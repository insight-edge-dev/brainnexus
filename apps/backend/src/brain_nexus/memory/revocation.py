"""Revocation tombstones that survive restore / replay / re-ingestion, and derived-artefact holds (M38 lane I).

QA501-Q07-03 (restore/replay never resurrects revoked trust), QA501-Q02-04 (revocation recalls dependants),
QA501-Q07-06 (scoped, versioned, propagates; no cross-tenant leak), T088. Sandbox, pre-T00; design and limits in
``docs/sandbox/M38_EGRESS_AND_REVOCATION.md``.

Three layers, each deterministic (no LLM decides anything here):

1. **Tombstone rows** (migration 0030, FORCE RLS tenant + brand, append-only). Every revocation path writes one in the
   same transaction as its own effect: memory chunk revocation (``MemoryIntelligence.revoke``), brand-memory retraction
   (``BrandMemory.retract_knowledge``), W26 approval revocation (``PolicyStore.apply``) and presenter consent revocation
   (``revoke_presenter_consent``). A tombstone names the subject id *and* its content hash, so retrieval excludes a
   row that was re-inserted (restore, replay) or re-ingested with the same content hash, even if the subject's own
   revocation row is missing. ``generation`` versions repeated revocations of one subject.
2. **Ledger** (``TombstoneLedger``): an HMAC-chained JSONL journal kept OUTSIDE the database backup set. It holds ids,
   hashes and digests only (never content or free-text reasons). After a restore, ``reconcile_after_restore`` verifies
   the chain (fail closed on any break) and re-applies every tombstone and reinstatement the restored database lacks,
   re-creates the subject's own revocation effect (``memory_revocations`` row; ``approvals.decision='REVOKED'``) and
   re-runs the derived-artefact sweep.
3. **Derived-artefact holds**: ``sweep`` finds artefacts built from a tombstoned subject by scanning their recorded
   provenance (ids and hashes in run records, contexts, packages, stage outputs, handoffs, media provenance) and records
   an append-only hold. ``approval_block`` is the check the approval-decision path and the publish gate call.

A tombstone stays active until an *independent named human* (``brand_editor``, not the revoker) reinstates it
(``reinstate``). Approval tombstones are never reinstated: a revoked approval needs a fresh approval of new content.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.config.settings import Settings
from brain_nexus.core import audit
from brain_nexus.core.authz import AuthError, Principal, authorize_brand, require_role
from brain_nexus.core.contracts import ErrorCode, EventStatus, format_utc
from brain_nexus.core.separation import is_same_person
from brain_nexus.infra.db import Database

# Mission 45: an entry of the client or shared level, a brand's access to the client level (both: memory/withdrawals.py), and
# a claim somebody doubts (memory/claims.py; the subject is its chunk, which is left out until another person upholds it)
KNOWLEDGE_KINDS = frozenset({"knowledge_item", "knowledge_grant"})
KINDS = frozenset({"memory_chunk", "memory_item", "approval", "presenter_consent", "claim_challenge"}) | KNOWLEDGE_KINDS
REINSTATABLE = KINDS - {"approval"}
# Mission 45: a withdrawn record of the studio (``studio_rights``), subject ``right:<id>`` of the kind presenter_consent. It is
# about that one record: a new right is a new record with its own decision, so this tombstone is never lifted.
RIGHT = "right:"
ARTIFACT_KINDS = frozenset({"brain_execution", "context_handoff", "approval", "media_asset", "memory_embedding"})
EDITOR_ROLE = "brand_editor"
LEDGER_ENV = "BN_TOMBSTONE_LEDGER_PATH"
LEDGER_GENESIS = "0" * 64
LEDGER_VERSION = "m38.tombstone_ledger.v1"
SWEEP_PAGE = 500
RECORDING_WORKFLOW = "W26"  # policy/rights-change runs list the subjects they revoke: records, never derivatives

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_ACTIVE = "NOT EXISTS (SELECT 1 FROM revocation_reinstatements r WHERE r.tombstone_id = t.tombstone_id)"


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def chunk_not_tombstoned(alias: str = "c") -> str:
    """SQL predicate: the ``memory_chunks`` row ``alias`` is not covered by an active chunk tombstone (by id, or by the
    normalized content hash: a restored or re-ingested copy of revoked content stays excluded)."""
    return (f"NOT EXISTS (SELECT 1 FROM revocation_tombstones t WHERE t.brand_id = {alias}.brand_id"
            f" AND ((t.subject_kind = 'memory_chunk' AND (t.subject_id = {alias}.chunk_id::text"
            f" OR t.content_sha256 = {alias}.normalized_sha256)) OR (t.subject_kind = 'claim_challenge'"
            f" AND t.subject_id = {alias}.chunk_id::text)) AND {_ACTIVE})")


def item_not_tombstoned(alias: str = "m") -> str:
    """SQL predicate for ``memory_items`` (brand memory knowledge): no active item tombstone by id or content hash."""
    return (f"NOT EXISTS (SELECT 1 FROM revocation_tombstones t WHERE t.brand_id = {alias}.brand_id"
            f" AND t.subject_kind = 'memory_item' AND (t.subject_id = {alias}.item_id::text"
            f" OR t.content_sha256 = {alias}.content_sha256) AND {_ACTIVE})")


class TombstoneRefused(ValueError):
    """Content or subject is covered by an active tombstone (re-ingestion / re-approval refused)."""

    def __init__(self, message: str, tombstone_id: str):
        super().__init__(message)
        self.code, self.tombstone_id = "TOMBSTONED", tombstone_id


class LedgerError(RuntimeError):
    """The tombstone ledger is unreadable, tampered with or signed with an unknown key: reconcile refuses."""


# ---- tombstone rows ---------------------------------------------------------------------------------------------------
_COLS = ("tombstone_id, tenant_id, brand_id, subject_kind, subject_id, content_sha256, generation, source_event,"
         " reason_sha256, actor_id, revoked_by_ref, restored_from_ledger, created_at")


def _row_entry(r: Any) -> dict[str, Any]:
    d = dict(r)
    return {"type": "tombstone", "tombstone_id": str(d["tombstone_id"]), "tenant_id": d["tenant_id"],
            "brand_id": d["brand_id"], "subject_kind": d["subject_kind"], "subject_id": d["subject_id"],
            "content_sha256": d["content_sha256"], "generation": int(d["generation"]),
            "source_event": d["source_event"], "reason_sha256": d["reason_sha256"], "actor_id": d["actor_id"],
            "revoked_by_ref": d.get("revoked_by_ref"), "created_at": format_utc(d["created_at"]) if isinstance(d["created_at"], datetime) else d["created_at"]}


def record(conn: Connection, *, tenant_id: str, brand_id: str | None, kind: str, subject_id: str,
           content_sha256: str | None, source_event: str, reason: str, actor_id: str,
           revoked_by_ref: str | None = None) -> dict[str, Any]:
    """Write one tombstone inside the caller's (already tenant + brand scoped) transaction. Returns its ledger entry.
    ``revoked_by_ref`` (``<artifact_kind>:<id>``) names the artefact that performed the revocation; the sweep never
    holds it (it records the revocation, it is not built from the revoked subject)."""
    if kind not in KINDS:
        raise ValueError(f"subject_kind must be one of {sorted(KINDS)}")
    if not brand_id:
        raise ValueError("a tombstone is brand-scoped: brand_id is required")
    if content_sha256 is not None and not _HEX64.match(content_sha256):
        raise ValueError("content_sha256 must be a lowercase hex SHA-256")
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('tombstone:' || :t || ':' || :b || ':' || :s))"),
                 {"t": tenant_id, "b": brand_id, "s": subject_id})
    gen = conn.execute(text(
        "SELECT coalesce(max(generation), 0) + 1 FROM revocation_tombstones WHERE tenant_id=:t AND brand_id=:b"
        " AND subject_kind=:k AND subject_id=:s"), {"t": tenant_id, "b": brand_id, "k": kind, "s": subject_id}
    ).scalar_one()
    row = conn.execute(text(
        f"INSERT INTO revocation_tombstones ({_COLS}) VALUES (:i, :t, :b, :k, :s, :h, :g, :e, :r, :a, :rb, false,"
        f" clock_timestamp()) RETURNING {_COLS}"),
        {"i": uuid.uuid4(), "t": tenant_id, "b": brand_id, "k": kind, "s": subject_id, "h": content_sha256,
         "g": gen, "e": source_event[:80], "r": _sha(reason or ""), "a": actor_id,
         "rb": revoked_by_ref[:200] if revoked_by_ref else None}).mappings().one()
    return _row_entry(row)


def active(conn: Connection, brand_id: str, *, kind: str | None = None, subject_id: str | None = None,
           content_sha256: str | None = None) -> list[dict[str, Any]]:
    """Active (not reinstated) tombstones of this brand, optionally filtered by kind and subject id OR hash."""
    where, params = ["t.brand_id = :b", _ACTIVE], {"b": brand_id}
    if kind is not None:
        where.append("t.subject_kind = :k")
        params["k"] = kind
    match = []
    if subject_id is not None:
        match.append("t.subject_id = :s")
        params["s"] = subject_id
    if content_sha256 is not None:
        match.append("t.content_sha256 = :h")
        params["h"] = content_sha256
    if match:
        where.append("(" + " OR ".join(match) + ")")
    rows = conn.execute(text(f"SELECT {', '.join('t.' + c.strip() for c in _COLS.split(','))}"
                             f" FROM revocation_tombstones t WHERE {' AND '.join(where)}"
                             " ORDER BY t.created_at, t.tombstone_id"), params).mappings().all()
    return [_row_entry(r) for r in rows]


def approval_block(conn: Connection, brand_id: str | None, approval_id: Any) -> str | None:
    """Deterministic check for an approval decision or a publish: ``APPROVAL_REVOKED`` when an approval tombstone exists
    (also after a restore rolled the row back to GO/PENDING), ``DERIVED_FROM_REVOKED`` when the approval, or the
    execution it approves, is held because it was built from a revoked source. None = not blocked."""
    if not brand_id or approval_id is None:
        return None
    aid = str(approval_id)
    if active(conn, brand_id, kind="approval", subject_id=aid):
        return "APPROVAL_REVOKED"
    held = conn.execute(text(
        "SELECT 1 FROM derived_artifact_holds h JOIN revocation_tombstones t ON t.tombstone_id = h.tombstone_id"
        f" WHERE h.brand_id = :b AND {_ACTIVE} AND ((h.artifact_kind = 'approval' AND h.artifact_id = :a)"
        " OR (h.artifact_kind = 'brain_execution' AND h.artifact_id IN"
        "     (SELECT e.execution_id::text FROM brain_executions e WHERE e.approval_id::text = :a)))"
        " LIMIT 1"), {"b": brand_id, "a": aid}).first()
    return "DERIVED_FROM_REVOKED" if held else None


def approval_block_db(db: Database, tenant_id: str, brand_id: str | None, approval_id: Any) -> str | None:
    """``approval_block`` in its own transaction scoped to the approval's tenant + brand (the RLS claim must name the
    approval's brand, or the tombstone rows would be invisible)."""
    if not brand_id:
        return None
    with db.scoped(tenant_id, brand_id) as conn:
        return approval_block(conn, brand_id, approval_id)


