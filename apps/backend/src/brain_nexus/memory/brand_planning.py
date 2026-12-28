"""What a brand plans with (Mission 45; PROPOSED): events over several years, search words, and whether a subject is wanted all
year or in a season.

* Every entry is written by a person and names its source. **Another person** approves it; before that nothing uses it.
* A season may also be worked out from the platform's own figures: at least twelve months in a row, and only what a video earned
  after its first weeks, because every new video is watched most at the start. Such a proposal is confirmed by a person.
* Without a confirmed entry the answer is "not known". It is never a guess.
* An entry is never changed: it is withdrawn and written anew.

``topic_choice`` uses approved entries, the Context Passport of a task names them.
"""

from __future__ import annotations

import json
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, is_platform_admin, require_whole_brand, row
from brain_nexus.core.separation import own_accounts
from brain_nexus.core.taxonomy import audit_event, uuid_or_422
from brain_nexus.memory.learning_center import APPROVER_ROLES, PROPOSER_ROLES
from brain_nexus.publishing.calendar import topic_key

KINDS = {"event": "Event", "word": "Search word", "season": "All year or season"}
MONTHS = "January February March April May June July August September October November December".split()
INTENTS = {"learn": "to learn something", "compare": "to compare", "do": "to do something step by step", "find": "to find an address or a provider"}
PLACES = {"title": "the title", "description": "the description", "words": "the words of the piece", "article": "an article", "tags": "the tags"}
MOST_DATES, LONGEST, AHEAD = 12, 62, 10  # dates per event, days per date, years ahead
SAME = 0.75  # share of the words of the entry found in the topic
FIRST_WEEKS = 60  # days after the publication that say more about the video than about the season
MONTHS_NEEDED = 12
PEAK, FLAT = 1.5, 1.25  # a season: its months lie this far above the year; all year: no month lies further above it than this
_SELECT = ("SELECT e.*, (SELECT array_agg(d.decision) FROM brand_planning_decisions d WHERE d.entry_id = e.entry_id) AS decided, (SELECT jsonb_build_object("
           "'by', d.actor_id, 'at', d.created_at, 'note', d.note) FROM brand_planning_decisions d WHERE d.entry_id = e.entry_id ORDER BY d.created_at DESC LIMIT 1)"
           " AS last FROM brand_planning_entries e WHERE e.tenant_id = :t AND e.brand_id = :b")


def _state(decided: list[str] | None) -> str:
    return next((s for s in ("withdrawn", "rejected", "approved") if s in (decided or ())), "waiting")


def _words(s: str) -> set[str]:
    return set(topic_key(s.replace("_", " ")).split())


def about(entry: dict[str, Any], subject: str, more: tuple[str, ...] = ()) -> bool:
    """Most words of the entry are in the subject; an entry of one or two words needs all of them."""
    theirs = _words(entry["title"])
    mine = _words(subject) | {w for m in more for w in _words(m)}
    both = len(theirs & mine)
    return bool(theirs) and (both == len(theirs) or (len(theirs) > 2 and both / len(theirs) >= SAME))


def _day(s: str) -> str:
    return f"{int(s[3:])} {MONTHS[int(s[:2]) - 1]}"


def in_season(from_day: str, to_day: str, today: date) -> bool:
    now = today.strftime("%m-%d")
    return from_day <= now <= to_day if from_day <= to_day else now >= from_day or now <= to_day  # over the new year


def near(entry: dict[str, Any], today: date) -> dict[str, str] | None:
    """The date of an event that is coming (within its lead time) or running."""
    for d in entry["dates"]:
        if date.fromisoformat(d["from"]) - timedelta(days=entry["lead_days"]) <= today <= date.fromisoformat(d["to"]):
            return d
    return None


# ---- reading for the work of the agents ------------------------------------------------------------------------------------------
def approved(db: Any, tenant: str, brand: str, language: str | None = None) -> list[dict[str, Any]]:
    """Every approved entry in force. ``language``: search words and events of another language stay out."""
    with db.scoped(tenant, brand) as conn:
        rows = [row(r) for r in conn.execute(text(_SELECT + " ORDER BY e.created_at DESC LIMIT 1000"), {"t": tenant, "b": brand}).mappings()]
    return [{**r, "entry_id": str(r["entry_id"]), "ref": f"plan:{r['entry_id']}"} for r in rows
            if _state(r["decided"]) == "approved" and (language is None or r["language"] == language[:2])]


