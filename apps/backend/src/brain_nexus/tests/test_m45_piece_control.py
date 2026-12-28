"""Mission 45: one piece in the hands of one named person (API over a throwaway DB, mock providers): take, edit, pass on, hand
back, stop. The double takeover, an edit while the automation runs, a decision on an old version, who may never decide, and
the other client. Also who has which piece of work."""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain import production_b9c as pb
from brain_nexus.core import approval_decision as AD
from brain_nexus.core.authz import Principal
from brain_nexus.core.content_passport import content_id_of, run_of_id
from brain_nexus.core.contracts import Scope
from brain_nexus.core.piece_control import check, held_by
from brain_nexus.core.piece_store import runs_of
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.workflows.automation import places as PL
from brain_nexus.workflows.automation.execution import runner_executor
from brain_nexus.workflows.automation.runner_identity import RUNNER_ROLES
from brain_nexus.workflows.automation.store import AutomationStore

OP = "platform-operator"
BA, PA, BB, PB = "brand-m45p-a", "prop-m45p-a", "brand-m45p-b", "prop-m45p-b"
SPECS = {
    "padmin": {"actor_id": "m45p-padmin", "roles": ["platform_admin"], "tenant_id": OP},
    "admin": {"actor_id": "m45p-admin", "roles": ["tenant_admin"], "tenant_id": T1},
    "author": {"actor_id": "m45p-author", "roles": ["publisher", "brand_editor"], "tenant_id": T1, "brand_id": BA},
    "editor": {"actor_id": "m45p-editor", "roles": ["brand_editor", "sandbox_approver"], "tenant_id": T1, "brand_id": BA},
    "second": {"actor_id": "m45p-second", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": BA},
    "viewer": {"actor_id": "m45p-viewer", "roles": ["client_viewer"], "tenant_id": T1, "brand_id": BA},
    "approver": {"actor_id": "m45p-approver", "roles": ["sandbox_approver"], "tenant_id": T1},
    "other": {"actor_id": "m45p-other", "roles": ["publisher", "brand_editor"], "tenant_id": T2, "brand_id": BB},
}
TOK = {k: secrets.token_urlsafe(32) for k in SPECS}
TABLE = {TOK[k]: {"brand_id": None, "property_id": None, "human": True, **v} for k, v in SPECS.items()}
P, I, A = "/sandbox/v1/work/pieces", "/sandbox/v1/content/items", "/sandbox/v1/work/assignments"
WHY = "the wording needs a person"
RUNNER = Principal(actor_id=f"automation-runner:{BA}", roles=RUNNER_ROLES, human=False,
                   scope=Scope(tenant_id=T1, brand_id=BA, property_id=None))


def H(who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[who]}", "Idempotency-Key": f"m45p-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def c(db, settings, admin_engine, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    for k in ("BN_PRODUCTION_RUNS_DIR", "BN_MEDIA_STORE_DIR"):
        mp.setenv(k, str(tmp_path_factory.mktemp(k.lower())))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("m45p-cfg") / "absent.json"))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    for t, b, p in ((T1, BA, PA), (T2, BB, PB)):
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=p)
    with admin_engine.begin() as conn:
        for k, name in (("author", "Asha"), ("editor", "Ravi"), ("second", "Meera"), ("approver", "Dev")):
            conn.execute(text("INSERT INTO client_team_members (tenant_id, actor_id, display_name, roles, brand_id, created_by,"
                              " updated_by) VALUES (:t, :a, :n, :r, :b, 'm45p', 'm45p') ON CONFLICT DO NOTHING"),
                         {"t": T1, "a": SPECS[k]["actor_id"], "n": name, "r": SPECS[k]["roles"], "b": SPECS[k].get("brand_id")})
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:900]}"
    return r.json()


def refused(r, status, code):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:500]


def make(c, days, topic):
    run = ok(c.post("/sandbox/v1/production/runs", headers=H("author"), json={
        "brand_id": BA, "property_id": PA, "pipeline": "whatsapp", "topic": topic,
        "planned_date": (date.today() + timedelta(days=days)).isoformat()}), 202)
    assert run["run_status"] == "AWAITING_APPROVAL", [(s["key"], s["status"], s["reason"][:90]) for s in run["stages"]]
    return f"pr-{run['run_id']}"


def item(c, cid, who="author"):
    return ok(c.get(f"{I}/{cid}", headers=H(who)))


def take(c, cid, who="editor", version=1, reason=WHY):
    return c.post(f"{P}/{cid}/take", headers=H(who), json={"expected_version": version, "reason": reason})


def edit(c, cid, who="editor", fence=1, version=1, title="A calmer title", body="Write the plan down before you begin.",
         cta="Save this note.", note="made it shorter"):
    return c.post(f"{P}/{cid}/edit", headers=H(who), json={"fence": fence, "expected_version": version, "title": title,
                                                           "text": body, "call_to_action": cta, "note": note})


def back(c, cid, who="editor", fence=1, outcome="go_on", note="read it, the words are right now"):
    return c.post(f"{P}/{cid}/hand-back", headers=H(who), json={"fence": fence, "outcome": outcome, "note": note})


def approve(c, it, who="approver", **over):
    body = {"asset_hash": it["approval"]["asset_hash"], "content_version": it["approval"]["content_version"],
            "expected_version": it["versions_count"], **over}
    return c.post(f"{I}/{it['content_id']}/approve", headers=H(who), json=body)


