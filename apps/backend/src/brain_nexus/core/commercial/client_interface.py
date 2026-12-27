"""Another system of a client reads the client's own pieces (T43, V4C24, first part; migration 0096). Switched off by default:
``BN_CLIENT_INTERFACE=1`` opens it.

The client's administrator makes a key per system: for every brand or for one, with an end and a number of requests per minute. The key is
shown once, only its hash is stored, and withdrawing it counts from the next request on. A key only reads: which pieces there are, where
each stands and when it goes out. It never reads texts, files, costs, people or another client, and nothing can be changed with it.

What the answers look like is version 1. A field is only ever added within a version; a change of meaning is a new version beside it.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.core import content_index
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, row
from brain_nexus.core.commercial.common import audit_both, client_of, now_utc, sees_documents, words
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.rate_limit import note_authenticated

FLAG, ADDRESS, VERSION = "BN_CLIENT_INTERFACE", "/interface/v1", "1"
MAX_KEYS, MAX_PER_MINUTE, MAX_DAYS, PAGE = 5, 120, 366, 100
_KEY = re.compile(r"Bearer (bnk\.([a-z0-9][a-z0-9_-]{1,62})\.[A-Za-z0-9_-]{43})")
_COLS = "key_id, name, brand_id, per_minute, expires_at, created_by, created_at, last_used_at, revoked_at"
_NO_KEY = ClientError(401, "KEY_INVALID", "this key is unknown, has ended or was withdrawn")


def interface_on(env: Any = None) -> bool:
    return (os.environ if env is None else env).get(FLAG) == "1"


def _sha(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _cursor(at: datetime, content_id: str) -> str:
    return base64.urlsafe_b64encode(f"{at.isoformat()}|{content_id}".encode()).decode()


def _after(cursor: str) -> tuple[datetime, str]:
    try:
        at, _, cid = base64.urlsafe_b64decode(cursor.encode()).decode().partition("|")
        moment = datetime.fromisoformat(at)
        if moment.tzinfo is None or not cid:
            raise ValueError
        return moment, cid
    except (ValueError, binascii.Error):
        raise ClientError(422, "VALIDATION_FAILED", "cursor: use the next_cursor of the answer before") from None


class ClientInterface:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings = db, settings

    # ---- the client's administrator ----------------------------------------------------------------------------------------------
    @staticmethod
    def _admin(p: Principal) -> str:
        t = client_of(p)
        if not sees_documents(p):
            raise ClientError(403, "CLIENT_ADMIN_REQUIRED", "only the administrator of the client decides which systems read its data")
        return t

    @staticmethod
    def _view(conn: Any, tenant: str) -> dict[str, Any]:
        now = now_utc()
        brands = {r[0]: r[1] for r in conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id=:t AND status <> 'archived' ORDER BY name,"
                                                        " brand_id"), {"t": tenant})}
        items = [{**row(r), "brand_name": brands.get(r["brand_id"], r["brand_id"]),
                  "state": "withdrawn" if r["revoked_at"] else "ended" if r["expires_at"] <= now else "works"} for r in conn.execute(text(
                      f"SELECT {_COLS} FROM interface_keys WHERE tenant_id=:t ORDER BY created_at DESC LIMIT 50"), {"t": tenant}).mappings()]
        return {"on": interface_on(), "address": ADDRESS, "items": items, "brands": [{"brand_id": k, "name": v} for k, v in brands.items()],
                "most": {"keys": MAX_KEYS, "per_minute": MAX_PER_MINUTE, "days": MAX_DAYS}}

    def mine(self, p: Principal) -> dict[str, Any]:
        t = self._admin(p)
        with self.db.scoped(t) as conn:
            return self._view(conn, t)

    def make(self, p: Principal, b: dict[str, Any]) -> dict[str, Any]:
        """The only answer that holds the key itself."""
        t = self._admin(p)
        if not interface_on():
            raise ClientError(409, "INTERFACE_OFF", "the operator has not switched this on: no other system can read data")
        name = words(b["name"], "name", 3, 80)
        key = f"bnk.{t}.{secrets.token_urlsafe(32)}"
        if _KEY.fullmatch(f"Bearer {key}") is None:
            raise ClientError(409, "KEY_NOT_POSSIBLE", "no key can be made for the name of this client")
        with self.db.scoped(t) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"bn-interface-keys:{t}"})
            if conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": t}).scalar() != "active":
                raise ClientError(409, "CLIENT_NOT_ACTIVE", "the client is not active")
            if b["brand_id"] is not None and conn.execute(text("SELECT 1 FROM brands WHERE tenant_id=:t AND brand_id=:b AND status <> 'archived'"),
                                                          {"t": t, "b": b["brand_id"]}).first() is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            if conn.execute(text("SELECT count(*) FROM interface_keys WHERE tenant_id=:t AND revoked_at IS NULL AND expires_at > now()"),
                            {"t": t}).scalar_one() >= MAX_KEYS:
                raise ClientError(409, "TOO_MANY_KEYS", f"at most {MAX_KEYS} keys work at the same time; withdraw one first")
            kid = conn.execute(text("INSERT INTO interface_keys (tenant_id, brand_id, name, secret_sha256, per_minute, expires_at, created_by) VALUES"
                                    " (:t, :b, :n, :h, :m, :e, :a) RETURNING key_id"),
                               {"t": t, "b": b["brand_id"], "n": name, "h": _sha(key), "m": b["per_minute"], "a": p.actor_id,
                                "e": now_utc() + timedelta(days=b["days"])}).scalar_one()
            audit_both(conn, self.settings, t, p.actor_id, "interface.key_made", f"interface_key:{kid}",
                       {"name": name, "brand": b["brand_id"], "per_minute": b["per_minute"], "days": b["days"]})
            return {**self._view(conn, t), "key": key}

    def withdraw(self, p: Principal, key_id: str) -> dict[str, Any]:
        """Also while the interface is off: taking access away is always possible."""
        t = self._admin(p)
        with self.db.scoped(t) as conn:
            done = conn.execute(text("UPDATE interface_keys SET revoked_at=clock_timestamp(), revoked_by=:a WHERE tenant_id=:t AND key_id::text=:k AND"
                                     " revoked_at IS NULL RETURNING name"), {"t": t, "k": key_id, "a": p.actor_id}).scalar()
            if done is None:
                raise ClientError(404, "NOT_FOUND", "there is no such key that still works")
            audit_both(conn, self.settings, t, p.actor_id, "interface.key_withdrawn", f"interface_key:{key_id}", {"name": done})
            return self._view(conn, t)

    # ---- the other system --------------------------------------------------------------------------------------------------------
    def enter(self, authorization: str | None) -> dict[str, Any]:
        """Who asks, counted in one statement: two requests at once never pass the limit together."""
        m = _KEY.fullmatch(authorization or "")
        if m is None:
            raise _NO_KEY
        if not interface_on():
            raise ClientError(403, "INTERFACE_OFF", "the operator has not switched this on")
        a = {"t": m[2], "h": _sha(m[1])}
        valid = "tenant_id=:t AND secret_sha256=:h AND revoked_at IS NULL AND expires_at > clock_timestamp()"
        with self.db.scoped(m[2]) as conn:
            k = conn.execute(text(
                "UPDATE interface_keys SET used_in_minute = CASE WHEN minute >= date_trunc('minute', now()) THEN used_in_minute + 1 ELSE 1 END,"
                " minute = greatest(minute, date_trunc('minute', now())), last_used_at = now() WHERE " + valid +
                " AND NOT (minute IS NOT NULL AND minute >= date_trunc('minute', now()) AND used_in_minute >= per_minute)"
                " RETURNING key_id, tenant_id, brand_id, name, per_minute, used_in_minute, expires_at"), a).mappings().first()
            if k is None:
                limit = conn.execute(text(f"SELECT per_minute FROM interface_keys WHERE {valid}"), a).scalar()
                if limit is None:
                    raise _NO_KEY
                note_authenticated()  # a real key that asks too often: its own limit counts, not the one of its network address
                raise ClientError(429, "RATE_LIMITED", "this key has asked too often; wait for the next minute",
                                  {"per_minute": limit, "retry_after_seconds": 60 - datetime.now(timezone.utc).second})
            note_authenticated()
            active = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), a).scalar() == "active"
        if not active:
            raise ClientError(403, "CLIENT_SUSPENDED", "this client organization is suspended or archived")
        return dict(k)

    @staticmethod
    def about(k: dict[str, Any]) -> dict[str, Any]:
        return {"schema_version": VERSION, "client_id": k["tenant_id"], "brand_id": k["brand_id"], "key_name": k["name"],
                "expires_at": format_utc(k["expires_at"]), "per_minute": k["per_minute"],
                "left_in_this_minute": k["per_minute"] - k["used_in_minute"], "reads": ["pieces"]}

    def pieces(self, k: dict[str, Any], *, since: datetime | None, cursor: str | None, limit: int) -> dict[str, Any]:
        """In the order in which the index learned of a change (``indexed_at``; one writer per client at a time): a system that keeps the last
        cursor gets every later change, also one whose own time is older. A piece can come again without a difference."""
        from brain_nexus.core.content_items import ContentCenter

        if since is not None and since.tzinfo is None:
            raise ClientError(422, "VALIDATION_FAILED", "changed_since: name the time zone, for example with Z")
        t = k["tenant_id"]
        complete = content_index.refresh(ContentCenter(self.db, self.settings), t)
        at, cid = _after(cursor) if cursor else (None, "")
        with self.db.scoped(t) as conn:
            got = conn.execute(text(
                "SELECT content_id, brand_id, platform, format, title, language, status, archived, origin, release, created_at, updated_at, scheduled_at,"
                " indexed_at FROM content_index WHERE tenant_id=:t AND brand_id IS NOT NULL AND (CAST(:b AS text) IS NULL OR brand_id=:b) AND"
                " (CAST(:s AS timestamptz) IS NULL OR updated_at >= :s) AND (CAST(:at AS timestamptz) IS NULL OR (indexed_at, content_id) >"
                " (CAST(:at AS timestamptz), :c)) ORDER BY indexed_at, content_id LIMIT :n"), {"t": t, "b": k["brand_id"], "s": since, "at": at, "c": cid, "n": limit + 1}).mappings().all()
        items = [{**{x: r[x] for x in ("brand_id", "platform", "format", "title", "language", "status", "archived")}, "piece_id": r["content_id"],
                  "approved_for_publication": r["release"] == "APPROVED_FOR_PUBLICATION", "test_material": r["origin"] == "TEST_FIXTURE",
                  **{x: format_utc(r[x]) if r[x] else None for x in ("created_at", "updated_at", "scheduled_at")}} for r in got[:limit]]
        last = got[min(limit, len(got)) - 1] if got else None
        return {"schema_version": VERSION, "items": items, "more": len(got) > limit, "complete": complete,
                "next_cursor": _cursor(last["indexed_at"], last["content_id"]) if last else cursor}


__all__ = ["ADDRESS", "ClientInterface", "FLAG", "VERSION", "interface_on"]
