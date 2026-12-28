"""Mission 38 central: manual takeover fence (QA501-Q01-02 / G46-11; sandbox, pre-T00; DB of ``./dev.sh test backend``).

Acceptance shape of QA501-Q01-02: race approve / dispatch / takeover, a stale worker, and fresh human-only cases;
prove exactly-once and no unauthorized effect. Clients, brands, accounts, automations and schedules are created
through the API; run execution uses ``AutomationStore`` with a scripted executor (what the scheduler activity calls),
so the fence is exercised at every effect point without the full production pipeline. Mock only; nothing published.
"""

from __future__ import annotations

import secrets
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError
from brain_nexus.core.contracts import Scope
from brain_nexus.scenarios import inprocess
from brain_nexus.workflows.automation.store import AutomationStore

UTC = timezone.utc
OP = "platform-operator"
CID, B = "m38t", "m38t-one"
TOK: dict[str, str] = {"padmin": secrets.token_urlsafe(32)}
TABLE: dict[str, dict] = {TOK["padmin"]: {"actor_id": "m38t-padmin", "roles": ["platform_admin"], "tenant_id": OP,
                                          "human": True}}
for _cid in (CID, "m38u"):
    for _k, _spec in {
        "admin": {"roles": ["tenant_admin"], "human": True},
        "author": {"roles": ["brand_editor", "publisher"], "human": True, "brand_id": f"{_cid}-one"},
        "approver": {"roles": ["sandbox_approver"], "human": True, "brand_id": f"{_cid}-one"},
        "approver2": {"roles": ["sandbox_approver"], "human": True, "brand_id": f"{_cid}-one"},
        "viewer": {"roles": ["client_viewer"], "human": True, "brand_id": f"{_cid}-one"},
        "reader": {"roles": ["viewer"], "human": True, "brand_id": f"{_cid}-one"},
    }.items():
        _t = secrets.token_urlsafe(32)
        TOK[f"{_cid}:{_k}"] = _t
        TABLE[_t] = {"actor_id": f"{_cid}-{_k}", "tenant_id": _cid, **_spec}
T = "/sandbox/v1/automations/takeovers"


def H(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[key]}", "Idempotency-Key": f"m38t-{uuid.uuid4()}"}


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path_factory.mktemp("m38t-runs")))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with inprocess.build_client(settings, db, TABLE) as client:
        yield client
    mp.undo()


def _ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:500]}"
    return r.json()


@pytest.fixture(scope="module")
def world(c):
    out = {}
    for cid in (CID, "m38u"):
        cr = _ok(c.post("/sandbox/v1/platform/clients", headers=H("padmin"), json={
            "tenant_id": cid, "display_name": f"M38 takeover {cid} (synthetic)",
            "brands": [{"brand_id": f"{cid}-one", "name": "One"}]}), 201)
        _ok(c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=H("padmin"),
                   json={"status": "active", "reason": "onboarded", "expected_version": cr["version"]}))
        acc = _ok(c.post("/sandbox/v1/accounts", headers=H(f"{cid}:admin"), json={
            "brand_id": f"{cid}-one", "platform": "whatsapp", "handle": f"{cid}-wa", "display_name": f"{cid} wa",
            "timezone": "UTC", "approved_formats": ["whatsapp_text"], "credential_ref": f"vault://bn/{cid}/wa"}), 201)
        a = _ok(c.post("/sandbox/v1/automations", headers=H(f"{cid}:author"), json={
            "brand_id": f"{cid}-one", "name": "M38 takeover", "template_id": "whatsapp_educational",
            "settings": {"account_ids": [acc["account_id"]], "topic_rotation": ["One topic", "Two topic"]}}), 201)
        aid = a["automation_id"]
        assert _ok(c.post(f"/sandbox/v1/automations/{aid}/versions/1/validate", headers=H(f"{cid}:author")))["valid"]
        ap = _ok(c.post(f"/sandbox/v1/automations/{aid}/versions/1/approve", headers=H(f"{cid}:approver"),
                        json={"note": "independent synthetic review"}))
        _ok(c.post(f"/sandbox/v1/automations/{aid}/status", headers=H(f"{cid}:author"),
                   json={"status": "active", "expected_version": ap["version"]}))
        out[cid] = {"acct": acc["account_id"], "aid": aid}
    return out


def _store(c) -> AutomationStore:
    svc = c.app.state.sandbox
    return AutomationStore(svc.db, svc.settings)


