"""What the older studio pages and every repeated request need to remember (Mission 45; sandbox, pre-T00).

Studio requests, their files, receipts and workflow rows, and the answers that are replayed for a repeated Idempotency-Key,
lived in the memory of one API process (known issue 20): a restart or a second process forgot them. They are rows now
(``studio_records``, ``api_replays``, migration 0062, forced row security). ``key_lock`` lets one request with a key work at a
time, in this process and in every other one.

An older installation's state file (``BN_SANDBOX_STATE_FILE``) is read at start and taken over, except what belongs to a client whose
data was deleted (Mission 46). Only that deletion changes the file (``forget_client``). An unreadable file stops the start, as before.
"""

from __future__ import annotations

import json
import threading
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from brain_nexus.infra.db import Database

NAMESPACE = 0x424E4B59  # "BNKY": the first key of the two-key advisory lock


def _encode(o: Any) -> Any:
    if isinstance(o, datetime):
        return {"$datetime": o.isoformat()}
    raise TypeError(f"studio record: cannot store {type(o).__name__}")


def _decode(o: Any) -> Any:
    if isinstance(o, dict):
        return datetime.fromisoformat(o["$datetime"]) if len(o) == 1 and "$datetime" in o else {k: _decode(v) for k, v in o.items()}
    return [_decode(v) for v in o] if isinstance(o, list) else o


def forget_client(path: str | None, tenant: str) -> int:
    """Takes everything of one client out of the older state file; returns how many entries that were. Written whole or not at all."""
    from brain_nexus.sandbox.service import SandboxState

    if not path or not Path(path).is_file():
        return 0
    s, n = SandboxState(path), 0
    for kept in (s.requests, s.assets, s.receipts):
        for key in [k for k, r in kept.items() if tenant in (r.get("tenant_id"), r.get("_tenant_id"))]:
            del kept[key]
            n += 1
    for again in [k for k in s.idempotency if k[0] == tenant]:
        del s.idempotency[again]
        n += 1
    n, s.workflows = n + sum(w["tenant_id"] == tenant for w in s.workflows), [w for w in s.workflows if w["tenant_id"] != tenant]
    if n:
        s.save()
    return n


