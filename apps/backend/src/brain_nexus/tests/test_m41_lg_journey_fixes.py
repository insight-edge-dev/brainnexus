"""Mission 41 Lane G: fixes for the three-client journey findings (operator-approved beyond RC4; sandbox, pre-T00).

Findings of ``docs/sandbox/evidence/m41_three_client_journey.md`` fixed here (each section names its finding):

* 12 (RC4 R16-02 separation of duties): the person who requested an intelligence brief can neither review nor reject
  it (403 ``SELF_APPROVAL``, by actor id and by human); a brief without a recorded requester fails closed (409
  ``REQUESTER_UNKNOWN``); every refusal is audited.
* 9: research analysis and brief generation of a suspended or archived client are refused like collection (403
  ``CLIENT_SUSPENDED`` / ``CLIENT_ARCHIVED``) and write nothing; the other clients are unaffected.

Synthetic clients are created through the platform API (never SQL). SQL here reads evidence only, except the one
documented setup step that recreates a brief generated before requesters were recorded. Mock providers only: nothing
leaves the machine.
"""

from __future__ import annotations

import secrets
import uuid
from typing import Any

import pytest
from sqlalchemy import text

from brain_nexus.sandbox.intelligence_models import BriefRequest
from brain_nexus.sandbox.intelligence_service import IntelligenceService
from brain_nexus.sandbox.media_router import STORE_ENV
from brain_nexus.sandbox.service import SandboxError
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S

W = S.world("m41lg", 3)
A, B, CS = W.clients  # A, B: owners and "the other client"; CS: suspended, reactivated, then archived (finding 9)
P, CL, IH = "/sandbox/v1/platform", "/sandbox/v1/clients", "/sandbox/v1/intelligence"


def _add(key: str, spec: dict) -> None:
    t = secrets.token_urlsafe(32)
    W.tok[key] = t
    W.table[t] = spec


for _t in W.clients:
    _b = f"{_t}-one"
    _add(f"{_b}:reviewer", {"actor_id": f"{_b}-reviewer", "roles": ["brand_editor"], "tenant_id": _t, "brand_id": _b,
                            "human": True})
    _add(f"{_b}:pub", {"actor_id": f"{_b}-pub", "roles": ["publisher"], "tenant_id": _t, "brand_id": _b})


def h(key: str, idem: bool = False) -> dict[str, str]:
    return W.h(key, idem=idem)


def _ok(r, code: int = 200) -> Any:
    assert r.status_code == code, f"{r.status_code} {r.text[:1500]}"
    return r.json()


def _err(r, status: int, code: str) -> dict:
    assert r.status_code == status and r.json().get("error_code") == code, f"{r.status_code} {r.text[:800]}"
    return r.json()


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("m41lg")
    for k, v in {"BN_PRODUCTION_RUNS_DIR": str(root / "runs"), STORE_ENV: str(root / "store"),
                 "BN_PROVIDER_CONFIG": str(root / "absent-provider-config.json")}.items():
        mp.setenv(k, v)
    for k in ("BN_TEMPORAL_DISPATCH", "BN_AUTOMATION_TEMPORAL_SYNC", "BN_KNOWLEDGE_TEMPORAL_SYNC",
              "BN_RESEARCH_TEMPORAL_SYNC", "BN_MEDIA_STORE_BACKEND"):
        mp.delenv(k, raising=False)  # in-process: no Temporal Schedule is created by this module
    with inprocess.build_client(settings, db, W.table) as client:
        client.store_root = root / "store"
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def world(c):
    nodes = S.seed(c, W)
    S.onboard(c, W)
    return {"nodes": nodes}


def _audit(admin_engine, event_type: str, ref: str) -> list[dict]:
    with admin_engine.connect() as conn:
        return [r[0] for r in conn.execute(text(
            "SELECT event FROM audit_log WHERE event->'envelope'->>'event_type'=:e"
            " AND event->'detail'->>'brief_id'=:b ORDER BY tenant_id, chain_index"), {"e": event_type, "b": ref})]


def _brief(c, key: str, brand: str, brief_id: str) -> dict:
    got = [x for x in _ok(c.get(f"{IH}/briefs", headers=h(key), params={"brand_id": brand, "limit": 100}))
           if x["brief_id"] == brief_id]
    assert len(got) == 1, got
    return got[0]


