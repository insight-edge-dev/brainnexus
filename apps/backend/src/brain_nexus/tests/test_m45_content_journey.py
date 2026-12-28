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


def _browser() -> str:
    """An installed browser that can play H.264. On GitHub there has to be one: there the films are really played."""
    found = "msedge" if os.name == "nt" else "chrome" if shutil.which("google-chrome") else ""
    assert found or not os.environ.get("CI"), "no installed Chrome: the film could not be played"
    return found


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
    asked = HO.wanted

    def start(x):
        # a core worker is polling: a simulated piece is handed over too and is not made inside the request
        monkeypatch.setattr(HO, "wanted", lambda p, mode: HO.delegation(p) is not None if mode == "mock" else asked(p, mode))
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


@pytest.fixture(scope="module")
def built():
    """One build of the pages for every journey of this file."""
    env = {**os.environ, "BN_NEXT_DIST_DIR": ".next-test", "NEXT_TELEMETRY_DISABLED": "1", "BN_ENV": "test"}
    r = subprocess.run([shutil.which("npx"), "next", "build"], cwd=FRONTEND, env=env, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=900, stdin=subprocess.DEVNULL)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]
    return env


@pytest.fixture
def walk(tmp_path, built, worker):
    """``walk(client, spec, **environment)``: the API, the pages and one journey in a browser with the client's people."""

    def go(x, spec: str, **more: str) -> None:
        problems, port, web = worker(x), _port(), _port()
        api = uvicorn.Server(uvicorn.Config(x.app, host="127.0.0.1", port=port, lifespan="off", log_level="warning"))
        t = threading.Thread(target=api.run, name="m45-journey-api", daemon=True)
        t.start()
        token = {k: x.http_head(k).removeprefix("Bearer ") for k in ("maker", "reader", "approver")}
        env = {**built, "BN_API_MODE": "connected-sandbox", "BN_SANDBOX_API_BASE": f"http://127.0.0.1:{port}", "BN_SANDBOX_API_TOKEN": token["reader"],
               "BN_SANDBOX_API_PRINCIPALS": json.dumps({"asker": token["reader"], "maker": token["maker"], "approver": token["approver"]})}
        server = None
        try:
            _until(lambda: api.started, "the API")
            with (tmp_path / "pages.log").open("wb") as log:
                server = subprocess.Popen([shutil.which("node"), str(FRONTEND / "node_modules" / "next" / "dist" / "bin" / "next"), "start",
                                           "-H", "127.0.0.1", "-p", str(web)], cwd=FRONTEND, env=env, stdout=log, stderr=subprocess.STDOUT,
                                          stdin=subprocess.DEVNULL)
            url = f"http://127.0.0.1:{web}"
            _until(lambda: _answers(url), "the page server", 90)
            seen = subprocess.run([shutil.which("npx"), "playwright", "test", "-c", "playwright.integration.config.ts", spec], cwd=FRONTEND,
                                  env={**os.environ, "BN_E2E_BASE_URL": url, "BN_ENV": "test", **more}, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=1800 if os.environ.get("BN_JOURNEY_PICTURES") else 1000, stdin=subprocess.DEVNULL)
            if seen.returncode or "1 passed" not in seen.stdout:  # pytest shortens the text of an assertion
                page = "".join(p.read_text(encoding="utf-8")[-9000:] for p in (FRONTEND / "test-results").glob(f"{spec.split('.')[0]}*/error-context.md"))
                pytest.fail(f"{seen.stdout[-6000:]}{seen.stderr[-1500:]}\nworker: {problems}\nthe page: {page}", pytrace=False)
        finally:
            if server:
                server.terminate()
                server.wait(20)
            api.should_exit = True
            t.join(20)
        assert problems == []

    return go


def test_from_the_request_to_the_approved_second_version(client, monkeypatch, db, settings, admin_engine, walk):  # noqa: F811
    x = paid_client(client, monkeypatch, db, settings, "journey")
    x.allow()
    walk(x, "m45-content-journey", BN_JOURNEY_CODE=x.codes["maker"])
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


def test_a_film_from_the_idea_to_the_approval(client, monkeypatch, db, settings, admin_engine, walk, tmp_path):  # noqa: F811
    """The simulated way: every picture, voice and clip comes from a stand-in, and every page says so."""
    x, seen = paid_client(client, monkeypatch, db, settings, "film"), tmp_path / "seen.json"
    walk(x, "m45-film-journey", BN_E2E_CHANNEL=_browser(), BN_JOURNEY_FILM=json.dumps({
        "topic": "Risk per trade for forex beginners", "pictures": os.environ.get("BN_JOURNEY_PICTURES"), "out": str(seen)}))
    said = json.loads(seen.read_text(encoding="utf-8"))
    (run, mode, written), = rows(admin_engine, "SELECT execution_id::text, objective->>'ai_mode', result->'state'->'run'->>'execution_id' FROM"
                                               " brain_executions WHERE tenant_id=:t AND idempotency_key LIKE 'production-b9c:%'", t=x.tn)
    assert mode == "mock" and said["address"].endswith(f"pr-{run}")
    both = [e for e in (run, written) if e]  # the piece and the run it gave its writing to
    # the sources on the page are the stored ones, and the Context Passport names each that an agent was given
    refs = dict(map(tuple, rows(admin_engine, "SELECT DISTINCT item_ref, title FROM knowledge_references WHERE execution_id::text = ANY(:e)", e=both)))
    assert refs and sorted(said["sources"]) == sorted(refs.values()), (said["sources"], refs)
    bodies = [r[0] for r in rows(admin_engine, "SELECT body FROM run_contexts WHERE execution_id::text = ANY(:e)", e=both)]
    # shared knowledge is listed entry by entry, the brand's own by its number
    given = {e["ref"] for b in bodies for e in b["entries"] if e["use"] != "found"} | {o.removeprefix("mem:") for b in bodies for o in b["own"]}
    assert bodies and said["passports"] == len(bodies) and given and given <= set(refs), (said["passports"], len(bodies), given, refs)
    assert all(refs[g] in said["given"] for g in given), (said["given"], given, refs)  # and the page says it by its title
    # nothing was ordered and nothing was spent
    assert not x.fake.calls and rows(admin_engine, "SELECT count(*) FROM client_paid_runs WHERE tenant_id=:t", t=x.tn) == [(0,)]