def _author(cid=CID) -> Principal:
    return Principal(actor_id=f"{cid}-author", roles=frozenset({"brand_editor", "publisher"}),
                     scope=Scope(tenant_id=cid, brand_id=f"{cid}-one", property_id=None), human=True)


def _pending_approval(admin_engine, cid=CID) -> str:
    """A synthetic PENDING approval standing in for the one the production run requests (asset hash known)."""
    aid = uuid.uuid4()
    with admin_engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO approvals (approval_id, tenant_id, brand_id, subject_ref, asset_sha256, author_id, risk_class,"
            " level, decision, source, synthetic) VALUES (:a, :t, :b, :s, :h, 'agent:A15', 'standard', 'L1', 'PENDING',"
            " 'sandbox', true)"),
            {"a": aid, "t": cid, "b": f"{cid}-one", "s": f"production:m38t:{aid}", "h": "ab" * 32})
    return str(aid)


def _executor(approval_id: str | None, hook=None):
    def run(p, plan, run_row):
        if hook:
            hook()
        return {"run_id": str(uuid.uuid4()), "run_status": "AWAITING_APPROVAL", "pipeline": "whatsapp",
                "waiting_for": {"stage": "approval", "approval_id": approval_id}, "published": False}
    return run


def _queue(c, world, cid=CID, key=None):
    run, created = _store(c).start_run(_author(cid), cid, world[cid]["aid"], {"trigger": "manual"},
                                       key or f"m38t-{uuid.uuid4()}", None)
    assert created and run["status"] == "queued", run
    return run


def _decide(c, approval_id, key=f"{CID}:approver2"):
    return c.post(f"/sandbox/v1/approvals/{approval_id}/decision", headers=H(key),
                  json={"decision": "approve", "asset_hash": "ab" * 32, "note": "independent"})


def _state(c, cid=CID, key="admin"):
    return _ok(c.get(f"{T}/{cid}-one", headers=H(f"{cid}:{key}")))


def _take(c, cid=CID, reason="human takes manual control"):
    return _ok(c.post(f"{T}/{cid}-one/take", headers=H(f"{cid}:admin"), json={"reason": reason}))


def _release(c, cid=CID):
    st = _state(c, cid)
    return _ok(c.post(f"{T}/{cid}-one/release", headers=H(f"{cid}:admin"), json={"expected_fence": st["fence"]}))


# ---- authorization -------------------------------------------------------------------------------------------------
def test_only_a_human_operator_of_the_brand_can_take_over(c, world):
    for key in ("viewer", "reader", "approver"):
        r = c.post(f"{T}/{CID}-one/take", headers=H(f"{CID}:{key}"), json={"reason": "x"})
        assert r.status_code == 403, (key, r.text)
    # another client's admin: resolved inside its own client, where the brand does not exist (no existence leak)
    assert c.post(f"{T}/{CID}-one/take", headers=H("m38u:admin"), json={"reason": "x"}).status_code == 404
    assert c.get(f"{T}/{CID}-one", headers=H("m38u:admin")).status_code == 404
    assert c.post(f"{T}/{CID}-one/take?tenant_id={CID}", headers=H("m38u:admin"),
                  json={"reason": "x"}).status_code == 403
    assert c.post(f"{T}/{CID}-one/take", headers=H(f"{CID}:admin"), json={"reason": ""}).status_code == 422
    assert c.post(f"{T}/no-such-brand/take", headers=H(f"{CID}:admin"), json={"reason": "x"}).status_code in (403, 404)
    runner = Principal(actor_id="automation-runner:m38t-one", roles=frozenset({"automation_runner", "publisher"}),
                       scope=Scope(tenant_id=CID, brand_id=B, property_id=None), human=False)
    from brain_nexus.core.takeover import TakeoverStore

    with pytest.raises(ClientError) as e:  # a workload can never take over (or hand back) for a human
        TakeoverStore(c.app.state.sandbox.db, _store(c)._audit).take(runner, CID, B, "automation")
    assert e.value.status == 403
    st = _state(c)
    assert st["active"] is False and st["fence"] == 0
    assert _state(c, key="viewer")["active"] is False  # client viewers can read the state


