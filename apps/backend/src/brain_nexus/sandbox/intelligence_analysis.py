"""Deterministic, explainable research analysis (Mission 40 recovery PA; sandbox, pre-T00).

No LLM and no network: every number below is a count or a fixed formula over the brand's own live research items
(not revoked, not quarantined, not archived), and every component of every score is returned with it. Missing data
is reported as ``None`` / ``"not_reported"``, never as zero.

* Trends: topic counts in the current window vs the previous window of the same length. Fewer than two windows of
  collected history -> ``INSUFFICIENT_HISTORY`` (counts are shown, no direction or confidence is claimed).
  ``confidence = volume (0.4) + growth (0.3) + source breadth (0.2) + competitor breadth (0.1)``.
* Opportunities: topics in third-party sources / competitors, scored by evidence (0.35), competitor coverage (0.25),
  recency (0.2) and the gap against the brand's own content (0.2; only when the brand has ``own_property`` sources,
  otherwise the gap is ``not_reported`` and is not scored).
* Competitor analysis: activity by type and ISO week, topics, formats, cadence, hooks/CTAs, latest items.
* Creative references: format, duration, chapters, slides, hook and CTA patterns, with example item ids. Patterns
  only: the brand's content is never copied from them (``usage: reference_only``).
* Daily brief: new since the last brief, competitor moves, trends, opportunities, creative references, data gaps
  and freshness, each with evidence item ids. A brief stays ``generated`` until a human reviews it.
"""

from __future__ import annotations

import json
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import opportunity_engines as OE
from brain_nexus.core import ai_use
from brain_nexus.core.contracts import format_utc
from brain_nexus.sandbox.intelligence_collect import (
    FRESH_FACTOR,
    STALE_FACTOR,
    effective_interval_seconds,
    freshness_label,
    topic_label,
)

UTC = timezone.utc
GENERATOR = "intelligence.analysis.v1"
MIN_TREND_ITEMS = 3
MAX_ROWS = 5000
USAGE = "reference_only: third-party research is untrusted data; patterns may inform, text is never copied"
LIVE = ("i.tenant_id=:t AND i.brand_id=:b AND i.revoked_at IS NULL "
        "AND (i.expires_at IS NULL OR i.expires_at > now()) "
        "AND i.processing_status NOT IN ('quarantined', 'archived')")


@dataclass(frozen=True)
class Row:
    item_id: str
    source_id: str | None
    source_name: str | None
    competitor_id: str | None
    competitor_name: str | None
    item_type: str
    title: str
    at: datetime
    topics: tuple[str, ...]
    attrs: dict[str, Any]
    synthetic: bool
    own: bool  # from a source whose permission basis is own_property (the brand's own channel)
    said_by: frozenset[str] | None = None  # only for an entry of a feed: what tells who is behind it
    official: bool = False  # the feed of an authority, on its own website
    for_ai: bool = True


_WORDS = re.compile(r"\W+")


def _behind(url: str | None, ed: dict[str, Any], title: str, content: str) -> frozenset[str]:
    """Who says it: the website that publishes the feed, the one the entry leads to, and the words (one agency text in two papers)."""
    out = {f"site:{s}" for s in (OE.site(f"https://{ed['feed_host']}"), OE.site(url)) if s}
    for kind, said, least in (("title", title, 4), ("text", content, 8)):
        words = _WORDS.sub(" ", said.casefold()).split()
        if len(words) >= least:
            out.add(f"{kind}:{' '.join(words[:40])}")
    return frozenset(out)


def news_basis(rows: list[Row]) -> OE.NewsBasis | None:
    """What a subject rests on when it needs entries of feeds; None when enough other pieces are about it, or none is from a feed."""
    if not any(r.said_by for r in rows) or sum(r.said_by is None for r in rows) >= OE.MARKET_MIN:
        return None
    use = [r for r in rows if r.said_by is None or r.for_ai]
    names = sorted({m[5:] for r in use for m in r.said_by or () if m.startswith("site:")} | {r.source_name or "an entry by hand" for r in use if r.said_by is None})
    return OE.NewsBasis(pieces=len(use), voices=OE.voices(r.said_by or {f"source:{r.source_id or r.item_id}"} for r in use),
                        official=any(r.official for r in use), held=len(rows) - len(use), names=tuple(names[:5]))