class ApiState:
    def __init__(self, db: Database, old_file: str | None = None) -> None:
        self.db = db
        self._lock = threading.Lock()
        self._threads: dict[tuple[str, str, str], list[Any]] = {}  # key -> [lock, how many hold or wait]
        self._engine: Any = None
        self._old = old_file if old_file and Path(old_file).is_file() else None
        if self._old:  # read now, so that a bad file stops the start; stored on first use, when the database is there
            from brain_nexus.sandbox.service import SandboxState

            self._old = SandboxState(self._old)

    # ---- the older state file ---------------------------------------------------------------------------------------
    def _take_over(self) -> None:
        with self._lock:
            if (old := self._old) is None:
                return
            gone: dict[str, bool] = {}

            def deleted(tenant: str) -> bool:
                if tenant not in gone:
                    from brain_nexus.core.commercial.privacy import deletion_begun

                    with self.db.scoped(tenant) as conn:
                        gone[tenant] = deletion_begun(conn, tenant)
                return gone[tenant]

            for kind, rows in (("request", old.requests), ("asset", old.assets), ("receipt", old.receipts)):
                for key, r in rows.items():
                    if not deleted(of := r.get("tenant_id") or r["_tenant_id"]):
                        self._put(kind, of, r.get("brand_id"), key, r)
            for w in old.workflows:
                if not deleted(w["tenant_id"]):
                    self._put("workflow", w["tenant_id"], w.get("brand_id"), w["id"], w)
            for (tenant, op, key), (sha, status, body) in old.idempotency.items():
                if not deleted(tenant):
                    self._remember(tenant, op, key, sha, status, body)
            self._old = None

    # ---- records ----------------------------------------------------------------------------------------------------
    def _put(self, kind: str, tenant: str, brand: str | None, key: str, record: dict[str, Any]) -> None:
        with self.db.scoped(tenant) as conn:
            conn.execute(text("INSERT INTO studio_records (tenant_id, kind, record_id, brand_id, record) VALUES (:t, :k, :i, :b,"
                              " CAST(:r AS json)) ON CONFLICT DO NOTHING"),
                         {"t": tenant, "k": kind, "i": key, "b": brand, "r": json.dumps(record, default=_encode)})

    def put(self, kind: str, tenant: str, brand: str | None, key: str, record: dict[str, Any]) -> None:
        self._take_over()
        self._put(kind, tenant, brand, key, record)

    def get(self, kind: str, tenant: str, brand: str | None, key: str) -> dict[str, Any] | None:
        self._take_over()
        with self.db.scoped(tenant, brand) as conn:
            row = conn.execute(text("SELECT record FROM studio_records WHERE tenant_id=:t AND kind=:k AND record_id=:i"),
                               {"t": tenant, "k": kind, "i": key}).first()
        return _decode(row[0]) if row else None

    def exists(self, kind: str, tenant: str, key: str) -> bool:
        """Also for a record of another client or brand; says nothing else about it."""
        with self.db.scoped(tenant) as conn:
            return bool(conn.execute(text("SELECT studio_record_exists(:k, :i)"), {"k": kind, "i": key}).scalar_one())

    def all(self, kind: str, tenant: str, brand: str | None) -> list[dict[str, Any]]:
        self._take_over()
        with self.db.scoped(tenant, brand) as conn:
            return [_decode(r[0]) for r in conn.execute(text(
                "SELECT record FROM studio_records WHERE tenant_id=:t AND kind=:k ORDER BY seq"), {"t": tenant, "k": kind})]

    def request_lines(self, tenant: str, brand: str | None, brands: Any, properties: Any, limit: int, offset: int) -> tuple[list[dict[str, Any]], int]:
        """The studio's orders as lines of a list, the newest first: never the drafts, plans and checks, which are most of a record.
        One statement, whatever the number of orders; ``decision`` is what a person decided since."""
        self._take_over()
        where = "r.tenant_id = :t AND r.kind = 'request'" + (" AND r.brand_id = :b" if brand is not None else "")
        if brands is not None:  # a person with chosen access
            where += " AND (r.brand_id = ANY(:bs)" + (" OR r.record ->> 'property_id' = ANY(:ps)" if properties else "") + ")"
        with self.db.scoped(tenant, brand) as conn:
            rows = conn.execute(text(
                f"WITH page AS MATERIALIZED (SELECT r.seq, r.record FROM studio_records r WHERE {where} ORDER BY r.seq DESC LIMIT :n OFFSET :o),"
                f" everything AS (SELECT count(*) AS n FROM studio_records r WHERE {where}),"
                " line AS (SELECT p.seq, x.* FROM page p, json_to_record(p.record) AS x(request_id text, status text, brand_id text, property_id text,"
                " platform text, channel_id text, brief text, format text, created_at text, engine text, approval json))"
                " SELECT l.request_id, l.status, l.brand_id, l.property_id, l.platform, l.channel_id, l.format, l.created_at, l.engine,"
                " left(regexp_replace(split_part(coalesce(l.brief, ''), chr(10), 1), '^Topic: *', ''), 200) AS subject, l.approval ->> 'approval_id' AS approval_id,"
                " a.decision, e.n AS total FROM everything e LEFT JOIN line l ON true"
                " LEFT JOIN approvals a ON a.approval_id = CAST(l.approval ->> 'approval_id' AS uuid) ORDER BY l.seq DESC"),
                {"t": tenant, "b": brand, "bs": sorted(brands or ()), "ps": sorted(properties or ()), "n": limit, "o": offset}).mappings().all()
        return [{k: v for k, v in r.items() if k != "total"} for r in rows if r["request_id"] is not None], int(rows[0]["total"])

    # ---- repeated requests --------------------------------------------------------------------------------------------
    def replay(self, tenant: str, op: str, key: str) -> tuple[str, int, dict[str, Any]] | None:
        self._take_over()
        with self.db.scoped(tenant) as conn:
            row = conn.execute(text("SELECT body_sha256, status, answer FROM api_replays WHERE tenant_id=:t AND operation=:o"
                                    " AND idempotency_key=:k"), {"t": tenant, "o": op, "k": key}).first()
        return (row[0], int(row[1]), row[2]) if row else None

    def _remember(self, tenant: str, op: str, key: str, body_sha256: str, status: int, answer: dict[str, Any]) -> None:
        with self.db.scoped(tenant) as conn:
            conn.execute(text("INSERT INTO api_replays (tenant_id, operation, idempotency_key, body_sha256, status, answer)"
                              " VALUES (:t, :o, :k, :s, :c, CAST(:a AS json)) ON CONFLICT DO NOTHING"),
                         {"t": tenant, "o": op, "k": key, "s": body_sha256, "c": status, "a": json.dumps(answer)})

    def remember(self, tenant: str, op: str, key: str, body_sha256: str, status: int, answer: dict[str, Any]) -> None:
        self._take_over()
        self._remember(tenant, op, key, body_sha256, status, answer)

    # ---- one at a time ------------------------------------------------------------------------------------------------
    @contextmanager
    def key_lock(self, tenant: str, op: str, key: str) -> Iterator[None]:
        """Held by one request in all processes. The database lets go of it when the process dies."""
        k = (tenant, op, key)
        with self._lock:
            mine = self._threads.setdefault(k, [threading.Lock(), 0])
            mine[1] += 1
            if self._engine is None:
                self._engine = create_engine(self.db.engine.url, poolclass=NullPool, isolation_level="AUTOCOMMIT")
        try:
            with mine[0], self._engine.connect() as conn:  # a connection of its own: never one the request itself needs
                n = zlib.crc32("\n".join(k).encode()) - 2**31
                conn.execute(text("SELECT pg_advisory_lock(:ns, :k)"), {"ns": NAMESPACE, "k": n})
                try:
                    yield
                finally:
                    conn.execute(text("SELECT pg_advisory_unlock(:ns, :k)"), {"ns": NAMESPACE, "k": n})
        finally:
            with self._lock:
                mine[1] -= 1
                if mine[1] == 0:
                    self._threads.pop(k, None)


__all__ = ["ApiState"]