def holds(conn: Connection, brand_id: str, *, artifact_kind: str | None = None,
          artifact_id: str | None = None) -> list[dict[str, Any]]:
    """Active holds (their tombstone is not reinstated)."""
    where, params = ["h.brand_id = :b", _ACTIVE], {"b": brand_id}
    if artifact_kind is not None:
        where.append("h.artifact_kind = :k")
        params["k"] = artifact_kind
    if artifact_id is not None:
        where.append("h.artifact_id = :a")
        params["a"] = artifact_id
    rows = conn.execute(text(
        "SELECT h.hold_id, h.artifact_kind, h.artifact_id, h.tombstone_id, h.matched_ref, h.via, h.created_at,"
        " t.subject_kind FROM derived_artifact_holds h JOIN revocation_tombstones t ON t.tombstone_id = h.tombstone_id"
        f" WHERE {' AND '.join(where)} ORDER BY h.created_at, h.hold_id"), params).mappings().all()
    return [{**dict(r), "hold_id": str(r["hold_id"]), "tombstone_id": str(r["tombstone_id"]),
             "created_at": format_utc(r["created_at"])} for r in rows]


def assert_reusable(conn: Connection, brand_id: str, artifact_kind: str, artifact_id: str) -> None:
    """Raise ``TombstoneRefused`` if the artefact is held (call before reusing a package/context in a new run)."""
    h = holds(conn, brand_id, artifact_kind=artifact_kind, artifact_id=artifact_id)
    if h:
        raise TombstoneRefused(f"{artifact_kind} {artifact_id} is held: derived from a revoked source",
                               h[0]["tombstone_id"])


