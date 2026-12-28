"""Mission 45: one automation from its first draft to its archive, and for every step the stored record, the visible answer and
the entry in the audit log with the person who did it; who may not do it; and that another client reaches none of it.

Throwaway database, everything over the API, a stand-in for the production (its content is shown by other files), no Temporal
(``test_m38_scheduler_db`` and ``test_m45_multi_client_automation`` show the clock and a worker that goes away)."""

from __future__ import annotations

import uuid
from contextlib import nullcontext
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m43_automation_support as M
from brain_nexus.tests.m43_automation_support import AU, err, ok
from brain_nexus.workflows.automation import definition as D
from brain_nexus.workflows.automation import execution as X
from brain_nexus.workflows.automation.store import AutomationStore

W = M.world("m45ar", 2)
A, B = W.clients
BR = f"{A}-one"
EDITOR, APPROVER = W.table[W.tok[f"{BR}:editor"]]["actor_id"], W.table[W.tok[f"{BR}:approver"]]["actor_id"]


@pytest.fixture
def c(db, settings, tmp_path, monkeypatch):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    for k, v in {"BN_PRODUCTION_RUNS_DIR": tmp_path / "runs", "BN_MEDIA_STORE_DIR": tmp_path / "media", "BN_PROVIDER_CONFIG": tmp_path / "absent.json",
                 "BN_AUTOMATION_TEMPORAL_SYNC": "0"}.items():
        monkeypatch.setenv(k, str(v))
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        yield client