def _iso(dt: datetime | None) -> str | None:
    return format_utc(dt) if dt is not None else None


def load_rows(conn: Any, t: str, b: str, since: datetime) -> list[Row]:
    rows = conn.execute(text(
        "SELECT i.item_id, i.source_id, s.name AS source_name, i.competitor_id, c.name AS competitor_name, "
        f"i.item_type, i.url, COALESCE(i.content, '') AS content, s.source_type, {ai_use.RESEARCH} AS for_ai, "
        "COALESCE(i.title, '') AS title, COALESCE(i.published_at, i.collected_at, i.created_at) AS at, "
        "i.extracted_data, i.synthetic, s.permission_basis FROM research_items i "
        "LEFT JOIN research_sources s ON s.source_id = i.source_id AND s.tenant_id = i.tenant_id "
        "AND s.brand_id = i.brand_id "
        "LEFT JOIN competitors c ON c.competitor_id = i.competitor_id AND c.tenant_id = i.tenant_id "
        "AND c.brand_id = i.brand_id "
        f"WHERE {LIVE} AND (s.status IS NULL OR s.status <> 'revoked') "
        "AND COALESCE(i.published_at, i.collected_at, i.created_at) >= :since "
        "ORDER BY at DESC, i.item_id LIMIT :lim"), {"t": t, "b": b, "since": since, "lim": MAX_ROWS}).mappings()
    out = []
    for r in rows:
        ed = r["extracted_data"] or {}
        if isinstance(ed, str):
            ed = json.loads(ed)
        out.append(Row(item_id=str(r["item_id"]), source_id=str(r["source_id"]) if r["source_id"] else None,
                       source_name=r["source_name"], competitor_id=str(r["competitor_id"]) if r["competitor_id"]
                       else None, competitor_name=r["competitor_name"], item_type=r["item_type"], title=r["title"],
                       at=r["at"], topics=tuple(ed.get("topics") or ()), attrs=ed, synthetic=bool(r["synthetic"]),
                       own=r["permission_basis"] == "own_property",
                       said_by=_behind(r["url"], ed, r["title"], r["content"]) if ed.get("feed_host") else None,
                       official=r["source_type"] == "regulatory_filing" and ed.get("same_website") is True, for_ai=bool(r["for_ai"])))
    return out


def earliest(conn: Any, t: str, b: str) -> datetime | None:
    return conn.execute(text(f"SELECT min(COALESCE(i.published_at, i.collected_at, i.created_at)) FROM research_items i "
                             f"WHERE {LIVE}"), {"t": t, "b": b}).scalar()


def own_source_count(conn: Any, t: str, b: str) -> int:
    return int(conn.execute(text("SELECT count(*) FROM research_sources WHERE tenant_id=:t AND brand_id=:b AND "
                                 "permission_basis='own_property' AND status <> 'revoked'"),
                            {"t": t, "b": b}).scalar() or 0)


