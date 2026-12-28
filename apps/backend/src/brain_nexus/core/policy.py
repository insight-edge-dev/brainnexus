"""Versioned brand policy store (W26, sandbox, pre-T00).

``policy_versions`` and ``policy_impacts`` are append-only (database triggers refuse UPDATE/DELETE).
The latest version of a brand is its current policy; a revert appends the earlier rules as a new
version. Deterministic code owns every change: ``apply`` runs in one transaction under a per-brand
lock, checks that the parent is still the current version (otherwise CONFLICT: re-run the change),
writes the version, revokes the affected approvals (only those still PENDING/GO with the exact hash
the impact list saw), records each impact and appends an HMAC-chained audit row.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core import audit
from brain_nexus.core.contracts import EventStatus, format_utc
from brain_nexus.infra.db import Database
from brain_nexus.memory import revocation

_HEX64 = re.compile(r"^[0-9a-f]{64}$")

VERSION_COLUMNS = ("policy_id, tenant_id, brand_id, version, parent_sha256, policy_sha256, change_kind, summary,"
                   " rules, change, execution_id, created_by, synthetic, created_at")
IMPACT_COLUMNS = ("impact_id, policy_id, subject_kind, subject_id, asset_sha256, action, reasons, actor_id,"
                  " created_at")


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def rule_id(rule: str, platform: str, value: str | None, limit: int | None) -> str:
    return "r-" + _sha([rule, platform, (value or "").strip().lower(), limit])[:10]


def canonical_rule(rule: str, platform: str, value: str | None, limit: int | None) -> dict[str, Any]:
    return {"rule_id": rule_id(rule, platform, value, limit), "rule": rule, "platform": platform,
            "value": value.strip() if value else None, "limit": limit}


def policy_digest(rules: list[dict[str, Any]] | tuple[dict[str, Any], ...]) -> str:
    """Order-independent digest of a full rule set (the policy version's identity)."""
    return _sha(sorted(rules, key=lambda r: r["rule_id"]))


class PolicyConflict(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.code, self.message = "POLICY_CONFLICT", message


def _out(r: Any) -> dict[str, Any]:
    d = dict(r)
    for k, v in d.items():
        if isinstance(v, uuid.UUID):
            d[k] = str(v)
        elif hasattr(v, "isoformat") and k.endswith("_at"):
            d[k] = format_utc(v)
    return d


@dataclass
class PolicyStore:
    db: Database
    settings: Settings

    # ---- reads -----------------------------------------------------------------------------------
    def current(self, tenant_id: str, brand_id: str) -> dict[str, Any] | None:
        with self.db.scoped(tenant_id, brand_id) as conn:
            r = conn.execute(text(f"SELECT {VERSION_COLUMNS} FROM policy_versions WHERE brand_id=:b"
                                  " ORDER BY version DESC LIMIT 1"), {"b": brand_id}).mappings().first()
        return _out(r) if r else None

    def versions(self, tenant_id: str, brand_id: str) -> list[dict[str, Any]]:
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text(f"SELECT {VERSION_COLUMNS} FROM policy_versions WHERE brand_id=:b"
                                     " ORDER BY version DESC"), {"b": brand_id}).mappings().all()
        return [_out(r) for r in rows]

    def impacts(self, tenant_id: str, brand_id: str, policy_id: str | None = None) -> list[dict[str, Any]]:
        q = f"SELECT {IMPACT_COLUMNS} FROM policy_impacts WHERE brand_id=:b"
        params: dict[str, Any] = {"b": brand_id}
        if policy_id is not None:
            q += " AND policy_id=:p"
            params["p"] = uuid.UUID(policy_id)
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text(q + " ORDER BY impact_id"), params).mappings().all()
        return [_out(r) for r in rows]

    # ---- writes ----------------------------------------------------------------------------------
    def _audit(self, conn: Connection, tenant_id: str, brand_id: str, actor: str, event_type: str, ref: str,
               detail: dict[str, Any], correlation_id: str) -> None:
        env = audit.audit_envelope(
            tenant_id=tenant_id, brand_id=brand_id, property_id=None, actor_id=actor, event_type=event_type,
            task_id=ref, correlation_id=correlation_id, idempotency_key=f"{ref}:{event_type}:{uuid.uuid4()}",
            payload_ref=f"policy:{ref}", status=EventStatus.accepted)
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    def _impact(self, conn: Connection, tenant_id: str, brand_id: str, policy_id: uuid.UUID, kind: str,
                subject_id: str, sha: str | None, action: str, reasons: list[str], actor: str) -> None:
        conn.execute(text(
            "INSERT INTO policy_impacts (tenant_id, brand_id, policy_id, subject_kind, subject_id, asset_sha256,"
            " action, reasons, actor_id) VALUES (:t, :b, :p, :k, :s, :h, :a, CAST(:r AS jsonb), :by)"
            " ON CONFLICT (policy_id, subject_kind, subject_id, action) DO NOTHING"),
            {"t": tenant_id, "b": brand_id, "p": policy_id, "k": kind, "s": subject_id, "h": sha, "a": action,
             "r": json.dumps(reasons), "by": actor})

    def apply(self, tenant_id: str, brand_id: str, *, policy_id: uuid.UUID, version: int, parent_sha256: str | None,
              policy_sha256: str, change_kind: str, summary: str, rules: list[dict[str, Any]],
              change: dict[str, Any], execution_id: str | None, actor: str, revoke: list[dict[str, Any]],
              flagged: list[dict[str, Any]], correlation_id: str) -> dict[str, Any]:
        """Writes the version and revokes approvals in one transaction. Idempotent on ``policy_id``.
        Returns {"created", "revoked": [ids], "skipped": [{approval_id, reason}]}."""
        try:
            with self.db.scoped(tenant_id, brand_id) as conn:
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('policy:' || :t || ':' || :b))"),
                             {"t": tenant_id, "b": brand_id})
                prior = conn.execute(text("SELECT policy_sha256 FROM policy_versions WHERE policy_id=:p"),
                                     {"p": policy_id}).first()
                if prior is not None:  # activity retry after a crash: already applied
                    return {"created": False, "revoked": [], "skipped": []}
                cur = conn.execute(text("SELECT version, policy_sha256 FROM policy_versions WHERE brand_id=:b"
                                        " ORDER BY version DESC LIMIT 1"), {"b": brand_id}).first()
                cur_version, cur_sha = (int(cur[0]), cur[1]) if cur else (0, None)
                if cur_version != version - 1 or cur_sha != parent_sha256:
                    raise PolicyConflict(f"policy changed since this run started (now v{cur_version}); "
                                         "submit the change again")
                conn.execute(text(
                    "INSERT INTO policy_versions (policy_id, tenant_id, brand_id, version, parent_sha256, policy_sha256,"
                    " change_kind, summary, rules, change, execution_id, created_by) VALUES (:p, :t, :b, :v, :ps, :s,"
                    " :k, :sum, CAST(:r AS jsonb), CAST(:c AS jsonb), :x, :by)"),
                    {"p": policy_id, "t": tenant_id, "b": brand_id, "v": version, "ps": parent_sha256,
                     "s": policy_sha256, "k": change_kind, "sum": summary, "r": json.dumps(rules),
                     "c": json.dumps(change, default=str), "x": uuid.UUID(execution_id) if execution_id else None,
                     "by": actor})
                revoked, skipped, tombs = [], [], []
                for item in revoke:
                    aid = uuid.UUID(item["approval_id"])
                    row = conn.execute(text("SELECT decision, asset_sha256 FROM approvals WHERE approval_id=:a"
                                            " AND brand_id=:b FOR UPDATE"), {"a": aid, "b": brand_id}).first()
                    if row is None or row[0] not in ("PENDING", "GO"):
                        skipped.append({"approval_id": str(aid), "reason": "no longer PENDING or GO"})
                        continue
                    if item.get("asset_sha256") and row[1] != item["asset_sha256"]:
                        skipped.append({"approval_id": str(aid), "reason": "asset hash changed since evaluation"})
                        continue
                    reason = f"policy v{version}: " + "; ".join(item.get("reasons", []))[:400]
                    conn.execute(text(
                        "UPDATE approvals SET decision='REVOKED', revoked_by=:by, revoked_reason=:r, revoked_at=now(),"
                        " revoked_by_policy=:p WHERE approval_id=:a"), {"by": actor, "r": reason, "p": policy_id,
                                                                       "a": aid})
                    self._impact(conn, tenant_id, brand_id, policy_id, "approval", str(aid), row[1], "REVOKED",
                                 list(item.get("reasons", [])), actor)
                    # M38 lane I: tombstone so a restore (row back to GO/PENDING) or replay never resurrects it
                    tombs.append(revocation.record(
                        conn, tenant_id=tenant_id, brand_id=brand_id, kind="approval", subject_id=str(aid),
                        content_sha256=row[1] if row[1] and _HEX64.match(row[1]) else None,
                        source_event="policy.approval_revoked", reason=reason, actor_id=actor,
                        revoked_by_ref=f"brain_execution:{execution_id}" if execution_id else None))
                    revoked.append(str(aid))
                for item in flagged:
                    self._impact(conn, tenant_id, brand_id, policy_id, "approval", item["approval_id"],
                                 item.get("asset_sha256"), "FLAGGED", list(item.get("reasons", [])), actor)
                self._audit(conn, tenant_id, brand_id, actor, "policy.version_applied", str(policy_id),
                            {"version": version, "policy_sha256": policy_sha256, "parent_sha256": parent_sha256,
                             "change_kind": change_kind, "revoked": revoked, "skipped": skipped,
                             "flagged": [f["approval_id"] for f in flagged]}, correlation_id)
                if tombs:  # hold executions / handoffs built on a revoked approval
                    revocation.sweep_conn(conn, tenant_id, brand_id, tombs)
            revocation.publish(revocation.TombstoneLedger.from_settings(self.settings), tombs)
            return {"created": True, "revoked": revoked, "skipped": skipped}
        except IntegrityError as e:  # a concurrent change took the same version number
            raise PolicyConflict("policy changed concurrently; submit the change again") from e

    def record_impact(self, tenant_id: str, brand_id: str, policy_id: uuid.UUID, kind: str, subject_id: str,
                      sha: str | None, action: str, reasons: list[str], actor: str) -> None:
        with self.db.scoped(tenant_id, brand_id) as conn:
            self._impact(conn, tenant_id, brand_id, policy_id, kind, subject_id, sha, action, reasons, actor)

    def revert(self, tenant_id: str, brand_id: str, *, rejected_version: int, actor: str, reason: str,
               correlation_id: str) -> dict[str, Any] | None:
        """Human rejected a version: append its parent's rules as a new version (nothing is edited).
        Revoked approvals stay revoked: the content needs a fresh review. None if it is no longer current."""
        with self.db.scoped(tenant_id, brand_id) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('policy:' || :t || ':' || :b))"),
                         {"t": tenant_id, "b": brand_id})
            rows = conn.execute(text(f"SELECT {VERSION_COLUMNS} FROM policy_versions WHERE brand_id=:b"
                                     " ORDER BY version DESC LIMIT 2"), {"b": brand_id}).mappings().all()
            if not rows or int(rows[0]["version"]) != rejected_version:
                return None
            parent = rows[1] if len(rows) > 1 else None
            rules = list(parent["rules"]) if parent else []
            pid = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-policy-revert:{rows[0]['policy_id']}")
            sha = policy_digest(rules)
            conn.execute(text(
                "INSERT INTO policy_versions (policy_id, tenant_id, brand_id, version, parent_sha256, policy_sha256,"
                " change_kind, summary, rules, change, created_by) VALUES (:p, :t, :b, :v, :ps, :s, 'manual_review',"
                " :sum, CAST(:r AS jsonb), CAST(:c AS jsonb), :by) ON CONFLICT (policy_id) DO NOTHING"),
                {"p": pid, "t": tenant_id, "b": brand_id, "v": rejected_version + 1,
                 "ps": rows[0]["policy_sha256"], "s": sha,
                 "sum": f"revert of v{rejected_version} (human rejected it)"[:300], "r": json.dumps(rules),
                 "c": json.dumps({"revert_of": str(rows[0]["policy_id"]), "reason": reason[:300]}), "by": actor})
            self._audit(conn, tenant_id, brand_id, actor, "policy.version_reverted", str(pid),
                        {"reverted_version": rejected_version, "new_version": rejected_version + 1,
                         "policy_sha256": sha}, correlation_id)
            return {"policy_id": str(pid), "version": rejected_version + 1, "policy_sha256": sha}


__all__ = ["PolicyStore", "PolicyConflict", "canonical_rule", "policy_digest", "rule_id"]