def test_every_step_of_an_automation_is_stored_shown_and_in_the_audit_log(c, admin_engine, monkeypatch):
    answers = [{"run_status": "AWAITING_APPROVAL", "run_id": "synthetic-1"}, {"run_status": "FAILED", "error_code": "PROVIDER_TIMEOUT"},
               {"run_status": "AWAITING_APPROVAL", "run_id": "synthetic-2"}, {"run_status": "AWAITING_APPROVAL", "run_id": "synthetic-3"}]
    stand_in = lambda p, plan, row: answers.pop(0)  # noqa: E731
    monkeypatch.setattr(X, "make_production_executor", lambda *a, **k: stand_in)
    me, refs, seen = W.h(f"{BR}:editor"), [], 0

    def new_entries() -> list[tuple[str, str]]:
        """What the audit log says about this automation and its runs since the last question: (event, who)."""
        nonlocal seen
        with admin_engine.connect() as conn:
            got = [tuple(r) for r in conn.execute(text(
                "SELECT event->'envelope'->>'event_type', event->'envelope'->>'actor_id' FROM audit_log WHERE tenant_id=:t"
                " AND event->'envelope'->>'payload_ref' = ANY(:r) ORDER BY seq"), {"t": A, "r": [f"automation:{x}" for x in refs]})]
        out, seen = got[seen:], len(got)
        return out

    def stored(table: str, key: str, ref: str, *columns: str) -> tuple:
        with admin_engine.connect() as conn:
            return tuple(conn.execute(text(f"SELECT {', '.join(columns)} FROM {table} WHERE tenant_id=:t AND {key}=CAST(:r AS uuid)"), {"t": A, "r": ref}).one())

    read = lambda: ok(c.get(f"{AU}/{aid}", headers=me))  # noqa: E731

    # create: a viewer and an approver may not; the draft is there
    d = D.template_definition("whatsapp_educational", topic_rotation=["Storing rye bread"])
    draft = {"brand_id": BR, "name": "Daily tip", "template_id": "whatsapp_educational", "definition": d}
    for other in ("writer", "approver"):
        err(c.post(AU, headers=W.h(f"{BR}:{other}"), json=draft), 403, "FORBIDDEN")
    aid = ok(c.post(AU, headers=me, json=draft), 201)["automation_id"]
    refs.append(aid)
    assert stored("automations", "automation_id", aid, "status", "brand_id", "approved_version") == ("draft", BR, None)
    assert read()["status"] == "draft" and new_entries() == [("automation.created", EDITOR)]

    # configure: a second version; the first one stays as it was
    d2 = D.template_definition("whatsapp_educational", topic_rotation=["Storing rye bread", "Flour for beginners"])
    ok(c.post(f"{AU}/{aid}/versions", headers=me, json={"expected_latest_version": 1, "definition": d2}), 201)
    err(c.post(f"{AU}/{aid}/versions", headers=me, json={"expected_latest_version": 1, "definition": d2}), 409, "VERSION_CONFLICT")
    one, two = (ok(c.get(f"{AU}/{aid}/versions/{n}", headers=me)) for n in (1, 2))
    assert one["definition"] != two["definition"] and new_entries() == [("automation.version_saved", EDITOR)]

    # nothing starts before it is checked and approved, and whoever wrote it does not approve it
    active = lambda: c.post(f"{AU}/{aid}/status", headers=me, json={"status": "active", "expected_version": read()["version"]})  # noqa: E731
    err(active(), 409, "APPROVAL_REQUIRED")
    assert ok(c.post(f"{AU}/{aid}/versions/2/validate", headers=me))["valid"] is True
    assert c.post(f"{AU}/{aid}/versions/2/approve", headers=me, json={"note": "my own work"}).status_code == 403
    assert new_entries() == [("automation.validated", EDITOR)]
    ok(c.post(f"{AU}/{aid}/versions/2/approve", headers=W.h(f"{BR}:approver"), json={"note": "independent review"}))
    ok(active())
    assert stored("automations", "automation_id", aid, "status", "approved_version") == ("active", 2)
    assert new_entries() == [("automation.version_approved", APPROVER), ("automation.active", EDITOR)]

    # schedule: its time comes, one run, also when the same time is reported twice
    s = ok(c.post(f"{AU}/{aid}/schedules", headers=me, json={"kind": "daily", "spec": {"times": ["09:00"]}, "timezone": "UTC"}), 201)
    sid = s["schedule_id"]
    refs.append(sid)
    assert stored("automation_schedules", "schedule_id", sid, "status", "timezone") == ("active", "UTC") and new_entries() == [("automation.schedule_added", EDITOR)]
    svc = c.app.state.sandbox
    store, slot = AutomationStore(svc.db, svc.settings), datetime.fromisoformat(s["next_run_at"].replace("Z", "+00:00"))

    def its_time(day: int) -> dict:
        at = slot + timedelta(days=day)
        return store.fire(A, sid, at, now=at + timedelta(minutes=1), executor_factory=lambda _p: nullcontext(stand_in))

    first = its_time(0)
    assert first["outcome"] == "executed" and its_time(0)["outcome"] == "duplicate" and len(answers) == 3
    refs.append(first["run_id"])
    shown = M.runs(c, W, A, aid)
    assert [(r["run_id"], r["status"], r["trigger"]) for r in shown] == [(first["run_id"], "awaiting_approval", "schedule")]
    robot = shown[0]["created_by"]
    assert robot not in (EDITOR, APPROVER)  # the clock did it, not a person
    assert {("automation.run_queued", robot), ("automation.run_finished", robot), ("automation.schedule_fired", robot)} <= set(_since(admin_engine, refs))
    new_entries()

    # pause and resume: while it is paused its time passes without a run; the time of the pause is not made up
    turn = lambda to: ok(c.post(f"{AU}/schedules/{sid}/status", headers=me,  # noqa: E731
                                json={"status": to, "expected_version": read()["schedules"][0]["version"]}))
    err(c.post(f"{AU}/schedules/{sid}/status", headers=W.h(f"{BR}:writer"), json={"status": "paused", "expected_version": 1}), 403, "FORBIDDEN")
    assert turn("paused")["status"] == "paused" == read()["schedules"][0]["status"]
    its_time(1)
    assert len(answers) == 3 and len(M.runs(c, W, A, aid)) == 1
    assert turn("active")["status"] == "active" and stored("automation_schedules", "schedule_id", sid, "status") == ("active",)
    assert [e for e in new_entries() if e[1] == EDITOR] == [("automation.schedule_paused", EDITOR), ("automation.schedule_active", EDITOR)]

    # by hand: it fails, the reason is shown, a person tries again and it goes through; the failed attempt stays on record
    start = {**me, "Idempotency-Key": f"run-{uuid.uuid4()}"}
    bad = ok(c.post(f"{AU}/{aid}/runs", headers=start, json={"trigger": "manual"}), 202)
    refs.append(bad["run_id"])
    assert ok(c.post(f"{AU}/{aid}/runs", headers=start, json={"trigger": "manual"}))["run_id"] == bad["run_id"]  # pressed twice: one run
    detail = ok(c.get(f"{AU}/runs/{bad['run_id']}", headers=me))
    assert (detail["status"], detail["failure"]["error_code"], detail["controls"]["retry"]["allowed"]) == ("failed", "PROVIDER_TIMEOUT", True), detail["failure"]
    err(c.post(f"{AU}/runs/{bad['run_id']}/retry", headers=W.h(f"{BR}:writer")), 403, "FORBIDDEN")
    good = ok(c.post(f"{AU}/runs/{bad['run_id']}/retry", headers=me))
    refs.append(good["run_id"])
    assert (good["status"], good["attempt"]) == ("awaiting_approval", 2) and stored("automation_runs", "run_id", bad["run_id"], "status", "error_code") == ("failed", "PROVIDER_TIMEOUT")
    err(c.post(f"{AU}/runs/{good['run_id']}/retry", headers=me), 409, "NOT_RETRYABLE")
    assert sorted(new_entries()) == sorted([("automation.run_queued", EDITOR), ("automation.run_finished", EDITOR)] * 2)

    # another client finds none of it and changes nothing; neither does a person of the client's other brand
    before = read()
    calls = [("get", f"/{aid}", None), ("get", f"/{aid}/versions/2", None), ("get", f"/runs/{good['run_id']}", None), ("get", f"/schedules/{sid}", None),
             ("post", f"/{aid}/versions", {"expected_latest_version": 2, "definition": d}), ("post", f"/{aid}/versions/2/validate", None),
             ("post", f"/{aid}/status", {"status": "paused", "expected_version": before["version"]}), ("post", f"/{aid}/runs", {"trigger": "manual"}),
             ("post", f"/{aid}/schedules", {"kind": "daily", "spec": {"times": ["10:00"]}, "timezone": "UTC"}),
             ("post", f"/schedules/{sid}/status", {"status": "paused", "expected_version": before["schedules"][0]["version"]}),
             ("post", f"/runs/{bad['run_id']}/retry", None), ("post", f"/runs/{good['run_id']}/cancel", {"reason": "not mine"})]
    for who in (f"{B}-one:editor", f"{B}:admin1", f"{A}-two:editor"):
        for method, path, body in calls:
            r = c.request(method.upper(), f"{AU}{path}", headers={**W.h(who), "Idempotency-Key": f"x-{uuid.uuid4()}"}, json=body)
            assert r.status_code in ((404,) if who.startswith(B) else (403, 404)) and aid not in r.text, (who, method, path, r.status_code, r.text[:300])
    assert read() == before and new_entries() == [] and len(answers) == 1

    # the whole automation: paused, resumed, archived for good
    for to in ("paused", "active", "archived"):
        ok(c.post(f"{AU}/{aid}/status", headers=me, json={"status": to, "expected_version": read()["version"]}))
        assert read()["status"] == to and new_entries() == [(f"automation.{to}", EDITOR)]
        if to == "paused":
            assert c.post(f"{AU}/{aid}/runs", headers={**me, "Idempotency-Key": f"run-{uuid.uuid4()}"}, json={"trigger": "manual"}).status_code == 409
    err(active(), 409, "INVALID_TRANSITION")
    assert stored("automation_schedules", "schedule_id", sid, "status") == ("archived",) and len(answers) == 1


def _since(admin_engine, refs: list[str]) -> list[tuple[str, str]]:
    with admin_engine.connect() as conn:
        return [tuple(r) for r in conn.execute(text(
            "SELECT event->'envelope'->>'event_type', event->'envelope'->>'actor_id' FROM audit_log WHERE tenant_id=:t"
            " AND event->'envelope'->>'payload_ref' = ANY(:r)"), {"t": A, "r": [f"automation:{x}" for x in refs]})]