def _generate(c, key: str, brand: str, title: str, brief_type: str = "daily") -> dict:
    return _ok(c.post(f"{IH}/briefs/generate", headers=h(key), params={"brand_id": brand},
                      json={"brief_type": brief_type, "title": title}), 201)


def _status(c, tenant: str, to: str, reason: str) -> dict:
    cur = _ok(c.get(f"{CL}/{tenant}", headers=h("padmin1")))
    return _ok(c.post(f"{P}/clients/{tenant}/status", headers=h("padmin1"),
                      json={"status": to, "reason": reason, "expected_version": cur["version"]}))


# ---- finding 12: brief review has separation of duties (RC4 R16-02) --------------------------------------------------
def test_12_the_requester_of_a_brief_can_neither_review_nor_reject_it(c, world, admin_engine):
    b = f"{A}-one"
    hb = {"brand_id": b}
    requester = W.spec(f"{b}:editor")["actor_id"]
    brief = _generate(c, f"{b}:editor", b, "LG daily brief (self-review drill)")
    assert brief["status"] == "generated" and brief["requested_by"] == requester, brief
    for decision in ("reviewed", "rejected"):
        r = c.post(f"{IH}/briefs/{brief['brief_id']}/review", headers=h(f"{b}:editor"), params=hb,
                   json={"decision": decision, "note": "my own brief"})
        _err(r, 403, "SELF_APPROVAL")
    now = _brief(c, f"{b}:editor", b, brief["brief_id"])
    assert now["status"] == "generated" and now["reviewed_by"] is None and now["reviewed_at"] is None, now
    refused = _audit(admin_engine, "intelligence.brief_review_refused", brief["brief_id"])
    assert [(e["envelope"]["status"], e["envelope"]["actor_id"], e["detail"]["requested_decision"],
             e["detail"]["error_code"], e["detail"]["status_unchanged"]) for e in refused] == [
        ("rejected", requester, "reviewed", "SELF_APPROVAL", "generated"),
        ("rejected", requester, "rejected", "SELF_APPROVAL", "generated")], refused
    assert all(e["envelope"]["tenant_id"] == A and e["detail"]["requirement"] == "R16-02" for e in refused)
    assert _audit(admin_engine, "intelligence.brief_reviewed", brief["brief_id"]) == []


def test_12_a_distinct_reviewer_with_write_permission_reviews_it_and_the_review_is_audited(c, world, admin_engine):
    b = f"{A}-one"
    hb = {"brand_id": b}
    brief = _generate(c, f"{b}:editor", b, "LG daily brief (independent review)")
    bid = brief["brief_id"]
    # no write permission, or not a person: refused before separation of duties is even considered
    _err(c.post(f"{IH}/briefs/{bid}/review", headers=h(f"{b}:viewer"), params=hb, json={"decision": "reviewed"}),
         403, "FORBIDDEN")
    _err(c.post(f"{IH}/briefs/{bid}/review", headers=h(f"{b}:pub"), params=hb, json={"decision": "reviewed"}),
         403, "HUMAN_REVIEW_REQUIRED")
    rev = _ok(c.post(f"{IH}/briefs/{bid}/review", headers=h(f"{b}:reviewer"), params=hb,
                     json={"decision": "reviewed", "note": "independent review (synthetic)"}))
    reviewer = W.spec(f"{b}:reviewer")["actor_id"]
    assert (rev["status"], rev["reviewed_by"], rev["requested_by"]) == (
        "reviewed", reviewer, W.spec(f"{b}:editor")["actor_id"]), rev
    assert rev["reviewed_at"]
    ok = _audit(admin_engine, "intelligence.brief_reviewed", bid)
    assert len(ok) == 1 and ok[0]["envelope"]["status"] == "accepted" and ok[0]["envelope"]["actor_id"] == reviewer
    assert ok[0]["detail"] == {"brief_id": bid, "decision": "reviewed", "requested_by": W.spec(f"{b}:editor")["actor_id"],
                               "separation_of_duties": "OK"}, ok[0]["detail"]
    # a decided brief is not decided twice, and the requester still cannot touch it
    _err(c.post(f"{IH}/briefs/{bid}/review", headers=h(f"{b}:reviewer"), params=hb, json={"decision": "rejected"}),
         409, "BRIEF_NOT_REVIEWABLE")
    _err(c.post(f"{IH}/briefs/{bid}/review", headers=h(f"{b}:editor"), params=hb, json={"decision": "rejected"}),
         403, "SELF_APPROVAL")
    assert _brief(c, f"{b}:editor", b, bid)["status"] == "reviewed"
    # a rejection by a distinct reviewer archives the brief
    other = _generate(c, f"{b}:editor", b, "LG daily brief (independent rejection)")
    rej = _ok(c.post(f"{IH}/briefs/{other['brief_id']}/review", headers=h(f"{b}:reviewer"), params=hb,
                     json={"decision": "rejected", "note": "independent rejection (synthetic)"}))
    assert (rej["status"], rej["reviewed_by"]) == ("archived", reviewer), rej


