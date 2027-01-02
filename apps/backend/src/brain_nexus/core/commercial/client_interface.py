"""Another system of a client reads the client's own records (T43, V4C24; migrations 0096 and 0103). Switched off by default:
``BN_CLIENT_INTERFACE=1`` opens it.

The client's administrator makes a key per system: for every brand or for one, with an end and a number of requests per minute. The key is
shown once, only its hash is stored, and withdrawing it counts from the next request on. It ends for good when the person who made it is
no longer an administrator of the whole client. What a key may do is chosen when it is made: read the list of pieces, read the counted
results, read the calendar, or ask for a piece of content. It never reads texts, files, costs, people or another client; it changes
nothing, and what it asks for waits for a person like the wish of anybody else.

What the answers look like is version 1. A field is only ever added within a version; a change of meaning is a new version beside it.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.core import content_index
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, row
from brain_nexus.core.commercial.common import audit_both, client_of, now_utc, sees_documents, words
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.notifications import notify
from brain_nexus.core.rate_limit import note_authenticated

FLAG, ADDRESS, VERSION = "BN_CLIENT_INTERFACE", "/interface/v1", "1"
MAX_KEYS, MAX_PER_MINUTE, MAX_DAYS, PAGE = 5, 120, 366, 100
MAY = {"pieces": "read the list of pieces", "results": "read counted results", "calendar": "read the calendar", "ask": "ask for a piece of content"}
MAX_CALENDAR_DAYS, MAX_OPEN_WISHES = 92, 20
REMIND_DAYS = (14, 7, 3, 1)  # a key ends: the client hears it this many days before
LEFT = "system:maker-left"
# the person who made the key still is an administrator of the whole client: in the team list, and in the membership behind the sign-in
_STILL = """((CASE WHEN EXISTS (SELECT 1 FROM client_team_members m WHERE m.tenant_id=k.tenant_id AND m.actor_id=k.created_by) THEN EXISTS (
 SELECT 1 FROM client_team_members m WHERE m.tenant_id=k.tenant_id AND m.actor_id=k.created_by AND m.status='active' AND 'tenant_admin'=ANY(m.roles)
 AND m.brand_id IS NULL AND m.access_mode <> 'selected' AND (m.access_expires_at IS NULL OR m.access_expires_at > clock_timestamp()))
 ELSE NOT EXISTS (SELECT 1 FROM tenants t WHERE t.tenant_id=k.tenant_id AND t.settings->>'team_roster_required'='true') END)
 AND (NOT EXISTS (SELECT 1 FROM tenant_memberships s WHERE s.tenant_id=k.tenant_id AND s.actor_id=k.created_by) OR EXISTS (
 SELECT 1 FROM tenant_memberships s WHERE s.tenant_id=k.tenant_id AND s.actor_id=k.created_by AND s.active AND s.brand_id IS NULL
 AND 'tenant_admin'=ANY(s.roles) AND NOT EXISTS (SELECT 1 FROM users u WHERE u.user_id=s.user_id AND u.disabled_at IS NOT NULL)
 AND NOT EXISTS (SELECT 1 FROM tenant_account_status a WHERE a.tenant_id=s.tenant_id AND a.user_id=s.user_id AND a.status <> 'active'))))"""
_KEY = re.compile(r"Bearer (bnk\.([a-z0-9][a-z0-9_-]{1,62})\.[A-Za-z0-9_-]{43})")
_COLS = "key_id, name, brand_id, per_minute, may, expires_at, created_by, created_at, last_used_at, revoked_at, revoked_by"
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

    def settle(self, conn: Any, tenant: str) -> int:
        """Ends the keys whose maker left or lost the role. For good: whoever comes back makes a new one."""
        gone = conn.execute(text("UPDATE interface_keys k SET revoked_at=clock_timestamp(), revoked_by=:l WHERE k.tenant_id=:t AND k.revoked_at IS NULL"
                                 f" AND k.expires_at > clock_timestamp() AND NOT {_STILL} RETURNING k.key_id, k.name"), {"t": tenant, "l": LEFT}).all()
        for kid, name in gone:
            audit_both(conn, self.settings, tenant, LEFT, "interface.key_ended", f"interface_key:{kid}", {"name": name, "why": "the maker left or lost the role"})
            notify(conn, tenant, "interface.key_ended", "warning", f"The key of {name} has ended",
                   "The person who made it is no longer an administrator. Another administrator can make a new one under Your Data.",
                   "interface_key", str(kid), dedup_key=f"interface-key-left:{kid}")
        return len(gone)

    def remind(self, conn: Any, tenant: str) -> int:
        """Says once per step that a key ends soon."""
        told = 0
        for kid, name, end in conn.execute(text("SELECT key_id, name, expires_at FROM interface_keys WHERE tenant_id=:t AND revoked_at IS NULL AND"
                                                " expires_at > clock_timestamp() AND expires_at <= clock_timestamp() + make_interval(days => :d) AND"
                                                " created_at < clock_timestamp() - interval '1 day'"), {"t": tenant, "d": max(REMIND_DAYS)}).all():
            step = min(d for d in REMIND_DAYS if end <= now_utc() + timedelta(days=d))
            told += notify(conn, tenant, "interface.key_ends_soon", "warning", f"The key of {name} ends on {end:%d %b %Y}",
                           "Make a new key under Your Data and put it into that system before this day. A key cannot be made longer.",
                           "interface_key", str(kid), dedup_key=f"interface-key-ends:{kid}:{step}") is not None
        return told

    @staticmethod
    def _view(conn: Any, tenant: str) -> dict[str, Any]:
        now = now_utc()
        used: dict[str, list[dict[str, Any]]] = {}
        for r in conn.execute(text("SELECT key_id, day, asked, refused FROM interface_key_days WHERE tenant_id=:t AND day > :d ORDER BY day DESC"),
                              {"t": tenant, "d": now.date() - timedelta(days=30)}):
            used.setdefault(str(r.key_id), []).append({"day": r.day.isoformat(), "asked": r.asked, "refused": r.refused})
        brands = {r[0]: r[1] for r in conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id=:t AND status <> 'archived' ORDER BY name,"
                                                        " brand_id"), {"t": tenant})}
        items = [{**row(r), "brand_name": brands.get(r["brand_id"], r["brand_id"]),
                  "state": "maker_left" if r["revoked_by"] == LEFT else "withdrawn" if r["revoked_at"] else "ended" if r["expires_at"] <= now else "works",
                  "ends_soon": r["revoked_at"] is None and now < r["expires_at"] <= now + timedelta(days=max(REMIND_DAYS)), "used": used.get(str(r["key_id"]), [])}
                 for r in conn.execute(text(
                      f"SELECT {_COLS} FROM interface_keys WHERE tenant_id=:t ORDER BY created_at DESC LIMIT 50"), {"t": tenant}).mappings()]
        return {"on": interface_on(), "address": ADDRESS, "items": items, "brands": [{"brand_id": k, "name": v} for k, v in brands.items()],
                "most": {"keys": MAX_KEYS, "per_minute": MAX_PER_MINUTE, "days": MAX_DAYS}}

    def mine(self, p: Principal) -> dict[str, Any]:
        t = self._admin(p)
        with self.db.scoped(t) as conn:
            self.settle(conn, t)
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
            self.settle(conn, t)
            if conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": t}).scalar() != "active":
                raise ClientError(409, "CLIENT_NOT_ACTIVE", "the client is not active")
            if b["brand_id"] is not None and conn.execute(text("SELECT 1 FROM brands WHERE tenant_id=:t AND brand_id=:b AND status <> 'archived'"),
                                                          {"t": t, "b": b["brand_id"]}).first() is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            if conn.execute(text("SELECT count(*) FROM interface_keys WHERE tenant_id=:t AND revoked_at IS NULL AND expires_at > now()"),
                            {"t": t}).scalar_one() >= MAX_KEYS:
                raise ClientError(409, "TOO_MANY_KEYS", f"at most {MAX_KEYS} keys work at the same time; withdraw one first")
            kid = conn.execute(text("INSERT INTO interface_keys (tenant_id, brand_id, name, secret_sha256, per_minute, may, expires_at, created_by) VALUES"
                                    " (:t, :b, :n, :h, :m, :may, :e, :a) RETURNING key_id"),
                               {"t": t, "b": b["brand_id"], "n": name, "h": _sha(key), "m": b["per_minute"], "a": p.actor_id, "may": sorted(set(b["may"])),
                                "e": now_utc() + timedelta(days=b["days"])}).scalar_one()
            if self.settle(conn, t):  # whoever makes a key that would end at once hears it now
                raise ClientError(409, "MAKER_NOT_ADMIN", "the team list does not name you as an administrator of the whole client")
            audit_both(conn, self.settings, t, p.actor_id, "interface.key_made", f"interface_key:{kid}",
                       {"name": name, "brand": b["brand_id"], "per_minute": b["per_minute"], "days": b["days"], "may": sorted(set(b["may"]))})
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
    def enter(self, authorization: str | None, need: str | None = None) -> dict[str, Any]:
        """Who asks, counted in one statement: two requests at once never pass the limit together. What is counted stays, also for a refusal."""
        m = _KEY.fullmatch(authorization or "")
        if m is None:
            raise _NO_KEY
        if not interface_on():
            raise ClientError(403, "INTERFACE_OFF", "the operator has not switched this on")
        a = {"t": m[2], "h": _sha(m[1])}
        valid = "k.tenant_id=:t AND k.secret_sha256=:h AND k.revoked_at IS NULL AND k.expires_at > clock_timestamp()"
        limit = None
        with self.db.scoped(m[2]) as conn:
            k = conn.execute(text(
                "UPDATE interface_keys k SET used_in_minute = CASE WHEN minute >= date_trunc('minute', now()) THEN used_in_minute + 1 ELSE 1 END,"
                f" minute = greatest(minute, date_trunc('minute', now())), last_used_at = now() WHERE {valid} AND {_STILL}"
                " AND NOT (minute IS NOT NULL AND minute >= date_trunc('minute', now()) AND used_in_minute >= per_minute)"
                " RETURNING key_id, tenant_id, brand_id, name, per_minute, used_in_minute, expires_at, may"), a).mappings().first()
            if k is None:
                late = conn.execute(text(f"SELECT key_id, per_minute FROM interface_keys k WHERE {valid} AND {_STILL}"), a).first()
                if late is None:
                    if conn.execute(text(f"SELECT 1 FROM interface_keys k WHERE {valid}"), a).first():
                        self.settle(conn, m[2])
                else:
                    limit = late.per_minute
                    self._count(conn, m[2], late.key_id, refused=1)
            else:
                self._count(conn, m[2], k["key_id"], refused=0)
            active = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), a).scalar() == "active"
        if k is None and limit is None:
            raise _NO_KEY
        note_authenticated()  # a real key: its own limit counts, not the one of its network address
        if k is None:
            raise ClientError(429, "RATE_LIMITED", "this key has asked too often; wait for the next minute",
                              {"per_minute": limit, "retry_after_seconds": 60 - datetime.now(timezone.utc).second})
        if not active:
            raise ClientError(403, "CLIENT_SUSPENDED", "this client organization is suspended or archived")
        if need is not None and need not in k["may"]:
            raise ClientError(403, "NOT_FOR_THIS_KEY", f"this key may not {MAY[need]}; the administrator of the client makes one that may")
        return dict(k)

    @staticmethod
    def _count(conn: Any, tenant: str, key_id: Any, *, refused: int) -> None:
        conn.execute(text("INSERT INTO interface_key_days AS d (key_id, tenant_id, day, asked, refused) VALUES (:k, :t, :day, 1, :r) ON CONFLICT (key_id, day)"
                          " DO UPDATE SET asked=d.asked + 1, refused=d.refused + :r"), {"k": key_id, "t": tenant, "day": now_utc().date(), "r": refused})

    @staticmethod
    def about(k: dict[str, Any]) -> dict[str, Any]:
        may = [x for x in MAY if x in k["may"]]
        return {"schema_version": VERSION, "client_id": k["tenant_id"], "brand_id": k["brand_id"], "key_name": k["name"],
                "expires_at": format_utc(k["expires_at"]), "per_minute": k["per_minute"],
                "left_in_this_minute": k["per_minute"] - k["used_in_minute"], "reads": [x for x in may if x != "ask"], "may_ask_for_content": "ask" in may}

    def results(self, k: dict[str, Any], analytics: Any, days: int) -> dict[str, Any]:
        """The stored figures of what was published, counted from the confirmed publication; this measures nothing itself."""
        from brain_nexus.publishing.look_back import LookBack

        t, back, items = k["tenant_id"], LookBack(self.db, self.settings, analytics), []
        with self.db.scoped(t) as conn:
            brands = [k["brand_id"]] if k["brand_id"] else list(conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id=:t ORDER BY brand_id"), {"t": t}).scalars())
        for b in brands:
            with self.db.scoped(t, b) as conn:
                items += [{**{x: r[x] for x in ("platform", "format", "title", "published_at", "period_start", "period_end", "metrics")}, "publication_id": r["job_id"],
                           "brand_id": b, "state": "no_figures" if r["state"] == "no_platform_figures" else r["state"], "practice": r["synthetic"],
                           "visits": sum(x["visits"] for x in r["results"]) if r["results"] else None,
                           "results": sum(x["results"] for x in r["results"]) if r["results"] else None} for r in back.figures(conn, t, b, days)]
        items.sort(key=lambda x: (x["published_at"], x["publication_id"]), reverse=True)
        return {"schema_version": VERSION, "days": days, "items": items[:500], "complete": len(items) <= 500}

    def calendar(self, k: dict[str, Any], start: date, end: date) -> dict[str, Any]:
        """What is planned, and the pieces with a time at which they go out. A plan is no promise and publishes nothing."""
        from brain_nexus.core.content_items import ContentCenter

        if not start <= end <= start + timedelta(days=MAX_CALENDAR_DAYS):
            raise ClientError(422, "VALIDATION_FAILED", f"from and to: at most {MAX_CALENDAR_DAYS} days, the first day first")
        t = k["tenant_id"]
        complete = content_index.refresh(ContentCenter(self.db, self.settings), t)
        a = {"t": t, "b": k["brand_id"], "s": start, "e": end}
        with self.db.scoped(t) as conn:
            plans = conn.execute(text(
                "SELECT entry_id::text AS entry_id, brand_id, platform, planned_date, slot_local, timezone, topic, format, lower(status) AS status FROM content_calendar_entries"
                " WHERE tenant_id=:t AND NOT test_run AND (CAST(:b AS text) IS NULL OR brand_id=:b) AND planned_date BETWEEN :s AND :e AND status NOT IN"
                " ('CANCELLED', 'DISCARDED', 'REJECTED') ORDER BY planned_date, slot_local, entry_id LIMIT 1000"), a).mappings().all()
            pieces = conn.execute(text(
                "SELECT content_id, brand_id, platform, format, title, status, scheduled_at FROM content_index WHERE tenant_id=:t AND brand_id IS NOT NULL AND NOT"
                " archived AND (CAST(:b AS text) IS NULL OR brand_id=:b) AND scheduled_at >= :s AND scheduled_at < CAST(:e AS date) + 1 ORDER BY scheduled_at,"
                " content_id LIMIT 1000"), a).mappings().all()
        return {"schema_version": VERSION, "from": start.isoformat(), "to": end.isoformat(), "complete": complete and len(plans) < 1000 and len(pieces) < 1000,
                "planned": [{**r, "planned_date": r["planned_date"].isoformat()} for r in plans],
                "scheduled": [{**{x: r[x] for x in ("brand_id", "platform", "format", "title", "status")}, "piece_id": r["content_id"],
                               "scheduled_at": format_utc(r["scheduled_at"])} for r in pieces]}

    def ask(self, k: dict[str, Any], b: dict[str, Any], idem: str | None) -> tuple[bool, dict[str, Any]]:
        """A wish for a piece: it waits for an editor of the client, starts nothing and costs nothing. The same key of a request is one wish."""
        from brain_nexus.core.content_items import ContentCenter
        from brain_nexus.core.content_requests import ContentRequests

        idem = (idem or "").strip()
        if not 1 <= len(idem) <= 120:
            raise ClientError(400, "IDEMPOTENCY_KEY_REQUIRED", "send an Idempotency-Key of up to 120 characters: a repeated request is then no second wish")
        brand = k["brand_id"] or b["brand_id"]
        if b["brand_id"] not in (None, brand):
            raise ClientError(404, "NOT_FOUND", "brand not found")
        if brand is None:
            raise ClientError(422, "BRAND_REQUIRED", "name the brand this is for")
        made, rid = ContentRequests(ContentCenter(self.db, self.settings)).submit_from_system(
            k["tenant_id"], brand, system=str(k["name"]), prefix=f"interface:{k['key_id']}:", idem=idem, most_open=MAX_OPEN_WISHES,
            **{x: b[x] for x in ("topic", "details", "fmt", "wanted_by", "language")})
        return made, self.wish(k, rid)

    def wish(self, k: dict[str, Any], request_id: str) -> dict[str, Any]:
        """How a wish of this key stands. A wish of a person or of another key is not found."""
        with self.db.scoped(k["tenant_id"]) as conn:
            r = conn.execute(text("SELECT request_id, brand_id, topic, format, state, decision_note, content_id, created_at, decided_at FROM client_content_requests WHERE"
                                  " tenant_id=:t AND request_id::text=:r AND starts_with(idempotency_key, :p)"),
                             {"t": k["tenant_id"], "r": request_id, "p": f"interface:{k['key_id']}:"}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "this key asked for no such piece")
        x = row(r)
        return {"schema_version": VERSION, "request_id": x["request_id"], "brand_id": x["brand_id"], "topic": x["topic"], "format": x["format"],
                "state": {"SUBMITTED": "waiting", "ACCEPTED": "accepted", "DECLINED": "declined", "CANCELLED": "withdrawn"}[x["state"]],
                "reason": x["decision_note"] if x["state"] == "DECLINED" else None, "piece_id": x["content_id"], "asked_at": x["created_at"], "decided_at": x["decided_at"]}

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


__all__ = ["ADDRESS", "ClientInterface", "FLAG", "MAY", "VERSION", "interface_on"]