# ---- take: fence, invalidated automated approval, held runs, blocked automation ----------------------------------
def test_takeover_voids_automated_approvals_and_blocks_automation(c, world, admin_engine):
    st = _store(c)
    pending = _pending_approval(admin_engine)
    waiting = st.execute(_author(), CID, _queue(c, world)["run_id"], _executor(pending))
    assert waiting["status"] == "awaiting_approval", waiting
    queued = _queue(c, world)
    took = _take(c)
    assert took["active"] is True and took["fence"] == 1
    assert set(took["runs_held"]) == {str(waiting["run_id"]), str(queued["run_id"])}
    assert took["approvals_revoked"] == [pending]
    # the automated approval is void: an independent approver can no longer approve it
    d = _decide(c, pending)
    assert d.status_code == 409 and d.json()["error_code"] == "APPROVAL_REVOKED", d.text
    with admin_engine.begin() as conn:
        rows = {str(r["run_id"]): r for r in conn.execute(text(
            "SELECT run_id, status, error_code FROM automation_runs WHERE tenant_id=:t"), {"t": CID}).mappings()}
    assert rows[str(waiting["run_id"])]["status"] == "held" and rows[str(queued["run_id"])]["error_code"] == \
        "TAKEOVER_FENCED"
    # concurrent automation is blocked while the takeover is active: manual start, and execution of anything queued
    with pytest.raises(ClientError) as e:
        _queue(c, world)
    assert e.value.code == "TAKEOVER_ACTIVE"
    again = c.post(f"{T}/{CID}-one/take", headers=H(f"{CID}:admin"), json={"reason": "twice"})
    assert again.status_code == 409 and again.json()["error_code"] == "TAKEOVER_ALREADY_ACTIVE"
    # another client is unaffected
    other = _queue(c, world, "m38u")
    assert other["status"] == "queued"
    # audit
    with admin_engine.begin() as conn:
        n = conn.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t"
                              " AND event::text LIKE '%automation.takeover.started%'"), {"t": CID}).scalar()
    assert n == 1
    # hand back: fence stays, so runs queued before the takeover stay void; new runs carry the new fence
    rel = _release(c)
    assert rel["active"] is False and rel["fence"] == 1 and rel["released_by"] == f"{CID}-admin"
    bad = c.post(f"{T}/{CID}-one/release", headers=H(f"{CID}:admin"), json={"expected_fence": 1})
    assert bad.status_code == 409 and bad.json()["error_code"] == "TAKEOVER_NOT_ACTIVE"
    fresh = _queue(c, world)
    assert fresh["detail"]["takeover_fence"] == 1
    ok = st.execute(_author(), CID, fresh["run_id"], _executor(_pending_approval(admin_engine)))
    assert ok["status"] == "awaiting_approval"


def test_scheduler_fires_during_a_takeover_are_skipped_with_the_reason(c, world, admin_engine):
    s = _ok(c.post(f"/sandbox/v1/automations/{world[CID]['aid']}/schedules", headers=H(f"{CID}:author"), json={
        "kind": "daily", "spec": {"times": ["07:45"]}, "timezone": "UTC", "account_id": world[CID]["acct"]}), 201)
    slot = datetime.fromisoformat(s["next_run_at"].replace("Z", "+00:00"))
    _take(c, reason="fires must skip")
    try:
        out = _store(c).fire(CID, s["schedule_id"], slot, executor_factory=None, now=slot + timedelta(minutes=1))
        assert out["outcome"] == "skipped" and out["reason"] == "TAKEOVER_ACTIVE" and out["run_id"] is None, out
        fires = _ok(c.get(f"/sandbox/v1/automations/schedules/{s['schedule_id']}/fires", headers=H(f"{CID}:author")))
        assert fires["items"][0]["reason"] == "TAKEOVER_ACTIVE" and fires["items"][0]["explanation"]
    finally:
        _release(c)


# ---- stale worker ---------------------------------------------------------------------------------------------------
def test_a_run_queued_before_a_takeover_never_starts_after_hand_back(c, world, admin_engine):
    run = _queue(c, world)
    fence = _take(c, reason="stale start")["fence"]
    with admin_engine.begin() as conn:  # undo take()'s hold to model the worker holding the stale queued row
        conn.execute(text("UPDATE automation_runs SET status='queued', error_code=NULL, finished_at=NULL"
                          " WHERE run_id=:r"), {"r": uuid.UUID(run["run_id"])})
    _release(c)
    called = []
    out = _store(c).execute(_author(), CID, run["run_id"], lambda *a: called.append(1) or {})
    assert out["status"] == "held" and out["error_code"] == "TAKEOVER_FENCED" and not called
    assert run["detail"]["takeover_fence"] == fence - 1