def for_topic(entries: list[dict[str, Any]], topic: str, more: tuple[str, ...] = (), today: date | None = None) -> list[dict[str, Any]]:
    """The approved entries that say something about this topic today, each with what it says and how it counts (0 to 1, or
    None: it is known and changes nothing)."""
    today, out = today or datetime.now(timezone.utc).date(), []
    for e in entries:
        if not about(e, topic, more):
            continue
        if e["kind"] == "event":
            d = near(e, today)
            if d is None:
                continue
            said, counts = f"{e['title']} is from {d['from']} to {d['to']}", 1.0
        elif e["kind"] == "word":
            said, counts = f"people look for '{e['title']}' {INTENTS[e['intent']]}; meant for {PLACES[e['place']]}", 1.0
        elif e["all_year"]:
            said, counts = f"{e['title']} is wanted all year", None
        else:
            now = in_season(e["from_day"], e["to_day"], today)
            said, counts = f"{e['title']} is {'in' if now else 'out of'} season ({_day(e['from_day'])} to {_day(e['to_day'])})", 1.0 if now else 0.0
        out.append({"ref": e["ref"], "entry_id": e["entry_id"], "kind": e["kind"], "title": e["title"], "says": said, "counts": counts, "source": e["source"],
                    "approved_by": e["last"]["by"]})
    return out


def seasons(db: Any, tenant: str, brand: str, subjects: list[str], today: date | None = None) -> list[dict[str, Any]]:
    """All year, seasonal or not known, for each subject, in the order asked."""
    today = today or datetime.now(timezone.utc).date()
    with db.scoped(tenant, brand) as conn:
        rows = [row(r) for r in conn.execute(text(_SELECT + " AND e.kind = 'season' ORDER BY e.created_at DESC"), {"t": tenant, "b": brand}).mappings()]
    out = []
    for s in subjects:
        fit = sorted((r for r in rows if about(r, s)), key=lambda r: -len(_words(r["title"])))
        e = next((r for r in fit if _state(r["decided"]) == "approved"), None)
        waiting = any(_state(r["decided"]) == "waiting" for r in fit)
        base = {"subject": s, "state": "not_known", "from_day": None, "to_day": None, "in_season": None, "source": None, "basis": None, "confirmed_by": None,
                "confirmed_at": None, "waiting": waiting, "text": "Not known." + (" An entry waits to be confirmed." if waiting else "")}
        if e is not None:
            base |= {"source": e["source"], "basis": e["basis"], "confirmed_by": e["last"]["by"], "confirmed_at": e["last"]["at"], "waiting": False}
            if e["all_year"]:
                base |= {"state": "all_year", "text": "Wanted all year."}
            else:
                now = in_season(e["from_day"], e["to_day"], today)
                base |= {"state": "seasonal", "from_day": e["from_day"], "to_day": e["to_day"], "in_season": now,
                         "text": f"Seasonal, {_day(e['from_day'])} to {_day(e['to_day'])}. {'In season now.' if now else 'Not in season now.'}"}
        out.append(base)
    return out


# ---- a season from figures ----------------------------------------------------------------------------------------------------------
def from_months(months: dict[str, float]) -> dict[str, Any]:
    """``months``: "2026-01" -> views per day and video. Needs twelve months in a row; says all year, a season, or that the
    figures do not carry either."""
    keys = sorted(months)
    run: list[str] = []
    for k in keys:  # the newest unbroken stretch
        y, m = int(k[:4]), int(k[5:])
        before = f"{y - (m == 1)}-{(m - 2) % 12 + 1:02d}"
        run = [*run, k] if run and run[-1] == before else [k]
    if len(run) < MONTHS_NEEDED:
        return {"state": "too_few", "months": len(run), "text": f"There are figures for {len(run)} months in a row; at least {MONTHS_NEEDED} are needed."}
    by: dict[int, list[float]] = defaultdict(list)
    for k in run:
        by[int(k[5:])].append(months[k])
    mean = {m: sum(v) / len(v) for m, v in by.items()}
    year = sum(mean.values()) / 12
    if year <= 0:
        return {"state": "unclear", "months": len(run), "text": "Nobody watched these pieces after their first weeks, so nothing can be said."}
    if max(mean.values()) <= FLAT * year:
        return {"state": "all_year", "months": len(run), "text": "No month stands out: the pieces were watched evenly over the year."}
    high = {m for m in mean if mean[m] >= PEAK * year}
    starts = [m for m in high if (m - 2) % 12 + 1 not in high]
    if len(starts) != 1 or len(high) > 6:
        return {"state": "unclear", "months": len(run), "text": "Some months stand out, but they do not form one season. A person has to say it."}
    first = starts[0]
    last = (first + len(high) - 2) % 12 + 1
    end = {2: 29, 4: 30, 6: 30, 9: 30, 11: 30}.get(last, 31)
    return {"state": "seasonal", "months": len(run), "from_day": f"{first:02d}-01", "to_day": f"{last:02d}-{end}",
            "text": f"From {MONTHS[first - 1]} to {MONTHS[last - 1]} the pieces were watched at least {PEAK} times as much as over the whole year."}