def test_a_person_takes_over_edits_and_an_independent_person_decides_about_the_new_version(c, db):
    cid = make(c, 401, "Position sizing in calm markets")
    before = item(c, cid)
    seen = ok(c.get(f"{P}/{cid}", headers=H("editor")))
    assert seen["active"] is False and seen["actions"]["take"]["allowed"] and not seen["actions"]["edit"]["allowed"]
    assert seen["words"]["title"] and seen["words"]["text"]
    refused(edit(c, cid), 409, "NOT_TAKEN_OVER")
    assert take(c, cid, reason="no").status_code == 422
    refused(take(c, cid, version=2), 409, "VERSION_CHANGED")
    refused(take(c, cid, who="approver"), 403, "FORBIDDEN")
    got = ok(take(c, cid))
    assert (got["active"], got["mine"], got["fence"], got["holder_name"]) == (True, True, 1, "Ravi")
    # nobody else: no second takeover, no decision, no edit, no regeneration
    refused(take(c, cid, who="second"), 409, "ALREADY_TAKEN_OVER")
    now = item(c, cid)
    assert now["status"] == "held" and "taken over" in now["status_reason"] and "Ravi" not in now["status_reason"]
    assert now["approval"]["content_version"] == before["approval"]["content_version"] + 1
    refused(approve(c, now), 409, "PIECE_TAKEN_OVER")
    refused(c.post(f"/sandbox/v1/approvals/{now['approval_id']}/decision", headers=H("approver"), json={
        "decision": "reject", "asset_hash": now["approval"]["asset_hash"]}), 409, "PIECE_TAKEN_OVER")
    refused(edit(c, cid, who="second"), 403, "NOT_THE_HOLDER")
    refused(edit(c, cid, fence=7), 409, "FENCE_CONFLICT")
    refused(edit(c, cid, version=4), 409, "VERSION_CHANGED")
    words = seen["words"]
    refused(edit(c, cid, title=words["title"], body=words["text"], cta=words["call_to_action"]), 409, "CONTENT_UNCHANGED")
    no = edit(c, cid, body="Guaranteed profit for everybody who starts today.")
    refused(no, 422, "WORDS_REFUSED")
    assert item(c, cid)["versions_count"] == 1  # a refused edit leaves nothing behind

    done = ok(edit(c, cid, body="Write the plan down before you begin. Risk at most 7 percent."))
    assert done["version"] == 2 and done["edited"] and done["words"]["title"] == "A calmer title"
    now = item(c, cid)
    assert [v["origin"] for v in now["versions"]] == ["manual", "manual_edit"] and now["status"] == "held"
    assert now["script"]["title"] == "A calmer title" and "Save this note." in now["script"]["text"]
    assert any("7" in f["text"] for f in now["quality"]["findings"])  # a figure nobody has checked is said to the reviewer
    assert now["asset_count"] == before["asset_count"]
    first = ok(c.get(f"{I}/{cid}", headers=H("author"), params={"version": 1}))
    assert first["script"]["text"] == before["script"]["text"] and first["selected_status"] == "cancelled"
    with db.scoped(T1, BA) as conn:  # every list names the edited version by its piece, and the piece knows both runs
        runs = [r["run_id"] for r in runs_of(conn, T1, BA, cid)]
        assert runs == [now["production_run_id"], before["production_run_id"]]
        assert {content_id_of(conn, T1, run_of_id(conn, T1, r)) for r in runs} == {cid}
    refused(approve(c, now), 409, "PIECE_TAKEN_OVER")
    assert ok(back(c, cid))["active"] is False
    now = item(c, cid)
    assert now["status"] == "awaiting_approval" and now["approval_id"] != before["approval_id"]
    # whoever wrote, edited or asked for it never decides; the old approval is gone; the old hash is refused
    refused(approve(c, now, who="editor"), 409, "SELF_APPROVAL")
    refused(c.post(f"/sandbox/v1/approvals/{before['approval_id']}/decision", headers=H("approver"), json={
        "decision": "approve", "asset_hash": before["approval"]["asset_hash"]}), 409, "APPROVAL_REVOKED")
    refused(approve(c, now, asset_hash=before["approval"]["asset_hash"]), 409, "ASSET_HASH_MISMATCH")
    out = ok(approve(c, now))
    assert out["approval_decision"] == "GO" and out["item"]["status"] == "approved"
    assert "plans" in out["item"]["required_action"]
    ev = ok(c.get(f"{P}/{cid}", headers=H("author")))["events"]
    assert [e["event"] for e in ev] == ["handed_back", "edited", "taken"] and ev[0]["detail"]["disposition"] == "review"
    with db.scoped(T1, BA) as conn:
        st = conn.execute(text("SELECT status, result->>'run_status' FROM brain_executions WHERE execution_id=:e"),
                          {"e": uuid.UUID(now["production_run_id"])}).one()
        n = conn.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event::text LIKE '%content.piece.%'"),
                         {"t": T1}).scalar_one()
    assert tuple(st) == ("PREPARED", "COMPLETED") and n >= 3
    data = c.get(f"{I}/{cid}/media/{now['assets'][-1]['sha256']}/preview", headers=H("author"))
    assert data.status_code == 200


def test_an_edited_article_has_the_limit_and_the_checks_of_an_article_and_is_never_planned(c):
    """Mission 47 (C065): far longer than a message; after the decision its way ends, because the website is switched off."""
    run = ok(c.post("/sandbox/v1/production/runs", headers=H("author"), json={"brand_id": BA, "property_id": PA, "pipeline": "article"}), 202)
    assert run["run_status"] == "AWAITING_APPROVAL", [(s["key"], s["status"], s["reason"][:90]) for s in run["stages"]]
    cid = f"pr-{run['run_id']}"
    it = item(c, cid)
    assert (it["format_label"], it["platform"], it["destination"]["label"]) == ("Article", "website", "Website")
    assert ok(take(c, cid))["limits"]["text"] == 8000
    body = "\n\n".join(f"Part {n}\n" + "Write the plan down before you begin. " * 14 for n in ("one", "two", "three"))
    refused(edit(c, cid, body=body * 6), 422, "WORDS_REFUSED")
    assert ok(edit(c, cid, body=body))["version"] == 2
    ok(back(c, cid))
    done = ok(approve(c, item(c, cid)))["item"]
    assert (done["status"], done["required_action"]) == ("approved", None) and "switched off" in done["status_reason"]


def test_other_clients_and_readers_do_nothing(c):
    cid = make(c, 402, "Spread costs for beginners")
    for call in (take(c, cid, who="other"), c.get(f"{P}/{cid}", headers=H("other")), back(c, cid, who="other")):
        assert call.status_code == 404
    for call in (take(c, cid, who="viewer"), c.get(f"{P}/{cid}", headers=H("viewer"))):
        assert call.status_code == 403
    # the platform administrator looks and does not act on a client's content
    seen = ok(c.get(f"{P}/{cid}", headers=H("padmin"), params={"tenant_id": T1}))
    assert not any(a["allowed"] for a in seen["actions"].values())
    assert take(c, cid, who="padmin").status_code in (403, 404, 422)
    ok(take(c, cid))
    assert "Ravi" not in c.get(f"{I}/{cid}", headers=H("viewer")).text  # the client reads the state, not the name


