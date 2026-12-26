"""Mission 45: what the dashboards may do (API over a throwaway DB; everything synthetic).

A plan change with its limits, a client's credits where they are used, a takeover read by the platform administrator, and a
seen incident of the watchdog. Every action with its refusals and with the other client left untouched."""

from __future__ import annotations

import secrets
import time
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.analytics.watchdog import incident, registry
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.sandbox import watchdog_router as wr
from brain_nexus.scenarios import inprocess
from brain_nexus.workflows.automation.store import AutomationStore
from brain_nexus.tests.test_watchdog_state import SINKS, _sha, _state

OP, A, B = "platform-operator", "m45d", "m45e"
TOK = {"padmin": secrets.token_urlsafe(32), "bot": secrets.token_urlsafe(32)}
TABLE: dict[str, dict] = {
    TOK["padmin"]: {"actor_id": "m45d-padmin", "roles": ["platform_admin"], "tenant_id": OP, "human": True},
    TOK["bot"]: {"actor_id": "m45d-bot", "roles": ["platform_admin"], "tenant_id": OP}}
for _cid in (A, B):
    for _k, _spec in {
        "admin": {"roles": ["tenant_admin"], "human": True},
        "author": {"roles": ["brand_editor", "publisher"], "human": True, "brand_id": f"{_cid}-one"},
        "approver": {"roles": ["sandbox_approver"], "human": True, "brand_id": f"{_cid}-one"},
        "viewer": {"roles": ["client_viewer"], "human": True, "brand_id": f"{_cid}-one"},
    }.items():
        _t = secrets.token_urlsafe(32)
        TOK[f"{_cid}:{_k}"] = _t
        TABLE[_t] = {"actor_id": f"{_cid}-{_k}", "tenant_id": _cid, **_spec}
CLIENTS = "/sandbox/v1/platform/clients"


def H(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[key]}", "Idempotency-Key": f"m45-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m45d-runs")))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:500]}"
    return r.json()


def no(r, status: int, code: str):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:500]
    return r.json()


def plan(c, plan_id: str, **limits) -> None:
    now = next((p for p in ok(c.get("/sandbox/v1/platform/plans", headers=H("padmin")))["items"] if p["plan_id"] == plan_id), None)
    ok(c.put("/sandbox/v1/platform/plans", headers=H("padmin"), json={
        "plan_id": plan_id, "name": f"{plan_id} (synthetic)", "limits": limits, "expected_version": now and now["version"]}))


