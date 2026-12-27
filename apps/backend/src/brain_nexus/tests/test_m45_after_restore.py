"""TR19-02, T081, TR11-04: after a restore nothing that was waiting goes out twice.

A backup is taken; afterwards a publication is sent and an order is paid; then the backup is put back. The restored copy believes that
both still wait. Everything runs on throwaway databases with stand-ins for the platform and the provider.
"""

from __future__ import annotations

import asyncio
import dataclasses
import importlib.util
import json
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from temporalio.worker import Worker

from brain_nexus.infra import bootstrap
from brain_nexus.infra.db import Database
from brain_nexus.tests import test_staging_usage_db as U
from brain_nexus.tests.conftest import T1, principal
from brain_nexus.tests.test_b96_restore_verify import _harness_container
from brain_nexus.tests.test_m39_yt_api import B, env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_publisher import HUMAN, _job, _worker
from brain_nexus.tests.test_staging_usage_db import limits, staging_auth  # noqa: F401 (fixtures)
from brain_nexus.workflows import publication as pub
from brain_nexus.workflows.worker import connect

BACK = "bn_proto_test_put_back"


def _script():
    path = Path(__file__).resolve().parents[3] / "scripts" / "deploy_db.py"
    spec = importlib.util.spec_from_file_location("bn_deploy_db_after_restore", path)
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


def test_a_workflow_that_still_runs_does_not_send_again_what_went_out_after_the_backup(env, db, settings, admin_engine, backup, capsys):  # noqa: F811
    mock, job, there = env["mock"], _job(env, admin_engine, approval=True)[2], {"wid": f"restore-{uuid.uuid4()}", "queue": f"proto-restore-{uuid.uuid4().hex[:8]}"}
    _workflow(start=job, **there)
    backup.take()
    assert _worker(env, db, settings).engine.execute(HUMAN, job)["state"] == "PUBLISHED"
    videos = mock.inserted
    copy, _ = backup.put_back()
    backup.post_restore(capsys)
    out = _workflow(_worker(env, copy, backup.settings), **there)
    assert mock.inserted == videos, f"the same video went out a second time: {out}"


def test_an_order_paid_after_the_backup_is_not_paid_again(db, settings, admin_engine, backup, capsys, limits, staging_auth):  # noqa: F811
    limits()
    fake, order = U.FakeReal(), U.oreq(run_id="run-after-restore")
    backup.take()
    p = principal()
    assert U.gateway(db, settings, fake)[0].execute(p, p.scope, order).response is not None and fake.calls == 1
    copy, _ = backup.put_back()
    backup.post_restore(capsys)
    U.gateway(copy, backup.settings, fake)[0].execute(p, p.scope, order)  # the run goes on where the copy says it stood
    assert fake.calls == 1, "the same order was paid a second time"