# ---- derived-from sweep -----------------------------------------------------------------------------------------------
_UUIDISH = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_HEXISH = re.compile(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")
_TOKEN = re.compile(r"[A-Za-z0-9_.:-]+")
MAX_LEAVES = 50_000


def references(obj: Any) -> set[str]:
    """Every id-like reference recorded in a JSON value (deterministic): whole string leaves, embedded UUIDs
    (``mem:<uuid>``, ``brain:<uuid>:...``, ``memory_chunk:<uuid>#sha256=...``), embedded 64-hex hashes and
    ``:``/``#``-separated tokens. Keys are not references. Bounded to ``MAX_LEAVES`` leaves."""
    out: set[str] = set()
    stack, seen = [obj], 0
    while stack and seen < MAX_LEAVES:
        o = stack.pop()
        seen += 1
        if isinstance(o, dict):
            stack.extend(o.values())
        elif isinstance(o, (list, tuple)):
            stack.extend(o)
        elif isinstance(o, str):
            if len(o) <= 200:
                out.add(o)
            out.update(m.lower() for m in _UUIDISH.findall(o))
            out.update(_HEXISH.findall(o))
            if len(o) <= 2000:
                for tok in _TOKEN.findall(o):
                    out.update(p for p in re.split(r"[:#=]", tok) if p)
        elif isinstance(o, uuid.UUID):
            out.add(str(o))
    return out


def _keys(t: dict[str, Any]) -> set[str]:
    """What a derived artefact must reference to depend on tombstone ``t``. Approval tombstones match on the approval
    id only (the asset is not revoked; its approval is)."""
    keys = {t["subject_id"]}
    if t["subject_kind"] in ("memory_chunk", "memory_item") and t.get("content_sha256"):
        keys.add(t["content_sha256"])
    return keys


_SOURCES: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("brain_execution", "brain_executions", "execution_id",
     ("objective", "normalized", "context", "plan", "steps", "result", "failure")),
    ("context_handoff", "context_handoffs", "task_id", ("passport", "record", "receipt", "feedback")),
    ("media_asset", "media_assets", "asset_id", ("provenance",)),
)


def _insert_hold(conn: Connection, tenant_id: str, brand_id: str, kind: str, artifact_id: str, tombstone_id: str,
                 ref: str, via: str) -> bool:
    return conn.execute(text(
        "INSERT INTO derived_artifact_holds (hold_id, tenant_id, brand_id, artifact_kind, artifact_id, tombstone_id,"
        " matched_ref, via) VALUES (:h, :t, :b, :k, :a, :ts, :r, :v)"
        " ON CONFLICT (artifact_kind, artifact_id, tombstone_id) DO NOTHING RETURNING hold_id"),
        {"h": uuid.uuid4(), "t": tenant_id, "b": brand_id, "k": kind, "a": artifact_id, "ts": uuid.UUID(tombstone_id),
         "r": ref[:200], "v": via}).first() is not None


_USED = {  # Mission 45: a run used a client or shared entry when a step was given it or cited it
    "knowledge_item": "k.item_id = :s AND k.level IN ('client', 'shared')",
    "knowledge_grant": (
        "k.level = 'client' AND EXISTS (SELECT 1 FROM brand_knowledge_grants g WHERE g.grant_id::text = :s AND g.brand_id = :b"
        " AND (g.node_id IS NULL OR g.node_id = ANY (taxonomy_lineage(k.node_id))))"
        " AND NOT EXISTS (SELECT 1 FROM brand_knowledge_grants o WHERE o.brand_id = :b AND o.status = 'active'"
        " AND (o.node_id IS NULL OR o.node_id = ANY (taxonomy_lineage(k.node_id))))")}


