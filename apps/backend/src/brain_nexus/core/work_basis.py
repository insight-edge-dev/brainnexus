"""What the work of a client or brand stands on, beside the map of the work (Mission 45, T44): the search figures, which piece
leads to which, the links and websites, the connected channels and the rules of the brand. Read only, inside the scope the map
has set.

Three states: ``good``, ``attention`` and ``unknown``. What nobody has recorded, checked or renewed lately is unknown; a stand-in is
never good. None of it changes the state of the work itself: a missing figure stops nothing."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.contracts import format_utc
from brain_nexus.core.guardian import connections
from brain_nexus.core.guardian.destinations import MAX_AGE, _same, last_checks

_B = "tenant_id=:t AND (CAST(:b AS text) IS NULL OR brand_id=:b)"


def _n(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _row(key: str, label: str, state: str, words: str, at: datetime | None = None, link: str | None = None) -> dict[str, Any]:
    return {"key": key, "label": label, "state": state, "text": words, "at": format_utc(at) if at else None, "link": link}


def _search(conn: Connection, a: dict[str, Any], now: datetime) -> dict[str, Any]:
    rows = conn.execute(text(f"SELECT state, expires_on, last_success_at, fresh_for_hours, failures FROM search_connectors WHERE {_B}"
                             " AND state <> 'withdrawn'"), a).mappings().all()
    newest = max((r["last_success_at"] for r in rows if r["last_success_at"]), default=None)
    bad = [_n(n, *w) for n, w in (
        (sum(r["state"] == "registered" for r in rows), ("source waits for a second person", "sources wait for a second person")),
        (sum(r["expires_on"] is not None and r["expires_on"] < now.date() for r in rows), ("right has ended", "rights have ended")),
        (sum(r["failures"] > 0 for r in rows), ("source could not be read last time", "sources could not be read last time"))) if n]
    old = sum(r["last_success_at"] is None or now - r["last_success_at"] > timedelta(hours=r["fresh_for_hours"]) for r in rows)
    state, words = (("unknown", "No source of search figures is registered.") if not rows else ("attention", ", ".join(bad) + ".") if bad else
                    ("unknown", f"{_n(old, 'source has', 'sources have')} no figures or old ones.") if old else
                    ("good", f"{_n(len(rows), 'source', 'sources')}, all with figures that are recent enough."))
    return _row("search", "Search figures", state, words, newest, "/search-figures")


def _relations(conn: Connection, a: dict[str, Any]) -> dict[str, Any]:
    kept, asked, wrong, at = conn.execute(text(
        "SELECT count(*) FILTER (WHERE state='accepted'), count(*) FILTER (WHERE state='proposed'), count(*) FILTER (WHERE"
        " state='accepted' AND EXISTS (SELECT 1 FROM content_corrections c WHERE c.tenant_id=r.tenant_id AND c.content_id=r.to_content"
        f" AND c.state='open')), max(coalesce(decided_at, created_at)) FROM content_relations r WHERE {_B} AND state <> 'removed'"), a).one()
    bad = [x for x in (wrong and _n(wrong, "piece leads to one that is being corrected", "pieces lead to one that is being corrected"),
                       asked and _n(asked, "proposal waits for a person", "proposals wait for a person")) if x]
    words = ", ".join([*([_n(kept, "accepted relation", "accepted relations")] if kept else []), *bad])
    return _row("relations", "Which piece leads to which", "attention" if bad else "good" if kept else "unknown",
                f"{words}." if words else "No piece leads to another one yet.", at)


def _links(conn: Connection, tenant: str, links: Iterable[tuple[str, str]], now: datetime) -> dict[str, Any]:
    """``links``: brand and address of every approved link. A post with a broken one waits; posts without a link go on."""
    links, last, seen = list(links), {}, []
    for brand in {b for b, _ in links}:
        last[brand] = last_checks(conn, tenant, brand)
    broken = unsure = 0
    for brand, url in links:
        c = last[brand].get(_same(url))
        seen += [c["checked_at"]] if c else []
        if c is not None and c["result"] == "unhealthy":
            broken += 1
        elif c is None or c["result"] != "healthy" or c["stand_in"] or now - c["checked_at"] > MAX_AGE:
            unsure += 1
    words = ("No link is approved." if not links else
             ", ".join(x for x in (broken and f"{_n(broken, 'link does', 'links do')} not work, posts with "
                                   f"{'it' if broken == 1 else 'them'} wait",
                                   unsure and f"{_n(unsure, 'link was', 'links were')} not really checked in the last day") if x) + "."
             if broken or unsure else f"{_n(len(links), 'link', 'links')}, all checked and working.")
    return _row("links", "Links and websites", "attention" if broken else "unknown" if unsure or not links else "good", words,
                min(seen, default=None), "/workspace/watch/links")


def _channels(conn: Connection, tenant: str, brand: str | None) -> dict[str, Any]:
    mine = [x for x in connections.read(conn, tenant) if brand in (None, x["brand_id"])]
    lost, failed = sum(x["state"] == "critical" for x in mine), sum(x["state"] == "warning" for x in mine)
    trial, unsure = sum(x["test_connection"] for x in mine), sum(x["state"] == "unknown" for x in mine)
    bad = [x for x in (lost and f"{_n(lost, 'connection is', 'connections are')} lost, posts there wait",
                       failed and _n(failed, "renewal failed", "renewals failed")) if x]
    state, words = (("attention", ", ".join(bad) + ".") if bad else ("unknown", "No channel is connected.") if not mine else
                    ("unknown", f"{_n(trial, 'connection is', 'connections are')} only for practice.") if trial else
                    ("unknown", f"{_n(unsure, 'account is', 'accounts are')} not connected yet.") if unsure else
                    ("good", f"{_n(len(mine), 'channel', 'channels')}, all connected."))
    return _row("channels", "Connected channels", state, words, None, "/workspace/watch/connections")


def _rules(conn: Connection, a: dict[str, Any], brands: int) -> dict[str, Any]:
    """How old the rules are is said as a date. After how long they have to be looked at again nobody has decided, so no date is bad."""
    have, oldest = conn.execute(text(
        f"SELECT count(*), min(at) FROM (SELECT brand_id, max(created_at) AS at FROM policy_versions WHERE {_B} GROUP BY brand_id) x"), a).one()
    none = max(brands - have, 0)
    return _row("rules", "Rules of the brand" if brands == 1 else "Rules of the brands", "unknown" if none or not have else "good",
                "No rules are recorded." if not have else f"{_n(none, 'brand has', 'brands have')} no recorded rules." if none else
                "Recorded; the date is that of the oldest version in force.", oldest)


def of(conn: Connection, tenant: str, brand: str | None, links: Iterable[tuple[str, str]], *, admin: bool = False,
       now: datetime | None = None) -> list[dict[str, Any]]:
    at, a = now or datetime.now(timezone.utc), {"t": tenant, "b": brand}
    brands = conn.execute(text(f"SELECT count(*) FROM brands WHERE {_B}"), a).scalar_one()
    rows = [_search(conn, a, at), _relations(conn, a), _links(conn, tenant, links, at), _channels(conn, tenant, brand), _rules(conn, a, brands)]
    # the administrator has these lists over all clients on the pages of the platform
    return [{**r, "link": r["link"] and r["link"].replace("/workspace/watch/", "/platform/guardian/")} for r in rows] if admin else rows


__all__ = ["of"]