def test_an_approval_given_before_the_takeover_is_void(c):
    cid = make(c, 403, "Reading an economic calendar")
    old = item(c, cid)
    assert ok(approve(c, old))["approval_decision"] == "GO"
    ok(take(c, cid))
    now = item(c, cid)
    assert now["approval"]["decision"] == "PENDING" and now["approval"]["asset_hash"] == old["approval"]["asset_hash"]
    ok(back(c, cid, note="nothing to change, the words are right"))
    stale = approve(c, old)  # the page of before the takeover
    assert stale.status_code == 409, stale.text
    assert ok(approve(c, item(c, cid)))["approval_decision"] == "GO"
    assert ok(c.get(f"{P}/{cid}", headers=H("author")))["events"][0]["detail"]["disposition"] == "continue"


def test_passing_on_and_stopping(c, db):
    cid = make(c, 404, "What a pip is")
    ok(take(c, cid))
    r = f"{P}/{cid}/reassign"
    body = {"fence": 1, "to": "m45p-second", "reason": "knows this topic better"}
    refused(c.post(r, headers=H("author"), json=body), 403, "NOT_THE_HOLDER")
    refused(c.post(r, headers=H("editor"), json={**body, "to": "m45p-approver"}), 409, "PERSON_NOT_AVAILABLE")  # no right to edit
    refused(c.post(r, headers=H("editor"), json={**body, "to": "m45p-other"}), 409, "PERSON_NOT_AVAILABLE")
    got = ok(c.post(r, headers=H("editor"), json=body))
    assert (got["fence"], got["holder_name"], got["mine"]) == (2, "Meera", False)
    refused(edit(c, cid), 409, "FENCE_CONFLICT")
    refused(edit(c, cid, fence=2), 403, "NOT_THE_HOLDER")
    # the client's administrator takes it away again
    assert ok(c.post(r, headers=H("admin"), json={**body, "fence": 2, "to": "m45p-author", "reason": "she is away today"}))[
        "holder"] == "m45p-author"
    out = ok(back(c, cid, who="author", fence=3, outcome="stop", note="the topic is out of date"))
    assert out["active"] is False
    now = item(c, cid)
    assert now["status"] == "cancelled" and "out of date" in now["status_reason"] and now["approval_decision"] == "REVOKED"
    refused(take(c, cid), 409, "PIECE_ENDED")
    refused(c.post(f"/sandbox/v1/approvals/{now['approval_id']}/decision", headers=H("approver"), json={
        "decision": "approve", "asset_hash": now["approval"]["asset_hash"]}), 409, "APPROVAL_REVOKED")
    # the list of runs, the run itself and the cockpit do not call it "held": nobody has to do anything with it
    rid = now["production_run_id"]
    page = ok(c.get("/sandbox/v1/executions", headers=H("author"), params={"q": rid, "include_children": True}))
    assert [x["state"] for x in page["items"] if x["id"] == rid] == ["cancelled"]
    assert ok(c.get(f"/sandbox/v1/executions/production/{rid}/graph", headers=H("author")))["state"] == "cancelled"
    cards = ok(c.get("/sandbox/v1/cockpit/snapshot", headers=H("author")))["decision_cards"]
    assert rid not in str(cards)


def ordered(admin_engine, cid, state, *, linked=True, tenant=T1, brand=BA):
    """An order to a provider for this piece, as the gateway records it. Nothing goes out."""
    run, rid = cid[3:], uuid.uuid4()
    key = f"m45p-order-{rid}" if linked else f"{run}:script:{rid}"
    with admin_engine.begin() as conn:
        conn.execute(text("INSERT INTO provider_requests (request_id, tenant_id, brand_id, provider_id, operation, idempotency_key, correlation_id,"
                          " state, charge_status, attempts, synthetic) VALUES (:i, :t, :b, 'm45p_voice', 'speech', :k, 'm45p', :s, 'POSSIBLE', 1, true)"),
                     {"i": rid, "t": tenant, "b": brand, "k": key, "s": state})
        if linked:
            conn.execute(text("INSERT INTO provider_request_links (tenant_id, brand_id, request_key, kind, provider_id, execution_id, brief_id, need_id,"
                              " role, ordered_by) VALUES (:t, :b, :k, 'ORDERED', 'm45p_voice', :e, 'brief', 'need', 'voice', 'm45p')"),
                         {"t": tenant, "b": brand, "k": key, "e": run})
    return rid


def settle(admin_engine, rid):
    with admin_engine.begin() as conn:  # an answer that never came is unclear first, and settled then
        conn.execute(text("UPDATE provider_requests SET state='UNCERTAIN' WHERE request_id=:i AND state='SENT'"), {"i": rid})
        conn.execute(text("UPDATE provider_requests SET state='RECONCILED', charge_status='NONE' WHERE request_id=:i"), {"i": rid})


@pytest.mark.parametrize("linked", [True, False])
def test_while_an_order_has_no_known_outcome_the_work_does_not_go_on(c, admin_engine, linked):
    cid, other = make(c, 420 + linked, f"What a swap is {linked}"), make(c, 422 + linked, f"What a margin call is {linked}")
    ok(take(c, cid)), ok(take(c, other))
    rid = ordered(admin_engine, cid, "UNCERTAIN", linked=linked)
    seen = ok(c.get(f"{P}/{cid}", headers=H("editor")))
    assert seen["unclear"]["count"] == 1 and "paid twice" in seen["unclear"]["text"] and seen["unclear"]["providers"] == ["m45p_voice"]
    refused(back(c, cid), 409, "OUTCOME_UNCLEAR")
    still = ok(c.get(f"{P}/{cid}", headers=H("editor")))
    assert (still["active"], still["fence"]) == (True, 1) and still["events"][0]["event"] == "taken"  # nothing has changed
    assert ok(back(c, other))["active"] is False  # another piece is not held up
    # the words may be changed meanwhile; the new version does not get around it
    ok(edit(c, cid))
    refused(back(c, cid), 409, "OUTCOME_UNCLEAR")
    settle(admin_engine, rid)
    done = ok(back(c, cid))
    assert done["active"] is False and done["unclear"] is None