def test_a_takeover_while_a_worker_is_mid_run_voids_its_outcome(c, world, admin_engine):
    """Stale worker: the takeover commits while the executor runs; the finish sees the new fence."""
    st = _store(c)
    pending = _pending_approval(admin_engine)
    run = _queue(c, world)

    def take_now():
        _take(c, reason="mid-run takeover")
    out = st.execute(_author(), CID, run["run_id"], _executor(pending, hook=take_now))
    assert out["status"] == "held" and out["error_code"] == "TAKEOVER_FENCED", out
    assert out["detail"]["result"]["takeover"] == {"fenced": True, "outcome_was": "awaiting_approval"}
    d = _decide(c, pending)
    assert d.status_code == 409 and d.json()["error_code"] in ("APPROVAL_REVOKED", "APPROVAL_FENCED"), d.text
    _release(c)


def test_an_unrevoked_stale_automated_approval_is_refused_at_decision_time(c, world, admin_engine):
    st = _store(c)
    pending = _pending_approval(admin_engine)
    run = st.execute(_author(), CID, _queue(c, world)["run_id"], _executor(pending))
    assert run["status"] == "awaiting_approval"
    _take(c, reason="decision fence")
    _release(c)
    with admin_engine.begin() as conn:  # model a takeover that could not revoke it (e.g. restored row)
        conn.execute(text("UPDATE approvals SET decision='PENDING', revoked_by=NULL, revoked_reason=NULL,"
                          " revoked_at=NULL WHERE approval_id=:a"), {"a": uuid.UUID(pending)})
    d = _decide(c, pending)
    assert d.status_code == 409 and d.json()["error_code"] == "APPROVAL_FENCED", d.text


# ---- races: exactly one of take / finish wins, never an unvoided automated approval --------------------------------
def test_race_takeover_against_finish_never_leaves_a_live_automated_approval(c, world, admin_engine):
    st = _store(c)
    for i in range(6):
        pending = _pending_approval(admin_engine)
        run = _queue(c, world)
        go = threading.Event()
        errs: list[BaseException] = []

        def taker():
            go.wait(5)
            try:
                _take(c, reason=f"race {i}")
            except BaseException as e:  # noqa: BLE001
                errs.append(e)
        t = threading.Thread(target=taker)
        t.start()
        out = st.execute(_author(), CID, run["run_id"], _executor(pending, hook=go.set))
        t.join(30)
        assert not errs, errs
        with admin_engine.begin() as conn:
            dec = conn.execute(text("SELECT decision FROM approvals WHERE approval_id=:a"),
                               {"a": uuid.UUID(pending)}).scalar()
            status = conn.execute(text("SELECT status FROM automation_runs WHERE run_id=:r"),
                                  {"r": uuid.UUID(run["run_id"])}).scalar()
        assert status == "held" and dec == "REVOKED", (i, out["status"], status, dec)
        assert _decide(c, pending).status_code == 409
        _release(c)


# ---- human action remains gated -----------------------------------------------------------------------------------
def test_human_actions_stay_gated_during_a_takeover(c, world, admin_engine):
    _take(c, reason="human-only window")
    try:
        pending = _pending_approval(admin_engine)  # a human-authored item: not an automated run's approval
        with admin_engine.begin() as conn:
            conn.execute(text("UPDATE approvals SET author_id=:a WHERE approval_id=:i"),
                         {"a": f"{CID}-approver2", "i": uuid.UUID(pending)})
        assert _decide(c, pending).json()["error_code"] == "SELF_APPROVAL"  # independent approval still required
        assert c.post(f"/sandbox/v1/approvals/{pending}/decision", headers=H(f"{CID}:author"), json={
            "decision": "approve", "asset_hash": "ab" * 32}).status_code == 403  # no approver role: refused
        assert _decide(c, pending, key=f"{CID}:approver").status_code == 200  # an independent approver decides
    finally:
        _release(c)
    with admin_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM publish_records WHERE tenant_id=:t"), {"t": CID}).scalar() == 0


# ---- the DB invariants -----------------------------------------------------------------------------------------------
# ---- one run only (Mission 45, build task T06) ----------------------------------------------------------------------------
def _take_run(c, run_id, key="author", cid=CID, reason="I finish this one myself"):
    return c.post(f"/sandbox/v1/automations/runs/{run_id}/take-over", headers=H(f"{cid}:{key}"), json={"reason": reason})


