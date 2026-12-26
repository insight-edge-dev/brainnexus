"""Mission 45, the owner's journey C in a browser: request, real piece for the confirmed cost, revision, next version, approval.

A production build of the pages talks to this API over HTTP; the generation and core workers' work is done by a thread that takes
up what the API hands over. Throwaway database, stand-in providers, no key, no spend. It builds the pages, so it runs on GitHub
(``CI``) or where ``BN_BROWSER_JOURNEY=1`` asks for it."""

from __future__ import annotations

import json
import os
import queue
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import pytest
import uvicorn

from brain_nexus.agents.central_brain import production_b9c_handover as HO
from brain_nexus.media.creative import render as R
from brain_nexus.tests.m45_paid import paid_client
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    _no_network, fakes, inputs, live_gw, people, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture

FRONTEND = Path(__file__).parents[5] / "apps" / "frontend"
pytestmark = [
    pytest.mark.skipif(not (os.environ.get("CI") or os.environ.get("BN_BROWSER_JOURNEY") == "1"),
                       reason="builds the pages: runs on GitHub or with BN_BROWSER_JOURNEY=1"),
    pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is not installed"),
]


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _until(ok, what: str, seconds: int = 60) -> None:
    end = time.monotonic() + seconds
    while not ok():
        assert time.monotonic() < end, f"{what} did not happen within {seconds} s"
        time.sleep(0.3)


def _answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=5) as r:  # noqa: S310 - loopback
            return r.status == 200
    except OSError:
        return False


@pytest.fixture
def worker(monkeypatch):
    """Takes up every run the API hands over, as the workers do."""
    todo: queue.Queue = queue.Queue()
    problems: list[str] = []

    def start(x):
        monkeypatch.setattr(HO, "hand_over", lambda row: todo.put((row["brand_id"], str(row["execution_id"]))) or "recorded")

        def work() -> None:
            while (got := todo.get()) is not None:
                try:
                    mode = x.svc.brain.store.get(x.tn, *got)["objective"].get("ai_mode")
                    HO.execute(x.svc, x.app, x.tn, *got, generation=mode == "real")
                except Exception as e:  # noqa: BLE001 - told by the test
                    problems.append(f"{got[1]}: {e!r}")

        threading.Thread(target=work, name="m45-journey-worker", daemon=True).start()
        return problems

    yield start
    todo.put(None)


@pytest.fixture
def pages(tmp_path):
    """``start(environment)`` builds the pages and serves them; the log is shown when something fails."""
    npx, procs = shutil.which("npx"), []
    env = {**os.environ, "BN_NEXT_DIST_DIR": ".next-test", "NEXT_TELEMETRY_DISABLED": "1", "BN_ENV": "test"}

    def start(**more: str) -> str:
        built = subprocess.run([npx, "next", "build"], cwd=FRONTEND, env=env, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=900, stdin=subprocess.DEVNULL)
        assert built.returncode == 0, built.stdout[-3000:] + built.stderr[-3000:]
        port, log = _port(), (tmp_path / "pages.log").open("wb")
        node = [shutil.which("node"), str(FRONTEND / "node_modules" / "next" / "dist" / "bin" / "next")]
        procs.append(subprocess.Popen([*node, "start", "-H", "127.0.0.1", "-p", str(port)], cwd=FRONTEND, env={**env, **more},
                                      stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL))
        url = f"http://127.0.0.1:{port}"
        _until(lambda: _answers(url), "the page server", 90)
        return url

    yield start
    for p in procs:
        p.terminate()
        p.wait(20)


def test_from_the_request_to_the_approved_second_version(client, monkeypatch, db, settings, admin_engine, worker, pages):  # noqa: F811
    x = paid_client(client, monkeypatch, db, settings, "journey")
    x.allow()
    problems, port = worker(x), _port()
    api = uvicorn.Server(uvicorn.Config(x.app, host="127.0.0.1", port=port, lifespan="off", log_level="warning"))
    t = threading.Thread(target=api.run, name="m45-journey-api", daemon=True)
    t.start()
    try:
        _until(lambda: api.started, "the API")
        token = {k: x.http_head(k).removeprefix("Bearer ") for k in ("maker", "reader", "approver")}
        url = pages(BN_API_MODE="connected-sandbox", BN_SANDBOX_API_BASE=f"http://127.0.0.1:{port}", BN_SANDBOX_API_TOKEN=token["reader"],
                    BN_SANDBOX_API_PRINCIPALS=json.dumps({"asker": token["reader"], "maker": token["maker"], "approver": token["approver"]}))
        seen = subprocess.run([shutil.which("npx"), "playwright", "test", "-c", "playwright.integration.config.ts", "m45-content-journey"],
                              cwd=FRONTEND, env={**os.environ, "BN_E2E_BASE_URL": url, "BN_JOURNEY_CODE": x.codes["maker"], "BN_ENV": "test"},
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1000, stdin=subprocess.DEVNULL)
        assert seen.returncode == 0 and "1 passed" in seen.stdout, (seen.stdout[-5000:] + seen.stderr[-1500:], problems)
    finally:
        api.should_exit = True
        t.join(20)
    assert problems == []
    # what the pages said is what is stored
    runs = rows(admin_engine, "SELECT objective->>'ai_mode', objective->>'wishes', execution_id::text FROM brain_executions WHERE tenant_id=:t"
                              " AND idempotency_key LIKE 'production-b9c:%' ORDER BY created_at", t=x.tn)
    assert [r[:2] for r in map(tuple, runs)] == [("real", "Please keep it short."),
                                                 ("mock", "The headline is too long.\nPlease keep it short.")]
    assert rows(admin_engine, "SELECT state, content_id FROM client_content_requests WHERE tenant_id=:t", t=x.tn) == [
        ("ACCEPTED", f"pr-{runs[0][2]}")]
    assert rows(admin_engine, "SELECT kind, feedback FROM content_revisions WHERE tenant_id=:t ORDER BY created_at", t=x.tn) == [
        ("revision_requested", "The headline is too long."), ("regeneration", None)]
    b = x.see()["budgets"][0]
    assert x.fake.calls and b["spent_microcredits"] > 0 and b["held_microcredits"] == 0  # paid once, by the confirmed run
    assert rows(admin_engine, "SELECT count(*) FROM client_paid_runs WHERE tenant_id=:t", t=x.tn) == [(1,)]
