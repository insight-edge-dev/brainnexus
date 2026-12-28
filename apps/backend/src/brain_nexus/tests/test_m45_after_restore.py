"""TR19-02, T081, TR11-04: after a restore nothing that was waiting goes out twice.

A backup is taken; afterwards a publication is sent and an order is paid; then the backup is put back. The restored copy believes that
both still wait. Everything runs on throwaway databases with stand-ins for the platform and the provider.
"""

from __future__ import annotations

import asyncio
import dataclasses
import importlib.util
import json
import secrets
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from temporalio.worker import Worker

from brain_nexus.app import create_app
from brain_nexus.core import after_restore
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.infra import bootstrap
from brain_nexus.infra.db import Database
from brain_nexus.publishing.engine import receipts
from brain_nexus.tests import test_staging_usage_db as U
from brain_nexus.tests.conftest import B1, T1, T2, principal
from brain_nexus.tests.test_b96_restore_verify import _harness_container
from brain_nexus.tests.test_m39_yt_api import B, _content, env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_manual_release import refused
from brain_nexus.tests.test_m44_publisher import HUMAN, _job, _worker
from brain_nexus.tests.test_staging_usage_db import limits, staging_auth  # noqa: F401 (fixtures)
from brain_nexus.workflows import publication as pub
from brain_nexus.workflows.worker import connect

BACK = "bn_proto_test_put_back"


def _script(name: str = "deploy_db"):
    path = Path(__file__).resolve().parents[3] / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"bn_{name}_after_restore", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Backup:
    """What the database held at one moment, and how it is put back into a new one."""

    def __init__(self, settings, tmp_path, monkeypatch):
        self.source, self.monkeypatch, self.dump = settings, monkeypatch, tmp_path / "copy.dump"
        self.settings = dataclasses.replace(settings, db=dataclasses.replace(settings.db, name=BACK))
        self.container, self.open = _harness_container(settings), []

    def _pg(self, *cmd: str, **kw) -> None:
        subprocess.run(["docker", "exec", "-i", self.container, *cmd], check=True, **kw)

    def take(self) -> None:
        with self.dump.open("wb") as f:
            self._pg("pg_dump", "-U", self.source.pg_admin_user, "-d", self.source.db.name, "-Fc", stdout=f)

    def drop(self) -> None:
        for x in self.open:
            x.dispose()
        self.open = []
        with bootstrap._admin_conn(self.source, "postgres") as c:
            c.execute(f"DROP DATABASE IF EXISTS {BACK} WITH (FORCE)")

    def put_back(self):
        """(database of the application, engine of the administrator); nobody has run anything on the copy yet."""
        self.drop()
        with bootstrap._admin_conn(self.source, "postgres") as c, c.cursor() as cur:
            bootstrap._create_db_and_grants(cur, self.settings)
        bootstrap._schema_setup(self.settings)
        with self.dump.open("rb") as f:
            self._pg("pg_restore", "-U", self.source.pg_admin_user, "-d", BACK, "--exit-on-error", stdin=f)
        self.open = [Database(self.settings.app_dsn()), create_engine(self.settings.admin_dsn(BACK))]
        return self.open

    def post_restore(self, capsys, *more: str) -> dict:
        """The one command every restore ends with."""
        mod = _script()
        self.monkeypatch.setattr(mod, "load_settings", lambda: dataclasses.replace(self.settings, env="staging"))
        assert mod.main(["deploy_db.py", "post-restore", "--confirm-restored", *more]) == 0
        return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


@pytest.fixture
def backup(settings, tmp_path, monkeypatch):
    b = Backup(settings, tmp_path, monkeypatch)
    yield b
    b.drop()


def _workflow(worker=None, *, start: str | None = None, wid: str, queue: str):
    """``start``: Temporal takes the order to publish this job, and no worker runs yet. ``worker``: one runs until that order has ended."""
    async def go():
        client = await connect()
        if start:
            await client.start_workflow(pub.PublicationWorkflow.run, pub.PublicationInput(T1, B, start, reconcile_backoff_s=1), id=wid, task_queue=queue,
                                        execution_timeout=timedelta(minutes=4))
            return None
        acts = pub.PublicationActivities(worker)
        with ThreadPoolExecutor(max_workers=2) as ex:
            async with Worker(client, task_queue=queue, workflows=[pub.PublicationWorkflow], activities=[acts.publication_attempt, acts.publication_reconcile],
                              activity_executor=ex):
                return await asyncio.wait_for(client.get_workflow_handle(wid).result(), 90)

    return asyncio.run(go())


