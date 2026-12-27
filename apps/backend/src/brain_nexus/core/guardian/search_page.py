"""Can search engines show an approved page? (Mission 45, T26: the technical part; sandbox, pre-T00). No migration.

Read together with the check of the link (``core.guardian.destinations``), from the same answer plus the file ``robots.txt`` of
the same website. Only what is written there counts; nothing is guessed about a position in the results. The newest reading of
every page is a row in ``guardian_measurements``. It never stops a post: a page may be kept away from search engines on purpose,
so a person judges it on the page of the links.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from sqlalchemy import Connection, text

from brain_nexus.core.guardian import measure as ME
from brain_nexus.publishing.destinations import norm

MEASURE = "search_page"
CRAWLERS = ("Googlebot", "Bingbot")
POINTS = {"noindex": "it asks search engines not to show it", "robots": "the file robots.txt keeps search engines away",
          "canonical": "it names another page as the original", "title": "it has no title",
          "description": "it has no description for the results", "heading": "it has no main heading"}


class _Head(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.canonical: str | None = None
        self.text = {"title": "", "h1": ""}
        self._in: str | None = None
        self._svg = 0  # a drawing may have a title of its own

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "svg":
            self._svg += 1
        elif tag == "meta" and (name := a.get("name", "").strip().lower()):
            self.meta[name] = f"{self.meta.get(name, '')} {a.get('content', '')}".strip()
        elif tag == "link" and "canonical" in a.get("rel", "").lower().split():
            self.canonical = self.canonical or a.get("href", "").strip() or None
        elif tag in self.text and not self._svg:
            self._in = tag
        elif tag == "img" and self._in == "h1":  # a heading that is a picture counts with its description
            self.text["h1"] += a.get("alt", "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "svg":
            self._svg = max(0, self._svg - 1)
        if tag == self._in:
            self._in = None

    def handle_data(self, data: str) -> None:
        if self._in:
            self.text[self._in] += data


def _kept_out(rule: str) -> bool:
    """``noindex`` for everybody or for one of the two large search engines (``googlebot: noindex``)."""
    for part in rule.lower().split(","):
        agent, sep, said = part.rpartition(":")
        if said.strip() in ("noindex", "none") and (not sep or agent.strip() in {c.lower() for c in CRAWLERS}):
            return True
    return False


def points(url: str, body: bytes, *, charset: str | None = None, robots_tag: str | None = None, robots: str | None = "") -> dict[str, Any]:
    """``robots``: the text of robots.txt, empty when the website has none, ``None`` when it could not be read."""
    p = _Head()
    try:
        words = body.decode(charset or "utf-8", "replace")
    except LookupError:
        words = body.decode("utf-8", "replace")
    p.feed(words)
    p.close()
    found = []
    if any(_kept_out(p.meta.get(k, "")) for k in ("robots", "googlebot", "bingbot")) or _kept_out(robots_tag or ""):
        found.append("noindex")
    if robots:
        rules = RobotFileParser()
        rules.parse(robots.splitlines())
        if not all(rules.can_fetch(c, url) for c in CRAWLERS):
            found.append("robots")
    original = urljoin(url, p.canonical) if p.canonical else None
    if original and _bare(original) != _bare(url):
        found.append("canonical")
    found += [k for k, there in (("title", p.text["title"]), ("description", p.meta.get("description", "")), ("heading", p.text["h1"]))
              if not there.strip()]
    return {"points": found, "original": original[:500] if original and "canonical" in found else None, "robots_read": robots is not None}


def _bare(url: str) -> str:
    """With or without ``www.`` it is the same page here."""
    return norm(url).replace("://www.", "://", 1)


def robots_of(url: str, fetch: Callable[[str], tuple[int | None, str | None]]) -> str | None:
    """``fetch`` gives the status and the text. A website that says there is no such file forbids nothing."""
    status, said = fetch(f"https://{urlsplit(url).hostname}/robots.txt")
    if said is not None:
        return said
    return "" if status is not None and 400 <= status < 500 and status != 429 else None


def _subject(brand: str, url: str) -> str:
    return hashlib.sha256(f"{brand}|{norm(url)}".encode()).hexdigest()[:32]


def store(conn: Connection, tenant: str, brand: str, url: str, got: dict[str, Any], stand_in: bool) -> None:
    n = len(got["points"])
    ME.store(conn, tenant, MEASURE, _subject(brand, url), float(n), "points", "warning" if n else "ok", "check of the link", url=url,
             brand_id=brand, stand_in=stand_in, **got)


def newest(conn: Connection, tenant: str, brand: str, urls: list[str], now: datetime, max_age: Any) -> dict[str, dict[str, Any]]:
    keys = {_subject(brand, u): u for u in urls}
    out = {}
    for r in conn.execute(text(
            "SELECT DISTINCT ON (subject) subject, detail, measured_at FROM guardian_measurements WHERE tenant_id=:t AND measure=:m AND"
            " subject = ANY(:s) ORDER BY subject, measured_at DESC, seq DESC"), {"t": tenant, "m": MEASURE, "s": list(keys)}).mappings():
        d, old = r["detail"], now - r["measured_at"] > max_age
        said = [POINTS[k] + (f" ({d['original']})" if k == "canonical" and d.get("original") else "") for k in d["points"] if k in POINTS]
        out[keys[r["subject"]]] = {"state": "unknown" if old else "warning" if said else "ok", "points": said,
                                   "robots_read": bool(d.get("robots_read")), "read_at": r["measured_at"].isoformat()}
    return out


__all__ = ["MEASURE", "POINTS", "newest", "points", "robots_of", "store"]
