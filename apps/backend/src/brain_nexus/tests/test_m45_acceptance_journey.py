"""Mission 45: the two acceptance journeys in a browser, connected, with real sign-in and without prepared data.

Everybody signs in at an identity provider (the development one: a real OpenID Connect exchange, no passwords); the API knows no
bearer token at all and the pages run as in an installation without development access. The database holds one membership, that of
the first Super Admin, which only the server can give; everything else is made in the pages. Orders and the schedule run on Temporal
with the real core and media workers. No real channel exists and nothing is paid: the text comes from the free stand-in of the
development set-up, and the pages call it simulated. The date of a piece is shown with the product's practice connection only. It builds the pages, so it runs on GitHub (``CI``) or where
``BN_BROWSER_JOURNEY=1`` asks for it."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import uuid

import pytest
import uvicorn
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.clients import ClientStore, operator_tenant
from brain_nexus.core.identity_store import DbMembershipStore
from brain_nexus.media.creative import render as R
from brain_nexus.memory.feed_work import start_feed_loop
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m37_a2_distributed_workers import BACKEND, MediaWorkerProcess
from brain_nexus.tests.test_m38_e2e_three_clients import RealCoreWorker, cleanup_temporal
from brain_nexus.tests.test_m45_content_journey import FRONTEND, _port, _until, built  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_launch_journey import pages  # noqa: F401 - fixture
from brain_nexus.workflows.automation import temporal_schedules as TS

sys.path.insert(0, str(BACKEND / "scripts"))
import dev_oidc_provider as devidp  # noqa: E402

pytestmark = [
    pytest.mark.skipif(not (os.environ.get("CI") or os.environ.get("BN_BROWSER_JOURNEY") == "1"),
                       reason="builds the pages: runs on GitHub or with BN_BROWSER_JOURNEY=1"),
    pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is not installed"),
]
RUN = uuid.uuid4().hex[:6]
CLIENT, OTHER = f"m45acc{RUN}", f"m45oth{RUN}"
PEOPLE = {"root": "bn-platform-admins", "ada": "bn-admins", "ben": "bn-admins", "eve": "bn-editors bn-publishers",
          "cleo": "bn-approvers", "cara": "bn-publishers"}
USERS = {p: {"sub": f"m45-{p}-{RUN}", "groups": g.split(), "amr": ["pwd", "mfa"], "label": f"{p.title()} Sample",
             "email": f"{p}@example.com", "email_verified": True} for p, g in PEOPLE.items()}
DEV_AUTH = ("BN_SANDBOX_API_TOKEN", "BN_SANDBOX_API_PRINCIPALS", "BN_SANDBOX_DEMO_TOKEN", "BN_PROTO_DEV_TOKENS", "BN_SANDBOX_TOKEN",
            "BN_SANDBOX_APPROVER_TOKEN", "BN_PROTO_NAMED_APPROVER")


@pytest.fixture
def queues(monkeypatch, tmp_path):
    q = {f"BN_TEMPORAL_{k}_QUEUE": f"proto-{k.lower()}-m45acc-{RUN}" for k in ("CORE", "MEDIA")}
    for k, v in {**q, "BN_TEMPORAL_DISPATCH": "queue", "BN_AUTOMATION_TEMPORAL_SYNC": "1", "BN_MEDIA_JOB_START_WAIT_S": "60",
                 "BN_PRODUCTION_RUNS_DIR": str(tmp_path / "runs"), "BN_MEDIA_STORE_DIR": str(tmp_path / "store"),
                 "BN_MEDIA_SCRATCH_DIR": str(tmp_path / "scratch"), "BN_PROVIDER_CONFIG": str(tmp_path / "no-provider.json")}.items():
        monkeypatch.setenv(k, v)
    return q


def _walk(url: str) -> None:
    env = {k: v for k, v in os.environ.items() if k not in DEV_AUTH}
    seen = subprocess.run([shutil.which("npx"), "playwright", "test", "-c", "playwright.integration.config.ts", "m45-acceptance"],
                          cwd=FRONTEND, env={**env, "BN_E2E_BASE_URL": url, "BN_ENV": "test", "BN_ACCEPTANCE": "1", "BN_ACC_CLIENT": CLIENT,
                                             "BN_ACC_OTHER": OTHER},
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1500, stdin=subprocess.DEVNULL)
    if seen.returncode or "2 passed" not in seen.stdout:  # pytest shortens the text of an assertion; synthetic people only
        pytest.fail(f"{seen.stdout[-16000:]}{seen.stderr[-2000:]}", pytrace=False)


def test_the_super_admin_and_the_client_do_their_whole_work_in_the_pages(db, settings, admin_engine, as_in_production, queues, tmp_path,
                                                                         monkeypatch, pages):  # noqa: F811
    web = _port()
    monkeypatch.setattr("brain_nexus.tests.test_m45_launch_journey._port", lambda: web)  # the provider has to know the address first
    url, port, stop = f"http://127.0.0.1:{web}", _port(), threading.Event()
    with devidp.DevOidcProvider("127.0.0.1", 0, redirect_uris=(f"{url}/auth/callback",), post_logout_uris=(f"{url}/session",),
                                users=USERS) as idp:
        for k, v in devidp.backend_env(idp.issuer, redirects=(f"{url}/auth/callback",), post_logout=(f"{url}/session",)).items():
            monkeypatch.setenv(k, v)
        ClientStore(db, settings).ensure_operator()
        DbMembershipStore(db).grant(issuer=idp.issuer, subject=USERS["root"]["sub"], actor_id=f"root-{RUN}", tenant_id=operator_tenant(),
                                    brand_id=None, property_id=None, roles=("platform_admin",), human=True, created_by="acceptance-journey")
        app = create_app(settings=settings, db=db, authn=DevTokenAuthenticator({}))  # no bearer token opens anything
        api = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, lifespan="off", log_level="warning"))
        t = threading.Thread(target=api.run, name="m45-acceptance-api", daemon=True)
        media = MediaWorkerProcess(queues, tmp_path / "scratch", tmp_path / "media.status.json", BN_MEDIA_STORE_DIR=str(tmp_path / "store"))
        t.start()
        try:
            _until(lambda: api.started, "the API")
            media.start()
            start_feed_loop(db, settings, stop)
            for k in DEV_AUTH:
                monkeypatch.delenv(k, raising=False)
            with RealCoreWorker():
                assert pages(BN_API_MODE="connected-sandbox", BN_SANDBOX_API_BASE=f"http://127.0.0.1:{port}", BN_ENV="acceptance",
                             **{k: "" for k in DEV_AUTH}) == url
                _walk(url)
        finally:
            stop.set()
            media.stop()
            with admin_engine.begin() as conn:
                ids = [TS.temporal_schedule_id(CLIENT, str(i)) for i in
                       conn.execute(text("SELECT schedule_id FROM automation_schedules WHERE tenant_id=:t"), {"t": CLIENT}).scalars()]
            cleanup_temporal(ids, queues["BN_TEMPORAL_CORE_QUEUE"], "acceptance journey ended")
            api.should_exit = True
            t.join(20)
    try:
        _what_is_stored(admin_engine)
    finally:
        drop_m44_rows(admin_engine)  # other files of the same run go back below the newer migrations


def _what_is_stored(admin_engine) -> None:
    """What the pages said is what the database holds."""
    with admin_engine.begin() as conn:
        def rows(sql: str, **kw):
            return [tuple(r) for r in conn.execute(text(sql), {"t": CLIENT, **kw})]

        orders = rows("SELECT topic, brand_id, state, requested_by <> decided_by, content_id FROM client_content_requests WHERE tenant_id=:t ORDER BY created_at")
        assert [o[:3] for o in orders] == [("Cold rest for rye bread dough", f"{CLIENT}-one", "ACCEPTED"),
                                           ("Flour for rye bread at home", f"{CLIENT}-one", "ACCEPTED")]
        assert orders[1][3] is True  # the client's person ordered, the editor accepted
        # one order, two versions: before and after the upload; only the second one names the new entry, cited, at its version
        first, second = orders[0][4].removeprefix("pr-"), rows(
            "SELECT new_run_id::text FROM content_revisions WHERE tenant_id=:t AND content_id=:c AND kind='regeneration'", c=orders[0][4])[0][0]
        assert rows("SELECT kind FROM content_revisions WHERE tenant_id=:t AND content_id=:c ORDER BY created_at", c=orders[0][4]) == [
            ("revision_requested",), ("regeneration",)]
        used = ("SELECT DISTINCT r.usage, r.entry_id = e.entry_id, r.entry_version FROM knowledge_references r JOIN knowledge_entries e"
                " ON e.tenant_id=:t AND e.title='Cold rest for rye bread dough' WHERE r.tenant_id=:t AND r.entry_id = e.entry_id AND"
                " r.execution_id::text IN (SELECT CAST(:x AS text) UNION SELECT result->'state'->'run'->>'execution_id' FROM brain_executions"
                " WHERE tenant_id=:t AND execution_id::text=CAST(:x AS text))")
        assert rows(used, x=first) == []
        assert ("cited", True, 1) in rows(used, x=second)
        # the same text and the same answer to every order, whoever placed it: an independent person approved
        approvals = rows("SELECT decision, author_id <> approver_id, synthetic FROM approvals WHERE tenant_id=:t AND decision='GO'")
        assert len(approvals) >= 3 and all(a[1] for a in approvals)
        # the schedule started the run by itself
        assert ("temporal", "executed") in rows("SELECT source, outcome FROM automation_schedule_fires WHERE tenant_id=:t")
        # every step in the Automation Studio is in the audit log with the one who did it: the author, another person for the approval, the clock
        did = {e: set(who) for e, who in rows("SELECT event->'envelope'->>'event_type', array_agg(DISTINCT event->'envelope'->>'actor_id') FROM audit_log"
                                              " WHERE tenant_id=:t AND event->'envelope'->>'event_type' LIKE 'automation.%' GROUP BY 1")}
        author = did["automation.created"]
        assert len(author) == 1 and all(did[f"automation.{e}"] == author for e in (
            "validated", "active", "schedule_added", "schedule_paused", "schedule_active", "archived")), did
        assert len(did["automation.version_approved"]) == 1 and did["automation.version_approved"] != author
        assert all(who.startswith("automation-runner:") for e in ("schedule_fired", "run_queued", "run_finished") for who in did[f"automation.{e}"]), did
        assert rows("SELECT count(*) FROM content_feedback WHERE tenant_id=:t") == [(1,)]
        assert rows("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type'='approval.decided'")[0][0] >= 3
        # the date: prepared, taken back by a person when Publishing was off again, never more than a preparation
        assert rows("SELECT state, publish_state FROM schedule_intents WHERE tenant_id=:t") == [("CANCELLED", "NOT_PUBLISHED")]
        # the channel is a practice connection, its permission and the switch each took two people, and the switch is off at the end
        assert rows("SELECT status, authorization_state, live_enabled FROM social_accounts WHERE tenant_id=:t") == [
            ("connected_synthetic", "authorized_synthetic", False)]
        assert rows("SELECT mode, evidence_state, created_by <> evidence_by FROM property_routes WHERE tenant_id=:t") == [("manual", "verified", True)]
        asked, confirmed, off = (rows("SELECT actor_id FROM property_events WHERE tenant_id=:t AND event=:e AND CAST(detail AS text) LIKE '%publishing%'", e=e)
                                 for e in ("switch_requested", "switch_confirmed", "switched"))
        assert len(asked) == len(confirmed) == len(off) == 1 and asked != confirmed
        assert rows("SELECT switches->>'publishing' FROM properties WHERE tenant_id=:t AND status='active'") == [("false",)]
        # at its time: a note for a person; with the switch off: refused. No receipt, no address of a post, all of it marked as practice
        assert rows("SELECT state, last_code, synthetic, automated, receipt, platform_ref FROM publication_jobs WHERE tenant_id=:t ORDER BY created_at") == [
            ("RECONCILE_REQUIRED", "MANUAL_WORK_ORDER_ISSUED", True, False, None, None), ("DENIED", "PROPERTY_SWITCH_OFF", True, False, None, None)]
        assert rows("SELECT count(*) FROM publish_records WHERE tenant_id=:t AND (mode <> 'sandbox' OR (decision='ALLOW' AND NOT synthetic))") == [(0,)]
        assert rows("SELECT path, state, synthetic FROM whatsapp_send_ledger WHERE tenant_id=:t") == [("manual", "MANUAL_WORK_ORDER", True)]
        # nothing paid, and the second client has nothing of it
        assert rows("SELECT count(*) FROM provider_requests WHERE tenant_id=:t AND NOT synthetic") == [(0,)]
        for table in ("publish_records", "publication_jobs", "social_accounts", "schedule_intents"):
            assert rows(f"SELECT count(*) FROM {table} WHERE tenant_id=:o", o=OTHER) == [(0,)], table
        assert rows("SELECT count(*) FROM client_content_requests WHERE tenant_id=:o", o=OTHER) == [(0,)]
