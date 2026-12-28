"""Media asset registry + storage lifecycle (migration ``0016_media_assets``; Batch 8 lane C, sandbox, pre-T00).

Deterministic code decides every transition; the DB trigger enforces the same state machine:

    (none) --REGISTERED--> ACTIVE --SOFT_DELETED--> SOFT_DELETED --RESTORED--> ACTIVE
                           ACTIVE --EXPIRED-------> EXPIRED
           SOFT_DELETED | EXPIRED --PURGE_REQUESTED--> PURGE_PENDING   (terminal; physical purge is an owner op)

* ``register`` records an immutable ``media_assets`` row for a stored asset (idempotent per tenant/brand/sha256),
  with the rights decision at registration. Unknown or synthetic rights are ``BLOCKED`` (DB CHECK as well).
* ``expire_due`` marks ACTIVE assets whose ``expires_at`` has passed as EXPIRED (system actor allowed only here).
* ``publish_eligibility`` = rights CLEARED (human approval still required) AND state ACTIVE AND not expired; anything
  else is BLOCKED with the reasons. It never authorizes publication by itself (the publish gate decides).
* Every table is brand scoped (FORCE RLS); a lookup under another brand finds nothing.
* Mission 41 lane B (migration 0041): ``backend`` may be ``cloudinary``; the provider identity of the stored object
  (public id, version, resource/delivery type, bytes, etag) is recorded in ``media_storage_objects`` in the same
  transaction as the asset and returned as ``storage_object``; ``PURGE_PENDING --PURGED--> PURGED`` (terminal) is
  recorded only by the audited operator purge (``cloudinary_ops.purge``), by a human.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra.db import Database
from brain_nexus.media import asset_roles, asset_scope, asset_usage
from brain_nexus.media.rights import rights_decision
from brain_nexus.media.store import StoredAsset

State = Literal["ACTIVE", "SOFT_DELETED", "EXPIRED", "PURGE_PENDING", "PURGED"]
Backend = Literal["local", "s3", "cloudinary"]
Action = Literal["soft_delete", "restore", "request_purge"]
DEFAULT_RETENTION_DAYS = 90  # sandbox default (configurable per call); production retention is PENDING_OWNER
_ACTION = {"soft_delete": ("SOFT_DELETED", "SOFT_DELETED"), "restore": ("RESTORED", "ACTIVE"),
           "request_purge": ("PURGE_REQUESTED", "PURGE_PENDING")}
_ALLOWED_FROM = {"soft_delete": {"ACTIVE"}, "restore": {"SOFT_DELETED"}, "request_purge": {"SOFT_DELETED", "EXPIRED"}}


class LifecycleError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _iso(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    return str(v)


class MediaAssetRegistry:
    def __init__(self, db: Database):
        self.db = db

    def register(self, tenant_id: str, brand_id: str, rec: StoredAsset, *, backend: Backend,
                 storage_key: str, actor_id: str, actor_human: bool, use: str = "any",
                 retention_days: int = DEFAULT_RETENTION_DAYS, now: datetime | None = None,
                 storage_object: dict[str, Any] | None = None, asset_role: str | None = None, run: str | None = None) -> dict[str, Any]:
        """``run``: the production run that asked for the file (or its correlation id); it says for which property the file is."""
        if not 1 <= retention_days <= 3650:
            raise LifecycleError(422, "VALIDATION_FAILED", "retention_days must be 1..3650")
        existing = self.get(tenant_id, brand_id, rec.sha256)
        if existing is not None:
            if storage_object is not None and existing.get("storage_object") is None:
                with self.db.scoped(tenant_id, brand_id) as conn:
                    self._storage_object(conn, uuid.UUID(existing["asset_id"]), tenant_id, brand_id, rec.sha256,
                                         storage_object, actor_id)
                existing = self.get(tenant_id, brand_id, rec.sha256) or existing
            if existing["made_for"] is None:  # stored before anybody could say for what
                with self.db.scoped(tenant_id, brand_id) as conn:
                    asset_scope.settle(conn, tenant_id, brand_id, existing["asset_id"], existing["provenance"], run=run)
                existing = self.get(tenant_id, brand_id, rec.sha256) or existing
            return {**existing, "duplicate": True}
        now = now or datetime.now(timezone.utc)
        prov = rec.provenance
        synthetic = bool(prov.synthetic or prov.source == "synthetic" or prov.license_status == "SYNTHETIC")
        lic = "SYNTHETIC" if synthetic else prov.license_status
        d = rights_decision(rec.sha256, prov, use=use, as_of=_iso(now) or "")
        rights = "CLEARED_PENDING_HUMAN" if d.publishable and lic == "CLEARED" else "BLOCKED"
        aid = uuid.uuid4()
        with self.db.scoped(tenant_id, brand_id) as conn:
            conn.execute(text(
                "INSERT INTO media_assets (asset_id, tenant_id, brand_id, sha256, backend, storage_key, mime_type, kind,"
                " byte_size, width, height, duration_ms, label, source, license_status, synthetic, provenance,"
                " rights_status, retention_days, expires_at, registered_by, registered_human, asset_role) VALUES"
                " (:a, :t, :b, :s, :be, :k, :m, :kind, :n, :w, :h, :d, :l, :src, :lic, :syn, CAST(:p AS jsonb), :r,"
                " :ret, :exp, :by, :hu, :role) ON CONFLICT (tenant_id, brand_id, sha256) DO NOTHING"),
                {"a": aid, "t": tenant_id, "b": brand_id, "s": rec.sha256, "be": backend, "k": storage_key[:600],
                 "m": rec.info.mime_type, "kind": rec.info.kind, "n": rec.byte_size, "w": rec.info.width,
                 "h": rec.info.height, "d": rec.info.duration_ms, "l": rec.label[:200], "src": prov.source, "lic": lic,
                 "syn": synthetic, "p": prov.model_dump_json(), "r": rights, "ret": retention_days,
                 "exp": now + timedelta(days=retention_days), "by": actor_id[:200], "hu": actor_human,
                 "role": asset_roles.clean(asset_role)})
            row = conn.execute(text("SELECT asset_id FROM media_assets WHERE tenant_id=:t AND brand_id=:b AND sha256=:s"),
                               {"t": tenant_id, "b": brand_id, "s": rec.sha256}).first()
            if row is not None and row[0] == aid:
                self._event(conn, aid, tenant_id, brand_id, "REGISTERED", "ACTIVE", actor_id, actor_human,
                            "stored and registered")
                asset_scope.settle(conn, tenant_id, brand_id, aid, prov.model_dump(mode="json"), run=run)
            if row is not None and storage_object is not None:
                self._storage_object(conn, row[0], tenant_id, brand_id, rec.sha256, storage_object, actor_id)
        out = self.get(tenant_id, brand_id, rec.sha256)
        assert out is not None
        return {**out, "duplicate": row is not None and row[0] != aid}

    @staticmethod
    def _event(conn: Any, aid: Any, tenant_id: str, brand_id: str, event: str, state: str, actor_id: str,
               actor_human: bool, reason: str | None) -> None:
        conn.execute(text(
            "INSERT INTO media_asset_events (event_id, asset_id, tenant_id, brand_id, event, state_after, actor_id,"
            " actor_human, reason) VALUES (:e, :a, :t, :b, :ev, :st, :by, :hu, :r)"),
            {"e": uuid.uuid4(), "a": aid, "t": tenant_id, "b": brand_id, "ev": event, "st": state, "by": actor_id[:200],
             "hu": actor_human, "r": (reason or None) and reason[:500]})

    @staticmethod
    def _storage_object(conn: Any, aid: Any, tenant_id: str, brand_id: str, sha: str, obj: dict[str, Any],
                        actor_id: str) -> None:
        """The provider identity (0041 ``media_storage_objects``; idempotent). Never an expiring URL."""
        conn.execute(text(
            "INSERT INTO media_storage_objects (object_id, asset_id, tenant_id, brand_id, sha256, provider, public_id,"
            " resource_type, delivery_type, version, bytes, etag, format, synthetic, recorded_by) VALUES"
            " (:o, :a, :t, :b, :s, :pr, :pid, :rt, :dt, :v, :n, :e, :f, :syn, :by)"
            " ON CONFLICT (tenant_id, brand_id, provider, sha256) DO NOTHING"),
            {"o": uuid.uuid4(), "a": aid, "t": tenant_id, "b": brand_id, "s": sha, "pr": obj["provider"],
             "pid": obj["public_id"], "rt": obj["resource_type"], "dt": obj["delivery_type"],
             "v": int(obj["version"]), "n": int(obj["bytes"]), "e": obj.get("etag"), "f": obj.get("format"),
             "syn": bool(obj.get("synthetic")), "by": actor_id[:200]})

    _SELECT = (
        "SELECT a.*, (SELECT e.state_after FROM media_asset_events e WHERE e.asset_id = a.asset_id"
        " ORDER BY e.created_at DESC, e.event_id DESC LIMIT 1) AS state,"
        " (SELECT jsonb_build_object('provider', o.provider, 'public_id', o.public_id, 'resource_type',"
        " o.resource_type, 'delivery_type', o.delivery_type, 'version', o.version, 'bytes', o.bytes, 'etag', o.etag,"
        " 'format', o.format, 'synthetic', o.synthetic) FROM media_storage_objects o WHERE o.asset_id = a.asset_id"
        " ORDER BY o.created_at LIMIT 1) AS storage_object,"
        " coalesce((SELECT h.action = 'PLACE' FROM media_asset_holds h WHERE h.asset_id = a.asset_id"
        " ORDER BY h.seq DESC LIMIT 1), false) AS on_hold, " + asset_scope.COLUMN + " AS made_for FROM media_assets a")

    @staticmethod
    def _view(r: Any, now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(timezone.utc)
        exp = r["expires_at"]
        return {"asset_id": str(r["asset_id"]), "sha256": r["sha256"], "brand_id": r["brand_id"],
                "backend": r["backend"], "storage_key": r["storage_key"], "mime_type": r["mime_type"],
                "kind": r["kind"], "byte_size": int(r["byte_size"]), "width": r["width"], "height": r["height"],
                "duration_ms": r["duration_ms"], "label": r["label"], "source": r["source"],
                "license_status": r["license_status"], "synthetic": bool(r["synthetic"]),
                "provenance": r["provenance"], "rights_status": r["rights_status"],
                "retention_days": int(r["retention_days"]), "expires_at": _iso(exp),
                "expired_by_date": exp is not None and exp <= now, "state": r["state"] or "ACTIVE",
                "registered_by": r["registered_by"], "registered_human": bool(r["registered_human"]),
                "created_at": _iso(r["created_at"]), "storage_object": r["storage_object"],
                "asset_role": r["asset_role"], "on_hold": bool(r["on_hold"]), "made_for": r["made_for"]}

    def get(self, tenant_id: str, brand_id: str, sha: str) -> dict[str, Any] | None:
        with self.db.scoped(tenant_id, brand_id) as conn:
            r = conn.execute(text(self._SELECT + " WHERE a.sha256 = :s"), {"s": sha}).mappings().first()
        return None if r is None else self._view(r)

    def list(self, tenant_id: str, brand_id: str, *, limit: int = 200) -> list[dict[str, Any]]:
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text(self._SELECT + " ORDER BY a.created_at DESC LIMIT :l"),
                                {"l": max(1, min(limit, 500))}).mappings().all()
        return [self._view(r) for r in rows]

    def on_hold(self, tenant_id: str, brand_id: str, sha: str) -> bool:
        a = self.get(tenant_id, brand_id, sha)
        return a is not None and a["on_hold"]

    def history(self, tenant_id: str, brand_id: str, sha: str) -> list[dict[str, Any]]:
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text(
                "SELECT e.* FROM media_asset_events e JOIN media_assets a ON a.asset_id = e.asset_id"
                " WHERE a.sha256 = :s ORDER BY e.created_at, e.event_id"), {"s": sha}).mappings().all()
        return [{"event_id": str(r["event_id"]), "event": r["event"], "state_after": r["state_after"],
                 "actor_id": r["actor_id"], "actor_human": bool(r["actor_human"]), "reason": r["reason"],
                 "created_at": _iso(r["created_at"])} for r in rows]

    def transition(self, tenant_id: str, brand_id: str, sha: str, action: Action, *, actor_id: str,
                   actor_human: bool, reason: str | None = None) -> dict[str, Any]:
        if action not in _ACTION:
            raise LifecycleError(422, "VALIDATION_FAILED", f"unknown lifecycle action {action!r}")
        cur = self.get(tenant_id, brand_id, sha)
        if cur is None:
            raise LifecycleError(404, "NOT_FOUND", "asset is not registered in this brand")
        if not actor_human and not cur["synthetic"]:
            raise LifecycleError(403, "HUMAN_REQUIRED", "lifecycle changes of a non-synthetic asset need a human")
        if cur["state"] not in _ALLOWED_FROM[action]:
            raise LifecycleError(409, "ILLEGAL_TRANSITION", f"{action} is not allowed from {cur['state']}")
        if action != "restore":
            if cur["on_hold"]:
                raise LifecycleError(409, "LEGAL_HOLD", f"{action} is refused: the asset is on legal hold")
            with self.db.scoped(tenant_id, brand_id) as conn:
                used = asset_usage.in_use(conn, tenant_id, [sha]).get(sha)
            if used:
                raise LifecycleError(409, "ASSET_IN_USE", f"{action} is refused: {used[0]['reason']} (content "
                                     f"{used[0]['production_run_id']})")
        ev, st = _ACTION[action]
        try:
            with self.db.scoped(tenant_id, brand_id) as conn:
                self._event(conn, uuid.UUID(cur["asset_id"]), tenant_id, brand_id, ev, st, actor_id, actor_human,
                            reason)
        except DBAPIError as e:  # the trigger is the backstop (e.g. a concurrent transition)
            raise LifecycleError(409, "ILLEGAL_TRANSITION", "transition refused by the lifecycle guard") from e
        out = self.get(tenant_id, brand_id, sha)
        assert out is not None
        return out

    def record_purged(self, tenant_id: str, brand_id: str, sha: str, *, actor_id: str,
                      reason: str | None = None) -> dict[str, Any]:
        """PURGE_PENDING -> PURGED after the physical deletion (``cloudinary_ops.purge`` only; a human actor)."""
        cur = self.get(tenant_id, brand_id, sha)
        if cur is None or cur["state"] != "PURGE_PENDING":
            raise LifecycleError(409, "ILLEGAL_TRANSITION", "PURGED is recorded only after PURGE_PENDING")
        try:
            with self.db.scoped(tenant_id, brand_id) as conn:
                self._event(conn, uuid.UUID(cur["asset_id"]), tenant_id, brand_id, "PURGED", "PURGED", actor_id, True,
                            reason or "physically deleted by the operator")
        except DBAPIError as e:
            raise LifecycleError(409, "ILLEGAL_TRANSITION", "transition refused by the lifecycle guard") from e
        out = self.get(tenant_id, brand_id, sha)
        assert out is not None
        return out

    def in_state(self, tenant_id: str, brand_id: str, state: State, *, due_before: datetime | None = None,
                 limit: int = 1000) -> list[dict[str, Any]]:
        """Assets of one lifecycle state, oldest expiry first, never on legal hold (the retention sweep's work list)."""
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text(
                f"SELECT * FROM ({self._SELECT} WHERE a.tenant_id = :t AND a.brand_id = :b"
                " AND (CAST(:d AS timestamptz) IS NULL OR a.expires_at <= :d)) x"
                " WHERE coalesce(x.state, 'ACTIVE') = :s AND NOT x.on_hold ORDER BY x.expires_at, x.asset_id LIMIT :l"),
                {"t": tenant_id, "b": brand_id, "d": due_before, "s": state, "l": limit}).mappings().all()
        return [self._view(r) for r in rows]

    def expire_due(self, tenant_id: str, brand_id: str, *, actor_id: str = "system:media-retention",
                   now: datetime | None = None) -> int:
        """Mark due ACTIVE assets EXPIRED. An asset on legal hold, or one that approved, scheduled or published content
        uses, is kept whatever its age."""
        now = now or datetime.now(timezone.utc)
        n = 0
        due = self.in_state(tenant_id, brand_id, "ACTIVE", due_before=now, limit=100_000)
        for i in range(0, len(due), 500):
            batch = due[i:i + 500]
            with self.db.scoped(tenant_id, brand_id) as conn:
                used = asset_usage.in_use(conn, tenant_id, [a["sha256"] for a in batch])
            for a in batch:
                if a["sha256"] in used:
                    continue
                with self.db.scoped(tenant_id, brand_id) as conn:
                    self._event(conn, uuid.UUID(a["asset_id"]), tenant_id, brand_id, "EXPIRED", "EXPIRED",
                                actor_id, False, "retention period elapsed")
                n += 1
        return n