def test_12_a_reviewer_from_another_client_is_refused_and_learns_nothing(c, world, admin_engine):
    b = f"{A}-one"
    brief = _generate(c, f"{b}:editor", b, "LG daily brief (cross-client drill)")
    bid = brief["brief_id"]
    for key in (f"{B}-one:editor", f"{B}:admin1"):
        # addressed through the owner's brand: the scope check refuses (403) before any read
        r = c.post(f"{IH}/briefs/{bid}/review", headers=h(key), params={"brand_id": b}, json={"decision": "reviewed"})
        assert r.status_code == 403, r.text
        assert bid not in r.text and A not in r.text, r.text
    # addressed through the other client's own brand: the brief does not exist there (404, same as a random id)
    r = c.post(f"{IH}/briefs/{bid}/review", headers=h(f"{B}-one:editor"), params={"brand_id": f"{B}-one"},
               json={"decision": "reviewed"})
    rnd = c.post(f"{IH}/briefs/{uuid.uuid4()}/review", headers=h(f"{B}-one:editor"), params={"brand_id": f"{B}-one"},
                 json={"decision": "reviewed"})
    assert (r.status_code, r.json()["error_code"]) == (rnd.status_code, rnd.json()["error_code"]) == (404, "NOT_FOUND")
    assert r.json()["message"] == rnd.json()["message"]
    assert _brief(c, f"{b}:editor", b, bid)["status"] == "generated"
    assert _audit(admin_engine, "intelligence.brief_reviewed", bid) == []


def test_12_the_same_person_under_another_actor_id_cannot_review_their_own_brief(db, settings, world, admin_engine):
    """One human = one IdP user (``core.approval_decision.human_key``): a second actor id of the requester's user is
    still the requester; a different user reviews."""
    svc = IntelligenceService(db, settings)
    b = f"{A}-one"
    user, other_user = str(uuid.uuid4()), str(uuid.uuid4())
    out = svc.generate_brief(W.p(f"{b}:editor", user_id=user), b,
                             BriefRequest(brief_type="weekly", title="LG weekly brief (one human, two actor ids)"))
    bid = str(out["brief_id"])
    with pytest.raises(SandboxError) as e:
        svc.review_brief(W.p(f"{b}:reviewer", user_id=user), b, bid, "reviewed", "same person, other actor id")
    assert (e.value.status, e.value.error_code) == (403, "SELF_APPROVAL")
    got = svc.review_brief(W.p(f"{b}:reviewer", user_id=other_user), b, bid, "reviewed", "a different person")
    assert got["status"] == "reviewed" and got["reviewed_by"] == W.spec(f"{b}:reviewer")["actor_id"]
    refused = _audit(admin_engine, "intelligence.brief_review_refused", bid)
    assert [x["detail"]["error_code"] for x in refused] == ["SELF_APPROVAL"]