URL = "/sandbox/v1/after-restore"
WHO = {"publisher": ("actor-yt-publisher", ["publisher"], T1, B, True), "second": ("actor-yt-publisher-2", ["publisher"], T1, B, True),
       "bot": ("actor-yt-bot", ["publisher"], T1, B, False), "client": ("actor-yt-client", ["client_viewer"], T1, B, True),
       "editor": ("actor-yt-editor", ["brand_editor"], T1, B, True), "money": ("billing-human-1", ["billing_approver"], T1, None, True),
       "money2": ("billing-human-2", ["billing_approver"], T1, None, True), "other": ("actor-yt-t2", ["publisher", "billing_approver"], T2, None, True)}


class Copy:
    """The application on the restored database, with every person of ``WHO``."""

    def __init__(self, backup, copy, services):
        self.tokens = {k: secrets.token_urlsafe(32) for k in WHO}
        app = create_app(settings=backup.settings, db=copy, authn=DevTokenAuthenticator({self.tokens[k]: {
            "actor_id": a, "roles": r, "tenant_id": t, "brand_id": b, "human": h} for k, (a, r, t, b, h) in WHO.items()}))
        app.state.publishing_services = services
        self.http = TestClient(app)

    def call(self, who: str, path: str = "", body: dict | None = None, status: int = 200):
        r = self.http.request("POST" if body else "GET", URL + path, headers={"Authorization": f"Bearer {self.tokens[who]}", "Idempotency-Key": uuid.uuid4().hex}, **({"json": body} if body else {}))
        assert r.status_code == status, (r.status_code, r.text[:800])
        return r.json()

    def find(self, who: str, kind: str, ref: str) -> dict:
        d = self.call(who)
        return next(x for x in d["waiting"] + d["earlier"] if (x["kind"], x["ref"]) == (kind, ref))

    def decide(self, who: str, kind: str, ref: str, decision: str = "release", status: int = 200, **kw):
        return self.call(who, f"/{self.find('money' if kind in ('orders', 'paid_run') else 'publisher', kind, ref)['hold_id']}/decide",
                         {"decision": decision, "compared": "looked at the account of the provider", **kw}, status)


def one(engine, q: str, **a):
    with engine.connect() as c:
        return c.execute(text(q), a).scalar()


