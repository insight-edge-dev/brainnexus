"""Mission 45: a new client sets up its first brand in a browser, from the first step to the last, on a wide and a narrow screen.

A production build of the pages talks to this API over HTTP. The client has nobody's brand yet: its administrator adds one, answers
every step, a second administrator approves the address and activates the property. Throwaway database, no key, no spend. It
builds the pages, so it runs on GitHub (``CI``) or where ``BN_BROWSER_JOURNEY=1`` asks for it; ``BN_JOURNEY_SHOTS`` names a
folder for pictures."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.media.creative import render as R
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.test_m45_content_journey import FRONTEND, _answers, _port, _until, built  # noqa: F401 - fixture

pytestmark = [
    pytest.mark.skipif(not (os.environ.get("CI") or os.environ.get("BN_BROWSER_JOURNEY") == "1"),
                       reason="builds the pages: runs on GitHub or with BN_BROWSER_JOURNEY=1"),
    pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is not installed"),
]
WIDTHS = (1440, 390)


@pytest.fixture
def pages(tmp_path, built):  # noqa: F811
    """``start(environment)`` serves the built pages and gives their address."""
    procs = []

    def start(**more: str) -> str:
        port = _port()
        with (tmp_path / "pages.log").open("wb") as log:
            procs.append(subprocess.Popen([shutil.which("node"), str(FRONTEND / "node_modules" / "next" / "dist" / "bin" / "next"), "start",
                                           "-H", "127.0.0.1", "-p", str(port)], cwd=FRONTEND, env={**built, **more}, stdout=log,
                                          stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL))
        url = f"http://127.0.0.1:{port}"
        _until(lambda: _answers(url), "the page server", 90)
        return url

    yield start
    for p in procs:
        p.terminate()
        p.wait(20)


def test_a_new_client_goes_from_the_first_step_to_the_last(db, settings, admin_engine, as_in_production, pages):
    w = S.world("m45new", len(WIDTHS))
    app = create_app(settings=settings, db=db, authn=DevTokenAuthenticator(w.table))
    c, who = TestClient(app), {}
    for width, cid in zip(WIDTHS, w.clients, strict=True):
        r = c.post("/sandbox/v1/platform/clients", headers=w.h("padmin1"), json={"tenant_id": cid, "display_name": f"New client {width} (synthetic)", "max_brands": 1})
        assert r.status_code == 201, r.text
        r = c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=w.h("padmin1"),
                   json={"status": "active", "reason": "onboarded", "expected_version": r.json()["version"]})
        assert r.status_code == 200, r.text
        for actor, name, roles in ((f"{cid}-admin-1", "Ada Sample", ["tenant_admin"]), (f"{cid}-admin-2", "Ben Sample", ["tenant_admin"]),
                                   (f"{cid}-approver", "Cleo Sample", ["sandbox_approver"])):
            r = c.post(f"/sandbox/v1/clients/{cid}/team", headers=w.h("padmin1"), json={"actor_id": actor, "display_name": name, "roles": roles})
            assert r.status_code == 201, r.text
        who |= {f"first{width}": w.tok[f"{cid}:admin1"], f"second{width}": w.tok[f"{cid}:admin2"]}
    port = _port()
    api = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, lifespan="off", log_level="warning"))
    t = threading.Thread(target=api.run, name="m45-launch-api", daemon=True)
    t.start()
    try:
        _until(lambda: api.started, "the API")
        url = pages(BN_API_MODE="connected-sandbox", BN_SANDBOX_API_BASE=f"http://127.0.0.1:{port}", BN_SANDBOX_API_TOKEN=who["first1440"],
                    BN_SANDBOX_API_PRINCIPALS=json.dumps(who))
        seen = subprocess.run([shutil.which("npx"), "playwright", "test", "-c", "playwright.integration.config.ts", "m45-launch-journey"],
                              cwd=FRONTEND, env={**os.environ, "BN_E2E_BASE_URL": url, "BN_LAUNCH_JOURNEY": "1", "BN_ENV": "test"},
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900, stdin=subprocess.DEVNULL)
        # what the page showed when it stopped (synthetic people and names only)
        shown = "" if seen.returncode == 0 else "\n".join(f.read_text(encoding="utf-8")[:9000] for f in sorted((FRONTEND / "test-results").glob("m45-launch-journey-*/error-context.md")))
        assert seen.returncode == 0 and f"{len(WIDTHS)} passed" in seen.stdout, seen.stdout[-6000:] + seen.stderr[-1500:] + shown
    finally:
        api.should_exit = True
        t.join(20)
    # what the pages said is what is stored: active by the second person, nothing published, no account
    with admin_engine.begin() as conn:
        for cid in w.clients:
            got = conn.execute(text("SELECT status, requested_by, activated_by, languages, regions, switches FROM properties WHERE tenant_id=:t"), {"t": cid}).mappings().all()
            assert len(got) == 1
            p = got[0]
            assert (p["status"], p["requested_by"], p["activated_by"]) == ("active", f"{cid}-admin-1", f"{cid}-admin-2")
            assert list(p["languages"]) == ["en"] and list(p["regions"]) == ["IN"]
            assert {k for k, v in p["switches"].items() if v} == {"research", "content"}
            assert conn.execute(text("SELECT count(*) FROM property_routes WHERE tenant_id=:t"), {"t": cid}).scalar() == 0