def test_12_a_brief_without_a_recorded_requester_fails_closed(c, world, admin_engine):
    """A brief generated before requesters were recorded (Mission 40 PA briefs carry ``generated_by``; earlier ones
    do not) cannot show an independent review: 409 ``REQUESTER_UNKNOWN``, audited, nothing changes. The setup removes
    the requester from a fresh brief (the only write SQL of this module) to recreate such a row."""
    b = f"{A}-one"
    hb = {"brand_id": b}
    bid = _generate(c, f"{b}:editor", b, "LG daily brief (legacy, no requester)")["brief_id"]
    with admin_engine.begin() as conn:
        n = conn.execute(text("UPDATE intelligence_briefs SET metadata = metadata - 'generated_by' - "
                              "'generated_by_user' WHERE brief_id=:i AND tenant_id=:t"), {"i": bid, "t": A}).rowcount
    assert n == 1
    legacy = _brief(c, f"{b}:reviewer", b, bid)
    assert legacy["requested_by"] is None and legacy["status"] == "generated"
    for key in (f"{b}:reviewer", f"{b}:editor"):
        _err(c.post(f"{IH}/briefs/{bid}/review", headers=h(key), params=hb, json={"decision": "reviewed"}),
             409, "REQUESTER_UNKNOWN")
    assert _brief(c, f"{b}:reviewer", b, bid)["status"] == "generated"
    refused = _audit(admin_engine, "intelligence.brief_review_refused", bid)
    assert [(x["envelope"]["status"], x["detail"]["error_code"]) for x in refused] == [
        ("rejected", "REQUESTER_UNKNOWN"), ("rejected", "REQUESTER_UNKNOWN")]
    # the remedy works: a new brief records its requester and is independently reviewable
    fresh = _generate(c, f"{b}:editor", b, "LG daily brief (regenerated)")
    assert _ok(c.post(f"{IH}/briefs/{fresh['brief_id']}/review", headers=h(f"{b}:reviewer"), params=hb,
                      json={"decision": "reviewed"}))["status"] == "reviewed"


# ---- finding 9: analysis and briefs of a suspended or archived client are refused like collection --------------------
def _research_counts(admin_engine, tenant: str) -> dict[str, int]:
    with admin_engine.connect() as conn:
        return {t: conn.execute(text(f"SELECT count(*) FROM {t} WHERE tenant_id=:t"), {"t": tenant}).scalar_one()
                for t in ("intelligence_briefs", "trend_signals")}


def _analysis(c, key: str, brand: str):
    return c.post(f"{IH}/analysis/run", headers=h(key), params={"brand_id": brand}, json={"window_days": 7})


def test_09_a_suspended_client_cannot_run_analysis_or_generate_briefs_and_the_others_can(c, world, admin_engine):
    b = f"{CS}-one"
    _ok(_analysis(c, f"{b}:editor", b))  # active: the client's own analysis runs
    _generate(c, f"{b}:editor", b, "LG brief before the suspension")
    _status(c, CS, "suspended", "Mission 41 LG finding 9 drill")
    before = _research_counts(admin_engine, CS)
    _err(_analysis(c, f"{b}:editor", b), 403, "CLIENT_SUSPENDED")
    for bt in ("daily", "weekly"):
        _err(c.post(f"{IH}/briefs/generate", headers=h(f"{b}:editor"), params={"brand_id": b},
                    json={"brief_type": bt, "title": "LG brief while suspended"}), 403, "CLIENT_SUSPENDED")
    assert _research_counts(admin_engine, CS) == before  # nothing was written
    # the other clients are unaffected
    for t in (A, B):
        _ok(_analysis(c, f"{t}-one:editor", f"{t}-one"))
        _generate(c, f"{t}-one:editor", f"{t}-one", "LG brief while another client is suspended")
    # reads stay available to the suspended client (its data is not deleted)
    assert _ok(c.get(f"{IH}/briefs", headers=h(f"{b}:editor"), params={"brand_id": b}))
    # reactivation restores new work
    _status(c, CS, "active", "Mission 41 LG finding 9 drill: reactivated")
    _ok(_analysis(c, f"{b}:editor", b))
    _generate(c, f"{b}:editor", b, "LG brief after reactivation")


def test_09_an_archived_client_cannot_run_analysis_or_generate_briefs(c, world, admin_engine):
    b = f"{CS}-one"
    _status(c, CS, "suspended", "Mission 41 LG finding 9 drill: before archive")
    _status(c, CS, "archived", "Mission 41 LG finding 9 drill: archived")
    before = _research_counts(admin_engine, CS)
    _err(_analysis(c, f"{b}:editor", b), 403, "CLIENT_ARCHIVED")
    _err(c.post(f"{IH}/briefs/generate", headers=h(f"{b}:editor"), params={"brand_id": b},
                json={"brief_type": "daily", "title": "LG brief while archived"}), 403, "CLIENT_ARCHIVED")
    assert _research_counts(admin_engine, CS) == before
    # archive is terminal: the client never becomes active again
    cur = _ok(c.get(f"{CL}/{CS}", headers=h("padmin1")))
    _err(c.post(f"{P}/clients/{CS}/status", headers=h("padmin1"),
                json={"status": "active", "reason": "try to resume", "expected_version": cur["version"]}),
         409, "INVALID_TRANSITION")
    _ok(_analysis(c, f"{A}-one:editor", f"{A}-one"))
