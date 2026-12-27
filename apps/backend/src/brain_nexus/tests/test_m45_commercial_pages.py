"""Mission 45, the owner's journey F as people walk it: a browser, the built pages, the real API and the real database.

What a piece costs before the start, credits held, used and given back, the ledger, a simulated document, the audit history, a
second client beside it and a paused subscription. The browser part is
``apps/frontend/e2e-integration/commercial-journey.spec.ts``. Two invented clients, example prices, no provider, no payment. It
builds the pages, so it runs on GitHub (``CI``) or where ``BN_BROWSER_JOURNEY=1`` asks for it."""

from __future__ import annotations

import json
import os
import queue
import secrets
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
import uuid
from pathlib import Path

import pytest
import uvicorn
from sqlalchemy import text

from brain_nexus.agents.central_brain import production_b9c_handover as HO
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.m44_support import approve_waiting

PAGES = Path(__file__).resolve().parents[4] / "frontend"
NPX = shutil.which("npx.cmd" if os.name == "nt" else "npx")
pytestmark = pytest.mark.skipif(not (os.environ.get("CI") or os.environ.get("BN_BROWSER_JOURNEY") == "1"),
                                reason="builds the pages: runs on GitHub or with BN_BROWSER_JOURNEY=1")
OP, A, B = "platform-operator", "m45pay", "m45payb"
M = 1_000_000
X = "/sandbox/v1/platform/commercial"
PEOPLE = {
    "owner": {"actor_id": "m45pay-owner", "roles": ["platform_admin"], "tenant_id": OP},
    "admin": {"actor_id": f"{A}-admin", "roles": ["tenant_admin"], "tenant_id": A},
    "maker": {"actor_id": f"{A}-maker", "roles": ["brand_editor", "publisher"], "tenant_id": A, "brand_id": f"{A}-one"},
    "approver": {"actor_id": f"{A}-approver", "roles": ["sandbox_approver"], "tenant_id": A, "brand_id": f"{A}-one"},
    "other": {"actor_id": f"{B}-admin", "roles": ["tenant_admin"], "tenant_id": B},
}
TOK = {k: secrets.token_urlsafe(32) for k in PEOPLE}


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _until(what: str, url: str, seconds: int = 90) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            with urllib.request.urlopen(url, timeout=5):  # noqa: S310 - loopback
                return
        except OSError:
            time.sleep(0.5)
    raise AssertionError(f"{what} did not start")


def ok(r, code: int = 200):
    assert r.status_code == code, f"{r.status_code} {r.text[:600]}"
    return r.json()


def prepare(c, db, settings) -> None:
    """Two active clients with a brand, an example price of a credit and an example plan; nobody has a subscription yet."""
    h = lambda: {"Authorization": f"Bearer {TOK['owner']}", "Idempotency-Key": f"m45pay-{uuid.uuid4()}"}  # noqa: E731
    named = {"person_name": "Example Person", "reason": "an example of this test", "status": "EXAMPLE"}
    ok(c.put("/sandbox/v1/platform/plans", headers=h(), json={"plan_id": "m45pay-plan", "name": "Journey plan", "limits": {
        "max_brands": 2, "max_accounts": 4, "max_automations": 3, "max_concurrent_runs": 5}, "expected_version": None}))
    ok(c.post(f"{X}/plans/m45pay-plan/terms", headers=h(), json={**named, "expected_version": 0, "terms": {
        "price_month_paisa": 1_00, "credits_month_microcredits": 20 * M, "credits_year_microcredits": 200 * M, "grace_days": 4,
        "pipelines": ["whatsapp", "static"]}}), 201)
    old = ok(c.get(f"{X}/prices", headers=h()))["items"]
    ok(c.post(f"{X}/prices", headers=h(), json={**named, "expected_version": max([x["version"] for x in old], default=0),
                                               "credit_price_micropaisa": M, "charges": {"whatsapp": 3 * M, "static": 6 * M, "carousel": 9 * M, "shorts": 30 * M, "longform": 90 * M}}), 201)
    approve_waiting(db, settings)
    for cid in (A, B):
        made = ok(c.post("/sandbox/v1/platform/clients", headers=h(), json={
            "tenant_id": cid, "display_name": f"M45 {cid} (synthetic)", "plan_id": "m45pay-plan", "brands": [{"brand_id": f"{cid}-one", "name": "One"}]}), 201)
        ok(c.post(f"/sandbox/v1/platform/clients/{cid}/status", headers=h(), json={"status": "active", "reason": "onboarded", "expected_version": made["version"]}))
        inprocess.seed_brand(settings, db, tenant_id=cid, brand_id=f"{cid}-one", property_id=f"{cid}-prop")


