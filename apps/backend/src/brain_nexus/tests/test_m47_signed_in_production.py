"""A person signed in for a client makes a piece by hand, of every kind, and starts an automation by hand (Mission 47).

The pipeline works with the person's own sign-in. What the platform spends and which AI services it has is closed to a
client's people, so the run reads those figures itself; before, every such run ended with a refusal. The other production
tests use development tokens, which are not people and are refused nothing: here every request comes from a session."""

from __future__ import annotations

import logging
import secrets
import uuid
from dataclasses import replace
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m43_automation_support import AU, ok
from brain_nexus.tests.wire_rules import wire_errors
from brain_nexus.workflows.automation import definition as D

B, P = "brand-m47sip", "prop-m47sip"
RUNS = "/sandbox/v1/production/runs"
PIPES = ["whatsapp", "shorts", "longform", "static", "carousel", "article"]


@pytest.fixture(scope="module")
def env(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    for k in ("BN_PRODUCTION_RUNS_DIR", "BN_MEDIA_STORE_DIR"):
        mp.setenv(k, str(tmp_path_factory.mktemp("sip")))
    mp.setenv("BN_PROVIDER_CONFIG", str(tmp_path_factory.mktemp("sip-cfg") / "absent.json"))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    pr = inprocess.principals(T1, B, P, "tsip")
    whole = []  # an automation belongs to the whole brand
    for who, roles, brand in (("author", ["publisher", "brand_editor"], B), ("approver", ["sandbox_approver"], B),
                              ("owner", ["tenant_admin"], None), ("viewer", ["viewer"], B)):
        whole.append(secrets.token_urlsafe(32))
        pr.table[whole[-1]] = {"actor_id": f"sip-whole-{who}", "roles": roles, "tenant_id": T1, "brand_id": brand, "property_id": None}
    inprocess.seed_brand(settings, db, tenant_id=T1, brand_id=B, property_id=P)
    with inprocess.build_client(settings, db, pr.table) as c:
        authn = c.app.state.sandbox.authn
        known = authn.authenticate
        mp.setattr(authn, "authenticate", lambda a: replace(known(a), session_id="signed-in", human=True))
        yield c, pr.author.token, pr.approver.token, *whole
    mp.undo()


def _h(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "Idempotency-Key": f"sip-{uuid.uuid4()}"}


def _failed(v: dict) -> dict:
    return {s["key"]: s["reason"] for s in v["stages"] if s["status"] == "FAILED"}


def test_the_figures_of_the_platform_stay_closed_to_a_client(env):
    c, author, *_ = env
    for path in ("spend", "providers"):
        r = c.get(f"/sandbox/v1/{path}", headers=_h(author))
        assert (r.status_code, r.json()["error_code"]) == (403, "PLATFORM_ONLY")


@pytest.mark.parametrize("n,pipeline", list(enumerate(PIPES)))
def test_a_signed_in_person_makes_a_piece_and_another_one_approves_it(env, n, pipeline):
    c, author, approver, *_ = env
    when = {} if pipeline == "article" else {"planned_date": (date.today() + timedelta(days=200 + n)).isoformat()}
    r = c.post(RUNS, headers=_h(author), json={"brand_id": B, "property_id": P, "pipeline": pipeline, **when})
    assert r.status_code == 202, r.text
    v = r.json()
    assert v["run_status"] == "AWAITING_APPROVAL" and not _failed(v), (v["run_status"], _failed(v))
    aid = v["waiting_for"]["approval_id"]
    item = next(i for i in ok(c.get("/sandbox/v1/approvals", headers=_h(approver)))["items"] if i["approval_id"] == aid)
    ok(c.post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(approver),
              json={"decision": "approve", "asset_hash": item["asset_hash"], "note": "checked"}))
    v = ok(c.post(f"{RUNS}/{v['run_id']}/advance", headers=_h(author), json={}))
    assert v["run_status"] not in ("FAILED", "AWAITING_APPROVAL", "REJECTED") and not _failed(v), (v["run_status"], _failed(v))
    said = c.get(f"{RUNS}/{v['run_id']}", headers=_h(author))
    page = said.json()  # what a stage says about itself is shown as it is (sandbox-client.ts PRODUCTION_OPAQUE)
    page["stages"] = [{k: x for k, x in s.items() if k not in ("evidence", "provenance", "media")} for s in page["stages"]]
    page = {k: x for k, x in page.items() if k not in ("invariants", "ai", "waiting_for")}
    assert not wire_errors(page)
    for hidden in ("real_reserved_or_consumed", "real_cap_microcredits", "real_providers_enabled"):
        assert hidden not in said.text
    if pipeline == "article":  # it is finished: that nothing was published or spent is said, without the platform's figures
        assert said.json()["invariants"] == {"publishing": {"passed": True}, "spending": {"passed": True}}