def test_a_workflow_that_still_runs_does_not_send_again_what_went_out_after_the_backup(env, db, settings, admin_engine, backup, capsys):  # noqa: F811
    mock, there = env["mock"], {"wid": f"restore-{uuid.uuid4()}", "queue": f"proto-restore-{uuid.uuid4().hex[:8]}"}
    aid, _, job, _ = _job(env, admin_engine, approval=True)
    _workflow(start=job, **there)
    backup.take()
    sent = _worker(env, db, settings).engine.execute(HUMAN, job)
    assert sent["state"] == "PUBLISHED"
    videos = mock.inserted
    copy, admin = backup.put_back()
    said = backup.post_restore(capsys)["held"]
    assert said["status"] == "HELD" and said["publications"] >= 1 and said["accounts"] >= 1 and said["waiting"][T1] >= 2
    worker = _worker(env, copy, backup.settings)
    out = _workflow(worker, **there)
    assert mock.inserted == videos, f"the same video went out a second time: {out}"
    assert (out["state"], {h["step"] for h in out["history"]}) == ("RECONCILE_REQUIRED", {"attempt", "reconcile"})
    # nothing settles it by itself: not the lookup of the worker, not a program that asks, not a person who only presses "send"
    receipts.look_up(worker, stale_s=0, retry_s=0, limit=500)
    assert worker.engine.reconcile(HUMAN, job)["last_code"] == "RESTORED"
    refused(worker.engine.execute, "RECONCILIATION_REQUIRED", HUMAN, job)
    app = Copy(backup, copy, worker)
    item = app.find("publisher", "publication", job)
    assert item["you_may_decide"] and item["state"] == "waiting" and app.find("editor", "publication", job)["you_may_decide"] is False
    app.call("client", status=403)
    app.call("bot", status=403)
    held, foreign = ({x["hold_id"] for x in app.call(who)["waiting"]} for who in ("publisher", "other"))  # the other client may have own ones
    assert item["hold_id"] in held and not held & foreign
    assert app.decide("other", "publication", job, status=404)["error_code"] == "NOT_FOUND"
    app.decide("editor", "publication", job, status=403)
    app.decide("publisher", "publication", job, "done", status=422)  # without the number of the post
    app.decide("publisher", "publication", job, "done", status=409, platform_ref="nosuchvideo")
    assert app.find("publisher", "publication", job)["state"] == "waiting"
    done = app.decide("publisher", "publication", job, "done", platform_ref=sent["platform_ref"])
    assert (done["state"], done["decided_by"], done["you_may_decide"]) == ("done", "actor-yt-publisher", False)
    assert worker.engine.get(HUMAN, job)["state"] == "PUBLISHED" and mock.inserted == videos
    app.decide("second", "publication", job, status=409)
    # a second call for the same restore changes nothing, also not what a person decided
    before = [one(admin, q) for q in ("SELECT count(*) FROM restore_holds", "SELECT count(*) FROM restore_marks", "SELECT sum(version) FROM publication_jobs")]
    again = backup.post_restore(capsys)["held"]
    assert again["status"] == "ALREADY_HELD" and again["waiting"][T1] == said["waiting"][T1] - 1
    assert before == [one(admin, q) for q in ("SELECT count(*) FROM restore_holds", "SELECT count(*) FROM restore_marks", "SELECT sum(version) FROM publication_jobs")]
    # what is released goes on, but never past the account whose later posts nobody has compared yet
    fresh = _submit_to(env, worker, aid)
    held = worker.engine.execute(HUMAN, fresh)
    assert (held["state"], held["last_code"], held["attempts"]) == ("HELD", "RESTORE_CHECK_OPEN", 0) and mock.inserted == videos
    app.decide("publisher", "account", aid, "done", status=422)
    assert app.decide("publisher", "account", aid)["state"] == "released"
    later = worker.engine.execute(HUMAN, fresh)  # the hold is gone, and the usual checks decide again: nobody has approved this post yet
    assert (later["state"], later["last_code"]) == ("HELD", "APPROVAL_REQUIRED") and mock.inserted == videos
    # a restore that leaves no trace in the database (a copy of the disk) is named by the operator
    assert backup.post_restore(capsys, "--again")["held"]["status"] == "HELD"
    assert app.find("publisher", "account", aid)["kind"] == "account" and one(admin, "SELECT count(*) FROM restore_marks WHERE kind='restored'") == 2


def _submit_to(env, worker, account: str) -> str:  # noqa: F811
    sha = env["assets"].add(uuid.uuid4().bytes * 20_000)
    return worker.engine.submit(HUMAN, account_id=account, content=_content(), asset_sha256=sha, fmt="long_video", idempotency_key=f"after-{uuid.uuid4()}")[1]["job_id"]


def test_what_was_released_by_a_person_is_sent_once(env, db, settings, admin_engine, backup, capsys):  # noqa: F811
    mock, (aid, _, job, _) = env["mock"], _job(env, admin_engine)
    backup.take()
    copy, admin = backup.put_back()
    worker, videos = _worker(env, copy, backup.settings), mock.inserted
    # nobody has run post-restore: the copy knows by itself that it is one
    assert one(admin, "SELECT restore_state()") == "restored" and one(admin_engine, "SELECT restore_state()") == "known"
    assert worker.engine.execute(HUMAN, job)["last_code"] == "RESTORE_NOT_CHECKED" and mock.inserted == videos
    app = Copy(backup, copy, worker)
    assert app.call("publisher")["checked"] is False
    backup.post_restore(capsys)
    assert app.call("publisher")["checked"] is True and one(admin, "SELECT restore_state()") == "known"
    with ThreadPoolExecutor(max_workers=2) as ex:  # two people at once: one decision
        hold = app.find("publisher", "publication", job)["hold_id"]
        body = {"decision": "release", "compared": "the channel shows nothing of it"}
        got = [f.result() for f in [ex.submit(app.http.post, f"{URL}/{hold}/decide", json=body, headers={"Authorization": f"Bearer {app.tokens[w]}"}) for w in ("publisher", "second")]]
    assert sorted(r.status_code for r in got) == [200, 409], [r.text for r in got]
    app.decide("second", "account", aid)
    assert worker.engine.execute(HUMAN, job)["state"] == "PUBLISHED" and mock.inserted == videos + 1
    assert one(admin, "SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type'='restore.compared'", t=T1) == 1