def monthly(conn: Any, tenant: str, brand: str, subject: str) -> tuple[dict[str, float], int]:
    """Views per day and video in each whole month, of really published videos about the subject, without their first weeks."""
    rows = conn.execute(text(
        "SELECT DISTINCT ON (s.video_id, s.period_start) s.video_id, s.period_start, s.period_end, s.metrics ->> 'views' AS views, j.content ->> 'title' AS title,"
        " (SELECT min(e.created_at) FROM publication_job_events e WHERE e.job_id = j.job_id AND e.state = 'PUBLISHED') AS published FROM youtube_analytics_snapshots s JOIN publication_jobs j ON j.platform_ref = s.video_id AND j.tenant_id = s.tenant_id"
        " AND j.brand_id = s.brand_id WHERE s.tenant_id = :t AND s.brand_id = :b AND s.level = 'video' AND s.source = 'analytics_api' AND NOT s.synthetic AND NOT"
        " j.synthetic AND j.state = 'PUBLISHED' AND s.period_start = date_trunc('month', s.period_start)::date AND s.period_end = (date_trunc('month', s.period_start)"
        " + interval '1 month - 1 day')::date ORDER BY s.video_id, s.period_start, s.revision DESC"), {"t": tenant, "b": brand}).mappings()
    got: dict[str, list[float]] = defaultdict(list)
    videos = set()
    for r in rows:
        if r["views"] is None or not r["published"] or not about({"title": subject}, r["title"] or ""):
            continue
        if r["period_start"] < r["published"].date() + timedelta(days=FIRST_WEEKS):
            continue
        videos.add(r["video_id"])
        got[r["period_start"].strftime("%Y-%m")].append(float(r["views"]) / ((r["period_end"] - r["period_start"]).days + 1))
    return {k: round(sum(v) / len(v), 4) for k, v in got.items()}, len(videos)


# ---- entries ------------------------------------------------------------------------------------------------------------------------
def _dates(given: list[dict[str, Any]], today: date) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for d in given:
        a, b = d["from"], d["to"]
        if b < a or (b - a).days > LONGEST:
            raise ClientError(422, "VALIDATION_FAILED", f"an event ends after it starts and lasts at most {LONGEST} days")
        if not today.year - 1 <= a.year <= today.year + AHEAD:
            raise ClientError(422, "VALIDATION_FAILED", f"dates lie between last year and {AHEAD} years ahead")
        out.append({"from": a.isoformat(), "to": b.isoformat()})
    out.sort(key=lambda x: x["from"])
    if not 1 <= len(out) <= MOST_DATES or any(x["to"] >= y["from"] for x, y in zip(out, out[1:], strict=False)):
        raise ClientError(422, "VALIDATION_FAILED", f"an event has 1 to {MOST_DATES} dates that do not overlap")
    if out[-1]["to"] < today.isoformat():
        raise ClientError(422, "VALIDATION_FAILED", "every date of this event is over")
    return out


def _authors(r: dict[str, Any]) -> set[str]:
    """Who may not approve it: who wrote it and, for a season worked out from figures, who asked for it. A season that nobody asked
    for (written by the system alone) is approved by anybody with the right."""
    return {a for a in (r["created_by"], (r["figures"] or {}).get("asked_by")) if a}


