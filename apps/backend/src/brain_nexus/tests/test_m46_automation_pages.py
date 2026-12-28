"""Mission 46: one automation from the button to the database, in one piece: a browser, the built pages, the real API and the
real database. The browser part is ``apps/frontend/e2e-integration/m46-automation-journey.spec.ts``; afterwards the database
has to hold exactly what the pages said. The first run fails for a real reason (a file lies where the folder of the pieces
belongs); no provider and nothing outside this computer is needed.

The second test does the same for the client's administrator: that account works for the whole client, so a real worker on a
real Temporal carries the run out (``m46-automation-worker.spec.ts``)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading

import pytest
import uvicorn
from sqlalchemy import text

from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m43_automation_support as M
from brain_nexus.tests.test_m37_a2_distributed_workers import MediaWorkerProcess
from brain_nexus.tests.test_m38_e2e_three_clients import QUEUES, RealCoreWorker
from brain_nexus.tests.test_m45_knowledge_pages import NPX, PAGES, _port, _until
from brain_nexus.workflows.automation.runner_identity import runner_principal

W = M.world("m46auto", 1)
A = W.clients[0]
BR = f"{A}-one"
FACTS = (("Feed the starter", "Feed a sourdough starter with equal weights of flour and water before baking bread."),
         ("Bread dough hydration", "Hydration is the weight of water divided by the weight of flour in bread dough."))

pytestmark = pytest.mark.skipif(not os.environ.get("CI") and (NPX is None or not (PAGES / "node_modules").exists()),
                                reason="needs the installed packages of apps/frontend")  # on the build server this never skips


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    mp, work = pytest.MonkeyPatch(), tmp_path_factory.mktemp("m46auto")
    for k in ("BN_PRODUCTION_RUNS_DIR", "BN_MEDIA_STORE_DIR"):
        mp.setenv(k, str(work / k))
    mp.setenv("BN_PROVIDER_CONFIG", str(work / "absent.json"))
    mp.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        M.set_up(client, W, A, S.seed(client, W), S.BAKING, S.SOURDOUGH, FACTS)
        client.work = work
        yield client
    mp.undo()


@pytest.fixture(scope="module")
def pages(c):
    """The API and the built pages on free ports, with four invented people; the folder of the pieces cannot be used."""
    api, web, work, server, proc = _port(), _port(), c.work, None, None
    (work / "BN_PRODUCTION_RUNS_DIR").write_text("a file lies where a folder belongs", encoding="utf-8")
    people = {"editor": W.tok[f"{BR}:editor"], "approver": W.tok[f"{BR}:approver"], "neighbour": W.tok[f"{A}-two:editor"],
              "owner": W.tok[f"{A}:admin1"]}
    env = {**os.environ, "BN_ENV": "test", "NEXT_TELEMETRY_DISABLED": "1", "BN_NEXT_DIST_DIR": ".next-real",
           "BN_API_MODE": "connected-sandbox", "BN_SANDBOX_API_BASE": f"http://127.0.0.1:{api}",
           "BN_SANDBOX_API_TOKEN": people["editor"], "BN_SANDBOX_API_PRINCIPALS": json.dumps(people), "BN_PROTO_NAMED_APPROVER": "",
           "BN_E2E_BASE_URL": f"http://127.0.0.1:{web}", "BN_JOURNEY": json.dumps({
               "brand": BR, "blocked": str(work / "BN_PRODUCTION_RUNS_DIR"), "seen": str(work / "seen.json")})}
    try:
        server = uvicorn.Server(uvicorn.Config(c.app, host="127.0.0.1", port=api, log_level="warning", lifespan="off"))
        threading.Thread(target=server.run, daemon=True).start()
        built = subprocess.run([NPX, "next", "build"], cwd=PAGES, env=env, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=900)
        assert built.returncode == 0, built.stdout[-3000:] + built.stderr[-3000:]
        with (work / "web.log").open("w", encoding="utf-8") as log:
            proc = subprocess.Popen([shutil.which("node"), "node_modules/next/dist/bin/next", "start", "-H", "127.0.0.1", "-p", str(web)],
                                    cwd=PAGES, env=env, stdout=log, stderr=log)
        _until("the API", f"http://127.0.0.1:{api}/livez")
        _until("the pages", f"http://127.0.0.1:{web}/")
        yield env
    finally:
        if proc:
            proc.terminate()
        if server:
            server.should_exit = True
        (work / "BN_PRODUCTION_RUNS_DIR").unlink(missing_ok=True) if (work / "BN_PRODUCTION_RUNS_DIR").is_file() else None


def _browser(spec: str, env: dict[str, str]) -> None:
    r = subprocess.run([NPX, "playwright", "test", "-c", "playwright.integration.config.ts", spec], cwd=PAGES, env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    print(r.stdout[-6000:])
    assert r.returncode == 0, r.stdout[-9000:] + r.stderr[-2000:]
    assert " skipped" not in r.stdout and " passed" in r.stdout


def test_from_the_button_to_the_database(c, pages, db, admin_engine):
    _browser("m46-automation-journey.spec.ts", pages)
    seen = json.loads((c.work / "seen.json").read_text(encoding="utf-8"))
    aid, bad, good = seen["automation"], seen["failed"], seen["waiting"]
    with db.scoped(A, BR) as conn:
        def rows(sql: str, **kw) -> list[tuple]:
            return [tuple(x) for x in conn.execute(text(sql), {"t": A, **kw})]

        # who did what
        assert rows("SELECT created_by, approved_by, state FROM automation_versions WHERE automation_id::text=:a", a=aid) == [
            (f"{BR}-editor", f"{BR}-approver", "APPROVED")]
        # two attempts of one start, and nothing else: neither a double click nor the third "Retry" made another run
        runs = rows("SELECT run_id::text, attempt, trigger, status, error_code, created_by, idempotency_key FROM automation_runs"
                    " WHERE tenant_id=:t ORDER BY attempt")
        assert [x[:6] for x in runs] == [(bad, 1, "manual", "failed", "EXECUTION_ERROR", f"{BR}-editor"),
                                         (good, 2, "manual", "awaiting_approval", None, f"{BR}-editor")]
        assert runs[1][6] == f"{runs[0][6]}:retry:2"
        # one piece for each attempt, and each says the same as its attempt
        made = rows("SELECT idempotency_key, status, result->>'run_status', execution_id::text FROM brain_executions WHERE tenant_id=:t"
                    " AND idempotency_key LIKE 'production-b9c%' ORDER BY created_at")
        assert [x[:3] for x in made] == [(f"production-b9c:automation:{bad}", "FAILED", "FAILED"),
                                         (f"production-b9c:automation:{good}", "RUNNING", "AWAITING_APPROVAL")]
        assert made[1][3] == seen["piece"]
        # exactly one result waits, undecided, and it is the one the page led to
        (ref,) = rows("SELECT detail->'result'->'waiting_for'->>'approval_id' FROM automation_runs WHERE run_id::text=:r", r=good)
        assert ref[0] in seen["decision"]
        assert rows("SELECT decision, revoked_at FROM approvals WHERE approval_id::text=:a", a=ref[0]) == [("PENDING", None)]
        # each step is in the history once
        steps = rows("SELECT event->'envelope'->>'event_type', count(*) FROM audit_log WHERE tenant_id=:t AND"
                     " event->'envelope'->>'event_type' IN ('automation.run_queued', 'automation.run_finished') GROUP BY 1")
        assert dict(steps) == {"automation.run_queued": 2, "automation.run_finished": 2}
    with admin_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM publish_records WHERE tenant_id=:t"), {"t": A}).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM provider_requests WHERE tenant_id=:t AND (NOT synthetic OR provider_id <> 'mock')"),
                            {"t": A}).scalar() == 0


def test_the_administrator_of_the_client_starts_it_through_the_worker(c, pages, db, admin_engine, monkeypatch):
    aid = M.automation(c, W, A, "whatsapp_educational", name="Bread by the owner",
                       topic_hint="Bread dough hydration")  # the piece of the first test still waits on this channel with its own subject
    blocked = c.work / "BN_PRODUCTION_RUNS_DIR"
    if blocked.is_dir():  # what the first test made there is not needed here
        shutil.rmtree(blocked)
    blocked.write_text("a file lies where a folder belongs", encoding="utf-8")
    for k, v in {"BN_AUTOMATION_TEMPORAL_SYNC": "1", "BN_TEMPORAL_DISPATCH": "queue", **QUEUES}.items():
        monkeypatch.setenv(k, v)
    media = MediaWorkerProcess(QUEUES, c.work / "scratch", c.work / "media.status.json", BN_MEDIA_STORE_DIR=str(c.work / "BN_MEDIA_STORE_DIR"))
    try:
        media.start()
        with RealCoreWorker():  # both as `worker_main run` builds them
            _browser("m46-automation-worker.spec.ts", {**pages, "BN_JOURNEY": json.dumps({
                "automation": aid, "blocked": str(blocked), "seen": str(c.work / "seen-worker.json")})})
    finally:
        media.stop()
        with db.scoped(A, BR) as conn:  # shown when the test fails: how far the worker came
            for sql in ("SELECT attempt, status, error_code, left(detail::text, 3000) FROM automation_runs WHERE automation_id::text=:a ORDER BY attempt",
                        "SELECT e.idempotency_key, s->>'key', s->>'status', left(s->>'reason', 400) FROM brain_executions e,"
                        " jsonb_array_elements(e.result->'stages') s WHERE e.idempotency_key LIKE 'production-b9c:automation:%' AND"
                        " s->>'status' IN ('HELD', 'FAILED') AND CAST(:a AS text) IS NOT NULL ORDER BY e.created_at DESC LIMIT 9"):
                print(*(tuple(x) for x in conn.execute(text(sql), {"a": aid})), sep="\n")
    seen = json.loads((c.work / "seen-worker.json").read_text(encoding="utf-8"))
    with db.scoped(A, BR) as conn:
        def rows(sql: str, **kw) -> list[tuple]:
            return [tuple(x) for x in conn.execute(text(sql), {"t": A, **kw})]

        # the administrator asked twice and pressed each button twice: two attempts, and nothing else
        assert rows("SELECT run_id::text, attempt, trigger, status, error_code, created_by FROM automation_runs WHERE tenant_id=:t AND"
                    " automation_id::text=:a ORDER BY attempt", a=aid) == [
            (seen["failed"], 1, "manual", "failed", "EXECUTION_ERROR", W.table[W.tok[f"{A}:admin1"]]["actor_id"]),
            (seen["waiting"], 2, "manual", "awaiting_approval", None, W.table[W.tok[f"{A}:admin1"]]["actor_id"])]
        # one piece for each attempt, made by the worker's identity of this brand and not with the wide rights of the administrator
        made = {x[0]: x[1:] for x in rows("SELECT idempotency_key, result->>'run_status', brand_id, actor_id FROM brain_executions"
                                          " WHERE tenant_id=:t AND idempotency_key IN (:x, :y)",
                                          x=f"production-b9c:automation:{seen['failed']}", y=f"production-b9c:automation:{seen['waiting']}")}
        assert [made[f"production-b9c:automation:{seen[k]}"][:2] for k in ("failed", "waiting")] == [("FAILED", BR), ("AWAITING_APPROVAL", BR)]
        assert {x[2] for x in made.values()} == {runner_principal(A, BR, "test").actor_id}
    with admin_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM publish_records WHERE tenant_id=:t"), {"t": A}).scalar() == 0
        assert conn.execute(text("SELECT count(*) FROM provider_requests WHERE tenant_id=:t AND (NOT synthetic OR provider_id <> 'mock')"),
                            {"t": A}).scalar() == 0


def test_a_piece_that_an_error_ended_is_not_left_running(c, db, tmp_path, monkeypatch):
    """A pass that nobody repeats ends the piece; one that a worker repeats leaves it open for the next try."""
    from brain_nexus.agents.central_brain.production_b9c import ProductionCoordinator, ProductionRunCreate

    svc, head = c.app.state.sandbox, W.h(f"{BR}:editor")
    p, coord = svc.principal(head["Authorization"]), ProductionCoordinator(svc, c.app, {"authorization": head["Authorization"]})
    (tmp_path / "file").write_text("no folder", encoding="utf-8")
    monkeypatch.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path / "file"))
    body = ProductionRunCreate(brand_id=BR, pipeline="whatsapp", topic="Bread dough hydration", ai_mode="mock")

    def state(key: str) -> tuple[str, str]:
        with db.scoped(A, BR) as conn:
            return tuple(conn.execute(text("SELECT status, result->>'run_status', execution_id::text FROM brain_executions WHERE tenant_id=:t"
                                           " AND idempotency_key=:k"), {"t": A, "k": f"production-b9c:{key}"}).one())

    with pytest.raises(OSError):
        coord.start(p, body, "m46-once", "m46")
    assert state("m46-once")[:2] == ("FAILED", "FAILED")
    created, view = coord.start(p, body, "m46-once", "m46")  # asked again with the same key: the same piece, not a second one
    assert (created, view["run_status"]) == (False, "FAILED")

    with monkeypatch.context() as m:
        m.setattr(coord, "_ended_by_error", lambda *a: None)  # as after the sudden end of a process
        with pytest.raises(OSError):
            coord.start(p, body, "m46-worker", "m46")
    status, _, rid = state("m46-worker")
    assert status == "RUNNING"
    with pytest.raises(OSError):
        coord.carry_out(p, coord._row(p, rid))
    assert state("m46-worker")[0] == "RUNNING"
    with pytest.raises(OSError):
        coord.carry_out(p, coord._row(p, rid), repeated=False)
    assert state("m46-worker")[:2] == ("FAILED", "FAILED")
