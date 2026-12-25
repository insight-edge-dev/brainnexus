"""What kind of output a stored file is (Mission 44, beyond RC4; sandbox, pre-T00). Read-only.

``real_ai``           a real provider made the file, or a file it was made from
``development_test``  the same, made for an internal test client: never cleared for publication, whatever is decided later
``own_file``          a person of the client uploaded it
``sandbox``           made by this system alone (own artwork, placeholder voice, plain layouts): not AI-generated media

The answer follows the recorded source of the file and of every file it was made from. A file without a record in the
library has no class (``None``, "not reported").
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from sqlalchemy import text

CLASSES = ("real_ai", "development_test", "own_file", "sandbox")
TEST_LABEL = "development test, not approved for publication"
_SQL = """
WITH RECURSIVE up AS (
  SELECT a.sha256 AS root, a.sha256, a.source, a.synthetic, a.provenance, 0 AS n FROM media_assets a
   WHERE a.tenant_id = :t AND a.brand_id = :b AND a.sha256 = ANY(:s)
  UNION
  SELECT up.root, p.sha256, p.source, p.synthetic, p.provenance, up.n + 1 FROM up
    CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(up.provenance->'derived_from') = 'array'
                                                      THEN up.provenance->'derived_from' ELSE '[]'::jsonb END) d(ref)
    JOIN media_assets p ON p.tenant_id = :t AND p.brand_id = :b AND p.sha256 = d.ref
   WHERE up.n < 8
)
SELECT root, bool_or(source = 'provider_generated' AND NOT synthetic) AS made_by_ai,
       bool_or(n = 0 AND source IN ('manual_upload', 'third_party') AND NOT synthetic) AS own
  FROM up GROUP BY root
"""


def is_test_client(conn: Any, tenant: str) -> bool:
    """Is this client marked in the database as an internal test client? Installations without that table have none."""
    if conn.execute(text("SELECT to_regclass('internal_test_clients')")).scalar() is None:
        return False
    return conn.execute(text("SELECT 1 FROM internal_test_clients WHERE tenant_id = :t"), {"t": tenant}).first() is not None


def classes(conn: Any, tenant: str, brand: str, shas: Iterable[str]) -> dict[str, str]:
    """``{sha256: class}`` for the files the library knows. ``conn`` is already in the scope of the tenant."""
    want = sorted({s for s in shas if s})
    if not want:
        return {}
    rows = conn.execute(text(_SQL), {"t": tenant, "b": brand, "s": want}).all()
    ai = "development_test" if any(r[1] for r in rows) and is_test_client(conn, tenant) else "real_ai"
    return {r[0]: ai if r[1] else "own_file" if r[2] else "sandbox" for r in rows}


def overall(found: Iterable[str | None]) -> str | None:
    """One class for several files: the strictest label that is true of any of them."""
    have = set(found) - {None}
    return next((c for c in ("development_test", "real_ai", "sandbox", "own_file") if c in have), None)


__all__ = ["CLASSES", "TEST_LABEL", "classes", "is_test_client", "overall"]