def test_the_owner_of_a_client_makes_a_piece_as_an_editor_of_its_brand_and_never_approves_it(env):
    """The owner works for every brand and has no content role: the stages run as the workload identity of the one brand."""
    c, _, approver, *_, owner, _ = env
    r = c.post(RUNS, headers=_h(owner), json={"brand_id": B, "property_id": P, "pipeline": "static", "topic": "Keeping a budget book",
                                              "planned_date": (date.today() + timedelta(days=230)).isoformat()})
    assert r.status_code == 202, r.text
    v = r.json()
    assert v["run_status"] == "AWAITING_APPROVAL" and not _failed(v), (v["run_status"], _failed(v))
    assert v["requested_by"] == "sip-whole-owner"
    aid = v["waiting_for"]["approval_id"]
    item = next(i for i in ok(c.get("/sandbox/v1/approvals", headers=_h(approver)))["items"] if i["approval_id"] == aid)
    say = {"decision": "approve", "asset_hash": item["asset_hash"], "note": "checked"}
    assert c.post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(owner), json=say).status_code in (403, 409)
    ok(c.post(f"/sandbox/v1/approvals/{aid}/decision", headers=_h(approver), json=say))
    v = ok(c.post(f"{RUNS}/{v['run_id']}/advance", headers=_h(owner), json={}))
    assert v["run_status"] == "AWAITING_EVIDENCE" and not _failed(v), (v["run_status"], _failed(v))


def test_who_may_not_make_a_piece_is_told_so_before_one_exists(env, admin_engine):
    c, _, approver, *_, viewer = env

    def count() -> int:
        with admin_engine.connect() as conn:
            return conn.execute(text("SELECT count(*) FROM brain_executions WHERE brand_id=:b"), {"b": B}).scalar_one()

    before = count()
    for who in (approver, viewer):
        r = c.post(RUNS, headers=_h(who), json={"brand_id": B, "property_id": P, "pipeline": "static", "topic": "Not for them"})
        assert (r.status_code, r.json()["error_code"]) == (403, "FORBIDDEN"), r.text
    assert count() == before


def test_a_signed_in_person_starts_an_automation_by_hand(env):
    c, _, _, author, approver, *_ = env
    d = D.template_definition("whatsapp_educational", topic_rotation=["Reading a price chart as a beginner"])
    a = ok(c.post(AU, headers=_h(author), json={"brand_id": B, "name": "By hand", "template_id": "whatsapp_educational",
                                                "definition": d}), 201)["automation_id"]
    assert ok(c.post(f"{AU}/{a}/versions/1/validate", headers=_h(author)))["valid"]
    v = ok(c.post(f"{AU}/{a}/versions/1/approve", headers=_h(approver), json={"note": "independent review"}))["version"]
    ok(c.post(f"{AU}/{a}/status", headers=_h(author), json={"status": "active", "expected_version": v}))
    r = c.post(f"{AU}/{a}/runs", headers=_h(author), json={"trigger": "manual"})
    assert r.status_code in (200, 202), r.text
    run = ok(c.get(f"{AU}/runs/{r.json()['run_id']}", headers=_h(author)))
    assert run["status"] in ("awaiting_approval", "held") and not run["failure"], (run["status"], run["failure"])


def test_an_unexpected_end_of_a_run_is_in_the_log_with_its_cause(env, monkeypatch, caplog):
    from brain_nexus.workflows.automation import execution as X

    def broken(*_a, **_k):
        def go(_p, _plan, _row):
            raise RuntimeError("the disk went away")
        return go

    c, _, _, author, *_ = env
    a = next(x for x in ok(c.get(AU, headers=_h(author)))["items"] if x["name"] == "By hand")["automation_id"]
    monkeypatch.setattr(X, "make_production_executor", broken)
    with caplog.at_level(logging.ERROR, logger="brain_nexus.automation"):
        r = c.post(f"{AU}/{a}/runs", headers=_h(author), json={"trigger": "manual"})
    rid = r.json()["run_id"]
    assert ok(c.get(f"{AU}/runs/{rid}", headers=_h(author)))["failure"]["error_code"] == "EXECUTION_ERROR"
    rec = next(x for x in caplog.records if rid in x.getMessage())
    assert rec.exc_info and "disk" in str(rec.exc_info[1])