def test_a_piece_with_an_unclear_order_can_be_stopped(c, admin_engine):
    cid = make(c, 424, "What a rollover is")
    ok(take(c, cid))
    rid = ordered(admin_engine, cid, "SENT")
    refused(back(c, cid), 409, "OUTCOME_UNCLEAR")
    assert ok(back(c, cid, outcome="stop", note="it is out of date"))["active"] is False
    settle(admin_engine, rid)


def evidence(c, cid, who="editor", fence=1, **kw):
    return c.post(f"{P}/{cid}/evidence", headers=H(who), json={"fence": fence, "source": "Yearly report of the exchange, page 4",
                                                               "url": "https://exchange.test/report", "note": "the figure stands there", **kw})


def test_evidence_of_the_holder_reaches_whoever_decides(c):
    cid = make(c, 425, "What an index is")
    refused(evidence(c, cid), 409, "NOT_TAKEN_OVER")
    ok(take(c, cid))
    refused(evidence(c, cid, who="second"), 403, "NOT_THE_HOLDER")
    refused(evidence(c, cid, fence=2), 409, "FENCE_CONFLICT")
    assert c.post(f"{P}/{cid}/evidence", headers=H("other"), json={"fence": 1, "source": "Another client"}).status_code == 404
    refused(evidence(c, cid, note="password: Sommer2026!x"), 422, "SECRET_REFUSED")
    for url in ("http://exchange.test/", "https://user@exchange.test/", "https://exchange.test/a b"):
        assert evidence(c, cid, url=url).status_code == 422, url
    before = ok(c.get(f"{P}/{cid}", headers=H("editor")))
    got = ok(evidence(c, cid))
    e = got["events"][0]
    assert (e["event"], e["actor_name"], e["reason"]) == ("evidence_added", "Ravi", "the figure stands there")
    assert e["detail"]["url"] == "https://exchange.test/report" and got["words"] == before["words"] and got["edited"] is False
    ok(back(c, cid))
    card = ok(c.get(f"{D}/{item(c, cid)['approval_id']}", headers=H("approver")))
    x = next(p for p in card["evidence"] if p["key"] == "added")
    assert x["state"] == "warn" and "Yearly report" in x["detail"] and "Ravi" in x["detail"] and x["link"] == f"/content/{cid}"
    plain = make(c, 426, "What a benchmark is")
    assert "added" not in [p["key"] for p in ok(c.get(f"{D}/{item(c, plain)['approval_id']}", headers=H("approver")))["evidence"]]


def queue(admin_engine, topic, n=1):
    """``n`` queued runs of an active automation, as a schedule leaves them."""
    aid, rids = uuid.uuid4(), []
    with admin_engine.begin() as conn:
        conn.execute(text("INSERT INTO client_entitlements (tenant_id, updated_by) VALUES (:t, 'm45p') ON CONFLICT DO NOTHING"),
                     {"t": T1})
        conn.execute(text("INSERT INTO automations (automation_id, tenant_id, brand_id, name, template_id, status, approved_version,"
                          " created_by) VALUES (:a, :t, :b, 'M45 piece', 'whatsapp_educational', 'active', 1, 'm45p')"),
                     {"a": aid, "t": T1, "b": BA})
        for _ in range(n):
            rid = uuid.uuid4()
            conn.execute(text("INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id, automation_version, trigger,"
                              " idempotency_key, created_by, detail) VALUES (:r, :t, :b, :a, 1, 'manual', :k, 'm45p', CAST(:d AS"
                              " jsonb))"), {"r": rid, "t": T1, "b": BA, "a": aid, "k": f"m45p-{rid}",
                                            "d": json.dumps({"plan": {"pipeline": "whatsapp", "topic_hint": topic},
                                                             "takeover_fence": 0})})
            rids.append(str(rid))
    return rids


def execute(c, db, settings, rid):
    with runner_executor(c.app.state.sandbox, c.app, RUNNER, "m45p") as ex:
        return AutomationStore(db, settings).execute(RUNNER, T1, rid, ex)


def test_a_takeover_while_the_automation_runs_stops_it_until_the_hand_back(c, db, settings, admin_engine, monkeypatch):
    (rid,) = queue(admin_engine, "Leverage explained slowly")
    cid, real, did = f"ar-{rid}", pb._run_stage, []

    def stage(ctx, s, st, reuse):
        out = real(ctx, s, st, reuse)
        if s.key == "creative_direction" and not did:
            did.append(ok(take(c, cid)))
            refused(edit(c, cid), 409, "PIECE_NOT_FINISHED")  # no edit of something the automation still makes
        return out

    monkeypatch.setattr(pb, "_run_stage", stage)
    got = execute(c, db, settings, rid)
    assert (got["status"], got["error_code"]) == ("queued", "PIECE_TAKEN_OVER"), got
    assert execute(c, db, settings, rid)["error_code"] == "PIECE_TAKEN_OVER"  # also when a worker asks again
    now = item(c, cid)
    assert now["status"] == "held" and not now["actions"]["retry_automation"]["allowed"], (now["status_reason"], [
        (s["key"], s["status"], s["reason"][:200]) for s in now["timeline"] if s["status"] not in ("PASS", "PENDING")])
    ok(back(c, cid))
    got = execute(c, db, settings, rid)
    assert got["status"] == "awaiting_approval", got
    # finished: taken over again, edited, and the automation's own run ends with that
    ok(take(c, cid, who="second"))
    ok(edit(c, cid, who="second", fence=3))
    with db.scoped(T1) as conn:
        assert tuple(conn.execute(text("SELECT status, error_code FROM automation_runs WHERE run_id=:r"),
                                  {"r": uuid.UUID(rid)}).one()) == ("held", "PIECE_EDITED")
    ok(back(c, cid, who="second", fence=3))
    now = item(c, cid)
    assert now["content_id"] == cid and now["status"] == "awaiting_approval" and now["versions"][-1]["origin"] == "manual_edit"
    with db.scoped(T1, BA) as conn:
        assert content_id_of(conn, T1, run_of_id(conn, T1, now["production_run_id"])) == cid
        assert runs_of(conn, T1, BA, cid)[0]["run_id"] == now["production_run_id"]
    listed = ok(c.get(I, headers=H("author"), params={"limit": 100}))["items"]
    assert [x["version"] for x in listed if x["content_id"] == cid] == [2] and not any(
        x["content_id"] == f"pr-{now['production_run_id']}" for x in listed)
    assert ok(approve(c, now))["item"]["status"] == "approved"