def test_an_order_paid_after_the_backup_is_not_paid_again(db, settings, admin_engine, backup, capsys, limits, staging_auth):  # noqa: F811
    limits()
    fake, order, p, run = U.FakeReal(), U.oreq(run_id="run-after-restore"), principal(), str(uuid.uuid4())
    with admin_engine.begin() as c:  # an order that was entered and had not left yet, a paid run that goes on, a message that waits
        key = f"waits-{uuid.uuid4()}"
        c.execute(text("INSERT INTO provider_requests (tenant_id, brand_id, provider_id, operation, model_id, idempotency_key, correlation_id, state, synthetic)"
                       " VALUES (:t, :b, 'openai', 'text', 'test-model', :k, 'corr', 'PENDING', false)"), {"t": T1, "b": B1, "k": key})
        c.execute(text("INSERT INTO client_paid_runs (execution_id, tenant_id, brand_id, origin, started_by, attestation, planned, max_microcredits, config_sha256)"
                       " VALUES (:r, :t, :b, 'PERSON', 'billing-human-1', 'SIGNED_IN', '{}', 500000, repeat('a', 64))"), {"r": run, "t": T1, "b": B1})
        target = c.execute(text("INSERT INTO interface_targets (tenant_id, name, address, asked_by) VALUES (:t, 'Example', 'https://a.example/', 'x') RETURNING target_id"), {"t": T1}).scalar_one()
        c.execute(text("UPDATE interface_targets SET state='allowed', decided_by='o', decided_person='Example Person', decided_reason='their own shop', decided_at=now(),"
                       " cursor_at=now() - interval '1 day' WHERE target_id=:i"), {"i": target})
        c.execute(text("INSERT INTO interface_messages (tenant_id, target_id, body) VALUES (:t, :i, '{}')"), {"t": T1, "i": target})
    try:
        backup.take()
        assert U.gateway(db, settings, fake)[0].execute(p, p.scope, order).response is not None and fake.calls == 1
        copy, admin = backup.put_back()
        gw = U.gateway(copy, backup.settings, fake)[0]
        assert gw.execute(p, p.scope, order).reason == "RESTORE_NOT_CHECKED"
        said = backup.post_restore(capsys)["held"]
        assert (said["orders_not_answered"], said["paid_runs"], said["messages_given_up"]) == (1, 1, 1) and said["clients_with_orders"] >= 1
        out = gw.execute(p, p.scope, order)  # the run goes on where the copy says it stood
        assert fake.calls == 1, "the same order was paid a second time"
        assert out.reason == "RESTORE_CHECK_OPEN" and out.response is None
        # what had not left counts as sent: the same key is never used again, and it cannot be given back as "never went out"
        rid = one(admin, "SELECT request_id FROM provider_requests WHERE idempotency_key=:k", k=key)
        assert gw.execute(p, p.scope, U.oreq(idempotency_key=key)).reason == "DUPLICATE_IN_FLIGHT" and fake.calls == 1
        assert one(admin, "SELECT state FROM provider_requests WHERE request_id=:r", r=rid) == "SENT"
        assert one(admin, "SELECT last_code FROM interface_messages WHERE target_id=:i", i=target) == "RESTORED"
        assert one(admin, "SELECT cursor_at > now() - interval '1 hour' FROM interface_targets WHERE target_id=:i", i=target) is True
        app = Copy(backup, copy, None)
        app.call("publisher", f"/{app.find('money', 'orders', 'orders')['hold_id']}/decide", {"decision": "release", "compared": "looked at the bill"}, 403)
        assert app.decide("money", "orders", "orders")["state"] == "released"
        # the paid run itself waits for somebody other than the person who started it; "done" stops it for good
        mine = U.oreq(run_id=run)
        assert gw.execute(p, p.scope, mine).reason == "RESTORE_CHECK_OPEN"
        assert app.decide("money", "paid_run", run, status=403)["error_code"] == "SAME_PERSON"
        assert app.decide("money2", "paid_run", run, "done")["state"] == "done"
        assert gw.execute(p, p.scope, mine).reason == "RESTORE_CHECK_OPEN" and fake.calls == 1
        assert gw.execute(p, p.scope, U.oreq(run_id="another-run")).response is not None and fake.calls == 2  # new work goes on
    finally:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            for q in ("DELETE FROM interface_messages WHERE target_id=:i", "DELETE FROM interface_targets WHERE target_id=:i", "DELETE FROM client_paid_runs WHERE execution_id=:r",
                      "DELETE FROM provider_requests WHERE idempotency_key=:k"):
                c.execute(text(q), {k: v for k, v in {"i": target, "r": run, "k": key}.items() if f":{k}" in q})