@pytest.fixture(scope="module")
def world(c):
    plan(c, "m45-small", max_brands=2, max_accounts=4, max_automations=3)
    plan(c, "m45-large", max_brands=5, max_accounts=20, max_automations=12, max_concurrent_runs=4)
    out = {}
    for cid in (A, B):
        cr = ok(c.post(CLIENTS, headers=H("padmin"), json={
            "tenant_id": cid, "display_name": f"M45 {cid} (synthetic)", "plan_id": "m45-small",
            "brands": [{"brand_id": f"{cid}-one", "name": "One"}]}), 201)
        ok(c.post(f"{CLIENTS}/{cid}/status", headers=H("padmin"),
                  json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
        acc = ok(c.post("/sandbox/v1/accounts", headers=H(f"{cid}:admin"), json={
            "brand_id": f"{cid}-one", "platform": "whatsapp", "handle": f"{cid}-wa", "display_name": f"{cid} wa",
            "timezone": "UTC", "approved_formats": ["whatsapp_text"], "credential_ref": f"vault://bn/{cid}/wa"}), 201)
        a = ok(c.post("/sandbox/v1/automations", headers=H(f"{cid}:author"), json={
            "brand_id": f"{cid}-one", "name": "M45", "template_id": "whatsapp_educational",
            "settings": {"account_ids": [acc["account_id"]], "topic_rotation": ["One topic", "Two topic"]}}), 201)
        aid = a["automation_id"]
        ok(c.post(f"/sandbox/v1/automations/{aid}/versions/1/validate", headers=H(f"{cid}:author")))
        ap = ok(c.post(f"/sandbox/v1/automations/{aid}/versions/1/approve", headers=H(f"{cid}:approver"),
                       json={"note": "independent synthetic review"}))
        ok(c.post(f"/sandbox/v1/automations/{aid}/status", headers=H(f"{cid}:author"),
                  json={"status": "active", "expected_version": ap["version"]}))
        out[cid] = aid
    return out


def client(c, cid: str) -> dict:
    return ok(c.get(f"/sandbox/v1/clients/{cid}", headers=H("padmin")))


def limits(c, cid: str) -> dict:
    e = client(c, cid)["entitlements"]
    return {k: e[k] for k in ("max_brands", "max_accounts", "max_automations", "max_concurrent_runs")}


def audit(admin_engine, tenant: str, kind: str) -> list[dict]:
    with admin_engine.connect() as conn:
        return [r[0] for r in conn.execute(text("SELECT event FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type'"
                                                "=:k ORDER BY chain_index"), {"t": tenant, "k": kind})]


# ---- plan and limits -----------------------------------------------------------------------------------------------
def preview(c, cid: str, plan_id: str | None) -> dict:
    return ok(c.get(f"{CLIENTS}/{cid}/plan-preview", headers=H("padmin"), params={"plan_id": plan_id} if plan_id else {}))


def change(pv: dict, **over) -> dict:
    return {"plan_id": pv["new_plan_id"], "confirmed_limits": {x["limit"]: x["new"] for x in pv["limits"]},
            "expected_client_version": pv["client_version"], "expected_limits_version": pv["limits_version"],
            "reason": "the client bought more", **over}


def test_a_plan_changes_the_limits_as_they_were_shown_and_confirmed(c, world, admin_engine):
    before, other = limits(c, A), limits(c, B)
    assert before["max_accounts"] == 4
    pv = preview(c, A, "m45-large")
    assert {x["limit"]: (x["old"], x["new"], x["in_use"], x["too_low"]) for x in pv["limits"]} == {
        "max_brands": (2, 5, 1, False), "max_accounts": (4, 20, 1, False), "max_automations": (3, 12, 1, False),
        "max_concurrent_runs": (before["max_concurrent_runs"], 4, None, False)}
    assert limits(c, A) == before  # reading changes nothing
    done = ok(c.post(f"{CLIENTS}/{A}/plan", headers=H("padmin"), json=change(pv)))
    assert done["plan_id"] == "m45-large" and limits(c, A) == {"max_brands": 5, "max_accounts": 20, "max_automations": 12,
                                                               "max_concurrent_runs": 4}
    assert limits(c, B) == other and client(c, B)["plan_id"] == "m45-small"
    for tenant in (A, OP):  # the client's chain and the operator's
        d = audit(admin_engine, tenant, "client.plan_changed")[-1]["detail"]
        assert (d["plan_before"], d["plan_after"], d["reason"]) == ("m45-small", "m45-large", "the client bought more")
        assert d["before"] == before and d["after"]["max_accounts"] == 20
    # the same page again, or somebody else in between
    no(c.post(f"{CLIENTS}/{A}/plan", headers=H("padmin"), json=change(pv)), 409, "VERSION_CONFLICT")
    no(c.post(f"{CLIENTS}/{A}/plan", headers=H("padmin"), json=change(preview(c, A, "m45-large"))), 409, "NOTHING_TO_CHANGE")


def test_a_plan_that_changed_after_it_was_read_needs_a_new_confirmation(c, world):
    plan(c, "m45-moving", max_brands=3)
    pv, before = preview(c, B, "m45-moving"), limits(c, B)
    plan(c, "m45-moving", max_brands=9)
    e = no(c.post(f"{CLIENTS}/{B}/plan", headers=H("padmin"), json=change(pv)), 409, "PLAN_LIMITS_CHANGED")
    assert "again" in e["message"] and limits(c, B) == before
    no(c.post(f"{CLIENTS}/{B}/plan", headers=H("padmin"), json=change(preview(c, B, "m45-moving"), confirmed_limits={})),
       409, "PLAN_LIMITS_CHANGED")


def test_a_lower_limit_is_marked_and_what_exists_stays(c, world):
    plan(c, "m45-none", max_accounts=0)
    pv = preview(c, B, "m45-none")
    assert [x["limit"] for x in pv["limits"] if x["too_low"]] == ["max_accounts"]
    ok(c.post(f"{CLIENTS}/{B}/plan", headers=H("padmin"), json=change(pv)))
    assert len(ok(c.get("/sandbox/v1/accounts", headers=H(f"{B}:admin")))["items"]) == 1
    r = c.post("/sandbox/v1/accounts", headers=H(f"{B}:admin"), json={
        "brand_id": f"{B}-one", "platform": "whatsapp", "handle": "m45-second", "display_name": "second", "timezone": "UTC",
        "approved_formats": ["whatsapp_text"], "credential_ref": f"vault://bn/{B}/second"})
    no(r, 422, "LIMIT_EXCEEDED")
    # back; and "no plan" keeps the limits
    ok(c.post(f"{CLIENTS}/{B}/plan", headers=H("padmin"), json=change(preview(c, B, "m45-small"))))
    pv = preview(c, B, None)
    assert pv["changes"] == 0 and pv["new_plan_id"] is None
    before = limits(c, B)
    assert ok(c.post(f"{CLIENTS}/{B}/plan", headers=H("padmin"), json=change(pv)))["plan_id"] is None and limits(c, B) == before


def test_only_a_person_who_administers_the_platform_changes_a_plan(c, world):
    pv = preview(c, A, "m45-small")
    for who in (f"{A}:admin", f"{A}:viewer", f"{B}:admin", "bot"):
        assert c.get(f"{CLIENTS}/{A}/plan-preview?plan_id=m45-small", headers=H(who)).status_code == 403, who
        assert c.post(f"{CLIENTS}/{A}/plan", headers=H(who), json=change(pv)).status_code == 403, who
    v = client(c, A)["version"]
    no(c.patch(f"/sandbox/v1/clients/{A}", headers=H("padmin"), json={"expected_version": v, "plan_id": "m45-small"}),
       409, "PLAN_CHANGE_NEEDS_CONFIRMATION")
    ok(c.patch(f"/sandbox/v1/clients/{A}", headers=H("padmin"),  # the same plan is no change
               json={"expected_version": v, "plan_id": client(c, A)["plan_id"], "display_name": "M45 renamed"}))
    no(c.get(f"{CLIENTS}/{A}/plan-preview?plan_id=m45-absent", headers=H("padmin")), 422, "PLAN_UNAVAILABLE")
    no(c.get(f"{CLIENTS}/m45-nobody/plan-preview?plan_id=m45-small", headers=H("padmin")), 404, "NOT_FOUND")
    no(c.put("/sandbox/v1/platform/plans", headers=H("padmin"), json={"plan_id": "m45-bad", "name": "x", "limits": {
        "max_brands": 100_000}}), 422, "VALIDATION_FAILED")
    assert c.post(f"{CLIENTS}/{A}/plan", headers=H("padmin"), json=change(pv, reason="")).status_code == 422


# ---- the client's credits -------------------------------------------------------------------------------------------
def credits(c, cid: str, **values) -> None:
    v = client(c, cid)["entitlements"]["version"]
    ok(c.put(f"{CLIENTS}/{cid}/limits", headers=H("padmin"), json={"expected_version": v, **values}))


def run(c, world, cid: str):
    return c.post(f"/sandbox/v1/automations/{world[cid]}/runs", headers=H(f"{cid}:author"), json={"trigger": "manual"})


def budget(c, world, cid: str) -> dict:
    return ok(c.get(f"/sandbox/v1/automations/{world[cid]}/budget", headers=H(f"{cid}:author")))


def test_the_credits_of_a_month_stop_a_run_before_it_starts(c, world, admin_engine):
    b = budget(c, world, A)
    ceiling = b["ceiling_microcredits"]
    assert ceiling > 0 and "client_credits" not in [x["scope"] for x in b["checks"]]  # none given: no limit
    credits(c, A, credit_allocation_microcredits=ceiling - 1)
    b = budget(c, world, A)
    assert b["fits"] is False and b["refusal_code"] == "CLIENT_CREDITS_USED_UP"
    row = next(x for x in b["checks"] if x["scope"] == "client_credits")
    assert (row["limit"], row["reserved"], row["fits"]) == (ceiling - 1, 0, False)
    no(run(c, world, A), 402, "CLIENT_CREDITS_USED_UP")
    with admin_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND status='queued'"), {"t": A}).scalar() == 0
    assert budget(c, world, B)["fits"] is True  # another client is not touched
    # two limits side by side, each by itself: one run fits both, a second one has credits left but no spending limit
    credits(c, A, credit_allocation_microcredits=2 * ceiling, spend_limit_microcredits=ceiling)
    svc = c.app.state.sandbox
    author = Principal(actor_id=f"{A}-author", roles=frozenset({"brand_editor", "publisher"}), human=True,
                       scope=Scope(tenant_id=A, brand_id=f"{A}-one", property_id=None))
    queued, created = AutomationStore(svc.db, svc.settings).start_run(author, A, world[A], {"trigger": "manual"}, f"m45-{uuid.uuid4()}", None)
    assert created and queued["status"] == "queued"
    b = budget(c, world, A)
    assert [(x["scope"], x["fits"]) for x in b["checks"] if x["scope"].startswith("client")] == [("client_credits", True), ("client", False)]
    no(run(c, world, A), 402, "CLIENT_SPEND_LIMIT_EXCEEDED")
    credits(c, A, credit_allocation_microcredits=0, spend_limit_microcredits=0)
    assert budget(c, world, A)["fits"] is True


# ---- takeover: reading for the platform administrator, deciding for the client -----------------------------------------
def test_the_platform_administrator_reads_a_takeover_but_never_takes_or_ends_one(c, world):
    url = f"/sandbox/v1/automations/takeovers/{A}-one"
    assert ok(c.get(f"{url}?tenant_id={A}", headers=H("padmin")))["active"] is False
    r = c.post(f"{url}/take?tenant_id={A}", headers=H("padmin"), json={"reason": "I take over"})
    assert r.status_code == 403, r.text
    ok(c.post(f"{url}/take", headers=H(f"{A}:admin"), json={"reason": "a person answers"}))
    st = ok(c.get(f"{url}?tenant_id={A}", headers=H("padmin")))
    assert st["active"] is True
    r = c.post(f"{url}/release?tenant_id={A}", headers=H("padmin"), json={"expected_fence": st["fence"]})
    assert r.status_code == 403, r.text
    assert ok(c.get(url, headers=H(f"{A}:admin")))["active"] is True
    # another client, and a program with the platform role
    assert c.get(f"{url}?tenant_id={A}", headers=H(f"{B}:admin")).status_code == 403
    assert c.get(url, headers=H(f"{B}:admin")).status_code == 404
    assert c.get(f"{url}?tenant_id={A}", headers=H("bot")).status_code == 403
    assert c.get(f"/sandbox/v1/automations/takeovers/{A}-one?tenant_id={B}", headers=H("padmin")).status_code == 404
    ok(c.post(f"{url}/release", headers=H(f"{A}:admin"), json={"expected_fence": st["fence"]}))


# ---- seen incidents ----------------------------------------------------------------------------------------------------
ACK = "/sandbox/v1/platform/incidents/acknowledgements"


def test_an_incident_is_acknowledged_once_with_a_reason_and_the_watchdog_is_not_touched(c, tmp_path, monkeypatch, admin_engine):
    now = int(time.time() * 1000)  # the API reads against the real clock
    path, store = _state(tmp_path, beat_at=now, registered_at=now - 5_000)
    _, iid = incident.open_or_suppress(store, SINKS, service=registry.services(store)[0], kind="STALE_HEARTBEAT", at_ms=now, detail={})
    body = {"incident_id": iid, "reason": "the test server was off for the holidays"}
    monkeypatch.delenv(wr.WATCHDOG_ENV, raising=False)
    no(c.post(ACK, headers=H("padmin"), json=body), 503, "WATCHDOG_STATE_UNAVAILABLE")
    monkeypatch.setenv(wr.WATCHDOG_ENV, str(path))
    before = _sha(path)
    for who in (f"{A}:admin", f"{A}:viewer", f"{A}:author", "bot"):
        assert c.post(ACK, headers=H(who), json=body).status_code == 403, who
        assert c.get(ACK, headers=H(who)).status_code == 403, who
    assert c.post(ACK, json=body).status_code == 401
    assert c.post(ACK, headers=H("padmin"), json={**body, "reason": "ok"}).status_code == 422
    assert c.post(ACK, headers=H("padmin"), json={**body, "reason": "      "}).status_code == 422
    no(c.post(ACK, headers=H("padmin"), json={**body, "incident_id": "INC-unknown"}), 404, "NOT_FOUND")
    assert not [i for i in ok(c.get(ACK, headers=H("padmin")))["items"] if i["incident_id"] == iid]
    row = ok(c.post(ACK, headers=H("padmin"), json=body), 201)["items"][0]
    assert (row["incident_id"], row["service_id"], row["reason"], row["acknowledged_by"], row["service_recovered"]) == (
        iid, "backend-api", body["reason"], "m45d-padmin", False)
    no(c.post(ACK, headers=H("padmin"), json=body), 409, "ALREADY_ACKNOWLEDGED")
    assert _sha(path) == before
    state = ok(c.get("/sandbox/v1/watchdog/state", headers=H("padmin")))
    assert state["open_incidents"][0]["acknowledged"] is False and state["frozen"] is True  # said as it is
    d = audit(admin_engine, OP, "platform.incident_acknowledged")[-1]
    assert d["detail"]["reason"] == body["reason"] and d["envelope"]["actor_id"] == "m45d-padmin"


def test_an_acknowledgement_is_never_rewritten(db):
    from brain_nexus.core.clients import claim

    for q in ("UPDATE incident_acknowledgements SET reason='changed later'", "DELETE FROM incident_acknowledgements"):
        with pytest.raises(DBAPIError):
            with db.scoped(OP) as conn:
                claim(conn, OP, platform=True)
                conn.execute(text(q))
    with db.scoped(OP) as conn:
        assert conn.execute(text("SELECT count(*) FROM incident_acknowledgements")).scalar() == 0  # only with the claim