def test_a_waiting_run_is_taken_over_and_stopped_and_holds_up_nobody(c, db, settings, admin_engine):
    first, second = queue(admin_engine, "Two waiting runs", 2)

    def waits():
        with db.scoped(T1) as conn:
            conn.execute(text("UPDATE automation_runs SET priority=0 WHERE run_id=:r"), {"r": uuid.UUID(first)})
            run = conn.execute(text("SELECT * FROM automation_runs WHERE run_id=:r"), {"r": uuid.UUID(second)}).mappings().one()
            return PL.why_wait(conn, T1, dict(run), running=0, client_limit=1)

    assert waits() == "HIGHER_PRIORITY_FIRST"
    ok(take(c, f"ar-{first}"))
    assert execute(c, db, settings, first)["error_code"] == "PIECE_TAKEN_OVER"
    assert waits() != "HIGHER_PRIORITY_FIRST"  # it waits for a person now, not for the place
    ok(back(c, f"ar-{first}", outcome="stop", note="nobody needs this piece"))
    with db.scoped(T1) as conn:
        assert tuple(conn.execute(text("SELECT status, error_code FROM automation_runs WHERE run_id=:r"),
                                  {"r": uuid.UUID(first)}).one()) == ("cancelled", "PIECE_STOPPED")
        conn.execute(text("UPDATE automation_runs SET status='cancelled', finished_at=now() WHERE run_id=:r"),
                     {"r": uuid.UUID(second)})


def test_an_open_incident_of_the_watchdog_refuses_no_approval_and_no_release_asks_it(c, tmp_path, monkeypatch):
    """The pages say that the watchdog switches nothing off (watchdog-words.ts). If this test has to change, so do they."""
    from pathlib import Path

    import brain_nexus
    from brain_nexus.analytics.watchdog import freeze
    from brain_nexus.analytics.watchdog.store import WatchdogStore

    path = tmp_path / "wd.sqlite"
    store = WatchdogStore(path)
    with store.tx() as conn:
        conn.execute("INSERT INTO incidents (incident_id, dedup_key, service_id, scope, kind, severity, owner_role, status,"
                     " opened_at_ms) VALUES ('inc-m45', 'k', 'api', 'global', 'ABSENT', 'SEV1', 'ops', 'OPEN', 1)")
        freeze.open_freeze(store, conn, scope="global", incident_id="inc-m45", at_ms=2)
    monkeypatch.setenv("BN_WATCHDOG_STATE", str(path))
    assert freeze.check(store, f"{T1}/{BA}", "approval_decision").allowed is False  # what the watchdog itself would advise
    now = item(c, make(c, 409, "Keeping calm while the page is watched"))
    assert ok(approve(c, now))["item"]["status"] == "approved"
    root = Path(brain_nexus.__file__).parent
    asks = [f.name for d in ("publishing", "core", "workflows") for f in (root / d).rglob("*.py")
            if "watchdog.freeze" in (t := f.read_text(encoding="utf-8")) or "watchdog import freeze" in t]
    assert asks == [], "a part that approves, plans or releases asks the watchdog now"


def test_a_decision_is_given_to_a_person_until_a_time(c):
    cid = make(c, 405, "Stop orders in plain words")
    aid = item(c, cid)["approval_id"]
    q = {"kind": "approval", "ref": aid}
    seen = ok(c.get(A, headers=H("author"), params=q))
    assert seen["current"] is None and {"m45p-approver", "m45p-editor"} <= {x["actor_id"] for x in seen["people"]}
    due = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    body = {**q, "assignee": "m45p-approver", "due_at": due, "note": "please before Friday", "replaces": None}
    assert c.post(A, headers=H("viewer"), json=body).status_code == 403
    assert c.post(A, headers=H("other"), json=body).status_code == 404
    refused(c.post(A, headers=H("author"), json={**body, "assignee": "m45p-second"}), 409, "PERSON_NOT_AVAILABLE")
    refused(c.post(A, headers=H("author"), json={**body, "due_at": "2020-01-01T00:00:00Z"}), 422, "VALIDATION_FAILED")
    cur = ok(c.post(A, headers=H("author"), json=body))["current"]
    assert cur["assignee_name"] == "Dev" and cur["accepted_at"] is None and cur["due_at"]
    refused(c.post(A, headers=H("editor"), json=body), 409, "ASSIGNMENT_CHANGED")  # an old page
    assert [x["ref"] for x in ok(c.get(f"{A}/mine", headers=H("approver")))["items"]] == [aid]
    ans = {**q, "assignment_id": cur["assignment_id"], "answer": "accept"}
    refused(c.post(f"{A}/answer", headers=H("author"), json=ans), 403, "NOT_YOURS")
    assert ok(c.post(f"{A}/answer", headers=H("approver"), json=ans))["current"]["accepted_at"]
    refused(c.post(f"{A}/answer", headers=H("approver"), json=ans), 409, "ALREADY_ACCEPTED")
    refused(c.post(f"{A}/answer", headers=H("approver"), json={**ans, "answer": "return"}), 422, "VALIDATION_FAILED")
    out = ok(c.post(f"{A}/answer", headers=H("approver"), json={**ans, "answer": "return", "reason": "I am away"}))
    assert out["current"] is None and out["history"][0]["outcome"] == "returned"


