"""How each published video did beside comparable ones, and what the figures give reason to test (Mission 45, addendum part 17;
UI criterion 28; PROPOSED).

A figure alone says little: an older video had more time, a Short is watched otherwise than a long video. So every video is
looked at over the same number of days after its own publication, and only beside videos of the same channel and format.

* The **place** of a video and the middle value of its group are given from ``ENOUGH`` measured videos on; before that the
  page says how many are missing.
* A **difference** between two groups (time of day, length, language ...) is shown only when it is larger than chance usually
  makes it, with the number of videos on both sides. It is a reason for a question, never a cause and never a change: somebody
  turns it into a planned comparison or a learning proposal, and another person decides about that. Each says how sure it is
  (many looks at the same videos find some differences by chance) and which person has the next step.
* The figures are the platform's own, unchanged. What was not reported stays ``None`` and is left out of every group.
  Practice videos and real ones are never in one group.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from statistics import NormalDist, median
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.work_people import WORK_ROLES, people
from brain_nexus.publishing import made_public
from brain_nexus.publishing.conversions import current
from brain_nexus.publishing.progress import called_back
from brain_nexus.publishing.progress import private as hidden
from brain_nexus.publishing.youtube.analytics import ANALYTICS_METRICS, LIVE, SNAKE, YouTubeAnalytics, state_of
from brain_nexus.publishing.youtube.connections import YouTubeError
from brain_nexus.publishing.youtube.weak_part import weak

WINDOWS = (7, 28)
CHANCE = 0.05  # a difference that chance makes more often than this is not named
ENOUGH = 5  # measured videos in a group before a place or a difference is named
PER_CALL = 25  # videos one request asks the platform about
METRICS = tuple(SNAKE[m] for m in ANALYTICS_METRICS)
RANKED = tuple(m for m in METRICS if m != "subscribers_lost")  # for this one more is not better
WATCHED = ("views", "average_view_duration_seconds")  # the figures a difference is looked for in
STATES = {
    "measured": "The figures of these days are stored.",
    "running": "These days are not over yet.",
    "not_fetched": "The days are over. Nobody has fetched the figures yet.",
    "private": "This video was uploaded as private. When it became public is not recorded, so its days cannot be counted.",
    "withdrawn": "This video was removed from the platform after a mistake. It is not compared.",
}


def part_of_day(at: datetime) -> str:
    return "in the morning" if 5 <= at.hour < 12 else "in the afternoon" if 12 <= at.hour < 17 else "in the evening" if 17 <= at.hour < 22 else "at night"


def length_of(seconds: float | None) -> str | None:
    if seconds is None:
        return None
    return "up to 30 seconds long" if seconds <= 30 else "31 to 60 seconds long" if seconds <= 60 else "1 to 3 minutes long" if seconds <= 180 else "over 3 minutes long"


TRAITS: dict[str, tuple[str, Callable[[dict[str, Any]], str | None]]] = {
    "time": ("Time of publication", lambda x: f"published {part_of_day(x['local'])}"),
    "day": ("Day of publication", lambda x: "published on a weekend" if x["local"].weekday() >= 5 else "published on a working day"),
    "length": ("Length", lambda x: length_of(x["seconds"])),
    "language": ("Language", lambda x: f"in the language {x['language']}" if x["language"] else None),
}


def by_chance(a: list[float], b: list[float]) -> float:
    """How often chance alone would make two groups differ at least this much (0 to 1): rank test of Mann and Whitney with the
    correction for equal values, both sides. It asks only for the order of the values, so one video that everybody saw does
    not decide it."""
    allv = sorted(a + b)
    n, m, t = len(a), len(b), len(allv)
    rank, ties, i = {}, 0, 0
    while i < t:
        j = i
        while j < t and allv[j] == allv[i]:
            j += 1
        rank[allv[i]], ties = (i + 1 + j) / 2, ties + (j - i) ** 3 - (j - i)
        i = j
    u = sum(rank[x] for x in a) - n * (n + 1) / 2
    var = n * m / 12 * ((t + 1) - ties / (t * (t - 1)))
    return min(1.0, 2 * (1 - NormalDist().cdf((abs(u - n * m / 2) - 0.5) / var ** 0.5))) if var > 0 else 1.0


def larger_than_chance(a: list[float], b: list[float]) -> bool:
    return by_chance(a, b) <= CHANCE


def how_sure(chance: float, looks: int) -> dict[str, Any]:
    """A difference that also holds when every look at these videos is counted is firmer than one that was found among many."""
    if chance * looks <= CHANCE:
        return {"confidence": "firm", "confidence_text": f"It also holds when all {looks} looks at these videos are counted. The cause is still open."
                if looks > 1 else "It was the only look at these videos. The cause is still open."}
    return {"confidence": "weak", "confidence_text": f"It is one of {looks} looks at these videos, so chance may have made it. More videos will show."}


def in_context(pieces: list[dict[str, Any]]) -> None:
    """Adds to every measured video its place among the measured ones of its format, for each reported figure."""
    for x in pieces:
        x["context"] = []
        if x["state"] != "measured":
            continue
        for k in RANKED:
            v = x["metrics"].get(k)
            group = [y["metrics"][k] for y in pieces if y["state"] == "measured" and y["format"] == x["format"] and y["metrics"].get(k) is not None]
            enough = v is not None and len(group) >= ENOUGH
            x["context"].append({"metric": k, "value": v, "of": len(group), "median": median(group) if enough else None,
                                 "place": 1 + sum(g > v for g in group) if enough else None,
                                 "missing": 0 if len(group) >= ENOUGH else ENOUGH - len(group)})


def question(group: str, others: str) -> str:
    """The question a difference gives reason to ask. It names no cause."""
    return f"Does it matter that a video is {group}, or did these videos differ in something else from the ones that are {others}?" if others != "all others" \
        else f"Does it matter that a video is {group}, or did these videos differ in something else?"


def differences(pieces: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Groups whose figures differ more than chance usually makes them. Each is a question, with the videos it rests on."""
    out, looks = [], 0
    done = [x for x in pieces if x["state"] == "measured"]
    for fmt in sorted({x["format"] for x in done}):
        for trait, (label, of) in TRAITS.items():
            found: dict[str, list[dict[str, Any]]] = {}
            for x in done:
                if x["format"] == fmt and (g := of(x)):
                    found.setdefault(g, []).append(x)
            two = len(found) == 2
            for g in sorted(found)[:1] if two else sorted(found):  # with two groups both sides say the same thing once
                for k in WATCHED:
                    a = [x["metrics"][k] for x in found[g] if x["metrics"].get(k) is not None]
                    b = [x["metrics"][k] for h, xs in found.items() if h != g for x in xs if x["metrics"].get(k) is not None]
                    if min(len(a), len(b)) < ENOUGH:
                        continue
                    looks += 1
                    if (chance := by_chance(a, b)) > CHANCE:
                        continue
                    others = next(h for h in found if h != g) if two else "all others"
                    out.append({"chance": chance, "question": question(g, others), "key": f"{fmt}:{trait}:{g}:{k}", "format": fmt, "trait": trait, "trait_label": label, "metric": k, "group": g, "others": others,
                                "median_group": median(a), "median_others": median(b), "pieces_group": len(a), "pieces_others": len(b),
                                "jobs": [x["job_id"] for x in found[g]]})
    return [{**{k: v for k, v in d.items() if k != "chance"}, **how_sure(d["chance"], looks)} for d in out]