class BrandPlanning:
    def __init__(self, center: Any, clock: Any = None):
        self.center, self.db, self.settings = center, center.db, center.settings
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def _scope(self, p: Principal, tenant_id: str | None, brand_id: str, *, write: bool = False, approve: bool = False) -> tuple[str, str]:
        tenant, brand = self.center._scope(p, "brand", tenant_id, brand_id)
        if (write or approve) and (is_client(p) or not p.human):
            raise ClientError(403, "FORBIDDEN", "a person of the team is needed")
        if write and not (p.roles & PROPOSER_ROLES or is_platform_admin(p)):
            raise ClientError(403, "FORBIDDEN", "an editor, a publisher or an administrator is needed")
        if approve and not (p.roles & APPROVER_ROLES or is_platform_admin(p)):
            raise ClientError(403, "APPROVER_REQUIRED", "approving needs a person who may approve")
        if write or approve:
            require_whole_brand(p)
        return tenant, brand

    def _view(self, r: dict[str, Any], own: bool) -> dict[str, Any]:
        state, today = _state(r["decided"]), self.clock().date()
        coming = near(r, today) if r["kind"] == "event" else None
        return {**{k: r[k] for k in ("kind", "title", "language", "dates", "lead_days", "all_year", "from_day", "to_day", "intent", "place", "source", "remark", "basis", "created_by",
                                     "created_at")},
                "entry_id": str(r["entry_id"]), "kind_label": KINDS[r["kind"]], "figures": r["figures"], "state": state,
                "decided_by": (r["last"] or {}).get("by"), "decided_at": (r["last"] or {}).get("at"), "note": (r["last"] or {}).get("note"),
                "now": state == "approved" and (coming is not None or r["kind"] == "word" or (r["kind"] == "season" and (r["all_year"] or in_season(
                    r["from_day"], r["to_day"], today)))),
                "own": own}

    def view(self, p: Principal, brand_id: str, tenant_id: str | None = None) -> dict[str, Any]:
        tenant, brand = self._scope(p, tenant_id, brand_id)
        if is_client(p):
            raise ClientError(403, "FORBIDDEN", "only the team of the platform plans here")
        with self.db.scoped(tenant, brand) as conn:
            rows = [row(r) for r in conn.execute(text(_SELECT + " ORDER BY e.created_at DESC LIMIT 500"), {"t": tenant, "b": brand}).mappings()]
            mine = own_accounts(conn, tenant, p, {a for r in rows for a in _authors(r)})
        return {"tenant_id": tenant, "brand_id": brand, "items": [self._view(r, bool(_authors(r) & mine)) for r in rows],
                "can_write": p.human and bool(p.roles & PROPOSER_ROLES or is_platform_admin(p)), "can_approve": p.human and bool(p.roles & APPROVER_ROLES or is_platform_admin(p))}

    def seasons(self, p: Principal, brand_id: str, subjects: list[str], tenant_id: str | None = None) -> dict[str, Any]:
        tenant, brand = self._scope(p, tenant_id, brand_id)
        items = seasons(self.db, tenant, brand, subjects, self.clock().date())
        return {"brand_id": brand, "items": [{**i, "confirmed_by": None} for i in items] if is_client(p) else items}

    def add(self, p: Principal, b: dict[str, Any]) -> dict[str, Any]:
        from brain_nexus.agents.central_brain.trade_calls import is_trade_call

        tenant, brand = self._scope(p, b.get("tenant_id"), b["brand_id"], write=True)
        kind, title = b["kind"], " ".join(b["title"].split())
        if is_trade_call(title):
            raise ClientError(422, "TRADE_CALL", "This reads like a call to buy or sell. That is never used.")
        season = b.get("season") or {}
        if (kind == "event") != bool(b.get("dates")) or (kind == "season") != bool(season):
            raise ClientError(422, "VALIDATION_FAILED", "an event needs dates; a season says all year or from when to when; a search word needs neither")
        if any((kind == "word") != bool(b.get(k)) for k in ("intent", "place")):
            raise ClientError(422, "VALIDATION_FAILED", "a search word says what people want with it and where it is meant for")
        dates = _dates(b["dates"], self.clock().date()) if kind == "event" else []
        return self._insert(p, tenant, brand, {"kind": kind, "title": title, "language": b["language"], "dates": dates,
                                               "lead_days": (b.get("lead_days") if b.get("lead_days") is not None else 21) if kind == "event" else None,
                                               "all_year": season["all_year"] if season else None, "from_day": season.get("from_day"), "to_day": season.get("to_day"),
                                               "intent": b.get("intent"), "place": b.get("place"),
                                               "source": b["source"].strip(), "remark": (b.get("remark") or "").strip() or None, "basis": "person", "figures": None})

    def from_figures(self, p: Principal, b: dict[str, Any]) -> dict[str, Any]:
        """Work a season out from stored figures. It waits for a person like every other entry."""
        tenant, brand = self._scope(p, b.get("tenant_id"), b["brand_id"], write=True)
        subject = " ".join(b["title"].split())
        with self.db.scoped(tenant, brand) as conn:
            months, videos = monthly(conn, tenant, brand, subject)
        got = from_months(months)
        if got["state"] not in ("all_year", "seasonal"):
            raise ClientError(409, "FIGURES_DO_NOT_CARRY", got["text"])
        return self._insert(p, tenant, brand, {"kind": "season", "title": subject, "language": b["language"], "dates": [], "lead_days": None,
                                               "all_year": got["state"] == "all_year", "from_day": got.get("from_day"), "to_day": got.get("to_day"),
                                               "intent": None, "place": None,
                                               "source": f"Figures of the platform: {videos} {'video' if videos == 1 else 'videos'}, {got['months']} months", "remark": got["text"], "basis": "figures",
                                               "figures": {"months": [{"month": m, "views": v} for m, v in sorted(months.items())], "videos": videos, "asked_by": p.actor_id}}, by="system:figures")

    def _insert(self, p: Principal, tenant: str, brand: str, e: dict[str, Any], by: str | None = None) -> dict[str, Any]:
        eid = uuid.uuid4()
        with self.db.scoped(tenant, brand) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('planning:' || :b))"), {"b": brand})
            for r in conn.execute(text(_SELECT + " AND e.kind = :k AND e.language = :l"), {"t": tenant, "b": brand, "k": e["kind"], "l": e["language"]}).mappings():
                if topic_key(r["title"]) == topic_key(e["title"]) and _state(r["decided"]) in ("waiting", "approved"):
                    raise ClientError(409, "ALREADY_THERE", "This is there already. Withdraw it first when it should change.")
            conn.execute(text("INSERT INTO brand_planning_entries (entry_id, tenant_id, brand_id, kind, title, language, dates, lead_days, all_year, from_day, to_day,"
                              " intent, place, source, remark, basis, figures, created_by) VALUES (:i, :t, :b, :kind, :title, :language, CAST(:dates AS jsonb), :lead_days, :all_year,"
                              " :from_day, :to_day, :intent, :place, :source, :remark, :basis, CAST(:figures AS jsonb), :a)"),
                         {**e, "i": eid, "t": tenant, "b": brand, "a": by or p.actor_id, "dates": json.dumps(e["dates"]),
                          "figures": json.dumps(e["figures"]) if e["figures"] else None})
            self._audit(conn, p, tenant, brand, "planning.entry_added", str(eid), {"kind": e["kind"], "basis": e["basis"]})
            return self._one(conn, p, tenant, brand, str(eid))

    def _one(self, conn: Any, p: Principal, tenant: str, brand: str, entry_id: str) -> dict[str, Any]:
        r = conn.execute(text(_SELECT + " AND e.entry_id = CAST(:i AS uuid)"), {"t": tenant, "b": brand, "i": entry_id}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "entry not found")
        e = row(r)
        return self._view(e, bool(own_accounts(conn, tenant, p, _authors(e))))

    def decide(self, p: Principal, entry_id: str, b: dict[str, Any]) -> dict[str, Any]:
        """``approved`` and ``rejected`` need a person who may approve, and not the one who wrote it or asked for it; ``withdrawn`` an editor."""
        what = b["decision"]
        tenant, brand = self._scope(p, b.get("tenant_id"), b["brand_id"], write=what == "withdrawn", approve=what != "withdrawn")
        eid = str(uuid_or_422(entry_id, "entry_id"))
        with self.db.scoped(tenant, brand) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('planning-entry:' || :e))"), {"e": eid})
            now = self._one(conn, p, tenant, brand, eid)
            if now["state"] in ("rejected", "withdrawn") or (now["state"] == "approved" and what != "withdrawn"):
                raise ClientError(409, "DECIDED_ALREADY", "This entry was decided already.")
            if what != "withdrawn" and now["own"]:
                raise ClientError(403, "SECOND_PERSON", "Another person decides about your entry.")
            try:
                with conn.begin_nested():
                    conn.execute(text("INSERT INTO brand_planning_decisions (decision_id, entry_id, tenant_id, brand_id, decision, note, actor_id) VALUES (:i,"
                                      " CAST(:e AS uuid), :t, :b, :d, :n, :a)"), {"i": uuid.uuid4(), "e": eid, "t": tenant, "b": brand, "d": what, "n": b["note"].strip(),
                                                                                  "a": p.actor_id})
            except DBAPIError as e:
                raise ClientError(409, "DECIDED_ALREADY", "This entry was decided already.") from e
            self._audit(conn, p, tenant, brand, f"planning.entry_{what}", eid, {})
            return self._one(conn, p, tenant, brand, eid)

    def _audit(self, conn: Any, p: Principal, tenant: str, brand: str, event: str, ref: str, detail: dict[str, Any]) -> None:
        audit_event(conn, self.settings, tenant=tenant, brand=brand, actor=p.actor_id, event_type=event, ref=ref, detail=detail)


__all__ = ["BrandPlanning", "KINDS", "about", "approved", "for_topic", "from_months", "in_season", "monthly", "near", "seasons"]