def test_the_hold_is_set_completely_or_not_at_all(settings, admin_engine, monkeypatch):
    import psycopg

    s = settings
    with psycopg.connect(host=s.pg_host, port=s.pg_port, user=s.db.app_role, password=s.app_role_password, dbname=s.db.name) as c, c.cursor() as cur:
        with pytest.raises(after_restore.NotReady, match="RESTORE_NEEDS_ADMIN"):
            after_restore.hold(cur)
    # when the hold fails, the command fails and the ended sessions are not kept either: the operator sees one clear refusal
    mod = _script()
    monkeypatch.setattr(mod, "load_settings", lambda: dataclasses.replace(settings, env="staging"))
    monkeypatch.setattr(mod.deploy_safety, "revoke_restored_sessions", lambda cur: cur.execute("CREATE TABLE left_over (x int)") and {} or {})

    def fails(cur, again):
        raise after_restore.NotReady("RESTORE_MARK")
    monkeypatch.setattr(mod.after_restore, "hold", fails)
    with pytest.raises(SystemExit, match="Do not route traffic"):
        mod.main(["deploy_db.py", "post-restore", "--confirm-restored"])
    assert one(admin_engine, "SELECT to_regclass('left_over')") is None and one(admin_engine, "SELECT count(*) FROM restore_holds") == 0


def test_the_local_restore_holds_as_well_and_migrates_an_older_backup_first(settings, backup, monkeypatch, capsys):  # noqa: F811
    from brain_nexus.config import settings as config
    from brain_nexus.tests.m44_support import drop_m44_rows, forget_ai_use, forget_decisions
    from brain_nexus.tests.test_m40r_migration_0040 import _alembic

    backup.take()
    _, admin = backup.put_back()
    drop_m44_rows(admin)  # the copy also holds what other files of the same run left
    with admin.begin() as c:
        forget_ai_use(c)  # the same: ``conftest`` clears only the database of the tests
        forget_decisions(c)
    monkeypatch.setitem(config.DB_FOR_ENV, "test", backup.settings.db)  # the migrations go to the copy, never to the database of the tests
    _alembic("downgrade", "0112_restore_holds-1")
    assert one(admin, "SELECT to_regclass('restore_holds')") is None
    mod = _script("sandbox_db")
    monkeypatch.setattr(mod, "_settings", lambda: backup.settings)
    monkeypatch.setattr(mod.sys, "argv", ["sandbox_db.py", "hold-restored"])
    assert mod.main() == 0
    out = capsys.readouterr().out
    assert "it is migrated first" in out and json.loads(out.strip().splitlines()[-1])["held"]["status"] == "HELD"
    assert one(admin, "SELECT count(*) FROM restore_marks WHERE kind='restored'") == 1 and mod._was_restored(backup.settings) is True and mod._was_restored(settings) is False
    # the one place that puts a local backup back calls it, and stops with a plain sentence when it fails
    sh = (Path(__file__).resolve().parents[5] / "dev.sh").read_text(encoding="utf-8")
    body = sh[sh.index("restore_sandbox() {"):sh.index("cmd_sandbox() {")]
    assert body.index("pg_restore") < body.index("sandbox_db hold-restored || die") < body.index("is back in $SANDBOX_DB")