def test_a_task_belongs_to_a_named_person(c, admin_engine):
    """T03: a stored task of the brand is given to a person of its team, never seen or given by another client."""
    task, h = str(uuid.uuid4()), "a" * 64
    with admin_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO context_handoffs (task_id, tenant_id, brand_id, receiver_role_id, receiver_capability_id, origin_workflow_id,"
            " target_workflow_id, subject_kind, subject_id, execution_id, originating_owner, passport_sha256, envelope_sha256,"
            " record_sha256, receipt_sha256, context_version, policy_version, passport, record, receipt, feedback, approval_id, created_by)"
            " VALUES (:i, :t, :b, 'A01', 'C001', 'W20', 'W12', 'calendar_entry', 'x', :i, 'm45p-author', :h, :h, :h, :h, '1', 1,"
            " '{}', '{}', '{}', '{}', :i, 'm45p-author')"), {"i": uuid.UUID(task), "t": T1, "b": BA, "h": h})
    q = {"kind": "task", "ref": task}
    assert ok(c.get(A, headers=H("author"), params=q))["current"] is None
    assert c.get(A, headers=H("other"), params=q).status_code == 404
    body = {**q, "assignee": "m45p-editor", "due_at": None, "note": None, "replaces": None}
    assert c.post(A, headers=H("other"), json=body).status_code == 404 and c.post(A, headers=H("viewer"), json=body).status_code == 403
    first = ok(c.post(A, headers=H("author"), json=body))["current"]
    assert first["assignee"] == "m45p-editor" and first["brand_id"] == BA
    again = ok(c.post(A, headers=H("author"), json={**body, "assignee": "m45p-approver", "replaces": first["assignment_id"]}))
    assert again["current"]["assignee"] == "m45p-approver" and again["history"][0]["outcome"] == "reassigned"


def test_the_check_of_the_words():
    a = {"financial": False, "language": "en", "platform": "whatsapp", "limit": 80, "rules": []}
    assert check("A calm plan.", "A plan.", **a) == ([], [])
    assert "too long" in check("word " * 40, "", **a)[0][0]
    assert "password" in " ".join(check("key sk-proj-" + "a1B2" * 12, "", **{**a, "limit": 500})[0])
    assert "English" in check("पहले योजना लिखें", "", **a)[0][0]
    assert check("Buy now, 12 percent.", "", **a)[0] or check("Buy now, 12 percent.", "", **a)[1]
    assert "12" in check("It was 12 percent.", "It was 5 percent.", **a)[1][0]
    stops, _ = check("Try our secret trick.", "", **{**a, "rules": [{"rule_id": "x", "rule": "prohibited_phrase", "value": "secret trick"}]})
    assert "prohibits" in stops[0]


def test_the_database_keeps_the_fence(c, db, admin_engine):
    cid = make(c, 406, "A fence is never lowered")
    ok(take(c, cid))
    for sql in ("UPDATE piece_takeovers SET holder='somebody' WHERE content_id=:c", "UPDATE piece_takeovers SET fence=0 WHERE content_id=:c",
                "DELETE FROM piece_takeovers WHERE content_id=:c", "UPDATE piece_control_events SET actor='x' WHERE content_id=:c"):
        with pytest.raises(DBAPIError), db.scoped(T1, BA) as conn:
            conn.execute(text(sql), {"c": cid})
    with db.scoped(T2) as conn:
        assert conn.execute(text("SELECT count(*) FROM piece_takeovers")).scalar_one() == 0


def test_the_rights_of_a_whole_page_are_those_of_each_approval(c, db, admin_engine):
    """The list reads every source once; the decision reads one approval. Both name the same people."""
    cid = make(c, 408, "Two readings of one rule")
    ok(take(c, cid))
    ok(edit(c, cid, body="Write the plan down before you begin."))
    held = str(item(c, cid)["approval_id"])
    with admin_engine.connect() as conn:
        user = conn.execute(text("INSERT INTO users (issuer, subject) VALUES ('m45p-test', :s) RETURNING user_id"), {"s": uuid.uuid4().hex}).scalar_one()
        conn.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, actor_id, roles, kind, created_by) VALUES"
                          " (:u, :t, 'm45p-editor', ARRAY['brand_editor'], 'internal', 'm45p')"), {"u": user, "t": T1})
        rows = [dict(r) for r in conn.execute(text("SELECT * FROM approvals WHERE tenant_id=:t"), {"t": T1}).mappings()]
        each = {str(r["approval_id"]): AD.forbidden_keys(conn, r, AD._run_for(conn, T1, str(r["approval_id"]))) for r in rows}
        assert AD._forbidden_all(conn, T1, rows) == each
        assert {f"user:{user}", "actor:m45p-editor", "actor:m45p-author"} <= each[held]
        for who in ("approver", "editor"):
            p = Principal(actor_id=SPECS[who]["actor_id"], roles=frozenset(SPECS[who]["roles"]), human=True, scope=Scope(tenant_id=T1, brand_id=None, property_id=None))
            said = AD.why_not_all(conn, p, T1, rows)
            assert said[held] == "TAKEN_OVER"
            for r in rows:
                a = str(r["approval_id"])
                assert (said[a] == "TAKEN_OVER") is (held_by(conn, T1, approval_id=a) is not None)
                assert said[a] == "TAKEN_OVER" or (said[a] == "OWN_WORK") is bool({AD.human_key(conn, T1, p.actor_id), f"actor:{p.actor_id}"} & each[a])
        conn.rollback()
    ok(back(c, cid))
    for who, why in (("approver", None), ("editor", "OWN_WORK"), ("author", "ROLE")):
        got = ok(c.get("/sandbox/v1/approvals?limit=100&order=newest", headers=H(who)))["items"]
        assert next(i for i in got if i["approval_id"] == held)["why_not"] == why