# ---- trends ---------------------------------------------------------------------------------------------------------
def trends(rows: list[Row], now: datetime, window_days: int, first_seen: datetime | None) -> dict[str, Any]:
    w = timedelta(days=window_days)
    cur_start, prev_start = now - w, now - 2 * w
    history_days = (now.date() - first_seen.date()).days + 1 if first_seen else 0
    enough = history_days >= 2 * window_days
    cur: dict[str, list[Row]] = defaultdict(list)
    prev: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        bucket = cur if r.at >= cur_start else (prev if r.at >= prev_start else None)
        if bucket is None:
            continue
        for tp in r.topics:
            bucket[tp].append(r)
    topics = []
    for tp in sorted(set(cur) | set(prev)):
        c, p = cur.get(tp, []), prev.get(tp, [])
        if len(c) < MIN_TREND_ITEMS and len(p) < MIN_TREND_ITEMS:
            continue
        srcs = {r.source_id for r in c if r.source_id}
        comps = {r.competitor_id for r in c if r.competitor_id}
        entry: dict[str, Any] = {"topic": tp, "label": topic_label(tp), "current_count": len(c),
                                 "previous_count": len(p) if enough else None, "sources": len(srcs),
                                 "competitors": len(comps), "evidence_item_ids": [r.item_id for r in c][:20],
                                 "counts": (news := news_basis(c)) is None or news.counts,
                                 "synthetic": any(r.synthetic for r in c + p)}
        if not enough:
            entry.update(direction="insufficient_history", growth=None, confidence=None, components=None)
        else:
            growth = (len(c) - len(p)) / max(len(p), 1)
            if not p and len(c) >= MIN_TREND_ITEMS:
                direction = "new"
            elif p and len(c) >= MIN_TREND_ITEMS and growth >= 0.5:
                direction = "rising"
            elif len(p) >= MIN_TREND_ITEMS and len(c) <= len(p) * 0.5:
                direction = "falling"
            else:
                direction = "steady"
            comp = {"volume": round(min(1.0, len(c) / 10) * 0.4, 4),
                    "growth": 0.3 if direction == "new" else round(min(1.0, max(0.0, growth) / 2) * 0.3, 4),
                    "source_breadth": round(min(1.0, len(srcs) / 3) * 0.2, 4),
                    "competitor_breadth": round(min(1.0, len(comps) / 2) * 0.1, 4)}
            entry.update(direction=direction, growth=round(growth, 4), components=comp,
                         confidence=round(sum(comp.values()), 4))
        topics.append(entry)
    topics.sort(key=lambda e: (-(e["confidence"] or 0), -e["current_count"], e["topic"]))
    return {"status": "ok" if enough else "INSUFFICIENT_HISTORY", "window_days": window_days,
            "history_days": history_days, "required_history_days": 2 * window_days,
            "current_window_start": format_utc(cur_start), "previous_window_start": format_utc(prev_start),
            "window_end": format_utc(now), "min_items": MIN_TREND_ITEMS,
            "formula": "confidence = volume 0.4*min(1,n/10) + growth 0.3*min(1,max(0,g)/2) (new: 0.3) "
                       "+ source breadth 0.2*min(1,s/3) + competitor breadth 0.1*min(1,c/2)",
            "topics": topics}


