"""Migration 0123 (a file stored after its run is told to the content index; throwaway database): the files that exist are marked once,
a new one is marked when it is stored, down takes the rule away and up again sets it."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import text

from brain_nexus.infra import bootstrap
from brain_nexus.tests import test_m45_migration_0087 as before
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0123_media_made_later"
A, B, A1, B1 = "tenant-m46-0123-a", "tenant-m46-0123-b", "brand-m46-0123-a", "brand-m46-0123-b"
RULE = ("SELECT (SELECT count(*) FROM pg_trigger WHERE tgname = 'media_assets_content_index'),"
        " (SELECT count(*) FROM pg_proc WHERE proname = 'media_assets_content_index')")
WALLS = "SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class WHERE relname IN ('media_assets', 'content_index_dirty')"


def test_round_trip_marks_the_files_that_exist_once(settings, admin_engine, monkeypatch):
    monkeypatch.setattr(before, "REV", REV)
    parent, now = before._parent(), datetime.now(timezone.utc)
    film, foreign, no_role, late = (str(uuid.uuid4()) for _ in range(4))

    def rule():
        with admin_engine.connect() as c:
            assert c.execute(text(WALLS)).scalar() is True  # the wall between clients stands at every step
            return tuple(c.execute(text(RULE)).one())

    def marks() -> list[tuple[str, str, str]]:
        with admin_engine.connect() as c:
            return sorted(tuple(r) for r in c.execute(text("SELECT tenant_id, kind, ref FROM content_index_dirty WHERE tenant_id IN (:a, :b)"), {"a": A, "b": B}))

    def clear() -> None:
        with admin_engine.begin() as c:
            c.execute(text("DELETE FROM content_index_dirty WHERE tenant_id IN (:a, :b)"), {"a": A, "b": B})

    def keep(tenant: str, brand: str, source, role: str | None = "video") -> None:
        with admin_engine.begin() as c:
            c.execute(text(
                "INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, mime_type, byte_size, label, source,"
                " license_status, synthetic, asset_role, provenance, rights_status, retention_days, expires_at, registered_by, registered_human)"
                " VALUES (:i, :t, :b, :s, 'local', :s, 'video/mp4', 10, 'm46 file', 'sandbox_rendered', 'UNKNOWN', false, :role,"
                " CAST(:p AS jsonb), 'BLOCKED', 30, :x, 'x', true)"),
                {"i": uuid.uuid4(), "t": tenant, "b": brand, "s": uuid.uuid4().hex * 2, "role": role, "x": now + timedelta(days=30),
                 "p": json.dumps({"source": "sandbox_rendered", "derived_from": source})})

    def of(run_id: str) -> list[str]:
        return [f"ref:script:production-run:{run_id}"]

    drop_m44_rows(admin_engine)
    try:
        with admin_engine.begin() as c:
            c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:a, 'File one'), (:b, 'File two')"), {"a": A, "b": B})
            c.execute(text("INSERT INTO brands VALUES (:x, :a, 'One'), (:y, :b, 'Two')"), {"x": A1, "y": B1, "a": A, "b": B})
        assert rule() == (1, 1)
        _alembic("downgrade", parent)
        assert rule() == (0, 0)
        clear()
        keep(A, A1, of(film))
        keep(A, A1, of(film), "thumbnail")          # two files of one run: one mark
        keep(B, B1, of(foreign))                    # the mark belongs to the client whose file it is
        keep(A, A1, ["ref:upload:something-else"])  # names no run
        keep(A, A1, f"production-run:{late}")       # not a list: read as nothing, no error
        assert marks() == []                        # without the rule nobody tells the index
        _alembic("upgrade", REV)
        found = sorted([(A, "run", film), (B, "run", foreign)])
        assert rule() == (1, 1) and marks() == found
        clear()
        keep(A, A1, of(late))
        keep(A, A1, of(no_role), None)              # a file without a part in a piece
        assert marks() == [(A, "run", late)]
        clear()
        _alembic("downgrade", parent)
        assert rule() == (0, 0) and marks() == []
        _alembic("upgrade", REV)
        # The one look over the existing files does not ask for the part in a piece, the rule for new files does: one entry more is worked out
        # again, and nothing is counted twice. 0123 has been carried out on real databases and is not changed for this.
        assert rule() == (1, 1) and marks() == sorted([*found, (A, "run", late), (A, "run", no_role)])
    finally:
        clear()
        drop_m44_rows(admin_engine)
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM media_assets WHERE tenant_id IN (:a, :b)"), {"a": A, "b": B})
        bootstrap.migrate(settings)
