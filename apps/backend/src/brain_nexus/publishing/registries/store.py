"""Registry store (migration 0014_registries). Deterministic code decides who may write and what counts.

* ``record`` / ``revoke``: a human internal author (``brand_editor`` or ``publisher``; client principals are refused
  before this point). A REVOKE applies at once (the safe direction) and needs no review.
* ``review``: a human ``sandbox_approver`` who is not the author (also enforced by a DB trigger).
* ``resolve``: per subject, the latest non-synthetic entry decides. ACTIVE only when it is an APPROVED RECORD;
  PENDING_REVIEW, REJECTED, REVOKED and unknown subjects never count.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from typing import Any, Literal
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.separation import is_same_person
from brain_nexus.infra.db import Database

Registry = Literal["consent", "destination", "link_rule"]
REGISTRIES: tuple[str, ...] = ("consent", "destination", "link_rule")
AUTHOR_ROLES = frozenset({"brand_editor", "publisher"})
REVIEWER_ROLE = "sandbox_approver"
PLATFORM_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


class RegistryError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def _sha(body: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def validate(registry: str, subject_key: str, action: str, value: dict[str, Any]) -> dict[str, Any]:
    """Return the normalized value or raise ``RegistryError(422)``. Keys are fixed per registry; nothing else."""
    if registry not in REGISTRIES:
        raise RegistryError(404, "NOT_FOUND", "unknown registry")
    if registry == "destination":
        u = urlsplit(subject_key)
        if u.scheme != "https" or not u.hostname or u.username or u.password:
            raise RegistryError(422, "VALIDATION_FAILED", "a destination subject is an https URL without credentials")
    elif registry == "link_rule" and not PLATFORM_RE.fullmatch(subject_key):
        raise RegistryError(422, "VALIDATION_FAILED", "a link-rule subject is a platform id (lowercase)")
    if action == "REVOKE":
        if value:
            raise RegistryError(422, "VALIDATION_FAILED", "a revocation carries no value")
        return {}
    allowed = {"consent": {"basis", "purpose"}, "destination": {"regulated"}, "link_rule": {"links_allowed"}}[registry]
    extra = set(value) - allowed
    if extra:
        raise RegistryError(422, "VALIDATION_FAILED", f"unknown value field(s) {sorted(extra)}")
    if registry == "consent":
        out = {k: value.get(k) for k in ("basis", "purpose")}
        if not all(isinstance(v, str) and 3 <= len(v.strip()) <= 200 for v in out.values()):
            raise RegistryError(422, "VALIDATION_FAILED", "consent needs a basis and a purpose (3-200 characters)")
        return {k: v.strip() for k, v in out.items()}
    if registry == "destination":
        reg = value.get("regulated", False)
        if not isinstance(reg, bool):
            raise RegistryError(422, "VALIDATION_FAILED", "regulated is a boolean")
        return {"regulated": reg}
    la = value.get("links_allowed")
    if not isinstance(la, bool):
        raise RegistryError(422, "VALIDATION_FAILED", "links_allowed is a boolean")
    return {"links_allowed": la}


def _author_role(p: Principal) -> str:
    if not p.human:
        raise RegistryError(403, "FORBIDDEN", "registry entries are made by a human only")
    roles = sorted(p.roles & AUTHOR_ROLES)
    if not roles:
        raise RegistryError(403, "FORBIDDEN", "registry entries need the brand_editor or publisher role")
    return roles[0]


class RegistryStore:
    def __init__(self, db: Database):
        self.db = db

    # ---- writes -----------------------------------------------------------------------------------
    def _insert(self, p: Principal, brand_id: str, registry: str, subject_key: str, action: str,
                value: dict[str, Any], note: str | None, *, synthetic: bool = False,
                author_role: str | None = None) -> dict[str, Any]:
        role = author_role if synthetic and author_role else _author_role(p)
        val = validate(registry, subject_key, action, value)
        eid = uuid.uuid4()
        body = {"entry_id": str(eid), "tenant_id": p.scope.tenant_id, "brand_id": brand_id, "registry": registry,
                "subject_key": subject_key, "action": action, "value": val, "note": note, "author_id": p.actor_id,
                "synthetic": synthetic}
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            conn.execute(text(
                "INSERT INTO registry_entries (entry_id, tenant_id, brand_id, registry, subject_key, action, value,"
                " note, author_id, author_role, author_human, synthetic, entry_sha256)"
                " VALUES (:e, :t, :b, :r, :k, :a, CAST(:v AS jsonb), :n, :au, :ar, :h, :s, :sha)"),
                {"e": eid, "t": p.scope.tenant_id, "b": brand_id, "r": registry, "k": subject_key, "a": action,
                 "v": json.dumps(val), "n": note, "au": p.actor_id, "ar": role, "h": p.human, "s": synthetic,
                 "sha": _sha(body)})
        return self.entry(p.scope.tenant_id, brand_id, str(eid))

    def record(self, p: Principal, brand_id: str, registry: str, subject_key: str, value: dict[str, Any],
               note: str | None = None) -> dict[str, Any]:
        return self._insert(p, brand_id, registry, subject_key, "RECORD", value, note)

    def revoke(self, p: Principal, brand_id: str, registry: str, subject_key: str,
               note: str | None = None) -> dict[str, Any]:
        return self._insert(p, brand_id, registry, subject_key, "REVOKE", {}, note)

    def review(self, p: Principal, brand_id: str, entry_id: str, decision: Literal["APPROVED", "REJECTED"],
               note: str | None = None, *, synthetic: bool = False) -> dict[str, Any]:
        if not synthetic and (not p.human or REVIEWER_ROLE not in p.roles):
            raise RegistryError(403, "FORBIDDEN", "a registry review needs a human sandbox_approver")
        e = self.entry(p.scope.tenant_id, brand_id, entry_id)
        if e is None:
            raise RegistryError(404, "NOT_FOUND", "registry entry not found")
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            own = is_same_person(conn, p.scope.tenant_id, p, e["author_id"])
        if own:
            raise RegistryError(409, "SELF_REVIEW", "the author of a registry entry can never review it (R16-02)")
        if e["action"] != "RECORD":
            raise RegistryError(409, "NOT_REVIEWABLE", "a revocation applies at once and is not reviewed")
        if e["review"] is not None:
            raise RegistryError(409, "ALREADY_DECIDED", f"this entry is already {e['review']['decision']}")
        if e["synthetic"] != synthetic:
            raise RegistryError(409, "SYNTHETIC_MISMATCH", "a synthetic entry is reviewed only by a fixture")
        try:
            with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
                conn.execute(text(
                    "INSERT INTO registry_reviews (review_id, tenant_id, brand_id, entry_id, decision, reviewer_id,"
                    " reviewer_role, reviewer_human, synthetic, note)"
                    " VALUES (:r, :t, :b, :e, :d, :rv, :role, :h, :s, :n)"),
                    {"r": uuid.uuid4(), "t": p.scope.tenant_id, "b": brand_id, "e": uuid.UUID(entry_id),
                     "d": decision, "rv": p.actor_id, "role": REVIEWER_ROLE, "h": p.human, "s": synthetic,
                     "n": note})
        except DBAPIError as ex:  # unique entry_id (a concurrent review) or the guard trigger
            raise RegistryError(409, "ALREADY_DECIDED" if "unique" in str(ex.orig).lower() else "REVIEW_REFUSED",
                                "registry review refused") from None
        return self.entry(p.scope.tenant_id, brand_id, entry_id)  # type: ignore[return-value]

    # ---- reads ------------------------------------------------------------------------------------
    _SELECT = ("SELECT e.entry_id, e.registry, e.subject_key, e.action, e.value, e.note, e.author_id, e.author_role,"
               " e.synthetic, e.entry_sha256, e.created_at, r.decision, r.reviewer_id, r.created_at AS reviewed_at"
               " FROM registry_entries e LEFT JOIN registry_reviews r ON r.entry_id = e.entry_id")

    @staticmethod
    def _view(row: Any) -> dict[str, Any]:
        rv = None if row["decision"] is None else {"decision": row["decision"], "reviewer_id": row["reviewer_id"],
                                                   "reviewed_at": format_utc(row["reviewed_at"])}
        return {"entry_id": str(row["entry_id"]), "registry": row["registry"], "subject_key": row["subject_key"],
                "action": row["action"], "value": dict(row["value"] or {}), "note": row["note"],
                "author_id": row["author_id"], "author_role": row["author_role"], "synthetic": row["synthetic"],
                "entry_sha256": row["entry_sha256"], "created_at": format_utc(row["created_at"]), "review": rv}

    def entry(self, tenant_id: str, brand_id: str, entry_id: str) -> dict[str, Any] | None:
        try:
            eid = uuid.UUID(entry_id)
        except ValueError:
            return None
        with self.db.scoped(tenant_id, brand_id) as conn:
            row = conn.execute(text(self._SELECT + " WHERE e.entry_id = :e"), {"e": eid}).mappings().first()
        return None if row is None else self._view(row)

    def history(self, tenant_id: str, brand_id: str, registry: str, subject_key: str | None = None,
                limit: int = 100) -> list[dict[str, Any]]:
        q = self._SELECT + " WHERE e.registry = :r" + (" AND e.subject_key = :k" if subject_key else "")
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text(q + " ORDER BY e.created_at DESC, e.entry_id DESC LIMIT :l"),
                                {"r": registry, "k": subject_key, "l": max(1, min(limit, 500))}).mappings().all()
        out = [self._view(r) for r in rows]
        latest: dict[tuple[str, bool], str] = {}
        for v in out:  # newest first: the first entry per (subject, synthetic) is the current one
            latest.setdefault((v["subject_key"], v["synthetic"]), v["entry_id"])
        for v in out:
            v["current"] = latest[(v["subject_key"], v["synthetic"])] == v["entry_id"]
            v["status"] = status_of(v)
        return out

    def resolve(self, tenant_id: str, brand_id: str, registry: str, keys: list[str]) -> dict[str, dict[str, Any]]:
        """Only ACTIVE (approved, current, non-synthetic) entries; any other subject is absent (deny by default)."""
        if not keys:
            return {}
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text(
                self._SELECT + " WHERE e.registry = :r AND e.subject_key = ANY(:k) AND NOT e.synthetic"
                " ORDER BY e.created_at DESC, e.entry_id DESC"), {"r": registry, "k": list(keys)}).mappings().all()
        out: dict[str, dict[str, Any]] = {}
        seen: set[str] = set()
        for r in rows:
            v = self._view(r)
            if v["subject_key"] in seen:
                continue
            seen.add(v["subject_key"])
            if status_of(v) == "ACTIVE":
                out[v["subject_key"]] = v
        return out


def status_of(v: dict[str, Any]) -> str:
    if v["action"] == "REVOKE":
        return "REVOCATION"
    if v.get("current") is False:
        return "SUPERSEDED"
    if v["review"] is None:
        return "PENDING_REVIEW"
    return "ACTIVE" if v["review"]["decision"] == "APPROVED" and not v["synthetic"] else (
        "SYNTHETIC_NOT_COUNTED" if v["review"]["decision"] == "APPROVED" else "REJECTED")


__all__ = ["RegistryStore", "RegistryError", "REGISTRIES", "validate", "status_of"]