def test_credits_from_the_plan_to_the_audit_history_in_a_browser(db, settings, tmp_path, monkeypatch):
    monkeypatch.setenv("BN_PRODUCTION_RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setenv("BN_MEDIA_STORE_DIR", str(tmp_path / "media"))
    monkeypatch.setenv("BN_PROVIDER_CONFIG", str(tmp_path / "absent.json"))
    for flag in ("BN_PAYMENTS_ENABLED", "BN_SELF_SERVICE_SIGNUP"):
        monkeypatch.delenv(flag, raising=False)
    todo: queue.Queue = queue.Queue()
    problems: list[str] = []
    monkeypatch.setattr(HO, "hand_over", lambda row: todo.put((row["tenant_id"], row["brand_id"], str(row["execution_id"]))) or "recorded")
    table = {TOK[k]: {"brand_id": None, "property_id": None, "human": True, **v} for k, v in PEOPLE.items()}
    pages = server = None
    with inprocess.build_client(settings, db, table) as c:
        prepare(c, db, settings)

        def worker() -> None:
            while (got := todo.get()) is not None:
                try:
                    HO.execute(c.app.state.sandbox, c.app, *got)
                except Exception as e:  # noqa: BLE001 - told by the test
                    problems.append(f"{got[2]}: {e!r}")
        threading.Thread(target=worker, name="m45pay-worker", daemon=True).start()
        api, web = _port(), _port()
        server = uvicorn.Server(uvicorn.Config(c.app, host="127.0.0.1", port=api, log_level="warning", lifespan="off"))
        threading.Thread(target=server.run, name="m45pay-api", daemon=True).start()
        env = {**os.environ, "BN_ENV": "test", "NEXT_TELEMETRY_DISABLED": "1", "BN_NEXT_DIST_DIR": ".next-real", "BN_API_MODE": "connected-sandbox",
               "BN_SANDBOX_API_BASE": f"http://127.0.0.1:{api}", "BN_SANDBOX_API_TOKEN": TOK["admin"], "BN_SANDBOX_API_PRINCIPALS": json.dumps(TOK),
               "BN_PROTO_NAMED_APPROVER": "", "BN_E2E_BASE_URL": f"http://127.0.0.1:{web}", "BN_JOURNEY_PAY": json.dumps({"a": A, "b": B})}
        run = {"cwd": PAGES, "env": env, "capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace", "stdin": subprocess.DEVNULL}
        try:
            built = subprocess.run([NPX, "next", "build"], timeout=900, **run)
            assert built.returncode == 0, built.stdout[-3000:] + built.stderr[-3000:]
            log = (tmp_path / "web.log").open("wb")
            pages = subprocess.Popen([shutil.which("node"), "node_modules/next/dist/bin/next", "start", "-H", "127.0.0.1", "-p", str(web)], cwd=PAGES, env=env,
                                     stdout=log, stderr=log, stdin=subprocess.DEVNULL)
            _until("the API", f"http://127.0.0.1:{api}/livez")
            _until("the pages", f"http://127.0.0.1:{web}/")
            seen = subprocess.run([NPX, "playwright", "test", "-c", "playwright.integration.config.ts", "commercial-journey.spec.ts"], timeout=900, **run)
            assert seen.returncode == 0 and " skipped" not in seen.stdout and " passed" in seen.stdout, (seen.stdout[-7000:] + seen.stderr[-1500:], problems)
        finally:
            todo.put(None)
            if pages:
                pages.terminate()
                pages.wait(20)
            server.should_exit = True
    assert problems == []
    # what the pages said is what is stored
    with db.scoped(A) as conn:
        w = conn.execute(text("SELECT available_microcredits, reserved_microcredits, consumed_microcredits FROM credit_wallets WHERE tenant_id=:t AND brand_id IS NULL"),
                         {"t": A}).one()
        holds = conn.execute(text("SELECT state FROM credit_reservations WHERE tenant_id=:t AND brand_id IS NULL ORDER BY created_at"), {"t": A}).scalars().all()
        papers = conn.execute(text("SELECT status, simulated FROM client_invoices WHERE tenant_id=:t"), {"t": A}).all()
        asked = conn.execute(text("SELECT count(*) FROM provider_requests WHERE tenant_id=:t AND NOT synthetic"), {"t": A}).scalar_one()
    assert tuple(w) == (17 * M, 0, 3 * M) and holds == ["SETTLED", "RELEASED"]
    assert [tuple(p) for p in papers] == [("ISSUED", True)] and asked == 0  # nothing was sold, nothing was ordered
    with db.scoped(B) as conn:
        assert conn.execute(text("SELECT count(*) FROM credit_wallets WHERE tenant_id=:t"), {"t": B}).scalar_one() == 0