def _hold_users(conn: Connection, tenant_id: str, brand_id: str, t: dict[str, Any]) -> list[dict[str, Any]]:
    """Hold the runs that used a withdrawn entry, and the runs these are a part of (their approval is the one that counts)."""
    new: list[dict[str, Any]] = []
    found = [(str(e), ref, "direct") for e, ref in conn.execute(text(
        f"SELECT k.execution_id, min(k.item_ref) FROM knowledge_references k WHERE k.brand_id = :b AND k.usage IN"
        f" ('provided', 'cited') AND {_USED[t['subject_kind']]} GROUP BY k.execution_id ORDER BY k.execution_id"),
        {"b": brand_id, "s": t["subject_id"]}).all()]
    seen = {e for e, _, _ in found}
    while found:
        eid, ref, via = found.pop(0)
        if _insert_hold(conn, tenant_id, brand_id, "brain_execution", eid, t["tombstone_id"], ref, via):
            new.append({"artifact_kind": "brain_execution", "artifact_id": eid, "tombstone_id": t["tombstone_id"],
                        "matched_ref": ref, "via": via})
        for (up,) in conn.execute(text(
                "SELECT execution_id FROM brain_executions WHERE brand_id = :b AND spec_workflow_id IS DISTINCT FROM :w AND"
                " (coalesce(steps::text, '') || coalesce(result::text, '')) LIKE :pat ORDER BY execution_id"),
                {"b": brand_id, "w": RECORDING_WORKFLOW, "pat": f"%{eid}%"}).all():
            if str(up) not in seen:
                seen.add(str(up))
                found.append((str(up), eid, "propagated"))
    return new


def withdrawn_items(conn: Connection, brand_id: str) -> set[str]:
    """Ids of client and shared entries, and of accesses to the client level, that this brand must not use, whatever their own
    row says (a restored backup)."""
    return {str(r[0]) for r in conn.execute(text(
        f"SELECT t.subject_id FROM revocation_tombstones t WHERE t.brand_id = :b AND t.subject_kind = ANY(:k) AND {_ACTIVE}"),
        {"b": brand_id, "k": sorted(KNOWLEDGE_KINDS)})}


