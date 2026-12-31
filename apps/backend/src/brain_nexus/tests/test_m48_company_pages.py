"""Mission 48 (PROPOSED ADR-0089): the company screens in one piece: a browser, the built pages, the real API, the real database and the real reader that works
off the parts. The browser part is ``apps/frontend/e2e-integration/m48-company-journey.spec.ts``; afterwards the database has to hold what the pages said.

Label of this evidence: SIMULATED. The websites are invented and answer from memory (``m48_web``); no request leaves the machine and no model is asked."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading

import pytest
import uvicorn
from sqlalchemy import text

from brain_nexus.intelligence.reader import Reader
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m48_web as M
from brain_nexus.tests.test_m45_knowledge_pages import NPX, PAGES, _port, _until

W = S.world("m48copages")
A, B = W.clients
ONE = f"{A}-one"
QUESTION = "when did Harbour School launch its course number 10"

pytestmark = pytest.mark.skipif(not os.environ.get("CI") and (NPX is None or not (PAGES / "node_modules").exists()),
                                reason="needs the installed packages of apps/frontend")  # on the build server this never skips


def test_from_the_profile_to_the_answer_and_the_queue(db, settings, admin_engine, tmp_path, monkeypatch):
    monkeypatch.setenv("BN_TEMPORAL_DISPATCH", "queue")
    web_of = M.Web(M.harbour(), M.riverbank())
    stop, errors, server, proc = threading.Event(), [], None, None

    def worker() -> None:
        """The loop of the research worker, one part at a time with a pause, so that a person can watch it and stop it."""
        r = Reader(db, settings, egress=web_of.way(), isolation="inline", sleep=lambda _s: None)
        while not stop.wait(0.5):
            try:
                r.due()
                if todo := [w for w in r.waiting(20) if w[0] in (A, B)]:
                    r.work(*todo[0])
            except Exception as e:  # shown at the end: a dead worker must not look like a slow page
                errors.append(repr(e))

    with inprocess.build_client(settings, db, W.table) as c:
        S.onboard(c, W)
        node = S.seed(c, W)[S.FOREX]["node_id"]
        for t in (A, B):
            assert c.post(f"/sandbox/v1/platform/clients/{t}/taxonomy", headers=W.h("padmin1"), json={"node_id": node}).status_code == 201
        api, web = _port(), _port()
        people = {"editor": W.tok[f"{ONE}:editor"], "admin": W.tok[f"{A}:admin1"], "viewer": W.tok[f"{ONE}:viewer"], "other": W.tok[f"{B}-one:editor"], "owner": W.tok["padmin1"]}
        env = {**os.environ, "BN_ENV": "test", "NEXT_TELEMETRY_DISABLED": "1", "BN_NEXT_DIST_DIR": ".next-real", "BN_API_MODE": "connected-sandbox",
               "BN_SANDBOX_API_BASE": f"http://127.0.0.1:{api}", "BN_SANDBOX_API_TOKEN": people["editor"], "BN_SANDBOX_API_PRINCIPALS": json.dumps(people),
               "BN_PROTO_NAMED_APPROVER": "", "BN_E2E_BASE_URL": f"http://127.0.0.1:{web}",
               "BN_JOURNEY": json.dumps({"tenant": A, "brand": ONE, "node": node, "own": M.OWN, "rival": M.RIVAL, "question": QUESTION})}
        hand = threading.Thread(target=worker, daemon=True)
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
            hand.start()
            r = subprocess.run([NPX, "playwright", "test", "-c", "playwright.integration.config.ts", "m48-company-journey.spec.ts"], cwd=PAGES, env=env,
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
            print(r.stdout[-3000:])
            assert r.returncode == 0 and " passed" in r.stdout and " skipped" not in r.stdout, f"worker: {errors[:3]}\n" + r.stdout[-9000:] + r.stderr[-2000:]
        finally:
            stop.set()
            if hand.is_alive():
                hand.join(30)
            if proc:
                proc.terminate()
            if server:
                server.should_exit = True
    assert not errors, errors[:3]

    with db.scoped(A, ONE) as conn:
        def rows(sql: str) -> list[tuple]:
            return [tuple(x) for x in conn.execute(text(sql))]

        # who proposed and who approved are two people, for the source and for every statement in use
        assert rows("SELECT s.state, s.proposed_by, s.decided_by, k.permission_basis, k.ai_use FROM ci_sources s JOIN knowledge_sources k ON k.source_id=s.knowledge_source_id"
                    " WHERE s.state='approved'") == [("approved", f"{ONE}-editor", f"{A}-admin-1", "own_property", "allowed")]
        assert rows("SELECT state, (SELECT count(*) FROM ci_batches b WHERE b.job_id=j.job_id AND b.state<>'done') FROM ci_jobs j WHERE kind='history'") == [("done", 0)]
        # exactly the two that were ticked were decided; the one taken back is out, and all others still wait
        decided = rows("SELECT statement, state FROM ci_facts WHERE state NOT IN ('waiting', 'held') ORDER BY statement")
        assert [(s.split(" on ")[0], st) for s, st in decided] == [("Harbour School launched its course number 10", "revoked"), ("Harbour School launched its course number 11", "approved")], decided
        assert rows("SELECT count(*) > 5 FROM ci_facts WHERE state='waiting'") == [(True,)]
        assert rows("SELECT state, source, asked_by, decided_by FROM topic_queue") == [("proposed", "intelligence", f"{ONE}-editor", None)]
    with db.scoped(B, f"{B}-one") as conn:
        assert conn.execute(text("SELECT (SELECT count(*) FROM ci_facts) + (SELECT count(*) FROM ci_sources)")).scalar() == 0
    with admin_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM publish_records WHERE tenant_id=:t"), {"t": A}).scalar() == 0
