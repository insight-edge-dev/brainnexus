"""Content calendar + scheduling-preparation store (sandbox, pre-T00).

Deterministic code owns every state change here (never an agent): entry status transitions, slot and
topic uniqueness, rescheduling, cancellation, schedule-intent persistence with conflict checks.
Each change writes an append-only ``calendar_events`` row and an HMAC-chained ``audit_log`` row in the
same transaction. Publishing is not part of this module: a schedule intent is only ever PREPARED,
CANCELLED or SUPERSEDED, and the database pins ``publish_state`` to NOT_PUBLISHED.

Scope is limited to the authorized planning channels (7 WhatsApp + 3 YouTube per brand).
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core import audit, content_strategy
from brain_nexus.core.contracts import EventStatus, format_utc
from brain_nexus.infra.db import Database

PLATFORMS = ("whatsapp", "youtube")
DEFAULT_TIMEZONE = "UTC"  # sandbox default; set the real channel timezone in the posting configuration
DEFAULT_CONFIG = {"whatsapp": {"posts_per_week": 7, "slots": ("09:00",)},
                  "youtube": {"posts_per_week": 3, "slots": ("18:00",)}}
DEFAULT_MIN_GAP_MINUTES = 60
APPROVAL_MAX_AGE_DAYS = 14  # sandbox rule: older approvals are stale for scheduling (W14 gate)
SLOT = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
STOP = frozenset("a an and the of in on for to with about how what why your our is are do i you basic basics".split())

TERMINAL = frozenset({"CANCELLED", "DISCARDED"})
TRANSITIONS: dict[str, frozenset[str]] = {
    "PROPOSED": frozenset({"PLANNED", "DISCARDED", "CANCELLED"}),
    "PLANNED": frozenset({"DRAFTING", "CANCELLED"}),
    "DRAFTING": frozenset({"AWAITING_APPROVAL", "PLANNED", "CANCELLED"}),
    "AWAITING_APPROVAL": frozenset({"APPROVED", "REJECTED", "CANCELLED"}),
    "REJECTED": frozenset({"DRAFTING", "CANCELLED"}),
    "APPROVED": frozenset({"SCHEDULE_PREPARED", "REJECTED", "CANCELLED"}),  # REJECTED: approval revoked (W26)
    "SCHEDULE_PREPARED": frozenset({"APPROVED", "CANCELLED"}),
    "CANCELLED": frozenset(),
    "DISCARDED": frozenset(),
}
ENTRY_COLUMNS = (
    "entry_id, tenant_id, brand_id, property_id, channel_id, platform, planned_date, slot_local, timezone, topic,"
    " topic_key, angle, category, format, priority, financial, trend_origin, knowledge_item_ids, knowledge_tags,"
    " status, source, source_execution_id, decision_sha256, plan_approval_id, content_execution_id, approval_id,"
    " schedule_execution_id, last_error, version, created_by, synthetic, created_at, updated_at,"
    " language, test_run, strategy_ref")
INTENT_COLUMNS = (
    "intent_id, tenant_id, brand_id, entry_id, channel_id, platform, approval_id, asset_sha256, scheduled_at, timezone,"
    " local_time, idempotency_key, state, publish_state, manual_only, retry_plan, preflight, execution_id,"
    " cancel_reason, created_by, synthetic, created_at, updated_at")


class CalendarError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


# ---- pure helpers ----------------------------------------------------------------------------------
def topic_key(topic: str) -> str:
    """Order-insensitive normalized topic used for duplicate prevention."""
    toks = sorted({t for t in re.findall(r"[a-z0-9\u0900-\u097f]+", topic.lower()) if t not in STOP and len(t) > 1})
    return " ".join(toks)[:200] or topic.strip().lower()[:200]


def check_timezone(tz: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise CalendarError(422, "INVALID_TIMEZONE", f"unknown IANA timezone {tz!r}") from e


def parse_date(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except ValueError as e:
        raise CalendarError(422, "VALIDATION_FAILED", f"invalid date {s!r} (YYYY-MM-DD)") from e


def local_to_utc(day: date, slot: str, tz: str) -> tuple[datetime, tuple[str, ...]]:
    """Local wall time -> UTC instant. A time skipped by a DST change is refused; an ambiguous time (DST
    fall-back) resolves to the first occurrence and says so."""
    if not SLOT.match(slot):
        raise CalendarError(422, "VALIDATION_FAILED", f"invalid slot {slot!r} (HH:MM, 24h)")
    zone = check_timezone(tz)
    hh, mm = (int(x) for x in slot.split(":"))
    naive = datetime.combine(day, time(hh, mm))
    first, second = naive.replace(tzinfo=zone, fold=0), naive.replace(tzinfo=zone, fold=1)
    notes: list[str] = []
    back = first.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)
    if back != naive:
        raise CalendarError(422, "NONEXISTENT_LOCAL_TIME",
                            f"{day} {slot} does not exist in {tz} (daylight-saving gap); choose another slot")
    if first.utcoffset() != second.utcoffset():
        notes.append(f"ambiguous local time in {tz} (daylight-saving overlap): first occurrence used")
    return first.astimezone(timezone.utc), tuple(notes)


def clashes(rows: Iterable[dict[str, Any]], gaps: dict[str, int]) -> dict[str, list[str]]:
    """``{entry_id: [entries on the same channel that are nearer than its smallest gap]}``, from the stored times."""
    by: dict[str, list[tuple[datetime, str]]] = {}
    for e in rows:
        if e["status"] in TERMINAL:
            continue
        try:
            at = local_to_utc(parse_date(str(e["planned_date"])), e["slot_local"], e["timezone"])[0]
        except CalendarError:
            continue  # a stored time that does not exist has no instant to compare
        by.setdefault(e["channel_id"], []).append((at, str(e["entry_id"])))
    out: dict[str, list[str]] = {}
    for channel, times in by.items():
        times.sort()
        gap = timedelta(minutes=gaps.get(channel, DEFAULT_MIN_GAP_MINUTES))
        for i, (at, one) in enumerate(times):
            for later, other in times[i + 1:]:
                if later != at and later - at >= gap:
                    break
                out.setdefault(one, []).append(other)
                out.setdefault(other, []).append(one)
    return out


def check_transition(old: str, new: str) -> None:
    if new not in TRANSITIONS.get(old, frozenset()):
        raise CalendarError(409, "ILLEGAL_TRANSITION", f"calendar entry cannot go from {old} to {new}")


def _iso(v: Any) -> Any:
    if isinstance(v, datetime):
        return format_utc(v)
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    return v


def _row(r: Any) -> dict[str, Any]:
    return {k: (list(v) if isinstance(v, (list, tuple)) else _iso(v)) for k, v in dict(r).items()}


# ---- store -----------------------------------------------------------------------------------------
@dataclass
class CalendarStore:
    db: Database
    settings: Settings

    def _audit(self, conn: Connection, tenant_id: str, brand_id: str, actor: str, event_type: str, ref: str,
               detail: dict[str, Any], correlation_id: str, ok: bool = True) -> None:
        env = audit.audit_envelope(
            tenant_id=tenant_id, brand_id=brand_id, property_id=None, actor_id=actor, event_type=event_type,
            task_id=ref, correlation_id=correlation_id, idempotency_key=f"{ref}:{event_type}:{uuid.uuid4()}",
            payload_ref=f"calendar:{ref}", status=EventStatus.accepted if ok else EventStatus.rejected)
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    def _event(self, conn: Connection, tenant_id: str, brand_id: str, actor: str, kind: str, payload: dict[str, Any],
               *, entry_id: Any = None, intent_id: Any = None, from_status: str | None = None,
               to_status: str | None = None, correlation_id: str = "calendar") -> None:
        conn.execute(text(
            "INSERT INTO calendar_events (tenant_id, brand_id, entry_id, intent_id, kind, from_status, to_status,"
            " actor_id, payload) VALUES (:t, :b, :e, :i, :k, :f, :s, :a, CAST(:p AS jsonb))"),
            {"t": tenant_id, "b": brand_id, "e": entry_id, "i": intent_id, "k": kind, "f": from_status,
             "s": to_status, "a": actor, "p": json.dumps(payload, default=str)})
        self._audit(conn, tenant_id, brand_id, actor, f"calendar.{kind}", str(entry_id or intent_id or brand_id),
                    {**payload, "from": from_status, "to": to_status}, correlation_id)

    # ---- posting configuration ----------------------------------------------------------------
    def config(self, tenant_id: str, brand_id: str, channels: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Effective config for each authorized channel: stored values or documented sandbox defaults."""
        from brain_nexus.agents.central_brain import brand_voice

        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = {r["channel_id"]: dict(r) for r in conn.execute(text(
                "SELECT channel_id, platform, timezone, posts_per_week, slots, min_gap_minutes, quiet_from, quiet_to, updated_by, updated_at"
                " FROM channel_schedule_config WHERE brand_id=:b"), {"b": brand_id}).mappings()}
            home = brand_voice.timezone_of(conn, tenant_id, brand_id) or DEFAULT_TIMEZONE  # Mission 45: the brand's time
        out = []
        for c in channels:
            r = rows.get(c["channel_id"])
            d = DEFAULT_CONFIG[c["platform"]]
            out.append({"channel_id": c["channel_id"], "platform": c["platform"], "label": c.get("label"),
                        "timezone": r["timezone"] if r else home,
                        "posts_per_week": r["posts_per_week"] if r else d["posts_per_week"],
                        "slots": list(r["slots"]) if r else list(d["slots"]),
                        "min_gap_minutes": r["min_gap_minutes"] if r else DEFAULT_MIN_GAP_MINUTES,
                        "quiet_from": r["quiet_from"] if r else None, "quiet_to": r["quiet_to"] if r else None,
                        "source": "configured" if r else "sandbox_default",
                        "updated_by": r["updated_by"] if r else None})
        return out

    def set_config(self, tenant_id: str, brand_id: str, actor: str, channel: dict[str, Any], *, tz: str,
                   posts_per_week: int, slots: list[str], correlation_id: str, **sent: Any) -> None:
        """``sent``: ``min_gap_minutes``, ``quiet_from`` and ``quiet_to``, as far as the request names them. What it does not name stays as it
        is stored; quiet hours end only when they are sent as empty (None)."""
        check_timezone(tz)
        if not slots or len(slots) > 6 or any(not SLOT.match(s) for s in slots) or len(set(slots)) != len(slots):
            raise CalendarError(422, "VALIDATION_FAILED", "slots: 1-6 distinct HH:MM values")
        if not 0 <= posts_per_week <= 21:
            raise CalendarError(422, "VALIDATION_FAILED", "posts_per_week must be 0..21")
        with self.db.scoped(tenant_id, brand_id) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('channel-config:' || :k))"), {"k": f"{tenant_id}/{brand_id}/{channel['channel_id']}"})
            stored = conn.execute(text("SELECT min_gap_minutes, quiet_from, quiet_to FROM channel_schedule_config WHERE tenant_id=:t AND"
                                       " brand_id=:b AND channel_id=:c"),
                                  {"t": tenant_id, "b": brand_id, "c": channel["channel_id"]}).mappings().first()
            whole = {"min_gap_minutes": DEFAULT_MIN_GAP_MINUTES, "quiet_from": None, "quiet_to": None, **(stored or {}), **sent}
            self._write_config(conn, tenant_id, brand_id, actor, channel, tz=tz, posts_per_week=posts_per_week, slots=slots,
                               correlation_id=correlation_id, **whole)

    def _write_config(self, conn: Connection, tenant_id: str, brand_id: str, actor: str, channel: dict[str, Any], *, tz: str,
                      posts_per_week: int, slots: list[str], min_gap_minutes: int, correlation_id: str,
                      quiet_from: str | None, quiet_to: str | None) -> None:
        from brain_nexus.publishing.day_limit import in_quiet

        if (quiet_from is None) != (quiet_to is None) or quiet_from is not None and quiet_from == quiet_to or any(
                q is not None and not SLOT.match(q) for q in (quiet_from, quiet_to)):
            raise CalendarError(422, "VALIDATION_FAILED", "quiet hours have a first and a last time (HH:MM) that differ, or neither")
        if (bad := [s for s in slots if in_quiet(s, quiet_from, quiet_to)]):
            raise CalendarError(422, "SLOT_IN_QUIET_HOURS", f"the posting time {', '.join(bad)} is in the quiet hours")
        conn.execute(text(
            "INSERT INTO channel_schedule_config (tenant_id, brand_id, channel_id, platform, timezone, posts_per_week,"
            " slots, min_gap_minutes, quiet_from, quiet_to, updated_by) VALUES (:t, :b, :c, :p, :tz, :n, :s, :g, :qf, :qt, :a)"
            " ON CONFLICT (tenant_id, brand_id, channel_id) DO UPDATE SET timezone=:tz, posts_per_week=:n,"
            " slots=:s, min_gap_minutes=:g, quiet_from=:qf, quiet_to=:qt, updated_by=:a, updated_at=now()"),
            {"t": tenant_id, "b": brand_id, "c": channel["channel_id"], "p": channel["platform"], "tz": tz,
             "n": posts_per_week, "s": sorted(slots), "g": min_gap_minutes, "a": actor,
             "qf": quiet_from, "qt": quiet_to})
        self._event(conn, tenant_id, brand_id, actor, "config_updated",
                    {"channel_id": channel["channel_id"], "timezone": tz, "posts_per_week": posts_per_week,
                     "slots": sorted(slots), "min_gap_minutes": min_gap_minutes, "quiet_from": quiet_from,
                     "quiet_to": quiet_to}, correlation_id=correlation_id)

    # ---- entries --------------------------------------------------------------------------------
    def list_entries(self, tenant_id: str, brand_id: str | None, *, start: date | None = None,
                     end: date | None = None, channel_id: str | None = None,
                     include_inactive: bool = True) -> list[dict[str, Any]]:
        q = f"SELECT {ENTRY_COLUMNS} FROM content_calendar_entries WHERE tenant_id=:t AND NOT test_run"
        params: dict[str, Any] = {"t": tenant_id}
        for cond, key, val in (("brand_id=:b", "b", brand_id), ("planned_date>=:s", "s", start),
                               ("planned_date<=:e", "e", end), ("channel_id=:c", "c", channel_id)):
            if val is not None:
                q += f" AND {cond}"
                params[key] = val
        if not include_inactive:
            q += " AND status NOT IN ('CANCELLED','DISCARDED')"
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text(q + " ORDER BY planned_date, slot_local, channel_id"), params).mappings().all()
        return [_row(r) for r in rows]

    def get_entry(self, tenant_id: str, brand_id: str | None, entry_id: str) -> dict[str, Any] | None:
        try:
            eid = uuid.UUID(entry_id)
        except ValueError:
            return None
        with self.db.scoped(tenant_id, brand_id) as conn:
            r = conn.execute(text(f"SELECT {ENTRY_COLUMNS} FROM content_calendar_entries WHERE entry_id=:e"),
                             {"e": eid}).mappings().first()
        if r is None or (brand_id is not None and r["brand_id"] != brand_id):
            return None
        return _row(r)

    def _locked(self, conn: Connection, entry_id: str) -> dict[str, Any]:
        r = conn.execute(text(f"SELECT {ENTRY_COLUMNS} FROM content_calendar_entries WHERE entry_id=:e FOR UPDATE"),
                         {"e": uuid.UUID(entry_id)}).mappings().first()
        if r is None:
            raise CalendarError(404, "NOT_FOUND", "calendar entry not found")
        return dict(r)

    def insert_entries(self, tenant_id: str, brand_id: str, actor: str, entries: list[dict[str, Any]], *,
                       status: str, source: str, correlation_id: str, **links: Any) -> list[str]:
        """Inserts all entries or none (one transaction). Slot/topic collisions raise CONFLICT. An entry without a language
        is in the language of its brand (Mission 45)."""
        from brain_nexus.agents.central_brain import brand_voice

        ids: list[str] = []
        try:
            with self.db.scoped(tenant_id, brand_id) as conn:
                try:
                    home = brand_voice.piece_language(conn, tenant_id, brand_id) if any(not e.get("language") for e in entries) else None
                except ValueError as ex:
                    raise CalendarError(409, "LANGUAGE_UNSUPPORTED", str(ex)) from None
                for e in entries:
                    eid = uuid.UUID(e["entry_id"]) if e.get("entry_id") else uuid.uuid4()
                    exists = conn.execute(text("SELECT 1 FROM content_calendar_entries WHERE entry_id=:e"),
                                          {"e": eid}).first()
                    if exists:  # idempotent replay of the same decision
                        ids.append(str(eid))
                        continue
                    day = parse_date(e["planned_date"])
                    plan = content_strategy.in_force(conn, tenant_id, brand_id, day)  # Mission 44: the version of that day
                    never = content_strategy.avoided(plan, e["topic"])
                    if never:
                        raise CalendarError(409, "TOPIC_AVOIDED", f"the approved content strategy avoids '{never}'; '{e['topic']}'"
                                            " cannot be planned")
                    conn.execute(text(
                        "INSERT INTO content_calendar_entries (entry_id, tenant_id, brand_id, property_id, channel_id,"
                        " platform, planned_date, slot_local, timezone, topic, topic_key, angle, category, format,"
                        " priority, financial, trend_origin, knowledge_item_ids, knowledge_tags, status, source,"
                        " source_execution_id, decision_sha256, plan_approval_id, created_by, language, test_run, strategy_ref) VALUES (:e, :t, :b, :p,"
                        " :c, :pl, :d, :s, :tz, :to, :tk, :an, :ca, :f, :pr, :fi, :tr, :ki, :kt, :st, :so, :sx, :ds,"
                        " :pa, :by, :la, :te, :sr)"),
                        {"e": eid, "t": tenant_id, "b": brand_id, "p": e.get("property_id"), "c": e["channel_id"],
                         "pl": e["platform"], "d": day, "s": e["slot_local"],
                         "tz": e["timezone"], "to": e["topic"], "tk": e.get("topic_key") or topic_key(e["topic"]),
                         "an": e.get("angle"), "ca": e.get("category", "general"), "f": e["format"],
                         "pr": int(e.get("priority", 3)), "fi": bool(e.get("financial")),
                         "tr": bool(e.get("trend_origin")), "ki": list(e.get("knowledge_item_ids", [])),
                         "kt": list(e.get("knowledge_tags", [])), "st": status, "so": source,
                         "sx": links.get("source_execution_id"), "ds": links.get("decision_sha256"),
                         "pa": links.get("plan_approval_id"), "by": actor, "la": e.get("language") or home,
                         "te": bool(e.get("test_run")), "sr": plan["ref"] if plan else None})
                    self._event(conn, tenant_id, brand_id, actor, "entry_created",
                                {"source": source, **({"test_run": True} if e.get("test_run") else {}),
                                 "topic": e["topic"], "channel_id": e["channel_id"],
                                 "planned_date": e["planned_date"], "slot_local": e["slot_local"],
                                 "source_execution_id": str(links.get("source_execution_id") or "")},
                                entry_id=eid, to_status=status, correlation_id=correlation_id)
                    ids.append(str(eid))
        except IntegrityError as ex:
            raise CalendarError(409, "CALENDAR_CONFLICT",
                                "slot already taken or topic already planned on this channel") from ex
        return ids

    def transition(self, tenant_id: str, brand_id: str, entry_id: str, new: str, *, actor: str, reason: str,
                   fields: dict[str, Any] | None = None, expected_version: int | None = None,
                   correlation_id: str = "calendar", request: str | None = None) -> dict[str, Any]:
        """``request``: the idempotency key of the request that asks for this step (``started_by``)."""
        allowed = {"content_execution_id", "approval_id", "schedule_execution_id", "last_error", "plan_approval_id"}
        fields = fields or {}
        if set(fields) - allowed:
            raise ValueError(f"fields not settable: {set(fields) - allowed}")
        with self.db.scoped(tenant_id, brand_id) as conn:
            row = self._locked(conn, entry_id)
            if expected_version is not None and row["version"] != expected_version:
                raise CalendarError(409, "VERSION_CONFLICT", "calendar entry changed; reload and retry")
            check_transition(row["status"], new)
            sets = ", ".join(f"{k}=:{k}" for k in fields)
            conn.execute(text("UPDATE content_calendar_entries SET status=:st, version=version+1, updated_at=now()"
                              + (f", {sets}" if sets else "") + " WHERE entry_id=:e"),
                         {"st": new, "e": row["entry_id"], **fields})
            self._event(conn, tenant_id, brand_id, actor, "status_changed", {"reason": reason, **{
                k: str(v) for k, v in fields.items()}, **({"request": request[:300]} if request else {})},
                entry_id=row["entry_id"], from_status=row["status"], to_status=new, correlation_id=correlation_id)
            return _row(self._locked(conn, entry_id))

    def started_by(self, tenant_id: str, brand_id: str, entry_id: str, status: str, request: str) -> bool:
        """Did this very request bring the entry into the status it is in? (its worker died right after)"""
        with self.db.scoped(tenant_id, brand_id) as conn:
            last = conn.execute(text("SELECT to_status, payload->>'request' AS request FROM calendar_events WHERE entry_id=:e AND"
                                     " to_status IS NOT NULL ORDER BY event_id DESC LIMIT 1"), {"e": uuid.UUID(entry_id)}).first()
        return last is not None and (last[0], last[1]) == (status, request[:300])

    def reschedule(self, tenant_id: str, brand_id: str, entry_id: str, *, actor: str, planned_date: str,
                   slot_local: str, tz: str, expected_version: int, correlation_id: str,
                   follow: Callable[[Connection, datetime], list[str]] | None = None) -> dict[str, Any]:
        """``follow`` moves the publications of the entry in the same transaction: both get the new time or none."""
        day = parse_date(planned_date)
        at, _ = local_to_utc(day, slot_local, tz)  # validates slot + timezone (refuses DST-gap times)
        if at <= datetime.now(timezone.utc):
            raise CalendarError(422, "SLOT_IN_PAST", "this time has passed; choose a later one")
        try:
            with self.db.scoped(tenant_id, brand_id) as conn:
                row = self._locked(conn, entry_id)
                if row["status"] in TERMINAL:
                    raise CalendarError(409, "ILLEGAL_TRANSITION", f"a {row['status']} entry cannot be rescheduled")
                if row["version"] != expected_version:
                    raise CalendarError(409, "VERSION_CONFLICT", "calendar entry changed; reload and retry")
                status = row["status"]
                if status == "SCHEDULE_PREPARED":  # the prepared intent no longer matches: supersede it
                    conn.execute(text("UPDATE schedule_intents SET state='SUPERSEDED', cancel_reason=:r, updated_at=now()"
                                      " WHERE entry_id=:e AND state='PREPARED'"),
                                 {"e": row["entry_id"], "r": "entry rescheduled"})
                    status = "APPROVED"
                conn.execute(text(
                    "UPDATE content_calendar_entries SET planned_date=:d, slot_local=:s, timezone=:tz, status=:st,"
                    " version=version+1, updated_at=now() WHERE entry_id=:e"),
                    {"d": day, "s": slot_local, "tz": tz, "st": status, "e": row["entry_id"]})
                jobs = follow(conn, at) if follow else []
                self._event(conn, tenant_id, brand_id, actor, "rescheduled",
                            {"from": {"date": str(row["planned_date"]), "slot": row["slot_local"], "tz": row["timezone"]},
                             "to": {"date": planned_date, "slot": slot_local, "tz": tz},
                             "schedule_superseded": row["status"] == "SCHEDULE_PREPARED", **({"publications": jobs} if jobs else {})},
                            entry_id=row["entry_id"], from_status=row["status"], to_status=status,
                            correlation_id=correlation_id)
                return _row(self._locked(conn, entry_id))
        except IntegrityError as ex:
            raise CalendarError(409, "CALENDAR_CONFLICT", "another active entry already uses that channel slot") from ex

    def cancel_entry(self, tenant_id: str, brand_id: str, entry_id: str, *, actor: str, reason: str,
                     correlation_id: str, follow: Callable[[Connection], list[str]] | None = None) -> dict[str, Any]:
        """``follow`` cancels the publications of the entry in the same transaction."""
        with self.db.scoped(tenant_id, brand_id) as conn:
            row = self._locked(conn, entry_id)
            check_transition(row["status"], "CANCELLED")
            jobs = follow(conn) if follow else []
            conn.execute(text("UPDATE schedule_intents SET state='CANCELLED', cancel_reason=:r, updated_at=now()"
                              " WHERE entry_id=:e AND state='PREPARED'"), {"e": row["entry_id"], "r": reason})
            conn.execute(text("UPDATE content_calendar_entries SET status='CANCELLED', version=version+1,"
                              " updated_at=now() WHERE entry_id=:e"), {"e": row["entry_id"]})
            self._event(conn, tenant_id, brand_id, actor, "cancelled",
                        {"reason": reason, **({"publications": jobs} if jobs else {})}, entry_id=row["entry_id"],
                        from_status=row["status"], to_status="CANCELLED", correlation_id=correlation_id)
            return _row(self._locked(conn, entry_id))

    def by_link(self, tenant_id: str, brand_id: str | None, column: str, value: str) -> list[dict[str, Any]]:
        if column not in {"approval_id", "plan_approval_id", "content_execution_id"}:
            raise ValueError(column)
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text(f"SELECT {ENTRY_COLUMNS} FROM content_calendar_entries WHERE {column}=:v"),
                                {"v": uuid.UUID(value)}).mappings().all()
        return [_row(r) for r in rows]

    def events(self, tenant_id: str, brand_id: str | None, entry_id: str) -> list[dict[str, Any]]:
        with self.db.scoped(tenant_id, brand_id) as conn:
            rows = conn.execute(text(
                "SELECT event_id, kind, from_status, to_status, actor_id, payload, intent_id, created_at"
                " FROM calendar_events WHERE entry_id=:e ORDER BY event_id"), {"e": uuid.UUID(entry_id)}).mappings()
            return [_row(r) for r in rows]

    # ---- schedule intents -----------------------------------------------------------------------
    def intents(self, tenant_id: str, brand_id: str | None, *, channel_id: str | None = None,
                entry_id: str | None = None, prepared_only: bool = False) -> list[dict[str, Any]]:
        q = f"SELECT {INTENT_COLUMNS} FROM schedule_intents WHERE tenant_id=:t"
        params: dict[str, Any] = {"t": tenant_id}
        if brand_id is not None:
            q += " AND brand_id=:b"
            params["b"] = brand_id
        if channel_id is not None:
            q += " AND channel_id=:c"
            params["c"] = channel_id
        if entry_id is not None:
            q += " AND entry_id=:e"
            params["e"] = uuid.UUID(entry_id)
        if prepared_only:
            q += " AND state='PREPARED'"
        with self.db.scoped(tenant_id, brand_id) as conn:
            return [_row(r) for r in conn.execute(text(q + " ORDER BY scheduled_at"), params).mappings()]

    def prepare_intent(self, tenant_id: str, brand_id: str, actor: str, intent: dict[str, Any], *,
                       min_gap_minutes: int, correlation_id: str) -> tuple[dict[str, Any], bool]:
        """Idempotent on ``idempotency_key``. Re-checks the channel gap under a per-channel lock, so two
        concurrent preparations cannot both take nearby slots. Returns (intent, created)."""
        at = datetime.fromisoformat(intent["scheduled_at_utc"].replace("Z", "+00:00"))
        try:
            with self.db.scoped(tenant_id, brand_id) as conn:
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('schedule:' || :t || ':' || :c))"),
                             {"t": tenant_id, "c": intent["channel_id"]})
                prior = conn.execute(text(f"SELECT {INTENT_COLUMNS} FROM schedule_intents WHERE tenant_id=:t AND"
                                          " idempotency_key=:k"), {"t": tenant_id, "k": intent["idempotency_key"]}
                                     ).mappings().first()
                if prior is not None:
                    return _row(prior), False
                entry = self._locked(conn, intent["entry_id"])
                if entry["status"] != "APPROVED":
                    raise CalendarError(409, "NOT_APPROVED", f"entry is {entry['status']}, not APPROVED")
                gap = timedelta(minutes=min_gap_minutes)
                clash = conn.execute(text(
                    "SELECT intent_id, scheduled_at FROM schedule_intents WHERE channel_id=:c AND state='PREPARED'"
                    " AND scheduled_at > :lo AND scheduled_at < :hi"),
                    {"c": intent["channel_id"], "lo": at - gap, "hi": at + gap}).first()
                if clash is not None:
                    raise CalendarError(409, "SCHEDULE_CONFLICT",
                                        f"another prepared schedule on this channel is within {min_gap_minutes} min")
                iid = uuid.uuid4()
                conn.execute(text(
                    "INSERT INTO schedule_intents (intent_id, tenant_id, brand_id, entry_id, channel_id, platform,"
                    " approval_id, asset_sha256, scheduled_at, timezone, local_time, idempotency_key, state,"
                    " manual_only, retry_plan, preflight, execution_id, created_by) VALUES (:i, :t, :b, :e, :c, :p,"
                    " :a, :h, :at, :tz, :lt, :k, 'PREPARED', :m, CAST(:rp AS jsonb), CAST(:pf AS jsonb), :x, :by)"),
                    {"i": iid, "t": tenant_id, "b": brand_id, "e": entry["entry_id"], "c": intent["channel_id"],
                     "p": entry["platform"], "a": uuid.UUID(intent["approval_id"]), "h": intent["asset_sha256"],
                     "at": at, "tz": intent["timezone"], "lt": intent["local_time"], "k": intent["idempotency_key"],
                     "m": bool(intent.get("manual_only")), "rp": json.dumps(intent["retry_plan"]),
                     "pf": json.dumps(intent.get("preflight", {})), "x": intent.get("execution_id"), "by": actor})
                conn.execute(text("UPDATE content_calendar_entries SET status='SCHEDULE_PREPARED', version=version+1,"
                                  " schedule_execution_id=:x, updated_at=now() WHERE entry_id=:e"),
                             {"x": intent.get("execution_id"), "e": entry["entry_id"]})
                self._event(conn, tenant_id, brand_id, actor, "schedule_prepared",
                            {"scheduled_at_utc": intent["scheduled_at_utc"], "local_time": intent["local_time"],
                             "timezone": intent["timezone"], "publish_state": "NOT_PUBLISHED",
                             "idempotency_key": intent["idempotency_key"]},
                            entry_id=entry["entry_id"], intent_id=iid, from_status="APPROVED",
                            to_status="SCHEDULE_PREPARED", correlation_id=correlation_id)
                row = conn.execute(text(f"SELECT {INTENT_COLUMNS} FROM schedule_intents WHERE intent_id=:i"),
                                   {"i": iid}).mappings().one()
                return _row(row), True
        except IntegrityError as ex:
            raise CalendarError(409, "SCHEDULE_CONFLICT", "slot or entry already has a prepared schedule") from ex

    def cancel_intent(self, tenant_id: str, brand_id: str | None, intent_id: str, *, actor: str, reason: str,
                      correlation_id: str) -> dict[str, Any]:
        try:
            iid = uuid.UUID(intent_id)
        except ValueError as e:
            raise CalendarError(404, "NOT_FOUND", "schedule not found") from e
        with self.db.scoped(tenant_id, brand_id) as conn:
            row = conn.execute(text(f"SELECT {INTENT_COLUMNS} FROM schedule_intents WHERE intent_id=:i FOR UPDATE"),
                               {"i": iid}).mappings().first()
            if row is None or (brand_id is not None and row["brand_id"] != brand_id):
                raise CalendarError(404, "NOT_FOUND", "schedule not found")
            if row["state"] != "PREPARED":
                raise CalendarError(409, "ILLEGAL_TRANSITION", f"schedule is {row['state']}")
            conn.execute(text("UPDATE schedule_intents SET state='CANCELLED', cancel_reason=:r, updated_at=now()"
                              " WHERE intent_id=:i"), {"i": iid, "r": reason})
            entry = self._locked(conn, str(row["entry_id"]))
            if entry["status"] == "SCHEDULE_PREPARED":
                conn.execute(text("UPDATE content_calendar_entries SET status='APPROVED', version=version+1,"
                                  " updated_at=now() WHERE entry_id=:e"), {"e": entry["entry_id"]})
            self._event(conn, row["tenant_id"], row["brand_id"], actor, "schedule_cancelled", {"reason": reason},
                        entry_id=row["entry_id"], intent_id=iid, from_status=entry["status"],
                        to_status="APPROVED" if entry["status"] == "SCHEDULE_PREPARED" else entry["status"],
                        correlation_id=correlation_id)
            return _row(conn.execute(text(f"SELECT {INTENT_COLUMNS} FROM schedule_intents WHERE intent_id=:i"),
                                     {"i": iid}).mappings().one())


__all__ = ["CalendarStore", "CalendarError", "clashes", "local_to_utc", "topic_key", "check_timezone", "TRANSITIONS",
           "DEFAULT_CONFIG", "DEFAULT_TIMEZONE", "APPROVAL_MAX_AGE_DAYS", "PLATFORMS"]
