"""Mission 48 (B-18): the topic queue in one piece: a browser, the built pages, the real API and the real database. The browser part is
``apps/frontend/e2e-integration/m48-topics-journey.spec.ts``; afterwards the database has to hold exactly what the pages said."""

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
from brain_nexus.tests.test_m45_knowledge_pages import NPX, PAGES, _port, _until

W = M.world("m48pages", 1)
A = W.clients[0]
BR = f"{A}-one"
FACTS = (("Feed the starter", "Feed a sourdough starter with equal weights of flour and water before baking bread."),
         ("Bread dough hydration", "Hydration is the weight of water divided by the weight of flour in bread dough."))

pytestmark = pytest.mark.skipif(not os.environ.get("CI") and (NPX is None or not (PAGES / "node_modules").exists()),
                                reason="needs the installed packages of apps/frontend")  # on the build server this never skips


def test_from_the_first_subject_to_the_empty_queue(db, settings, admin_engine, tmp_path, monkeypatch):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    for k in ("BN_PRODUCTION_RUNS_DIR", "BN_MEDIA_STORE_DIR"):
        monkeypatch.setenv(k, str(tmp_path / k))
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(tmp_path / "absent.json"))
    monkeypatch.setenv("BN_AUTOMATION_TEMPORAL_SYNC", "0")
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as c:
        S.onboard(c, W)
        M.set_up(c, W, A, S.seed(c, W), S.BAKING, S.SOURDOUGH, FACTS)
        aid = M.automation(c, W, A, "whatsapp_educational", name="Bread from the queue", topic_source="queue")
        api, web, server, proc = _port(), _port(), None, None
        people = {"editor": W.tok[f"{BR}:editor"], "approver": W.tok[f"{BR}:approver"]}
        env = {**os.environ, "BN_ENV": "test", "NEXT_TELEMETRY_DISABLED": "1", "BN_NEXT_DIST_DIR": ".next-real", "BN_API_MODE": "connected-sandbox",
               "BN_SANDBOX_API_BASE": f"http://127.0.0.1:{api}", "BN_SANDBOX_API_TOKEN": people["editor"], "BN_SANDBOX_API_PRINCIPALS": json.dumps(people),
               "BN_PROTO_NAMED_APPROVER": "", "BN_E2E_BASE_URL": f"http://127.0.0.1:{web}", "BN_JOURNEY": json.dumps({"automation": aid})}
        try:
            server = uvicorn.Server(uvicorn.Config(c.app, host="127.0.0.1", port=api, log_level="warning", lifespan="off"))
            threading.Thread(target=server.run, daemon=True).start()
            built = subprocess.run([NPX, "next", "build"], cwd=PAGES, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
            assert built.returncode == 0, built.stdout[-3000:] + built.stderr[-3000:]
            with (tmp_path / "web.log").open("w", encoding="utf-8") as log:
                proc = subprocess.Popen([shutil.which("node"), "node_modules/next/dist/bin/next", "start", "-H", "127.0.0.1", "-p", str(web)],
                                        cwd=PAGES, env=env, stdout=log, stderr=log)
            _until("the API", f"http://127.0.0.1:{api}/livez")
            _until("the pages", f"http://127.0.0.1:{web}/")
            r = subprocess.run([NPX, "playwright", "test", "-c", "playwright.integration.config.ts", "m48-topics-journey.spec.ts"], cwd=PAGES, env=env,
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
            assert r.returncode == 0 and " passed" in r.stdout and " skipped" not in r.stdout, r.stdout[-9000:] + r.stderr[-2000:]
        finally:
            if proc:
                proc.terminate()
            if server:
                server.should_exit = True
    with db.scoped(A, BR) as conn:
        def rows(sql: str) -> list[tuple]:
            return [tuple(x) for x in conn.execute(text(sql), {"t": A, "a": aid})]

        used, open_ = f"{BR}-approver", None
        got = rows("SELECT q.subject, q.state, q.proposed_by, q.decided_by, r.status FROM topic_queue q LEFT JOIN automation_runs r ON r.run_id=q.run_id WHERE q.tenant_id=:t"
                   " AND CAST(:a AS text) IS NOT NULL ORDER BY q.subject")
        assert got[:2] == [("Bread dough hydration", "used", f"{BR}-editor", used, "awaiting_approval"), ("Feed the starter", "proposed", f"{BR}-editor", open_, None)]
        assert rows("SELECT status, detail->'plan'->>'topic_hint' FROM automation_runs WHERE tenant_id=:t AND automation_id::text=:a") == [("awaiting_approval", "Bread dough hydration")]
        assert rows("SELECT topic_level, topic_level_to, topic_level_by FROM automations WHERE tenant_id=:t AND automation_id::text=:a") == [(1, 3, f"{BR}-editor")]
        # the piece itself, and every other result of its production, still waits for a person: approving a subject approved nothing made from it
        own = rows("SELECT a.subject_ref, a.decision, a.approver_id FROM automation_runs r JOIN approvals a ON a.tenant_id=r.tenant_id AND a.approval_id::text="
                   "r.detail->'result'->'waiting_for'->>'approval_id' WHERE r.tenant_id=:t AND r.automation_id::text=:a")
        every = rows("SELECT subject_ref, decision, approver_id FROM approvals WHERE tenant_id=:t AND CAST(:a AS text) IS NOT NULL")
        assert len(own) == 1 and own[0] in every and {x[1:] for x in every} == {("PENDING", None)}, every
    with admin_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM publish_records WHERE tenant_id=:t"), {"t": A}).scalar() == 0