def test_a_person_takes_one_run_over_and_the_automation_goes_on(c, world, admin_engine):
    st, pending = _store(c), _pending_approval(admin_engine)
    waiting = st.execute(_author(), CID, _queue(c, world)["run_id"], _executor(pending))
    other = _queue(c, world)
    took = _ok(_take_run(c, waiting["run_id"]))
    assert took["status"] == "held" and took["approval_withdrawn"] is True
    d = _decide(c, pending)
    assert d.status_code == 409 and d.json()["error_code"] == "APPROVAL_REVOKED", d.text
    seen = _ok(c.get(f"/sandbox/v1/automations/runs/{waiting['run_id']}", headers=H(f"{CID}:author")))["run"]
    assert (seen["status"], seen["error_code"]) == ("held", "TAKEOVER_FENCED")
    assert seen["detail"]["own_hands"]["by"] == f"{CID}-author" and seen["detail"]["own_hands"]["reason"] == "I finish this one myself"
    assert _state(c)["active"] is False  # the brand itself stays automated
    ok = st.execute(_author(), CID, other["run_id"], _executor(_pending_approval(admin_engine)))
    assert ok["status"] == "awaiting_approval", ok
    again = _take_run(c, waiting["run_id"])
    assert again.status_code == 409 and again.json()["error_code"] == "TAKEOVER_ALREADY_ACTIVE"
    back = st.retry_run(_author(), CID, str(waiting["run_id"]), None)  # handing back is a new attempt without the mark
    assert back["status"] == "queued" and "own_hands" not in back["detail"] and back["run_id"] != waiting["run_id"]


def test_a_run_under_way_ends_its_step_and_asks_nobody_any_more(c, world, admin_engine):
    st, pending, run = _store(c), _pending_approval(admin_engine), _queue(c, world)
    said = []
    out = st.execute(_author(), CID, run["run_id"], _executor(pending, hook=lambda: said.append(_ok(_take_run(c, run["run_id"])))))
    assert said[0]["status"] == "running" and "ends first" in said[0]["message"]
    assert out["status"] == "held" and out["error_code"] == "TAKEOVER_FENCED" and "own_hands" in out["detail"], out
    assert _decide(c, pending).status_code == 409
    assert _take_run(c, run["run_id"]).status_code == 409


def test_one_run_is_taken_over_only_by_its_own_people(c, world):
    run = _queue(c, world)
    for key, cid in (("viewer", CID), ("reader", CID), ("approver", CID)):
        assert _take_run(c, run["run_id"], key, cid).status_code == 403, key
    assert _take_run(c, run["run_id"], "author", "m38u").status_code == 404  # another client does not even learn that it exists
    assert _take_run(c, "no-run").status_code == 404 and _take_run(c, run["run_id"], reason=" ").status_code == 422
    _ok(_take_run(c, run["run_id"]))


def test_fence_never_decreases_and_rows_are_never_deleted(c, world, admin_engine):
    st = _state(c)
    assert st["fence"] >= 1
    with pytest.raises(DBAPIError):
        with admin_engine.begin() as conn:
            conn.execute(text("UPDATE brand_takeovers SET fence=fence-1, version=version+1 WHERE tenant_id=:t"),
                         {"t": CID})
    with pytest.raises(DBAPIError):
        with admin_engine.begin() as conn:
            conn.execute(text("DELETE FROM brand_takeovers WHERE tenant_id=:t"), {"t": CID})
    with pytest.raises(DBAPIError):
        with admin_engine.begin() as conn:
            conn.execute(text("UPDATE brand_takeovers SET active=true, taken_by=NULL, version=version+1"
                              " WHERE tenant_id=:t"), {"t": CID})  # active needs who/why/when


def test_takeover_rows_are_tenant_isolated(db):
    with db.scoped("m38u") as conn:
        assert conn.execute(text("SELECT count(*) FROM brand_takeovers WHERE tenant_id=:t"), {"t": CID}).scalar() == 0
    with pytest.raises(DBAPIError):
        with db.scoped("m38u") as conn:
            conn.execute(text("INSERT INTO brand_takeovers (tenant_id, brand_id) VALUES (:t, :b)"),
                         {"t": CID, "b": B})