# ---- opportunities --------------------------------------------------------------------------------------------------
def opportunities(rows: list[Row], now: datetime, window_days: int, own_sources: int) -> dict[str, Any]:
    start = now - timedelta(days=window_days)
    recent = [r for r in rows if r.at >= start]
    has_own = own_sources > 0
    own = Counter(tp for r in recent if r.own for tp in r.topics)
    ext: dict[str, list[Row]] = defaultdict(list)
    for r in recent:
        if not r.own:
            for tp in r.topics:
                ext[tp].append(r)
    out = []
    for tp, rs in ext.items():
        comps = sorted({r.competitor_name for r in rs if r.competitor_name})
        newest = max(r.at for r in rs)
        age_days = max(0.0, (now - newest).total_seconds() / 86400)
        own_n = own.get(tp, 0) if has_own else None
        comp = {"evidence": round(min(1.0, len(rs) / 8) * 0.35, 4),
                "competitor_coverage": round(min(1.0, len(comps) / 3) * 0.25, 4),
                "recency": round(max(0.0, 1 - age_days / window_days) * 0.2, 4),
                "gap": None if own_n is None else (0.2 if own_n == 0 else (0.1 if own_n * 4 < len(rs) else 0.0))}
        score = round(sum(v for v in comp.values() if v is not None), 4)
        if own_n is None:
            why = f"{len(rs)} third-party items; the brand's own coverage is not reported (no own_property source)"
        elif own_n == 0:
            why = f"{len(rs)} third-party items and none from the brand's own channels"
        else:
            why = f"{len(rs)} third-party items vs {own_n} from the brand's own channels"
        news = news_basis(rs)
        gates = OE.market_gates(len(rs), age_days, window_days, news)
        out.append({"topic": tp, "label": topic_label(tp), "score": score, "components": comp,
                    "engine": "content_gaps" if comp["gap"] else "competitors" if comps else "general_interest",
                    "confidence": round(0.7 * min(1.0, len(rs) / 8) + 0.3 * min(1.0, len(comps) / 3), 2),
                    "gates": [g.model_dump() for g in gates], "decision": OE.decide(gates), "counts": news is None or news.counts,
                    "external_count": len(rs), "own_count": own_n, "competitors": comps[:10],
                    "evidence_item_ids": [r.item_id for r in sorted(rs, key=lambda r: r.at, reverse=True)][:10],
                    "latest_published_at": format_utc(newest), "rationale": why,
                    "synthetic": any(r.synthetic for r in rs)})
    out.sort(key=lambda o: (-o["score"], o["topic"]))
    return {"window_days": window_days, "own_coverage_basis": "own_property_sources" if has_own else "not_reported",
            "formula": "score = evidence 0.35*min(1,n/8) + competitor coverage 0.25*min(1,c/3) "
                       "+ recency 0.2*max(0,1-age/window) + gap 0.2 (uncovered) | 0.1 (under-covered) | 0",
            "opportunities": out}


# ---- competitor analysis / creative references ---------------------------------------------------------------------
def _week(d: datetime) -> str:
    day: date = d.date()
    return (day - timedelta(days=day.weekday())).isoformat()


def _counts(values: list[Any], key: str, limit: int = 8) -> list[dict[str, Any]]:
    c = Counter(v for v in values if v not in (None, ""))
    total = sum(c.values())
    return [{key: k, "count": n, "share": round(n / total, 4)} for k, n in
            sorted(c.items(), key=lambda kv: (-kv[1], str(kv[0])))[:limit]]


def competitor_analysis(rows: list[Row], competitor: dict[str, Any], now: datetime, window_days: int,
                        sources: list[dict[str, Any]]) -> dict[str, Any]:
    cid = str(competitor["competitor_id"])
    rs = sorted([r for r in rows if r.competitor_id == cid and r.at >= now - timedelta(days=window_days)],
                key=lambda r: r.at)
    base = {"competitor_id": cid, "name": competitor["name"], "window_days": window_days,
            "sources": [{"source_id": str(s["source_id"]), "name": s["name"], "source_type": s["source_type"],
                         "status": s["status"], "freshness": freshness_label(dict(s), now)} for s in sources],
            "usage": USAGE}
    if not rs:
        return {**base, "status": "no_data", "item_count": 0, "by_type": [], "by_week": [], "top_topics": [],
                "formats": [], "hook_patterns": [], "cta_kinds": [], "cadence": None, "latest_items": [],
                "synthetic": False}
    gaps = [(b.at - a.at).total_seconds() / 3600 for a, b in zip(rs, rs[1:])]
    weeks = Counter(_week(r.at) for r in rs)
    return {**base, "status": "ok", "item_count": len(rs),
            "by_type": _counts([r.item_type for r in rs], "item_type"),
            "by_week": [{"week_start": k, "count": weeks[k]} for k in sorted(weeks)],
            "top_topics": [{**x, "label": topic_label(x["topic"])}
                           for x in _counts([tp for r in rs for tp in r.topics], "topic", 6)],
            "formats": _counts([r.attrs.get("format") for r in rs], "format"),
            "hook_patterns": _counts([r.attrs.get("hook_pattern") for r in rs], "pattern"),
            "cta_kinds": _counts([r.attrs.get("cta_kind") for r in rs], "kind"),
            "cadence": {"items_per_week": round(len(rs) / (window_days / 7), 2),
                        "median_gap_hours": round(statistics.median(gaps), 1) if gaps else None},
            "latest_items": [{"item_id": r.item_id, "title": r.title, "item_type": r.item_type,
                              "format": r.attrs.get("format"), "published_at": format_utc(r.at)}
                             for r in reversed(rs[-5:])],
            "synthetic": any(r.synthetic for r in rs)}