def test_the_pages_of_the_pieces_offer_a_decision_to_nobody_whom_it_refuses(c, db, settings, admin_engine):
    """A second account of whoever asked for the piece, somebody who edited it and somebody who signed it see no button; and a page with
    many pieces asks as often as a page with one."""
    from sqlalchemy import event

    from brain_nexus.core.content_items import ContentCenter

    cid = make(c, 413, "A pause before each step")
    ok(take(c, cid))
    ok(edit(c, cid))
    ok(back(c, cid))
    aid, plain = str(item(c, cid)["approval_id"]), make(c, 414, "A list on the wall")
    with admin_engine.begin() as conn:
        user = conn.execute(text("INSERT INTO users (issuer, subject) VALUES ('m45p-test', :s) RETURNING user_id"), {"s": uuid.uuid4().hex}).scalar_one()
        for actor, brand, role in (("m45p-author", BA, "publisher"), ("m45p-author-2", None, "sandbox_approver")):
            conn.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, brand_id, actor_id, roles, kind, created_by) VALUES"
                              " (:u, :t, :b, :a, ARRAY[:r], 'internal', 'm45p')"), {"u": user, "t": T1, "b": brand, "a": actor, "r": role})
    center = ContentCenter(db, settings)

    def may(name: str) -> tuple[bool, bool, bool]:
        p = Principal(actor_id=f"m45p-{name}", roles=frozenset({"sandbox_approver"}), human=True, scope=Scope(tenant_id=T1, brand_id=None, property_id=None))
        rows = center.summaries(p, T1, [cid, plain])
        page = center.get(p, cid)["actions"]
        assert page["approve"]["allowed"] is page["reject"]["allowed"] is rows[cid]["may_decide"], page["approve"]
        with db.scoped(T1) as conn:  # the answer of the decision, read without the runs of the page
            pending = [dict(r) for r in conn.execute(text("SELECT * FROM approvals WHERE tenant_id=:t AND decision='PENDING'"), {"t": T1}).mappings()]
            why = AD.why_not_all(conn, p, T1, pending)
        assert [rows[x]["may_decide"] for x in (cid, plain)] == [why[str(rows[x]["approval_id"])] is None for x in (cid, plain)], name
        return rows[cid]["may_decide"], rows[plain]["may_decide"], page["approve"]["allowed"]

    assert {n: may(n) for n in ("approver", "author", "author-2", "editor")} == {
        "approver": (True, True, True), "author": (False, False, False), "author-2": (False, False, False), "editor": (False, True, False)}
    r = approve(c, item(c, cid), who="editor")
    assert (r.status_code, r.json()["error_code"]) == (409, "SELF_APPROVAL"), r.text
    signed = uuid.uuid4()
    with admin_engine.begin() as conn:  # one of two signatures
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("INSERT INTO approval_signoffs (signoff_id, tenant_id, brand_id, approval_id, approver_actor_id, human_key, approver_human, roles, capacity, decision,"
                          " asset_sha256, content_version, policy, synthetic, created_at, expires_at) SELECT :s, tenant_id, brand_id, approval_id, 'm45p-approver',"
                          " 'actor:m45p-approver', true, ARRAY['sandbox_approver'], 'content', 'approve', asset_sha256, content_version, 'dual_independent', true, now(),"
                          " now() + interval '1 day' FROM approvals WHERE approval_id = CAST(:a AS uuid)"), {"s": signed, "a": aid})
    try:
        assert may("approver") == (False, True, False)
    finally:
        with admin_engine.begin() as conn:
            conn.execute(text("SET LOCAL session_replication_role = replica"))
            conn.execute(text("DELETE FROM approval_signoffs WHERE signoff_id = :s"), {"s": signed})
    asked: list[str] = []
    note = lambda *a: asked.append(a[2])  # noqa: E731
    p, counts = Principal(actor_id="m45p-approver", roles=frozenset({"sandbox_approver"}), human=True, scope=Scope(tenant_id=T1, brand_id=None, property_id=None)), []
    with admin_engine.connect() as conn:
        every = [f"pr-{x}" for x in conn.execute(text("SELECT execution_id FROM brain_executions WHERE brand_id = :b AND objective->>'kind' = 'production_run_b9c'"), {"b": BA}).scalars()]
    for ids in ([plain], every):
        d = center._load(T1, BA, ids)
        event.listen(db.engine, "before_cursor_execute", note)
        try:
            center._deciding(p, d)
        finally:
            event.remove(db.engine, "before_cursor_execute", note)
        counts.append((len(asked), len(d.why_not)))
        asked.clear()
    assert counts[0][0] == counts[1][0] <= 10 and counts[0][1] == 1 < counts[1][1], counts


# ---- the decision card --------------------------------------------------------------------------------------------------
D = "/sandbox/v1/work/decisions"


def test_the_card_of_a_decision(c, db):
    cid = make(c, 407, "Why a trade journal helps")
    it = item(c, cid)
    url = f"{D}/{it['approval_id']}"
    d = ok(c.get(url, headers=H("approver")))
    assert d["state"] == "open" and d["content_id"] == cid and d["bound_to"]["asset_hash"] == it["approval"]["asset_hash"]
    assert d["bound_to"]["version"] == it["approval"]["content_version"] and d["bound_to"]["files"] == it["asset_count"]
    o = {x["key"]: x for x in d["options"]}
    assert set(o) == {"approve", "approve_for_publication", "request_revision", "reject", "wait"} and o["approve"]["allowed"]
    assert not o["approve_for_publication"]["allowed"] and all(x["effect"] and x["undo"] for x in d["options"])
    assert d["recommendation"]["option"] != "approve"  # test material: a person has to look
    assert any("not reported" in x for x in d["uncertainty"]) and d["owner"]["assignment"] is None
    assert "m45p-author" not in [x["actor_id"] for x in d["owner"]["people"]]  # whoever asked for it is not offered
    assert item(c, cid)["approval_decision"] == "PENDING"  # looking decided nothing
    mine = {x["key"]: x for x in ok(c.get(url, headers=H("author")))["options"]}
    assert not mine["approve"]["allowed"]
    assert c.get(url, headers=H("other")).status_code == 404 and c.get(url, headers=H("viewer")).status_code == 403
    assert c.get(f"{D}/{uuid.uuid4()}", headers=H("approver")).status_code == 404
    away = ok(c.get(url, headers=H("padmin"), params={"tenant_id": T1}))
    assert not any(x["allowed"] for x in away["options"] if x["key"] != "wait")
    # taken over: nobody decides now; edited: this request is withdrawn and the new version has its own card
    ok(take(c, cid, who="second"))
    d = ok(c.get(url, headers=H("approver")))
    assert d["recommendation"]["option"] == "wait" and "Meera" in d["recommendation"]["because"][0]
    ok(edit(c, cid, who="second", body="Write one line after every trade. Read them on Sunday."))
    d = ok(c.get(url, headers=H("approver")))
    assert d["state"] == "superseded" and d["options"] == [] and d["recommendation"]["option"] is None
    ok(back(c, cid, who="second"))
    new = ok(c.get(f"{D}/{item(c, cid)['approval_id']}", headers=H("approver")))
    assert new["state"] == "open" and new["bound_to"]["piece_version"] == 2
    assert "m45p-second" not in [x["actor_id"] for x in new["owner"]["people"]]
    # what people decided before is shown with the version it was for, and no longer as valid once the piece changed
    ok(approve(c, item(c, cid)))
    past = ok(c.get(f"{D}/{item(c, cid)['approval_id']}", headers=H("approver")))
    first = past["earlier"][0]
    assert past["state"] == "approved" and past["now"]["label"] == item(c, cid)["status_label"]
    assert (first["same_piece"], first["approved"], first["counts"], first["by"]) == (True, True, True, "Dev"), first
    held = ok(take(c, cid, who="second", version=2))
    again = ok(c.get(f"{D}/{past['approval_id']}", headers=H("approver")))["earlier"][0]
    assert again["approval_id"] == first["approval_id"] and again["counts"] is False
    ok(back(c, cid, who="second", fence=held["fence"]))