def sweep_conn(conn: Connection, tenant_id: str, brand_id: str,
               tombstones: Iterable[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Hold every artefact of this brand derived from the given (default: all active) tombstones. Idempotent: returns
    only holds that are new. Runs in the caller's tenant + brand scoped transaction."""
    ts = list(tombstones) if tombstones is not None else active(conn, brand_id)
    new: list[dict[str, Any]] = []
    for t in ts:
        if t["subject_kind"] in KNOWLEDGE_KINDS:
            new += _hold_users(conn, tenant_id, brand_id, t)
            continue
        keys = _keys(t)
        if t["subject_kind"] == "presenter_consent" and t["subject_id"].startswith(RIGHT):
            from brain_nexus.media.studio_library import without_right

            keys = without_right(conn, tenant_id, brand_id, t["subject_id"][len(RIGHT):])
            if not keys:
                continue
        by_kind, _, by_id = (t.get("revoked_by_ref") or "").partition(":")
        pats = [f"%{k}%" for k in keys]
        for kind, table, id_col, cols in _SOURCES:
            blob = " || ' ' || ".join(f"coalesce({c}::text, '')" for c in cols)
            extra = " OR approval_id::text = :sid" if table == "context_handoffs" else ""
            last = None
            while True:
                extra_cols = ", spec_workflow_id" if table == "brain_executions" else ""
                page = conn.execute(text(
                    f"SELECT {id_col} AS id, {', '.join(cols)}{extra_cols} FROM {table} WHERE brand_id = :b"
                    f" AND (({blob}) LIKE ANY(:pats){extra})"
                    + (f" AND {id_col}::text > :last" if last else "")
                    + f" ORDER BY {id_col}::text LIMIT {SWEEP_PAGE}"),
                    {"b": brand_id, "pats": pats, "sid": t["subject_id"], "last": last}).mappings().all()
                for r in page:
                    if (kind == by_kind and str(r["id"]) == by_id) or (
                            kind == "brain_execution" and r.get("spec_workflow_id") == RECORDING_WORKFLOW):
                        continue  # the revoking run records the revocation; it is not built from the subject
                    refs = references([r[c] for c in cols])
                    hit = sorted(keys & refs)
                    if table == "context_handoffs" and not hit and t["subject_kind"] == "approval":
                        hit = [t["subject_id"]]  # matched on the approval_id column itself
                    if hit and _insert_hold(conn, tenant_id, brand_id, kind, str(r["id"]), t["tombstone_id"],
                                            hit[0], "direct"):
                        new.append({"artifact_kind": kind, "artifact_id": str(r["id"]),
                                    "tombstone_id": t["tombstone_id"], "matched_ref": hit[0], "via": "direct"})
                if len(page) < SWEEP_PAGE:
                    break
                last = str(page[-1]["id"])
        if t["subject_kind"] == "memory_chunk":  # embeddings of the revoked chunk and of same-hash copies
            for (eid,) in conn.execute(text(
                    "SELECT e.embedding_id FROM memory_embeddings e JOIN memory_chunks c ON c.chunk_id = e.chunk_id"
                    " WHERE c.brand_id = :b AND (c.chunk_id::text = :s OR c.normalized_sha256 = :h)"
                    " ORDER BY e.embedding_id"), {"b": brand_id, "s": t["subject_id"],
                                                  "h": t.get("content_sha256") or ""}).all():
                if _insert_hold(conn, tenant_id, brand_id, "memory_embedding", str(eid), t["tombstone_id"],
                                t["subject_id"], "direct"):
                    new.append({"artifact_kind": "memory_embedding", "artifact_id": str(eid),
                                "tombstone_id": t["tombstone_id"], "matched_ref": t["subject_id"], "via": "direct"})
    # Propagation: an approval of a held execution, and a handoff of a held execution, are held too.
    for h in holds(conn, brand_id, artifact_kind="brain_execution"):
        for (aid,) in conn.execute(text(
                "SELECT approval_id FROM brain_executions WHERE execution_id::text = :e AND approval_id IS NOT NULL"
                " UNION SELECT approval_id FROM approvals WHERE brand_id = :b AND subject_ref LIKE :pat"),
                {"e": h["artifact_id"], "b": brand_id, "pat": f"brain:{h['artifact_id']}%"}).all():
            if _insert_hold(conn, tenant_id, brand_id, "approval", str(aid), h["tombstone_id"], h["artifact_id"],
                            "propagated"):
                new.append({"artifact_kind": "approval", "artifact_id": str(aid), "tombstone_id": h["tombstone_id"],
                            "matched_ref": h["artifact_id"], "via": "propagated"})
        for (tid,) in conn.execute(text("SELECT task_id FROM context_handoffs WHERE execution_id::text = :e"),
                                   {"e": h["artifact_id"]}).all():
            if _insert_hold(conn, tenant_id, brand_id, "context_handoff", str(tid), h["tombstone_id"],
                            h["artifact_id"], "propagated"):
                new.append({"artifact_kind": "context_handoff", "artifact_id": str(tid),
                            "tombstone_id": h["tombstone_id"], "matched_ref": h["artifact_id"], "via": "propagated"})
    return new


def sweep(db: Database, tenant_id: str, brand_id: str,
          tombstones: Iterable[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    with db.scoped(tenant_id, brand_id) as conn:
        return sweep_conn(conn, tenant_id, brand_id, tombstones)


# ---- ledger (outside the database backup set) -------------------------------------------------------------------------
def _canon(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


@dataclass
class TombstoneLedger:
    """Append-only, HMAC-chained JSONL journal of tombstones and reinstatements. Lives outside the database and its
    backups (separate path / volume / retention), so a database restore cannot roll it back. Single writer per file
    (the sandbox has one backend process; a shared deployment needs one ledger writer or a per-writer file: see doc)."""

    path: Path
    key: bytes = field(repr=False)
    key_id: str

    def __post_init__(self) -> None:
        self.path = Path(self.path)
        if not self.key:
            raise LedgerError("tombstone ledger needs an HMAC key")

    @classmethod
    def from_settings(cls, settings: Settings, env: dict[str, str] | None = None) -> TombstoneLedger | None:
        """The configured ledger (``BN_TOMBSTONE_LEDGER_PATH``), or None when not configured (DB tombstones only)."""
        p = (env if env is not None else os.environ).get(LEDGER_ENV, "").strip()
        if not p or not settings.audit_hmac_key:
            return None
        return cls(Path(p), settings.audit_hmac_key, settings.audit_key_id)

    def _mac(self, seq: int, prev: str, entry: dict[str, Any], key_id: str) -> str:
        return hmac.new(self.key, _canon({"v": LEDGER_VERSION, "seq": seq, "prev": prev, "entry": entry,
                                          "key_id": key_id}), hashlib.sha256).hexdigest()

    def records(self) -> list[dict[str, Any]]:
        """All records, chain-verified. Raises ``LedgerError`` on any gap, reorder, edit or unknown key."""
        if not self.path.exists():
            return []
        return self.verify_lines(self.path.read_text(encoding="utf-8").splitlines())

    def verify_lines(self, lines: Iterable[str], *, first_seq: int = 1, prev: str = LEDGER_GENESIS,
                     where: str = "line") -> list[dict[str, Any]]:
        """Chain-verify serialized records (this file, or an off-host copy: ``memory/revocation_offhost.py``).
        ``first_seq``/``prev`` continue a chain from an already verified prefix."""
        out: list[dict[str, Any]] = []
        for n, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                seq, entry, key_id, mac = rec["seq"], rec["entry"], rec["key_id"], rec["mac"]
            except (ValueError, KeyError, TypeError) as e:
                raise LedgerError(f"ledger {where} {n} is malformed") from e
            if seq != first_seq + len(out) or rec.get("prev") != prev:
                raise LedgerError(f"ledger chain broken at {where} {n}")
            if key_id != self.key_id or not hmac.compare_digest(self._mac(seq, prev, entry, key_id), mac):
                raise LedgerError(f"ledger signature invalid at {where} {n}")
            out.append(rec)
            prev = mac
        return out

    def entries(self) -> list[dict[str, Any]]:
        return [r["entry"] for r in self.records()]

    def append(self, entries: Iterable[dict[str, Any]]) -> int:
        recs = self.records()
        seq, prev = len(recs), (recs[-1]["mac"] if recs else LEDGER_GENESIS)
        have = {(e["type"], e.get("tombstone_id"), e.get("reinstatement_id")) for e in (r["entry"] for r in recs)}
        lines = []
        for e in entries:
            if (e["type"], e.get("tombstone_id"), e.get("reinstatement_id")) in have:
                continue  # idempotent: replaying an append never duplicates an entry
            seq += 1
            mac = self._mac(seq, prev, e, self.key_id)
            lines.append(json.dumps({"v": LEDGER_VERSION, "seq": seq, "prev": prev, "entry": e,
                                     "key_id": self.key_id, "mac": mac}, sort_keys=True))
            have.add((e["type"], e.get("tombstone_id"), e.get("reinstatement_id")))
            prev = mac
        if lines:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
                f.flush()
                os.fsync(f.fileno())
        return len(lines)


def publish(ledger: TombstoneLedger | None, entries: Iterable[dict[str, Any]]) -> int:
    """Post-commit journal write. A crash between commit and this call is closed by ``sync_ledger``.
    Mission 39 lane I: when an off-host copy is configured (``BN_TOMBSTONE_OFFHOST_BACKEND``), the new records are
    exported right away (best effort; ``memory/revocation_offhost.py``)."""
    if ledger is None:
        return 0
    n = ledger.append(list(entries))
    if n and (os.environ.get("BN_TOMBSTONE_OFFHOST_BACKEND") or "").strip().lower() not in ("", "off", "none", "0"):
        from brain_nexus.memory.revocation_offhost import export_on_write

        export_on_write(ledger)
    return n


def _reinstatement_entry(r: Any) -> dict[str, Any]:
    return {"type": "reinstatement", "reinstatement_id": str(r["reinstatement_id"]),
            "tombstone_id": str(r["tombstone_id"]), "tenant_id": r["tenant_id"], "brand_id": r["brand_id"],
            "reviewer_id": r["reviewer_id"], "note_sha256": r["note_sha256"],
            "created_at": format_utc(r["created_at"])}


def sync_ledger(db: Database, ledger: TombstoneLedger, tenant_id: str, brand_id: str) -> int:
    """Copy every DB tombstone/reinstatement of a brand that the ledger lacks (run before each backup)."""
    with db.scoped(tenant_id, brand_id) as conn:
        ts = [_row_entry(r) for r in conn.execute(text(
            f"SELECT {_COLS} FROM revocation_tombstones WHERE brand_id=:b ORDER BY created_at, tombstone_id"),
            {"b": brand_id}).mappings()]
        rs = [_reinstatement_entry(r) for r in conn.execute(text(
            "SELECT reinstatement_id, tombstone_id, tenant_id, brand_id, reviewer_id, note_sha256, created_at"
            " FROM revocation_reinstatements WHERE brand_id=:b ORDER BY created_at, reinstatement_id"),
            {"b": brand_id}).mappings()]
    return ledger.append([*ts, *rs])


# ---- restore reconciliation -------------------------------------------------------------------------------------------
@dataclass
class ReconcileReport:
    tombstones_reapplied: int = 0
    reinstatements_reapplied: int = 0
    chunk_revocations_reapplied: int = 0
    approvals_rerevoked: int = 0
    rights_rerevoked: int = 0
    holds_created: int = 0
    skipped: list[dict[str, Any]] = field(default_factory=list)
    scopes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def _audit(conn: Connection, settings: Settings, tenant_id: str, brand_id: str, actor_id: str, event_type: str,
           ref: str, detail: dict[str, Any], status: EventStatus = EventStatus.accepted) -> None:
    env = audit.audit_envelope(tenant_id=tenant_id, brand_id=brand_id, property_id=None, actor_id=actor_id,
                               event_type=event_type, task_id="n/a", correlation_id=ref,
                               idempotency_key=f"{event_type}:{ref}", payload_ref=f"revocation:{ref}", status=status)
    audit.append(conn, settings.audit_hmac_key, settings.audit_key_id, env, detail)


def _reapply_effect(conn: Connection, e: dict[str, Any], rep: ReconcileReport) -> None:
    """Re-create the subject's own revocation effect if the restored row lacks it."""
    if e["subject_kind"] == "memory_chunk" and _is_uuid(e["subject_id"]):
        n = conn.execute(text(
            "INSERT INTO memory_revocations (revocation_id, tenant_id, brand_id, chunk_id, reason, actor_id)"
            " SELECT :r, :t, :b, c.chunk_id, 'tombstone re-applied after restore', :a FROM memory_chunks c"
            " WHERE c.chunk_id = CAST(:s AS uuid) AND c.brand_id = :b ON CONFLICT (chunk_id) DO NOTHING"
            " RETURNING revocation_id"),
            {"r": uuid.uuid4(), "t": e["tenant_id"], "b": e["brand_id"], "s": e["subject_id"],
             "a": e["actor_id"]}).first()
        rep.chunk_revocations_reapplied += 1 if n else 0
    elif e["subject_kind"] == "approval" and _is_uuid(e["subject_id"]):
        n = conn.execute(text(
            "UPDATE approvals SET decision='REVOKED', revoked_by=:a, revoked_reason='tombstone re-applied after"
            " restore', revoked_at=now() WHERE approval_id = CAST(:s AS uuid) AND decision <> 'REVOKED'"
            " RETURNING approval_id"), {"a": e["actor_id"], "s": e["subject_id"]}).first()
        rep.approvals_rerevoked += 1 if n else 0
    elif e["subject_kind"] == "presenter_consent" and e["subject_id"].startswith(RIGHT) and _is_uuid(e["subject_id"][len(RIGHT):]):
        n = conn.execute(text(
            "UPDATE studio_rights SET status='REVOKED', decided_by=:a, decided_at=clock_timestamp(),"
            " decision_note='withdrawn before the restore' WHERE right_id = CAST(:s AS uuid) AND tenant_id = :t AND status='APPROVED'"
            " RETURNING right_id"), {"a": e["actor_id"], "s": e["subject_id"][len(RIGHT):], "t": e["tenant_id"]}).first()
        rep.rights_rerevoked += 1 if n else 0


def _is_uuid(s: str) -> bool:
    try:
        uuid.UUID(str(s))
        return True
    except ValueError:
        return False


def reconcile_after_restore(db: Database, settings: Settings, ledger: TombstoneLedger, *,
                            actor_id: str = "system:restore-reconcile") -> ReconcileReport:
    """Run after every restore (before the app serves traffic). Verifies the ledger (``LedgerError`` = refuse to
    serve), re-applies missing tombstones / reinstatements with their original ids, re-creates the subjects'
    revocation effects for every tombstone (reinstated or not: a reinstatement lifts the hash block for future
    content, never the original subject's revocation), sweeps derived artefacts and audits one event per scope."""
    entries = ledger.entries()  # raises LedgerError on tampering: fail closed
    rep = ReconcileReport()
    by_scope: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for e in entries:
        by_scope.setdefault((e["tenant_id"], e["brand_id"]), []).append(e)
    for (tenant, brand), es in sorted(by_scope.items()):
        with db.scoped(tenant, brand) as conn:
            if conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id=:t"), {"t": tenant}).first() is None:
                rep.skipped.append({"tenant_id": tenant, "brand_id": brand, "reason": "tenant not in restored DB"})
                continue
            before = rep.tombstones_reapplied, rep.reinstatements_reapplied
            for e in es:
                if e["type"] == "tombstone":
                    n = conn.execute(text(
                        f"INSERT INTO revocation_tombstones ({_COLS}) VALUES (:i, :t, :b, :k, :s, :h, :g, :e, :r, :a,"
                        " :rb, true, CAST(:c AS timestamptz)) ON CONFLICT DO NOTHING RETURNING tombstone_id"),
                        {"i": uuid.UUID(e["tombstone_id"]), "t": tenant, "b": brand, "k": e["subject_kind"],
                         "s": e["subject_id"], "h": e["content_sha256"], "g": e["generation"],
                         "e": e["source_event"], "r": e["reason_sha256"], "a": e["actor_id"],
                         "rb": e.get("revoked_by_ref"), "c": e["created_at"]}).first()
                    if n:
                        rep.tombstones_reapplied += 1
                    elif conn.execute(text("SELECT 1 FROM revocation_tombstones WHERE tombstone_id=:i"),
                                      {"i": uuid.UUID(e["tombstone_id"])}).first() is None:
                        rep.skipped.append({"tombstone_id": e["tombstone_id"], "reason": "generation conflict"})
                        continue
                    _reapply_effect(conn, e, rep)
                elif e["type"] == "reinstatement":
                    n = conn.execute(text(
                        "INSERT INTO revocation_reinstatements (reinstatement_id, tenant_id, brand_id, tombstone_id,"
                        " reviewer_id, reviewer_human, note_sha256, restored_from_ledger, created_at)"
                        " SELECT :i, :t, :b, t.tombstone_id, :rv, true, :n, true, CAST(:c AS timestamptz)"
                        " FROM revocation_tombstones t WHERE t.tombstone_id = :ts ON CONFLICT DO NOTHING"
                        " RETURNING reinstatement_id"),
                        {"i": uuid.UUID(e["reinstatement_id"]), "t": tenant, "b": brand,
                         "ts": uuid.UUID(e["tombstone_id"]), "rv": e["reviewer_id"], "n": e["note_sha256"],
                         "c": e["created_at"]}).first()
                    rep.reinstatements_reapplied += 1 if n else 0
            new_holds = sweep_conn(conn, tenant, brand)
            rep.holds_created += len(new_holds)
            rep.scopes.append(f"{tenant}/{brand}")
            _audit(conn, settings, tenant, brand, actor_id, "revocation.reconciled_after_restore",
                   f"{tenant}:{brand}:{len(entries)}",
                   {"ledger_entries": len(es), "tombstones_reapplied": rep.tombstones_reapplied - before[0],
                    "reinstatements_reapplied": rep.reinstatements_reapplied - before[1],
                    "holds_created": len(new_holds)})
    return rep


def ledger_gaps(entries: Iterable[dict[str, Any]], present_tombstone_ids: Iterable[str]) -> list[dict[str, Any]]:
    """Pure check for ``scripts/restore_verify.py``: ledger tombstones the restored database lacks (each must be
    re-applied by ``reconcile_after_restore`` before the restored database serves traffic)."""
    have = {str(x) for x in present_tombstone_ids}
    return [{"tombstone_id": e["tombstone_id"], "tenant_id": e["tenant_id"], "brand_id": e["brand_id"],
             "subject_kind": e["subject_kind"]}
            for e in entries if e.get("type") == "tombstone" and e["tombstone_id"] not in have]


def lift(conn: Connection, settings: Settings, *, tenant_id: str, brand_id: str, tombstone: Any, actor_id: str,
         note: str) -> dict[str, Any]:
    """Write one reinstatement in the caller's transaction, which has checked that an independent person decides."""
    r = conn.execute(text(
        "INSERT INTO revocation_reinstatements (reinstatement_id, tenant_id, brand_id, tombstone_id, reviewer_id,"
        " reviewer_human, note_sha256) VALUES (:i, :t, :b, :ts, :a, true, :n) ON CONFLICT (tombstone_id) DO NOTHING"
        " RETURNING reinstatement_id, tombstone_id, tenant_id, brand_id, reviewer_id, note_sha256, created_at"),
        {"i": uuid.uuid4(), "t": tenant_id, "b": brand_id, "ts": uuid.UUID(str(tombstone["tombstone_id"])), "a": actor_id,
         "n": _sha(note)}).mappings().first()
    if r is None:
        raise AuthError(ErrorCode.IDEMPOTENCY_CONFLICT, "this tombstone is already reinstated")
    _audit(conn, settings, tenant_id, brand_id, actor_id, "revocation.reinstated", str(tombstone["tombstone_id"]),
           {"subject_kind": tombstone["subject_kind"], "generation": tombstone["generation"]})
    return _reinstatement_entry(r)


# ---- independent reinstatement / presenter consent ---------------------------------------------------------------------
def reinstate(db: Database, settings: Settings, p: Principal, brand_id: str, tombstone_id: str, note: str,
              ledger: TombstoneLedger | None = None) -> dict[str, Any]:
    """An independent named human lifts one tombstone (the subject's content may then be ingested again; the original
    subject's own revocation stays). Refused for approvals (a fresh approval is required), for non-humans, without the
    ``brand_editor`` role, for the revoker, and when already reinstated."""
    authorize_brand(p, p.scope.tenant_id, brand_id)
    require_role(p, EDITOR_ROLE)
    if not p.human:
        raise AuthError(ErrorCode.FORBIDDEN, "reinstatement needs an independent named human")
    if not note or not note.strip():
        raise ValueError("a reinstatement note is required")
    with db.scoped(p.scope.tenant_id, brand_id) as conn:
        t = conn.execute(text(f"SELECT {_COLS} FROM revocation_tombstones WHERE tombstone_id = :i AND brand_id = :b"),
                         {"i": uuid.UUID(str(tombstone_id)), "b": brand_id}).mappings().first()
        if t is None:
            raise AuthError(ErrorCode.NOT_FOUND, "tombstone not found in this brand")
        if t["subject_kind"] not in REINSTATABLE:
            raise AuthError(ErrorCode.FORBIDDEN, "a revoked approval is never reinstated: request a fresh approval")
        if t["subject_id"].startswith(RIGHT):
            raise AuthError(ErrorCode.FORBIDDEN, "a withdrawn right is never reinstated: record a new right")
        if is_same_person(conn, p.scope.tenant_id, p, t["actor_id"]):
            raise AuthError(ErrorCode.FORBIDDEN, "SELF_APPROVAL: the revoker cannot reinstate their own revocation")
        entry = lift(conn, settings, tenant_id=p.scope.tenant_id, brand_id=brand_id, tombstone=t, actor_id=p.actor_id, note=note)
    publish(ledger, [entry])
    return entry


def revoke_presenter_consent(db: Database, settings: Settings, p: Principal, brand_id: str, avatar_id: str,
                             reason: str, ledger: TombstoneLedger | None = None) -> dict[str, Any]:
    """Record a presenter-avatar consent revocation for one brand and hold every artefact that references the avatar.
    The file-based consent registry (``video_tasks.consent_problem``) is not changed here; callers check
    ``presenter_consent_revoked`` before a submission (see the M38 doc: remaining hook)."""
    authorize_brand(p, p.scope.tenant_id, brand_id)
    require_role(p, EDITOR_ROLE)
    if not p.human:
        raise AuthError(ErrorCode.FORBIDDEN, "consent revocation is recorded by a named human")
    if not avatar_id or len(avatar_id) > 200 or not reason.strip():
        raise ValueError("avatar_id and reason are required")
    with db.scoped(p.scope.tenant_id, brand_id) as conn:
        entry = record(conn, tenant_id=p.scope.tenant_id, brand_id=brand_id, kind="presenter_consent",
                       subject_id=avatar_id, content_sha256=None, source_event="presenter.consent_revoked",
                       reason=reason, actor_id=p.actor_id)
        held = sweep_conn(conn, p.scope.tenant_id, brand_id, [entry])
        _audit(conn, settings, p.scope.tenant_id, brand_id, p.actor_id, "presenter.consent_revoked", avatar_id,
               {"tombstone_id": entry["tombstone_id"], "holds": len(held)})
    publish(ledger, [entry])
    return {**entry, "holds": held}


def presenter_consent_revoked(db: Database, tenant_id: str, brand_id: str, avatar_id: str) -> bool:
    with db.scoped(tenant_id, brand_id) as conn:
        return bool(active(conn, brand_id, kind="presenter_consent", subject_id=avatar_id))


__all__ = ["ARTIFACT_KINDS", "KINDS", "LEDGER_ENV", "LedgerError", "ReconcileReport", "TombstoneLedger",
           "TombstoneRefused", "active", "approval_block", "approval_block_db", "assert_reusable", "chunk_not_tombstoned", "holds",
           "item_not_tombstoned", "ledger_gaps", "lift", "withdrawn_items", "presenter_consent_revoked", "publish", "reconcile_after_restore",
           "record", "references", "reinstate", "revoke_presenter_consent", "sweep", "sweep_conn", "sync_ledger"]