def next_person(conn: Connection, p: Principal, account_id: str) -> dict[str, Any] | None:
    """Who has the next step with a difference: the person who looks after the channel, while they are active in the team. A client
    account does not see who that is."""
    if is_client(p):
        return None
    tid = p.scope.tenant_id
    r = conn.execute(text("SELECT brand_id, owner_actor_id FROM social_accounts WHERE tenant_id=:t AND account_id=:a"), {"t": tid, "a": account_id}).first()
    who = next((x for x in people(conn, tid, r[0], WORK_ROLES) if x["actor_id"] == r[1]), None) if r and r[1] else None
    return {"actor_id": who["actor_id"] if who else None, "name": who["name"] if who else None,
            "text": "plans a comparison, or leaves it." if who else "Nobody is named for this channel. Name the person who looks after it."}


def _published_at(r: dict[str, Any]) -> datetime | None:
    seen = (r["receipt"] or {}).get("observed_at")
    return datetime.fromisoformat(str(seen).replace("Z", "+00:00")) if seen else r["first_out"]


class PiecePerformance:
    def __init__(self, analytics: YouTubeAnalytics, clock: Callable[[], datetime] | None = None):
        self.analytics, self.connections = analytics, analytics.connections
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def _pieces(self, conn: Connection, tenant: str, account_id: str, days: int) -> tuple[list[dict[str, Any]], str | None]:
        now = self.clock()
        zone = conn.execute(text("SELECT timezone FROM channel_schedule_config WHERE tenant_id=:t AND channel_id=:a AND platform='youtube'"),
                            {"t": tenant, "a": account_id}).scalar()
        rows = [dict(r) for r in conn.execute(text(
            "SELECT j.job_id, j.brand_id, j.approval_id, j.format, j.synthetic, j.asset_sha256, j.content_version, j.content->>'media_sha256' AS file, j.content->>'thumbnail_sha256'"
            " AS cover, (SELECT x.result->'state'->'script'->>'hook' FROM brain_executions x WHERE x.tenant_id = j.tenant_id AND x.brand_id = j.brand_id AND x.approval_id ="
            " j.approval_id LIMIT 1) AS opening, j.platform_ref, j.receipt, j.content->>'title' AS title, j.content->>'language' AS language,"
            " (SELECT m.duration_ms FROM media_assets m WHERE m.tenant_id = j.tenant_id AND m.sha256 = j.content->>'media_sha256' AND m.duration_ms IS NOT NULL"
            "  LIMIT 1) AS ms, (SELECT min(e.created_at) FROM publication_job_events e WHERE e.job_id = j.job_id AND e.state = 'PUBLISHED') AS first_out"
            " FROM publication_jobs j WHERE j.tenant_id=:t AND j.account_id=:a AND j.platform='youtube' AND j.state='PUBLISHED'"
            " AND j.platform_ref IS NOT NULL AND j.receipt IS NOT NULL ORDER BY j.created_at DESC LIMIT 500"), {"t": tenant, "a": account_id}).mappings()]
        if any(not r["synthetic"] for r in rows):  # once something really went out, practice videos do not count
            rows = [r for r in rows if not r["synthetic"]]
        figures = {(s["video_id"], s["period_start"], s["period_end"], s["synthetic"]): s for s in conn.execute(text(
            f"SELECT s.video_id, s.period_start, s.period_end, s.synthetic, s.metrics, s.created_at, {LIVE} AS live FROM youtube_analytics_snapshots s"
            " JOIN youtube_connections c ON c.connection_id = s.connection_id WHERE s.tenant_id=:t AND c.account_id=:a AND s.level='video'"
            " AND s.source='analytics_api' AND s.created_at <= :at ORDER BY s.revision"),
            {"t": tenant, "a": account_id, "at": now, "past": False}).mappings()}  # the highest revision of a series stays
        back = called_back(conn, tenant, [(r["brand_id"], r["job_id"]) for r in rows if not r["synthetic"]])
        shown = made_public.confirmed(conn, tenant, [(r["brand_id"], r["job_id"]) for r in rows if not r["synthetic"] and hidden(r["receipt"])])
        out = []
        for r in rows:
            seen = shown.get(str(r["job_id"]))  # its days begin when the public could see it
            at = seen["public_at"] if seen else _published_at(r)
            if at is None:
                continue
            first = at.astimezone(timezone.utc).date()
            last = first + timedelta(days=days - 1)
            s = figures.get((r["platform_ref"], first, last, r["synthetic"]))
            private = not r["synthetic"] and hidden(r["receipt"]) and not seen
            fits = s is not None and s["created_at"].date() > last  # an answer from before the last day was over is not the whole time
            state = "withdrawn" if back.get(str(r["job_id"])) == "WITHDRAWN" else "private" if private else "running" if last >= now.date() else "measured" if fits else "not_fetched"
            seconds = r["ms"] / 1000 if r["ms"] else None
            got = state == "measured"
            out.append({
                "job_id": str(r["job_id"]), "approval_id": str(r["approval_id"]) if r["approval_id"] else None, "video_id": r["platform_ref"], "title": r["title"],
                "format": r["format"], "language": r["language"], "seconds": seconds, "synthetic": r["synthetic"], "published_at": format_utc(at),
                "local": at.astimezone(ZoneInfo(zone or "UTC")),
                "version": {"number": r["content_version"], "sha256": r["asset_sha256"], "file_sha256": r["file"], "cover_sha256": r["cover"], "opening": r["opening"]}, "period_start": first.isoformat(), "period_end": last.isoformat(), "state": state,
                "state_text": STATES[state], "metrics": {k: ((s["metrics"] or {}).get(k) if got else None) for k in METRICS},
                "fetched_at": format_utc(s["created_at"]) if got else None, "age": state_of(s["created_at"], s["live"], now) if got else None})
        in_context(out)
        return out, zone

    @staticmethod
    def _window(days: int) -> int:
        if days not in WINDOWS:
            raise YouTubeError(422, "VALIDATION_FAILED", f"the number of days is one of {', '.join(map(str, WINDOWS))}")
        return days

    def view(self, p: Principal, account_id: str, days: int) -> dict[str, Any]:
        self._window(days)
        brand = self.connections.health(p, account_id)["brand_id"]  # scope first: another client's channel is not found
        with self.connections.db.scoped(p.scope.tenant_id, brand) as conn:
            pieces, zone = self._pieces(conn, p.scope.tenant_id, account_id, days)
            meant = {k.partition(":")[2]: e["value"] for k, e in current(conn, p.scope.tenant_id, brand, "metric").items() if k.startswith("youtube:")}
            who = next_person(conn, p, account_id)
        for x in pieces:  # which part of which version a weak figure speaks about; a client account sees the figures only
            x["weak"] = None if is_client(p) else weak(x, account_id=account_id, brand_id=brand, days=days)
        return {"account_id": account_id, "days": days, "enough": ENOUGH, "timezone": zone or "UTC", "timezone_set": zone is not None,
                "synthetic": any(x["synthetic"] for x in pieces), "definitions": meant, "pieces": [{k: v for k, v in x.items() if k not in ("local", "version")} for x in pieces],
                "differences": differences(pieces), "next_person": who, "waiting": sum(x["state"] == "not_fetched" for x in pieces)}

    def fetch(self, p: Principal, account_id: str, days: int) -> dict[str, Any]:
        """Ask the platform for the days of every video whose days are over and whose figures are missing, the newest first.
        Each answer is stored on its own: what came before a refusal stays."""
        self._window(days)
        brand = self.connections.health(p, account_id)["brand_id"]
        with self.connections.db.scoped(p.scope.tenant_id, brand) as conn:
            todo = [x for x in self._pieces(conn, p.scope.tenant_id, account_id, days)[0] if x["state"] == "not_fetched"]
        for x in todo[:PER_CALL]:
            self.analytics.ingest(p, account_id, start=date.fromisoformat(x["period_start"]), end=date.fromisoformat(x["period_end"]), video_id=x["video_id"])
        return {**self.view(p, account_id, days), "fetched": min(len(todo), PER_CALL)}


__all__ = ["CHANCE", "ENOUGH", "WINDOWS", "PiecePerformance", "by_chance", "differences", "how_sure", "in_context", "larger_than_chance", "next_person",
           "question"]
