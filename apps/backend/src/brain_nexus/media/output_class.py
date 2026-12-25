"""Is a client an internal test client? (Mission 44, beyond RC4; sandbox, pre-T00). Read-only.

What a file is and whether it may be published is decided in ``media.media_status``; everything a real provider makes for
an internal test client is a development test and never cleared for publication.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text


def is_test_client(conn: Any, tenant: str) -> bool:
    """Is this client marked in the database as an internal test client? Installations without that table have none."""
    if conn.execute(text("SELECT to_regclass('internal_test_clients')")).scalar() is None:
        return False
    return conn.execute(text("SELECT 1 FROM internal_test_clients WHERE tenant_id = :t"), {"t": tenant}).first() is not None


__all__ = ["is_test_client"]