def publish_eligibility(asset: dict[str, Any] | None, *, rights: dict[str, Any] | None = None) -> dict[str, Any]:
    """BLOCKED unless rights are cleared (still pending a human), the asset is ACTIVE and inside its retention.
    ``rights``: the effective rights from the human decisions (``rights_records.effective``); they replace the
    registration snapshot, in both directions."""
    reasons: list[str] = []
    if asset is None:
        return {"eligible": False, "status": "BLOCKED", "reasons": ["asset not registered (rights unknown)"],
                "approval_effect": "NONE"}
    if rights is not None:
        if rights["status"] != "CLEARED":
            reasons += [f"rights: {r}" for r in rights["reasons"]] or ["rights not cleared"]
    elif asset["rights_status"] != "CLEARED_PENDING_HUMAN":
        reasons.append(f"rights {asset['rights_status']} (licence {asset['license_status']})")
    if asset["synthetic"]:
        reasons.append("synthetic sandbox asset: never publishable")
    if asset["state"] != "ACTIVE":
        reasons.append(f"lifecycle state {asset['state']}")
    if asset["expired_by_date"]:
        reasons.append("retention period elapsed")
    return {"eligible": not reasons, "status": "BLOCKED" if reasons else "NEEDS_HUMAN_APPROVAL",
            "reasons": reasons, "approval_effect": "NONE"}


__all__ = ["DEFAULT_RETENTION_DAYS", "LifecycleError", "MediaAssetRegistry", "publish_eligibility"]
