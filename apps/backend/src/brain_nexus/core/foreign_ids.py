"""Whose record is this id? Asked only after a request was answered "not found" (Mission 45, O46; sandbox, pre-T00).

The answer to the person is given before anybody looks, and it is the same for an id that does not exist and for one of
another client. The search opens each client's own rows with the application's ordinary database role (no wall between
clients is lowered), reads nothing but the id itself, and only the platform sees the outcome, as a count without the id.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Any

from sqlalchemy import text

MAX_IDS, MAX_BODY = 40, 65536
_CLIENT_FIELDS = frozenset({"tenant_id", "client_id", "client", "tenant"})
_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{2,127}")

# Keys that name one record in the whole database: every unique uuid of a client's table, and every text that is unique on
# its own and is called an id. A text that is unique within one client only (a slug, a key) says nothing about whose it is.
CATALOGUE = """
SELECT DISTINCT c.relname AS t, a.attname AS c, a.atttypid = 'uuid'::regtype AS is_uuid
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'public'
JOIN pg_index i ON i.indrelid = c.oid AND i.indisunique AND i.indpred IS NULL AND i.indexprs IS NULL
JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = ANY (i.indkey::smallint[]) AND a.attname <> 'tenant_id'
JOIN pg_attribute o ON o.attrelid = c.oid AND o.attname = 'tenant_id' AND NOT o.attisdropped
WHERE c.relkind = 'r' AND c.relrowsecurity AND c.relforcerowsecurity
  AND has_column_privilege(current_user, c.oid, a.attnum, 'SELECT')
  AND ((a.atttypid = 'uuid'::regtype AND (i.indnkeyatts = 1 OR (i.indnkeyatts = 2 AND o.attnum = ANY (i.indkey::smallint[]))))
       OR (a.atttypid = 'text'::regtype AND i.indnkeyatts = 1 AND a.attname LIKE '%\\_id'))
ORDER BY 1, 2
"""


def _walk(x: Any, field: str = "", depth: int = 0) -> Iterator[tuple[str, str]]:
    if isinstance(x, str):
        yield field, x
    elif depth < 8 and isinstance(x, dict):
        for k, v in list(x.items())[:200]:
            yield from _walk(v, str(k), depth + 1)
    elif depth < 8 and isinstance(x, list):
        for v in x[:200]:
            yield from _walk(v, field, depth + 1)


def ids_of(*places: Any) -> tuple[list[str], list[str]]:
    """(uuids, other ids) a request names in its address, its question and its content."""
    uuids: dict[str, None] = {}
    words: dict[str, None] = {}
    for place in places:
        for field, v in _walk(place):
            for m in _UUID.findall(v[:4096]):  # also inside a longer id, such as run:<uuid>
                uuids[m.lower()] = None
            if field.endswith("_id") and _WORD.fullmatch(v) and not _UUID.fullmatch(v):
                words[v] = None
    return list(uuids)[:MAX_IDS], list(words)[:MAX_IDS]


def client_in(body: Any) -> str | None:
    return next((v for f, v in _walk(body) if f in _CLIENT_FIELDS and re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,62}", v)), None)


class ForeignIds:
    def __init__(self, db: Any):
        self.db, self._sql = db, None

    def _queries(self, conn: Any) -> dict[bool, str]:
        if self._sql is None:
            got: dict[bool, list[str]] = {True: [], False: []}
            for t, c, is_uuid in conn.execute(text(CATALOGUE)).all():
                got[is_uuid].append(f'SELECT CAST("{c}" AS text) FROM "{t}" WHERE "{c}" = ANY(CAST(:i AS {"uuid" if is_uuid else "text"}[]))')
            self._sql = {k: " UNION ".join(v) for k, v in got.items() if v}
        return self._sql

    def _present(self, tenant: str, uuids: Iterable[str], words: Iterable[str]) -> set[str]:
        with self.db.scoped(tenant) as conn:
            sql = self._queries(conn)
            return {r[0] for is_uuid, ids in ((True, list(uuids)), (False, list(words))) if ids and is_uuid in sql
                    for r in conn.execute(text(sql[is_uuid]), {"i": ids})}

    def owner(self, own: str, others: Iterable[str], uuids: list[str], words: list[str]) -> str | None:
        """The first other client that holds one of these ids; None when they are the person's own or nobody's."""
        if not (uuids or words):
            return None
        mine = self._present(own, uuids, words)
        uuids, words = [x for x in uuids if x not in mine], [x for x in words if x not in mine]
        if not (uuids or words):
            return None
        return next((t for t in others if t != own and self._present(t, uuids, words)), None)