def creative_references(rows: list[Row], now: datetime, window_days: int) -> dict[str, Any]:
    rs = [r for r in rows if r.at >= now - timedelta(days=window_days) and r.attrs.get("format")]
    by: dict[str, list[Row]] = defaultdict(list)
    for r in rs:
        by[str(r.attrs["format"])].append(r)
    formats = []
    for fmt, xs in sorted(by.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        dur = [int(x.attrs["duration_seconds"]) for x in xs if isinstance(x.attrs.get("duration_seconds"), int)]
        chap = [len(x.attrs.get("chapters") or []) for x in xs if x.attrs.get("chapters")]
        slides = [int(x.attrs["slides"]) for x in xs if isinstance(x.attrs.get("slides"), int)]
        read = [int(x.attrs["reading_minutes"]) for x in xs if isinstance(x.attrs.get("reading_minutes"), int)]
        formats.append({
            "format": fmt, "count": len(xs), "competitor_count": len({x.competitor_id for x in xs if x.competitor_id}),
            "median_duration_seconds": int(statistics.median(dur)) if dur else None,
            "median_chapters": int(statistics.median(chap)) if chap else None,
            "median_slides": int(statistics.median(slides)) if slides else None,
            "median_reading_minutes": int(statistics.median(read)) if read else None,
            "hook_patterns": _counts([x.attrs.get("hook_pattern") for x in xs], "pattern", 6),
            "cta_kinds": _counts([x.attrs.get("cta_kind") for x in xs], "kind", 6),
            "example_item_ids": [x.item_id for x in sorted(xs, key=lambda r: r.at, reverse=True)][:3],
            "synthetic": any(x.synthetic for x in xs)})
    return {"window_days": window_days, "item_count": len(rs), "usage": USAGE, "formats": formats,
            "hook_patterns": _counts([r.attrs.get("hook_pattern") for r in rs], "pattern"),
            "cta_kinds": _counts([r.attrs.get("cta_kind") for r in rs], "kind")}


# ---- freshness ------------------------------------------------------------------------------------------------------
def freshness_report(conn: Any, t: str, b: str, now: datetime) -> dict[str, Any]:
    srcs = conn.execute(text(
        "SELECT s.source_id, s.name, s.source_type, s.collector, s.status, s.fetch_interval_minutes, "
        "s.sandbox_interval_seconds, s.last_collected_at, s.error_count, s.schedule_state, "
        "(SELECT c.status FROM research_collections c WHERE c.source_id = s.source_id AND c.tenant_id = s.tenant_id "
        " AND c.brand_id = s.brand_id ORDER BY c.created_at DESC LIMIT 1) AS last_run_status, "
        "(SELECT c.error_code FROM research_collections c WHERE c.source_id = s.source_id AND c.tenant_id = "
        " s.tenant_id AND c.brand_id = s.brand_id ORDER BY c.created_at DESC LIMIT 1) AS last_error_code "
        "FROM research_sources s WHERE s.tenant_id=:t AND s.brand_id=:b AND s.status <> 'revoked' "
        "ORDER BY s.name LIMIT 500"), {"t": t, "b": b}).mappings().all()
    out = []
    for s in srcs:
        iv = effective_interval_seconds(dict(s))
        last = s["last_collected_at"]
        out.append({"source_id": str(s["source_id"]), "name": s["name"], "source_type": s["source_type"],
                    "collector": s["collector"], "status": s["status"], "freshness": freshness_label(dict(s), now),
                    "last_collected_at": _iso(last), "age_seconds": int((now - last).total_seconds()) if last else None,
                    "interval_seconds": iv, "fresh_within_seconds": int(FRESH_FACTOR * iv),
                    "stale_after_seconds": int(STALE_FACTOR * iv), "error_count": int(s["error_count"] or 0),
                    "schedule_state": s["schedule_state"], "last_run_status": s["last_run_status"],
                    "last_error_code": s["last_error_code"]})
    counts = Counter(x["freshness"] for x in out)
    return {"generated_at": format_utc(now), "sources": out,
            "summary": [{"freshness": k, "count": counts[k]} for k in sorted(counts)],
            "rule": "fresh: collected within 1.5 intervals; aging: within 3; stale: older; manual and disabled "
                    "collectors are never scheduled"}


# ---- persisted signals ----------------------------------------------------------------------------------------------
def persist_signals(conn: Any, t: str, b: str, now: datetime, tr: dict[str, Any], opp: dict[str, Any],
                    window_days: int) -> dict[str, int]:
    """Replace this analyzer's active signals with the current ones (human-acknowledged ones are left alone)."""
    expired = conn.execute(text(
        "UPDATE trend_signals SET status='expired', updated_at=:now WHERE tenant_id=:t AND brand_id=:b AND "
        "status='active' AND metadata->>'generator' = :g"), {"now": now, "t": t, "b": b, "g": GENERATOR}).rowcount
    created = 0
    exp = now + timedelta(days=window_days)
    for e in tr["topics"] if tr["status"] == "ok" else []:
        if e["direction"] not in ("new", "rising") or not e["counts"]:  # current news that only one publisher reports is no signal
            continue
        conf = e["confidence"]
        conn.execute(text(
            "INSERT INTO trend_signals (tenant_id, brand_id, signal_type, title, description, confidence, urgency, "
            "source_items, recommended_actions, expires_at, status, synthetic, metadata) VALUES (:t, :b, "
            "'trending_topic', :ti, :d, :c, :u, CAST(:si AS jsonb), CAST(:ra AS jsonb), :exp, 'active', :syn, "
            "CAST(:md AS jsonb))"),
            {"t": t, "b": b, "ti": f"{'New' if e['direction'] == 'new' else 'Rising'}: {e['label']}",
             "d": f"{e['current_count']} items in the last {window_days} days vs {e['previous_count']} in the "
                  f"previous {window_days} days, across {e['sources']} sources and {e['competitors']} competitors.",
             "c": conf, "u": "high" if conf >= 0.7 else ("normal" if conf >= 0.4 else "low"),
             "si": json.dumps(e["evidence_item_ids"]),
             "ra": json.dumps([{"action": "plan_content", "topic": e["topic"],
                                "reason": "rising third-party attention; plan an original explainer"}]),
             "exp": exp, "syn": e["synthetic"],
             "md": json.dumps({"generator": GENERATOR, "topic": e["topic"], "direction": e["direction"],
                               "components": e["components"], "growth": e["growth"],
                               "window_days": window_days})})
        created += 1
    for o in [o for o in opp["opportunities"] if o["counts"]][:5]:
        if o["score"] < 0.3:
            continue
        conn.execute(text(
            "INSERT INTO trend_signals (tenant_id, brand_id, signal_type, title, description, confidence, urgency, "
            "source_items, recommended_actions, expires_at, status, synthetic, metadata) VALUES (:t, :b, "
            "'opportunity', :ti, :d, :c, :u, CAST(:si AS jsonb), CAST(:ra AS jsonb), :exp, 'active', :syn, "
            "CAST(:md AS jsonb))"),
            {"t": t, "b": b, "ti": f"Opportunity: {o['label']}", "d": o["rationale"], "c": min(1.0, o["score"]),
             "u": "high" if o["score"] >= 0.7 else ("normal" if o["score"] >= 0.4 else "low"),
             "si": json.dumps(o["evidence_item_ids"]),
             "ra": json.dumps([{"action": "plan_content", "topic": o["topic"],
                                "reason": "covered by others, under-covered by the brand"
                                if opp["own_coverage_basis"] == "own_property_sources"
                                else "covered by others; the brand's own coverage is not reported"}]),
             "exp": exp, "syn": o["synthetic"],
             "md": json.dumps({"generator": GENERATOR, "topic": o["topic"], "components": o["components"],
                               "own_coverage_basis": opp["own_coverage_basis"], "window_days": window_days})})
        created += 1
    return {"signals_created": created, "signals_expired": expired}


# ---- daily brief ----------------------------------------------------------------------------------------------------
def brief_sections(conn: Any, t: str, b: str, now: datetime, brief_type: str) -> tuple[list[dict[str, Any]], str,
                                                                                       list[str], bool]:
    """Sections, summary, every evidence item id, synthetic flag. Each section has a ``status`` (ok | no_data)."""
    window = 1 if brief_type == "daily" else 7
    last = conn.execute(text("SELECT max(generated_at) FROM intelligence_briefs WHERE tenant_id=:t AND brand_id=:b "
                             "AND brief_type=:bt"), {"t": t, "b": b, "bt": brief_type}).scalar()
    since = last if last is not None else now - timedelta(days=window)
    rows = load_rows(conn, t, b, now - timedelta(days=28))
    new = conn.execute(text(
        "SELECT i.item_id, i.title, i.item_type, i.synthetic, s.name AS source_name, "
        "COALESCE(i.published_at, i.collected_at, i.created_at) AS at FROM research_items i "
        "LEFT JOIN research_sources s ON s.source_id = i.source_id AND s.tenant_id = i.tenant_id AND "
        f"s.brand_id = i.brand_id WHERE {LIVE} AND COALESCE(i.collected_at, i.created_at) > :since "
        "ORDER BY at DESC LIMIT 200"), {"t": t, "b": b, "since": since}).mappings().all()
    tr = trends(rows, now, 7, earliest(conn, t, b))
    opp = opportunities(rows, now, 14, own_source_count(conn, t, b))
    cre = creative_references(rows, now, 28)
    fr = freshness_report(conn, t, b, now)
    quarantined = int(conn.execute(text(
        "SELECT count(*) FROM research_items WHERE tenant_id=:t AND brand_id=:b AND revoked_at IS NULL AND "
        "processing_status='quarantined' AND COALESCE(collected_at, created_at) > :since"),
        {"t": t, "b": b, "since": since}).scalar() or 0)
    failed = conn.execute(text(
        "SELECT c.collection_id, c.source_id, c.error_code FROM research_collections c WHERE c.tenant_id=:t AND "
        "c.brand_id=:b AND c.status='failed' AND c.created_at > :since ORDER BY c.created_at DESC LIMIT 20"),
        {"t": t, "b": b, "since": since}).mappings().all()

    moves: dict[str, dict[str, Any]] = {}
    new_ids = {str(r["item_id"]) for r in new}
    for r in rows:
        if r.item_id in new_ids and r.competitor_id:
            m = moves.setdefault(r.competitor_id, {"competitor_id": r.competitor_id, "name": r.competitor_name,
                                                   "new_items": 0, "formats": Counter(), "topics": Counter(),
                                                   "evidence_item_ids": []})
            m["new_items"] += 1
            m["formats"][r.attrs.get("format") or r.item_type] += 1
            m["topics"].update(r.topics)
            m["evidence_item_ids"].append(r.item_id)
    move_list = [{"competitor_id": m["competitor_id"], "name": m["name"], "new_items": m["new_items"],
                  "formats": [{"format": k, "count": v} for k, v in m["formats"].most_common(4)],
                  "topics": [{"topic": k, "label": topic_label(k), "count": v} for k, v in m["topics"].most_common(4)],
                  "evidence_item_ids": m["evidence_item_ids"][:10]}
                 for m in sorted(moves.values(), key=lambda m: (-m["new_items"], m["name"] or ""))]
    gaps = [s for s in fr["sources"] if s["freshness"] in ("stale", "never_collected", "collector_disabled")
            or s["status"] == "error"]

    def sec(key: str, title: str, content: Any, ids: list[str], empty: bool, note: str | None = None):
        return {"key": key, "title": title, "status": "no_data" if empty else "ok", "content": content,
                "evidence_item_ids": ids[:50], "note": note}

    by_type = Counter(r["item_type"] for r in new)
    sections = [
        sec("new_since_last_brief", "New since the last brief",
            {"since": format_utc(since), "count": len(new),
             "by_type": [{"item_type": k, "count": v} for k, v in sorted(by_type.items(), key=lambda kv: -kv[1])],
             "items": [{"item_id": str(r["item_id"]), "title": r["title"], "item_type": r["item_type"],
                        "source_name": r["source_name"], "published_at": _iso(r["at"]),
                        "synthetic": bool(r["synthetic"])} for r in new[:10]]},
            [str(r["item_id"]) for r in new], not new),
        sec("competitor_moves", "Competitor moves", move_list,
            [i for m in move_list for i in m["evidence_item_ids"]], not move_list),
        sec("trends", "Trends", {"status": tr["status"], "history_days": tr["history_days"],
                                 "required_history_days": tr["required_history_days"],
                                 "topics": [{k: e[k] for k in ("topic", "label", "direction", "confidence",
                                                                  "current_count", "previous_count",
                                                                  "evidence_item_ids")} for e in tr["topics"][:6]]},
            [i for e in tr["topics"][:6] for i in e["evidence_item_ids"]], not tr["topics"],
            "Not enough history to compare two periods: counts only." if tr["status"] != "ok" else None),
        sec("opportunities", "Opportunities", {"own_coverage_basis": opp["own_coverage_basis"],
                                               "items": opp["opportunities"][:5]},
            [i for o in opp["opportunities"][:5] for i in o["evidence_item_ids"]], not opp["opportunities"]),
        sec("creative_references", "Creative references (patterns only)",
            {"usage": USAGE, "formats": [{k: f[k] for k in ("format", "count", "median_duration_seconds",
                                                           "hook_patterns", "cta_kinds", "example_item_ids")}
                                         for f in cre["formats"][:5]]},
            [i for f in cre["formats"][:5] for i in f["example_item_ids"]], not cre["formats"]),
        sec("data_gaps", "Data gaps and freshness",
            {"freshness": fr["summary"], "gaps": gaps[:20], "quarantined_new_items": quarantined,
             "failed_runs": [{"collection_id": str(f["collection_id"]), "source_id": str(f["source_id"]),
                              "error_code": f["error_code"]} for f in failed]},
            [], not fr["sources"], None if fr["sources"] else "No research source is registered: not reported."),
    ]
    ids = list(dict.fromkeys(i for s in sections for i in s["evidence_item_ids"]))
    synthetic = any(r.synthetic for r in rows) or any(bool(r["synthetic"]) for r in new) or not rows
    top = next((o for o in opp["opportunities"] if o["counts"]), None)
    rising = [e for e in tr["topics"] if e["direction"] in ("new", "rising") and e["counts"]]
    summary = (f"{len(new)} new research items since {format_utc(since)[:10]}; {len(move_list)} competitors active; "
               + (f"{len(rising)} rising topics" if tr["status"] == "ok" else "trend history insufficient")
               + (f"; top opportunity: {top['label']} (score {top['score']})" if top else "; no opportunity scored")
               + f"; {len(gaps)} sources need attention.")
    return sections, summary, ids, synthetic


__all__ = ["GENERATOR", "Row", "brief_sections", "competitor_analysis", "creative_references", "earliest",
           "freshness_report", "load_rows", "opportunities", "own_source_count", "persist_signals", "trends"]
