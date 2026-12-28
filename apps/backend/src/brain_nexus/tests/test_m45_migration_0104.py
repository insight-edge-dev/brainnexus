"""Migration 0104 (TR01-01, throwaway database): the third kind of property, down, up again, and the refusal while there is one."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, T, B, P = "0104_adjacent_property", "tenant-m45-0104", "brand-m45-0104", "page-m45-0104"
KIND = text("UPDATE properties SET kind = :k WHERE property_id = :p")


def test_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, :t) ON CONFLICT DO NOTHING"), {"t": T})
        c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, :b) ON CONFLICT DO NOTHING"), {"b": B, "t": T})
        c.execute(text("INSERT INTO properties (property_id, tenant_id, brand_id, slug, risk_class, kind) VALUES (:p, :t, :b, :p, 'STANDARD', 'adjacent')"
                       " ON CONFLICT DO NOTHING"), {"p": P, "t": T, "b": B})
    try:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("UPDATE properties SET kind = 'generic' WHERE kind = 'adjacent' AND property_id <> :p"), {"p": P})
        with pytest.raises(DBAPIError, match="ADJACENT_PROPERTIES_PRESENT"):
            _alembic("downgrade", REV + "-1")
        with admin_engine.connect() as c:  # nothing was changed, and the wall stands
            assert c.execute(text("SELECT kind FROM properties WHERE property_id = :p"), {"p": P}).scalar() == "adjacent"
            assert c.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'properties'")).scalar()
        drop_m44_rows(admin_engine)
        _alembic("downgrade", REV + "-1")
        with pytest.raises(IntegrityError, match="properties_kind_check"), admin_engine.begin() as c:
            c.execute(KIND, {"k": "adjacent", "p": P})
        _alembic("upgrade", REV)
        with admin_engine.begin() as c:
            c.execute(KIND, {"k": "adjacent", "p": P})
            c.execute(KIND, {"k": "generic", "p": P})
            assert c.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'properties'")).scalar()
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
