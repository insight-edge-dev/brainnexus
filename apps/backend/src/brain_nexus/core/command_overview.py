"""The command overview and the activity history (Mission 45; PROPOSED beyond RC4; reads only).

One read for the start page of both portals: what was made in the last 1, 7 or 30 days against the time before, what runs
and what is stuck now, how every brand is doing, what each channel is doing and what waits for a person. Every figure is
counted from the content index, which is derived from the authoritative records (``core.content_index``). What nobody has
measured is ``None`` with the reason, never 0.

Scope as everywhere: a platform administrator reads every client or the one they name, and each read is recorded in the
operator's audit chain; anybody else is pinned to their own organization, and to their brand when they have one.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.core import content_index
from brain_nexus.core.approval_decision import is_decider
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, is_platform_admin, operator_tenant
from brain_nexus.core.content_items import STATUS_LABELS, ContentCenter
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.work_people import deciding

DAYS = (1, 7, 30)
MAKING = ("researching", "planning", "generating", "rendering", "quality_review")
STUCK = ("failed", "held")
#: a piece in the making without any change for this long is reported as silent, not as running
SILENT_AFTER = timedelta(hours=24)
CHANNELS = ("youtube", "instagram", "x", "whatsapp", "telegram", "google")
PER_CLIENT = 6  # decisions read per client; the list of the page is cut after sorting all of them
TOP = 8
PIECES = 24  # pieces shown around one channel; the list of the content page has them all
LEVELS = ("client", "brand", "channel", "piece")
#: reading is not an action; it is recorded, but not listed as something that somebody did
READS = r"(viewed|read|listed|previewed|searched|accessed)$"
#: what the machinery writes about itself: services, enforcement, queues. The platform team can ask for it; a client's
#: people never get it (it names services and limits of the installation)
TECHNICAL = r"^(provider|enforcement|staging|lease|send|revocation|kill_switch|brain\.|automation\.scheduler|test\.|handoff)"

_S = content_index._SCOPE


def _iso(v: datetime | None) -> str | None:
    return format_utc(v) if v else None


def _share(good: int, ended: int) -> float | None:
    return round(100 * good / ended, 1) if ended else None


class CommandOverview:
    def __init__(self, center: ContentCenter):
        self.center, self.db = center, center.db

    def _where(self, p: Principal, tenant_id: str | None, brand_id: str | None) -> list[tuple[str, str | None]]:
        if brand_id and is_platform_admin(p) and not tenant_id:
            raise ClientError(422, "CLIENT_REQUIRED", "name the client of this brand")
        scopes = self.center.scopes(p, tenant_id, all_clients=True)
        if not brand_id:
            return scopes
        tid, own = scopes[0]
        if own and own != brand_id:
            raise ClientError(404, "NOT_FOUND", "brand not found")
        with self.db.scoped(tid) as conn:
            if not conn.execute(text("SELECT 1 FROM brands WHERE tenant_id = :t AND brand_id = :b"),
                                {"t": tid, "b": brand_id}).first():
                raise ClientError(404, "NOT_FOUND", "brand not found")
        return [(tid, brand_id)]

    def _deciding(self, p: Principal, scopes: list[tuple[str, str | None]], shown: list[dict[str, Any]]) -> dict[str, Any]:
        """Whether the caller may decide (each shown piece by the rule of its own page), and how many of the team can."""
        may = is_decider(p) and not is_platform_admin(p)
        waiting = [d["content_id"] for d in shown if d["status"] == "awaiting_approval"]
        tid, brand = scopes[0] if len(scopes) == 1 else (None, None)
        look = lambda: self.center.summaries(p, tid, waiting, brand=brand) if waiting and tid else {}  # noqa: E731
        now = look() if may else {}
        for d in shown:
            d["may_decide"] = bool(now.get(d["content_id"], {}).get("may_decide"))
        return deciding(self.db, p, tid, brand, may=may, about=lambda: [
            x["approval_id"] for x in (now or look()).values() if x["approval_decision"] == "PENDING"])

    def read(self, p: Principal, *, days: int = 7, tenant_id: str | None = None, brand_id: str | None = None,
             now: datetime | None = None) -> dict[str, Any]:
        if days not in DAYS:
            raise ClientError(422, "VALIDATION_FAILED", "days must be 1, 7 or 30")
        now = now or datetime.now(timezone.utc)
        step = timedelta(hours=1) if days == 1 else timedelta(days=1)
        n = 24 if days == 1 else days
        start, before = now - n * step, now - 2 * n * step
        args = {"start": start, "before": before, "now": now, "step": step.total_seconds(), "making": list(MAKING),
                "stuck": list(STUCK), "silent": now - SILENT_AFTER}
        this, last = [0] * n, [0] * n
        tot = {"made": 0, "made_before": 0, "test": 0, "good": 0, "ended": 0, "good_before": 0, "ended_before": 0,
               "running": 0, "silent": 0, "stuck": 0, "waiting": 0, "scheduled": 0, "manual": 0}
        channels: dict[str, dict[str, int]] = {c: {"accounts": 0, "active": 0, "stuck": 0, "made": 0} for c in CHANNELS}
        brands: list[dict[str, Any]] = []
        decisions: list[dict[str, Any]] = []
        oldest: list[datetime] = []
        truncated = False
        scopes = self._where(p, tenant_id, brand_id)
        for tid, brand in scopes:
            truncated = not content_index.refresh(self.center, tid) or truncated
            a = {**args, "t": tid, "b": brand, "prop": None if is_platform_admin(p) else p.scope.property_id}
            with self.db.scoped(tid) as conn:
                client, names = self.center._names(conn, tid, brand, strict=False)
                for i, c in conn.execute(text(
                        f"SELECT floor(extract(epoch FROM created_at - :before) / :step)::int, count(*) FROM content_index"
                        f" WHERE {_S} AND created_at >= :before AND created_at < :now AND status <> 'cancelled' GROUP BY 1"), a):
                    (last if i < n else this)[i % n] += c
                rows = conn.execute(text(
                    "SELECT brand_id, platform,"
                    " count(*) FILTER (WHERE created_at >= :start AND status <> 'cancelled') AS made,"
                    " count(*) FILTER (WHERE created_at >= :start AND status <> 'cancelled' AND origin = 'TEST_FIXTURE') AS test,"
                    " count(*) FILTER (WHERE created_at < :start AND created_at >= :before AND status <> 'cancelled') AS made_before,"
                    " count(*) FILTER (WHERE created_at >= :start AND ended) AS ended,"
                    " count(*) FILTER (WHERE created_at >= :start AND ended AND fine) AS good,"
                    " count(*) FILTER (WHERE created_at < :start AND created_at >= :before AND ended) AS ended_before,"
                    " count(*) FILTER (WHERE created_at < :start AND created_at >= :before AND ended AND fine) AS good_before,"
                    " count(*) FILTER (WHERE making AND updated_at >= :silent) AS running,"
                    " count(*) FILTER (WHERE making AND updated_at < :silent) AS silent,"
                    " count(*) FILTER (WHERE stuck) AS stuck,"
                    " count(*) FILTER (WHERE status = 'awaiting_approval') AS waiting,"
                    " count(*) FILTER (WHERE status = 'scheduled') AS scheduled, max(updated_at) AS last,"
                    " min(updated_at) FILTER (WHERE status = 'awaiting_approval') AS waiting_since"
                    " FROM (SELECT *, status = ANY(:making) AS making, status = ANY(:stuck) AS stuck,"
                    "       NOT (status = ANY(:making)) AND status <> 'cancelled' AS ended,"
                    # refused or withdrawn, or a picture or film without a file: ended, but not without a problem (a post may be words alone)
                    "       NOT (status = ANY(:stuck)) AND status <> 'revision_required' AND (origin IS NOT NULL OR"
                    "         coalesce(format, '') NOT IN ('shorts', 'longform', 'static', 'carousel')) AS fine"
                    f"       FROM content_index WHERE {_S}) c GROUP BY brand_id, platform"), a).mappings().all()
                accounts = conn.execute(text(
                    "SELECT brand_id, platform, count(*) AS n FROM social_accounts WHERE tenant_id = :t AND status <> 'archived'"
                    " AND (CAST(:b AS text) IS NULL OR brand_id = :b) GROUP BY 1, 2"), {"t": tid, "b": brand}).mappings().all()
                manual = {r[0]: r[1] for r in conn.execute(text(
                    "SELECT brand_id, taken_by FROM brand_takeovers WHERE tenant_id = :t AND active"
                    " AND (CAST(:b AS text) IS NULL OR brand_id = :b)"), {"t": tid, "b": brand})}
                wait = conn.execute(text(
                    "(SELECT content_id, title, status, brand_id, updated_at, origin FROM content_index"
                    f"  WHERE {_S} AND status = ANY(:stuck) ORDER BY updated_at DESC LIMIT :top)"
                    " UNION ALL (SELECT content_id, title, status, brand_id, updated_at, origin FROM content_index"
                    f"  WHERE {_S} AND status IN ('awaiting_approval', 'revision_required') ORDER BY updated_at LIMIT :top)"),
                    {**a, "top": PER_CLIENT}).mappings().all()
            tot["manual"] += len(manual)
            oldest += [r["waiting_since"] for r in rows if r["waiting_since"]]
            per: dict[str, dict[str, Any]] = {b: {"made": 0, "ended": 0, "good": 0, "running": 0, "stuck": 0, "waiting": 0,
                                                  "last": None} for b in names}
            for r in rows:
                for k in tot:
                    if k in r:
                        tot[k] += r[k]
                if r["platform"] in channels:
                    ch = channels[r["platform"]]
                    ch["active"] += r["running"]
                    ch["stuck"] += r["stuck"]
                    ch["made"] += r["made"]
                if r["brand_id"] in per:
                    b = per[r["brand_id"]]
                    for k in ("made", "ended", "good", "running", "stuck", "waiting"):
                        b[k] += r[k]
                    b["last"] = max(filter(None, (b["last"], r["last"])), default=None)
            for r in accounts:
                if r["platform"] in channels:
                    channels[r["platform"]]["accounts"] += r["n"]
            brands += [{"tenant_id": tid, "client_name": client, "brand_id": b, "brand_name": names[b], "made": v["made"],
                        "health": _share(v["good"], v["ended"]), "ended": v["ended"], "running": v["running"],
                        "stuck": v["stuck"], "waiting": v["waiting"], "manual_by": manual.get(b),
                        "last_change_at": _iso(v["last"])} for b, v in per.items()]
            decisions += [{"content_id": r["content_id"], "title": r["title"], "status": r["status"], "tenant_id": tid,
                           "client_name": client, "brand_id": r["brand_id"], "brand_name": names.get(r["brand_id"]),
                           "level": "high" if r["status"] in STUCK else "normal", "since": _iso(r["updated_at"]),
                           "test_fixture": r["origin"] == "TEST_FIXTURE"} for r in wait]
        self.center._audit(p, "platform.command_overview.viewed", {"client": tenant_id, "clients": len(scopes)})
        # what stopped comes before what waits; within each, what has waited longest
        decisions.sort(key=lambda d: (d["level"] != "high", d["since"] or ""))
        brands.sort(key=lambda b: (-(b["stuck"] + b["waiting"]), -b["made"], b["brand_name"]))
        labels = [_iso(start + i * step) for i in range(n)]
        return {"days": days, "from": _iso(start), "to": _iso(now), "bucket": "hour" if days == 1 else "day", "buckets": labels,
                "made": {"value": tot["made"], "before": tot["made_before"], "series": this, "series_before": last,
                         "test_fixture": tot["test"]},
                "health": {"value": _share(tot["good"], tot["ended"]), "before": _share(tot["good_before"], tot["ended_before"]),
                           "good": tot["good"], "ended": tot["ended"]},
                "reach": {"value": None, "before": None,
                          "reason": "No channel is connected that reports its figures; publishing is off."},
                "now": {k: tot[k] for k in ("running", "silent", "stuck", "waiting", "scheduled", "manual")},
                "oldest_waiting_at": _iso(min(oldest, default=None)),
                "channels": [{"platform": k, **v} for k, v in channels.items()],
                "brands": brands[:TOP], "brands_total": len(brands), "decisions": decisions[:TOP],
                "deciding": self._deciding(p, scopes, decisions[:TOP]), "decisions_total": tot["stuck"] + tot["waiting"], "truncated": truncated,
                "clients": len({t for t, _ in scopes})}

    # ---- the universe: one level at a time ----------------------------------------------------------------------
    def universe(self, p: Principal, *, days: int = 7, tenant_id: str | None = None, brand_id: str | None = None,
                 channel: str | None = None, now: datetime | None = None) -> dict[str, Any]:
        """The next level below the named place: every client, a client's brands, a brand's channels, a channel's pieces.
        Each part carries what was made in the period and what runs, waits and stands still now, counted as in ``read``."""
        if days not in DAYS:
            raise ClientError(422, "VALIDATION_FAILED", "days must be 1, 7 or 30")
        if channel is not None and channel not in (*CHANNELS, "other"):
            raise ClientError(422, "VALIDATION_FAILED", "unknown channel")
        if channel and not brand_id:
            raise ClientError(422, "BRAND_REQUIRED", "name the brand of this channel")
        now = now or datetime.now(timezone.utc)
        scopes = self._where(p, tenant_id, brand_id)
        every = is_platform_admin(p) and not tenant_id
        level = "client" if every else "brand" if not brand_id else "channel" if not channel else "piece"
        by = {"client": "''", "brand": "coalesce(brand_id, '')",
              "channel": "CASE WHEN platform = ANY(:known) THEN platform ELSE 'other' END"}.get(level, "''")
        path = [{"kind": "all", "id": None, "name": None}] if is_platform_admin(p) else []
        parts: list[dict[str, Any]] = []
        total, truncated = 0, False
        for tid, brand in scopes:
            truncated = not content_index.refresh(self.center, tid) or truncated
            a = {"t": tid, "b": brand, "prop": None if is_platform_admin(p) else p.scope.property_id, "making": list(MAKING),
                 "stuck": list(STUCK), "start": now - timedelta(days=days), "silent": now - SILENT_AFTER,
                 "known": list(CHANNELS), "channel": channel, "top": PIECES}
            with self.db.scoped(tid) as conn:
                client, names = self.center._names(conn, tid, brand, strict=False)
                if not every:
                    path.append({"kind": "client", "id": tid, "name": client})
                if brand_id:
                    path.append({"kind": "brand", "id": brand_id, "name": names.get(brand_id, brand_id)})
                if channel:
                    path.append({"kind": "channel", "id": channel, "name": None})
                    here = f"{_S} AND (CASE WHEN platform = ANY(:known) THEN platform ELSE 'other' END) = :channel"
                    total = conn.execute(text(f"SELECT count(*) FROM content_index WHERE {here}"), a).scalar_one()
                    parts = [{"kind": "piece", "id": r["content_id"], "tenant_id": tid, "name": r["title"], "status": r["status"],
                              "status_label": STATUS_LABELS.get(r["status"], r["status"]), "at": _iso(r["updated_at"]),
                              "test_fixture": r["origin"] == "TEST_FIXTURE",
                              **self._figures({"stuck": int(r["status"] in STUCK), "waiting": int(r["status"] == "awaiting_approval"),
                                               "running": int(r["status"] in MAKING and r["updated_at"] >= a["silent"])})}
                             for r in conn.execute(text(
                                 f"SELECT content_id, title, status, updated_at, origin FROM content_index WHERE {here}"
                                 " ORDER BY updated_at DESC, content_id LIMIT :top"), a).mappings()]
                    continue
                rows = {r["part"]: r for r in conn.execute(text(
                    f"SELECT {by} AS part, count(*) FILTER (WHERE created_at >= :start AND status <> 'cancelled') AS made,"
                    " count(*) FILTER (WHERE status = ANY(:making) AND updated_at >= :silent) AS running,"
                    " count(*) FILTER (WHERE status = ANY(:stuck)) AS stuck,"
                    " count(*) FILTER (WHERE status = 'awaiting_approval') AS waiting, max(updated_at) AS last"
                    f" FROM content_index WHERE {_S} GROUP BY 1"), a).mappings()}
                accounts = dict(conn.execute(text(
                    "SELECT platform, count(*) FROM social_accounts WHERE tenant_id = :t AND status <> 'archived'"
                    " AND brand_id = :b GROUP BY 1"), {"t": tid, "b": brand}).all()) if level == "channel" else {}
            if level == "client":
                ids = [(tid, client, rows.get(""))]
            elif level == "brand":
                ids = [(b, n, rows.get(b)) for b, n in names.items()]
            else:
                ids = [(c, None, rows.get(c)) for c in (*CHANNELS, *(("other",) if "other" in rows else ()))]
            parts += [{"kind": level, "id": i, "tenant_id": tid, "name": n, "status": None, "status_label": None,
                       "at": _iso(r["last"]) if r else None, "test_fixture": False,
                       **self._figures(r or {}, accounts.get(i, 0) if level == "channel" else None)} for i, n, r in ids]
        if level != "piece":
            total = len(parts)
            if level != "channel":  # channels keep their fixed order
                parts.sort(key=lambda x: (-(x["stuck"] + x["waiting"]), -x["made"], x["name"] or ""))
        self.center._audit(p, "platform.universe.viewed", {"client": tenant_id, "level": level})
        return {"level": level, "days": days, "path": path, "parts": parts, "total": total, "truncated": truncated}

    @staticmethod
    def _figures(r: Any, accounts: int | None = None) -> dict[str, Any]:
        return {**{k: r.get(k, 0) for k in ("made", "running", "stuck", "waiting")}, "accounts": accounts}

    # ---- activity ------------------------------------------------------------------------------------------------
    def activity(self, p: Principal, *, tenant_id: str | None = None, actor: str | None = None, days: int = 30,
                 limit: int = 50, offset: int = 0, technical: bool = False) -> dict[str, Any]:
        """Who did what and when, newest first, from the append-only audit chains. Reads of a page are left out."""
        technical = technical and p.scope.tenant_id == operator_tenant()
        if not 1 <= days <= 90:
            raise ClientError(422, "VALIDATION_FAILED", "days must lie between 1 and 90")
        lim, off = max(1, min(limit, 100)), max(0, min(offset, 2000))
        scopes = self.center.scopes(p, tenant_id, all_clients=True)
        if is_platform_admin(p) and not tenant_id:
            scopes = [*scopes, (operator_tenant(), None)]
        rows: list[dict[str, Any]] = []
        total, people = 0, set()
        names: dict[str, str] = {}
        kind = "event->'envelope'->>'event_type'"
        who = "event->'envelope'->>'actor_id'"
        where = (f"tenant_id = :t AND created_at >= :since AND {kind} !~ :reads AND (:all OR {kind} !~ :machine)"
                 " AND (CAST(:b AS text) IS NULL OR event->'envelope'->>'brand_id' = :b)")
        for tid, brand in scopes:
            a = {"t": tid, "b": brand, "a": actor, "n": lim + off, "since": datetime.now(timezone.utc) - timedelta(days=days),
                 "reads": READS, "machine": TECHNICAL, "all": technical}
            with self.db.scoped(tid) as conn:
                name = conn.execute(text("SELECT coalesce(display_name, name) FROM tenants WHERE tenant_id = :t"), {"t": tid}).scalar()
                called = {r[0]: r[1] for r in conn.execute(text(
                    "SELECT actor_id, display_name FROM client_team_members WHERE tenant_id = :t"), {"t": tid})}
                for w, c in conn.execute(text(f"SELECT {who}, count(*) FROM audit_log WHERE {where} GROUP BY 1"), a):
                    people.add(w)
                    if w in called:
                        names.setdefault(w, called[w])
                    total += c if actor in (None, w) else 0
                rows += [{"seq": r["chain_index"], "tenant_id": tid, "client_name": name or "Platform", "action": r["action"],
                          "actor_id": r["actor_id"], "actor_name": called.get(r["actor_id"]), "brand_id": r["brand_id"],
                          "subject": r["ref"], "at": _iso(r["created_at"])}
                         for r in conn.execute(text(
                             f"SELECT chain_index, {kind} AS action, {who} AS actor_id, event->'envelope'->>'brand_id' AS brand_id,"
                             f" event->'envelope'->>'payload_ref' AS ref, created_at FROM audit_log WHERE {where}"
                             f" AND (CAST(:a AS text) IS NULL OR {who} = :a) ORDER BY chain_index DESC LIMIT :n"), a).mappings()]
        self.center._audit(p, "platform.activity.viewed", {"client": tenant_id})
        rows.sort(key=lambda r: (r["at"], r["seq"]), reverse=True)
        return {"items": rows[off:off + lim], "total": total, "days": days,
                "people": [{"actor_id": x, "name": names.get(x)} for x in sorted(x for x in people if x)]}


__all__ = ["CommandOverview", "DAYS"]