def test_a_draft_without_a_page_of_its_own_shows_all_its_words(c, admin_engine):
    """The list shows the beginning and says so by three dots; the page of the decision shows everything, to this client only."""
    run, aid, words = uuid.uuid4(), uuid.uuid4(), "Write the plan down before you begin. " * 40 + "The last sentence."
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256, author_id, risk_class,"
                          " level, decision, source, synthetic) VALUES (:a, :t, :b, :p, :s, :h, 'agent:A15', 'standard', 'sandbox_review',"
                          " 'PENDING', 'SYNTHETIC', true)"), {"a": aid, "t": T1, "b": BA, "p": PA, "s": f"brain:{run}:W07", "h": "a" * 64})
        conn.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, property_id, actor_id, correlation_id, idempotency_key,"
                          " request_sha256, temporal_workflow_id, spec_workflow_id, status, objective, plan, result, approval_id) VALUES (:e, :t, :b,"
                          " :p, 'm45p-author', 'c', :k, :h, :k, 'W07', 'RUNNING', '{}', CAST(:n AS jsonb), CAST(:r AS jsonb), :a)"),
                     {"e": run, "t": T1, "b": BA, "p": PA, "k": f"m45p-{run}", "h": "0" * 64, "a": aid,
                      "n": json.dumps({"workflow_id": "W07", "workflow_name": "A draft"}), "r": json.dumps({"title": "A plan", "payload": words})})
    listed = ok(c.get("/sandbox/v1/approvals?limit=100&order=newest", headers=H("approver")))["items"]
    short = next(i for i in listed if i["approval_id"] == str(aid))["about"]["words"]
    assert short.endswith(" …") and len(short) < len(words)
    card = ok(c.get(f"{D}/{aid}", headers=H("approver")))
    assert card["text"] == words and card["content_id"] is None and card["evidence"][0]["state"] == "warn"
    assert card["recommendation"]["option"] == "look"  # nobody is told that a text nobody checked is in order
    assert c.get(f"{D}/{aid}", headers=H("other")).status_code == 404
    assert ok(c.get(f"{D}/{item(c, make(c, 412, 'A piece with its own page'))['approval_id']}", headers=H("approver")))["text"] is None


def test_the_runs_of_a_client_can_be_read_by_the_page(c):
    """A page refuses an answer with a time in another form: one stage of one production run hid every run of the client."""
    from brain_nexus.tests.test_m45_work_map import UNREAD
    from brain_nexus.tests.wire_rules import wire_errors

    from brain_nexus.sandbox.models import _canonical_echo_ts

    cid = make(c, 411, "Why a pause helps")
    ok(take(c, cid))
    ok(edit(c, cid))  # the new version is written by the hand of a person, in another place of the code
    run = item(c, cid)["production_run_id"]
    listed = ok(c.get("/sandbox/v1/brain/executions?limit=50", headers=H("author")))
    assert [e for e in wire_errors(listed) if not UNREAD.search(e.split(":")[0])] == []  # what the page checks, and no more
    mine = next(i for i in listed["items"] if i["execution_id"] == run)
    assert mine["result"] is None and mine["steps"] == [] and mine["status"] and mine["objective"]["topic"]
    # the list leads to the piece by the run: a later version opens the piece it belongs to, for its own client only
    assert f"pr-{run}" != cid and item(c, f"pr-{run}")["content_id"] == cid and item(c, f"pr-{run}", "approver")["content_id"] == cid
    assert c.get(f"{I}/pr-{run}", headers=H("other")).status_code == 404 == c.get(f"{I}/pr-{uuid.uuid4()}", headers=H("author")).status_code
    whole = ok(c.get(f"/sandbox/v1/brain/executions/{run}", headers=H("author")))
    assert [e for e in wire_errors(whole) if not UNREAD.search(e.split(":")[0])] == []
    assert whole["result"]["stages"] and any(s["started_at"] for s in whole["result"]["stages"])
    # what older records hold
    old = {"started_at": "2026-12-25T01:24:33.123456+05:30", "note": "2026-12-25T01:24:33+00:00", "ends_at": None}
    assert _canonical_echo_ts(old) == {"started_at": "2026-12-24T19:54:33.123Z", "note": "2026-12-25T01:24:33+00:00", "ends_at": None}


def test_the_recommendation_never_says_approve_when_something_is_wrong_or_unknown():
    from brain_nexus.core.decision_card import recommend

    def say(*states, wait=(), open_=True):
        pts = [{"key": s, "label": s, "state": s, "detail": "d", "link": None} for s in states]
        return recommend(open_=open_, wait=list(wait), points=pts, piece=True)["option"]

    assert say("ok", "ok") == "approve" and say("ok", "warn") == "look" and say("warn", "unknown") == "wait"
    assert say("unknown", "bad") == "request_revision" and say("ok", wait=["stopped"]) == "wait"
    assert say() == "wait" and say("ok", open_=False) is None
