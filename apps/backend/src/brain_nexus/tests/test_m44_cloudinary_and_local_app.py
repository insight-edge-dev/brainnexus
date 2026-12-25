"""A paid stage that keeps its finished files at Cloudinary, seen in an app that was started with the local store
(Mission 44, OP-11; throwaway database, fake providers, a fake Cloudinary that checks signatures).

The start command of the owner selects Cloudinary for its own process only. The dashboards of the running app read the
shared local folder: every finished piece must open there, for the client and for the Super Admin, without a provider read."""

from __future__ import annotations

import hashlib
import secrets
import time

from sqlalchemy import text

from brain_nexus.core.clients import operator_tenant
from brain_nexus.media import cloudinary_store as cs
from brain_nexus.media.benchmark.runner import BenchmarkRunner
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.cloudinary_fake import ENV, FakeCloudinary
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401
from brain_nexus.tests.test_m44_real_benchmark_db import by, needs_renderer, owner, why  # noqa: F401
from brain_nexus.tests.test_m41_le_benchmark_live_db import _no_network, scope  # noqa: F401 - fixtures

REAL_STORE = BenchmarkRunner._media_store  # before a fixture replaces it


@needs_renderer
def test_a_local_app_opens_what_a_cloudinary_run_made(owner, db, settings, admin_engine, monkeypatch):  # noqa: F811
    x = owner("cloud", only=("D01", "D09"))
    cloud = FakeCloudinary(now=time.time)
    transport = cloud.transport()
    monkeypatch.setattr(cs, "_shared_transport", lambda: transport)
    monkeypatch.setattr(BenchmarkRunner, "_media_store", REAL_STORE)
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("BN_MEDIA_STORE_BACKEND", "cloudinary")
    v = x.command()
    assert v["status"] == "PREPARED", (v["failure"], why(v))
    monkeypatch.delenv("BN_MEDIA_STORE_BACKEND")  # the app the owner looks at
    for k in ENV:
        monkeypatch.delenv(k)

    assert 2 <= cloud.uploads_committed <= 4 and {t for _r, t, _p in cloud.resources} == {"authenticated"}  # finished files, private
    kept = {hashlib.sha256(r["data"]).hexdigest() for r in cloud.resources.values()}
    with admin_engine.connect() as c:
        rows = {r[0] for r in c.execute(text("SELECT sha256 FROM media_storage_objects WHERE tenant_id=:t"), {"t": x.tn})}
    assert rows == kept
    before = len(cloud.calls)

    def person(role: str, tenant: str, brand: str | None):
        tok = secrets.token_urlsafe(32)
        client = inprocess.build_client(settings, db, {tok: {"actor_id": f"{role}-{tenant}", "roles": [role], "tenant_id": tenant,
                                                              "brand_id": brand, "property_id": None, "human": True}})
        return lambda path: client.get(path, headers={"Authorization": f"Bearer {tok}"})

    seen = set()
    for who, more in ((person("client_viewer", x.tn, None), ""), (person("platform_admin", operator_tenant(), None), f"?tenant_id={x.tn}")):
        for i in by(v).values():
            cid = i["content"]["content_id"]
            r = who(f"/sandbox/v1/content/items/{cid}{more}")
            assert r.status_code == 200, r.text[:600]
            shown = {a["sha256"] for a in r.json()["assets"]} & kept
            assert shown, r.json()["assets"]
            for sha in shown:
                got = who(f"/sandbox/v1/content/items/{cid}/media/{sha}/preview{more}")
                assert got.status_code == 200 and hashlib.sha256(got.content).hexdigest() == sha, got.text[:600]
                assert got.headers["X-Synthetic"] == "false"
                seen.add(sha)
    assert seen == kept and len(cloud.calls) == before
