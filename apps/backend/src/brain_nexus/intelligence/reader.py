"""The research worker reads approved public sources (Mission 48; PROPOSED ADR-0089).

Before every page: the work is still wanted, the budget is open, the source is still approved, robots.txt allows this address, and the time the site
asks for between two pages has gone by. One worker at a time reads a site, also when several clients follow it. The way out is ``connectors.egress``:
only https, only public addresses, only the hosts of the sources that this brand approved, every redirect asked again, everything bounded.

What is kept: the page's own dates and how sure they are, its text (when the right to keep it was given), and a new version only when the text changed.
A page that asks not to be kept, that needs a login or payment, or that holds something like a password is left out, and it says why."""

from __future__ import annotations

import os
import re
import socket
import threading
import time
import urllib.robotparser
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import Connection, text

from brain_nexus.connectors import safe_parse as sp
from brain_nexus.connectors.egress import ConnectorEgressPolicy, EgressFetcher, EgressRefused, FetchResult, HostRateLimiter
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.intelligence import facts as F
from brain_nexus.intelligence import rules as R
from brain_nexus.intelligence import sources as S
from brain_nexus.intelligence.jobs import SOURCE_OPEN, Jobs, backoff
from brain_nexus.intelligence.profiles import SYSTEM, CiProfileIn, window

CONNECTOR = "company_research"
AGENT = "brain-nexus-connector"
MEDIA = {"text/html": "text/html", "application/xhtml+xml": "text/html", "text/plain": "text/plain", "text/markdown": "text/plain", "text/csv": "text/csv",
         "application/pdf": "application/pdf", "application/json": "application/json",
         "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         "application/vnd.openxmlformats-officedocument.presentationml.presentation": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}
TYPES = (*MEDIA, "application/xml", "text/xml", "application/rss+xml", "application/atom+xml", "application/feed+json")
MAX_BYTES = 10 * 1024 * 1024
TURN_PAGES, TURN_S = 60, 240  # after that somebody else has a turn; the batch goes on later
SITEMAPS, CRAWL = 200, 200    # for one list
OPEN_AFTER = 3                # failures in a row before a site is left alone for a while
LONGEST_DELAY = 30.0          # a site that asks for more gets one page per turn
NOT_OURS = frozenset({"EGRESS_DISABLED", "KILL_SWITCH", "CONNECTOR_UNKNOWN", "CONNECTOR_NOT_APPROVED", "CONNECTOR_RECORD_ENDED", "CONNECTOR_MAY_NOT", "NO_POLICY",
                      "REAL_TRANSPORT_IN_TEST"})
OF_THE_PAGE = frozenset({"CONTENT_TYPE_REFUSED", "RESPONSE_TOO_LARGE", "ENCODING_REFUSED", "REDIRECT_REFUSED", "REDIRECT_INVALID", "HOST_NOT_ALLOWLISTED", "URL_INVALID",
                         "PORT_REFUSED", "SCHEME_REFUSED", "CREDENTIALS_IN_URL", "IP_LITERAL_REFUSED", "HOST_INVALID"})
KEEP_NOT = re.compile(r"\b(noindex|noarchive|none|noai)\b", re.I)


class Wait(Exception):
    """The batch goes on later. ``code`` None: nothing went wrong."""

    def __init__(self, code: str | None, message: str = "", after: timedelta | None = None, *, site: bool = False):
        super().__init__(message)
        self.code, self.message, self.after, self.site = code, message, after, site


class Page(HTMLParser):
    """Only what the fixed rules read: what the page says about itself, its links and its text in blocks. ``safe_parse`` has checked it before."""

    BLOCK = {"p", "h1", "h2", "h3", "h4", "li", "td", "th", "blockquote", "figcaption", "dd", "dt", "pre"}
    AWAY = {"script", "style", "nav", "footer", "aside", "form", "template", "noscript", "svg", "iframe", "button"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.links: list[tuple[str, str]] = []
        self.feeds: list[tuple[str, str]] = []
        self.title = self.structured = self.canonical = ""
        self.lang = ""
        self.blocks: list[str] = []
        self._buf: list[str] = []
        self._away = 0
        self._in = ""
        self._href: str | None = None
        self._words: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "html":
            self.lang = a.get("lang", "")[:20]
        elif tag == "meta":
            self.meta.setdefault((a.get("name") or a.get("property") or a.get("itemprop") or "").lower(), a.get("content", "")[:500])
        elif tag == "link":
            rel = a.get("rel", "").lower().split()
            if "canonical" in rel:
                self.canonical = a.get("href", "")
            elif "alternate" in rel and a.get("type", "").lower() in ("application/rss+xml", "application/atom+xml"):
                self.feeds.append((a.get("href", ""), a.get("title", "")[:200]))
        elif tag == "time" and a.get("datetime") and "date" not in self.meta and not self._away:
            self.meta["date"] = a["datetime"][:60]
        if tag == "script" and a.get("type", "").lower() == "application/ld+json":
            self._in = "ld"
        elif tag == "title" and not self.title:
            self._in = "title"
        if tag in self.AWAY:
            self._away += 1
        elif tag == "a" and a.get("href") and len(self.links) < 3000:
            self._href, self._words = a["href"], []
        elif tag in self.BLOCK or tag in ("div", "section", "article", "br", "tr"):
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "title"):
            self._in = ""
        if tag in self.AWAY:
            self._away = max(0, self._away - 1)
        elif tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join(" ".join(self._words).split())[:200]))
            self._href = None
        elif tag in self.BLOCK or tag in ("div", "section", "article", "tr"):
            self._flush()

    def handle_data(self, data: str) -> None:
        if self._in == "ld":
            self.structured = (self.structured + data)[:200_000]
        elif self._in == "title":
            self.title = (self.title + data)[:300]
        elif not self._away:
            self._buf.append(data)
            if self._href is not None:
                self._words.append(data)

    def _flush(self) -> None:
        if t := " ".join("".join(self._buf).split()):
            self.blocks.append(t)
        self._buf = []

    def close(self) -> None:
        super().close()
        self._flush()


@dataclass
class Text:
    title: str
    body: str
    reader: str
    media: str
    truncated: bool = False
    published: tuple[datetime | None, str, str | None] = (None, R.UNKNOWN, None)
    modified: datetime | None = None
    language: str = ""
    page: Page | None = None


@dataclass
class Turn:
    """One batch in one worker's hands."""

    b: dict[str, Any]
    src: dict[str, Any]
    s: CiProfileIn
    span: tuple[datetime, datetime]
    hosts: frozenset[str]
    counts: dict[str, int] = field(default_factory=dict)
    pages: int = 0
    began: float = field(default_factory=time.monotonic)

    def add(self, k: str, n: int = 1) -> None:
        self.counts[k] = self.counts.get(k, 0) + n


@dataclass
class Reader(Jobs):
    egress: Any = None                # tests: a fetcher without a network. None: the real way out, off as shipped
    isolation: str = "subprocess"
    sleep: Callable[[float], None] = time.sleep
    beat: Callable[[], None] = lambda: None
    name: str = field(default_factory=lambda: f"{socket.gethostname()}:{os.getpid()}:{threading.get_ident()}")
    limiter: HostRateLimiter = field(default_factory=HostRateLimiter)
    turn_pages: int = TURN_PAGES
    _robots: dict[str, tuple[float, Any, str]] = field(default_factory=dict)
    _last: dict[str, float] = field(default_factory=dict)

    # ---- the way out ----------------------------------------------------------------------------------------------------------------------
    def fetcher(self, brand: str, hosts: frozenset[str]) -> EgressFetcher:
        policy = ConnectorEgressPolicy.from_dict(CONNECTOR, {"brand_hosts": {brand: sorted(hosts)}, "content_types": TYPES, "max_bytes": MAX_BYTES, "max_redirects": 3,
                                                            "rate_limit": 60, "total_timeout_s": 60, "read_timeout_s": 20})
        if self.egress is not None:
            return EgressFetcher({CONNECTOR: policy}, transport=self.egress.transport, resolver=self.egress.resolver, enabled=self.egress.enabled, record=self.egress.record,
                                 kill_switch=self.egress.kill_switch, rate_limiter=self.limiter)
        from brain_nexus.connectors.egress import db_kill_switch
        from brain_nexus.core.connector_records import asker

        return EgressFetcher({CONNECTOR: policy}, kill_switch=db_kill_switch(self.db), rate_limiter=self.limiter, record=asker(self.db))

    def get(self, t: Turn, url: str, *, etag: str | None = None, last_modified: str | None = None, page: bool = True) -> FetchResult:
        """One request, after ``keep`` and the pause that the site asks for. Counted before its answer is used."""
        if (why := self.keep(t.b)) is not None:
            raise Wait(None, why, timedelta(0))  # not a fault: it goes on as soon as it is wanted again
        host = urlsplit(url).hostname or ""
        delay = max(t.src["min_delay_ms"] / 1000, self._delay(host))
        if (left := self._last.get(host, -1e9) + delay - time.monotonic()) > 0:
            if left > LONGEST_DELAY:
                raise Wait(None, "the site asks for a long pause", timedelta(seconds=left))
            self.sleep(left)
        self.beat()
        n = 0
        try:
            res = self.fetcher(t.b["brand_id"], t.hosts).fetch(CONNECTOR, url, brand_id=t.b["brand_id"], correlation_id=f"research-{t.b['batch_id']}", etag=etag,
                                                               last_modified=last_modified)
            n = len(res.body)
            return res
        except EgressRefused as e:
            if e.code in NOT_OURS:
                raise Wait(e.code, e.message, timedelta(minutes=10)) from None
            if e.code == "RATE_LIMITED":
                raise Wait(None, e.message, timedelta(minutes=1)) from None
            if e.status in (429, 503):
                m = re.search(r"wait (\d+) s", e.message)
                raise Wait("SITE_BUSY", e.message, timedelta(seconds=min(86400, max(60, int(m[1])))) if m else None, site=True) from None
            if e.status is None and e.code not in OF_THE_PAGE or (e.status or 0) >= 500:
                raise Wait(e.code, e.message, site=True) from None
            raise
        finally:
            self._last[host] = time.monotonic()
            t.pages += 1
            with self.scope(t.b["tenant_id"], t.b["brand_id"]) as conn:
                conn.execute(text("INSERT INTO ci_usage (tenant_id, brand_id, job_id, source_id, kind, requests, bytes) VALUES (:t, :b, :j, :s, 'page', 1, :n)"),
                             {"t": t.b["tenant_id"], "b": t.b["brand_id"], "j": t.b["job_id"], "s": t.b["source_id"], "n": n})
            if page and t.pages >= self.turn_pages:
                t.counts["_full"] = 1

    def _delay(self, host: str) -> float:
        got = self._robots.get(host)
        try:
            return float(got[1].crawl_delay(AGENT) or 0) if got else 0.0
        except (TypeError, ValueError):
            return 0.0

    def robots(self, t: Turn, url: str) -> Any:
        """The rules of the site, read once a day. No file: nothing is restricted. Not readable: nothing is read."""
        host = urlsplit(url).hostname or ""
        got = self._robots.get(host)
        if got is None or time.monotonic() - got[0] > 86400:
            rules, how = urllib.robotparser.RobotFileParser(), "allowed"
            try:
                rules.parse(self.get(t, f"https://{host}/robots.txt", page=False).body[:500_000].decode("utf-8", "replace").splitlines())
            except EgressRefused as e:
                if e.status is None or not 400 <= e.status < 500 and e.code != "CONTENT_TYPE_REFUSED":
                    raise Wait("ROBOTS_UNAVAILABLE", f"robots.txt could not be read ({e.code})", site=True) from None
                rules.parse([])
                how = "none"
            got = self._robots[host] = (time.monotonic(), rules, how)
            with self.scope(t.b["tenant_id"], t.b["brand_id"]) as conn:
                conn.execute(text("UPDATE ci_sources SET robots=CASE WHEN state='approved' AND :r='disallowed' THEN 'partly' ELSE :r END WHERE source_id=:s"),
                             {"r": how, "s": t.b["source_id"]})
        return got[1]

    # ---- one batch -----------------------------------------------------------------------------------------------------------------------
    def work(self, tenant: str, brand: str, batch_id: str) -> dict[str, Any]:
        b = self.claim(tenant, brand, batch_id, f"{self.name}:{uuid.uuid4().hex[:8]}")  # a second try in the same process is somebody else
        if b is None:
            return {"batch_id": batch_id, "state": "not_mine"}
        with self.scope(tenant, brand) as conn:
            src = dict(conn.execute(text("SELECT * FROM ci_sources WHERE source_id=:s"), {"s": b["source_id"]}).mappings().one())
            pr = self.need_profile(conn)
            hosts = R.hosts(conn.execute(text(f"SELECT s.url FROM ci_sources s WHERE {SOURCE_OPEN}")).scalars())
        hosts |= {h.removeprefix("www.") for h in hosts} | {f"www.{h}" for h in hosts if h.count(".") == 1}
        t = Turn(b, src, pr["settings"], window(pr, self.clock()), hosts)
        how, code, message, again = "done", None, None, None
        try:
            with self._alone(src["host"]):
                if b["step"] == "list":
                    self._list(t)
                elif self._read(t):
                    how, again = "waiting", self.clock()  # more pages are open: after the others had their turn
            with self.scope(tenant, brand) as conn:
                conn.execute(text("UPDATE ci_sources SET failures=0, open_again_at=NULL, last_error=NULL, last_read_at=:n WHERE source_id=:s"), {"n": self.clock(), "s": b["source_id"]})
        except Wait as e:
            how, code, message, again = "waiting", e.code, e.message, self.clock() + (backoff(b["attempts"]) if e.after is None else e.after)
            if e.code in NOT_OURS:
                self._said(t, e.code)
                b["attempts"] = 0  # not a failure of the source: it waits until people opened the way
            elif e.code:
                self._failed(t, e, again)
        except Exception as e:  # noqa: BLE001 - the batch never stays "running"; the type is recorded, no content
            how, code, message, again = "waiting", "READER_ERROR", type(e).__name__, self.clock() + backoff(b["attempts"])
            self._log(b, e)
        t.counts.pop("_full", None)
        how = self.end(b, how, t.counts, code=code, message=message, again=again)
        return {"batch_id": batch_id, "state": how, "error_code": code, **t.counts}

    @staticmethod
    def _log(b: dict[str, Any], e: Exception) -> None:
        import logging

        logging.getLogger("brain_nexus.research").exception("research batch failed: %s", type(e).__name__, extra={"event": "research_batch_failed", "batch_id": str(b["batch_id"])})

    def _said(self, t: Turn, code: str) -> None:
        with self.scope(t.b["tenant_id"], t.b["brand_id"]) as conn:
            conn.execute(text("UPDATE ci_sources SET last_error=:c WHERE source_id=:s"), {"c": code[:64], "s": t.b["source_id"]})

    def _failed(self, t: Turn, e: Wait, again: datetime) -> None:
        """Three failures in a row: the site is left alone, longer each time, for every batch of this source."""
        with self.scope(t.b["tenant_id"], t.b["brand_id"]) as conn:
            n = conn.execute(text("UPDATE ci_sources SET failures=failures+1, last_error=:c WHERE source_id=:s RETURNING failures"), {"c": (e.code or "")[:64], "s": t.b["source_id"]}).scalar_one()
            if n >= OPEN_AFTER or e.code == "SITE_BUSY":
                conn.execute(text("UPDATE ci_sources SET open_again_at=:a WHERE source_id=:s"), {"a": max(again, self.clock() + backoff(n - OPEN_AFTER + 1)), "s": t.b["source_id"]})
                if n == OPEN_AFTER:
                    self.audit(conn, None, t.b["tenant_id"], t.b["brand_id"], "source_left_alone", str(t.b["source_id"]), {"code": e.code, "failures": n}, ok=False)

    @contextmanager
    def _alone(self, host: str) -> Iterator[None]:
        """One reader for one site on the whole installation. The lock goes with the connection, so a worker that dies holds nothing."""
        with self.db.engine.connect() as c:
            if not c.execute(text("SELECT pg_try_advisory_lock(hashtextextended('ci-site:' || :h, 0))"), {"h": host.removeprefix("www.")}).scalar():
                raise Wait(None, "somebody else reads this site", timedelta(seconds=20))
            c.commit()
            try:
                yield
            finally:
                c.execute(text("SELECT pg_advisory_unlock(hashtextextended('ci-site:' || :h, 0))"), {"h": host.removeprefix("www.")})
                c.commit()

    # ---- which pages there are ------------------------------------------------------------------------------------------------------------
    def _found(self, conn: Connection, t: Turn, url: str, *, hint: datetime | None = None, changed: datetime | None = None, title: str | None = None, entry: str | None = None,
               key: str | None = None) -> bool:
        if conn.execute(text("SELECT count(*) FROM ci_documents WHERE source_id=:s"), {"s": t.b["source_id"]}).scalar_one() >= t.src["max_pages"]:
            t.counts["over_limit"] = t.counts.get("over_limit", 0) + 1
            return False
        if hint is None and (d := R.day_in_url(url)):
            hint = d[0]
        lo, hi = t.span
        early = hint is None and changed is not None and changed < lo  # last changed before the range starts: it cannot be younger
        state, why = ("outside", "OUT_OF_RANGE") if early or (hint is not None and not lo - timedelta(days=1) <= hint <= hi + timedelta(days=1)) else ("found", None)
        r = conn.execute(text(
            "INSERT INTO ci_documents AS d (tenant_id, brand_id, source_id, url, url_key, title, hint_at, modified_at, entry_text, state, state_why) VALUES (:t, :b, :s, :u, :k, :ti, :h,"
            " :m, :e, :st, :w) ON CONFLICT (tenant_id, brand_id, url_key) DO UPDATE SET modified_at=coalesce(EXCLUDED.modified_at, d.modified_at), hint_at=coalesce(d.hint_at,"
            " EXCLUDED.hint_at), state=CASE WHEN d.state='read' AND EXCLUDED.modified_at > d.checked_at THEN 'found' WHEN d.state='outside' AND EXCLUDED.state='found' AND d.version=0"
            " THEN 'found' ELSE d.state END WHERE d.source_id=EXCLUDED.source_id RETURNING (xmax = 0)"),
            {"t": t.b["tenant_id"], "b": t.b["brand_id"], "s": t.b["source_id"], "u": url, "k": key or R.url_key(url), "ti": (title or "")[:300] or None, "h": hint, "m": changed,
             "e": entry and entry[:20000], "st": state, "w": why}).scalar()
        t.add("listed")
        if r:
            t.add("new")
        return bool(r)

    def _list(self, t: Turn) -> None:
        kind, url = t.src["kind"], t.src["url"]
        if kind in ("feed", "youtube_channel", "api"):
            return self._feed(t, url, kind)
        with self.scope(t.b["tenant_id"], t.b["brand_id"]) as conn:
            self._found(conn, t, url, title=t.src["name"])
        if kind == "document":
            return None
        rules = self.robots(t, url)
        root = f"https://{urlsplit(url).hostname}"
        maps = [m for x in (rules.site_maps() or []) if (m := R.clean_url(x)) and (urlsplit(m).hostname or "") in t.hosts] or [f"{root}/sitemap.xml"]
        listed = self._maps(t, maps, urlsplit(url).path.rsplit("/", 1)[0] + "/")
        full = listed > 0 and not t.counts.get("over_limit") and not t.counts.get("lists_not_read") and len(maps) <= SITEMAPS
        self._crawl(t, url, deep=listed == 0)
        with self.scope(t.b["tenant_id"], t.b["brand_id"]) as conn:
            conn.execute(text("UPDATE ci_sources SET listed_all=:f WHERE source_id=:s"), {"f": full, "s": t.b["source_id"]})
        return None

    def _maps(self, t: Turn, maps: list[str], prefix: str) -> int:
        from brain_nexus.sandbox.knowledge_collectors import parse_sitemap

        seen: set[str] = set()
        n, lo = 0, t.span[0]
        while maps and len(seen) < SITEMAPS:
            url = maps.pop(0)
            if url in seen:
                continue
            seen.add(url)
            try:
                res = self.get(t, url)
                if "xml" not in res.content_type:
                    continue
                sp.parse(res.body, "application/xml", res.charset, isolation=self.isolation)
                what, rows = parse_sitemap(res.body)
            except (EgressRefused, sp.ParseRefused) as e:
                t.add("lists_not_read")
                if len(seen) == 1:
                    self._said(t, e.code)
                continue
            if what == "index":
                maps += [u for loc, changed in rows if (u := R.clean_url(loc)) and (urlsplit(u).hostname or "") in t.hosts and (changed is None or changed >= lo)]
                continue
            with self.scope(t.b["tenant_id"], t.b["brand_id"]) as conn:
                for loc, changed in rows:
                    u = R.clean_url(loc)
                    if u and (urlsplit(u).hostname or "") in t.hosts and urlsplit(u).path.startswith(prefix):
                        n += 1
                        self._found(conn, t, u, changed=changed)
        return n

    def _crawl(self, t: Turn, start: str, *, deep: bool) -> None:
        """The first page (its feeds are candidates); without a list of pages also the links below it, as deep as the profile says. They are read here."""
        todo, seen = [(start, 0)], {R.url_key(start)}
        prefix = urlsplit(start).path.rsplit("/", 1)[0] + "/"
        while todo and len(seen) < 5000 and t.pages < CRAWL:
            url, depth = todo.pop(0)
            page = self._page(t, url)
            if page is None:
                continue
            self._candidates(t, url, page)
            if not deep or depth >= t.s.depth:
                continue
            for href, words in page.links:
                u = R.clean_url(href, url)
                if u is None or (urlsplit(u).hostname or "") not in t.hosts or not urlsplit(u).path.startswith(prefix) or R.url_key(u) in seen \
                        or re.search(r"\.(jpe?g|png|gif|webp|svg|zip|mp4|mp3|css|js|ico|woff2?)$", urlsplit(u).path, re.I):
                    continue
                seen.add(R.url_key(u))
                with self.scope(t.b["tenant_id"], t.b["brand_id"]) as conn:
                    self._found(conn, t, u, title=words or None)
                todo.append((u, depth + 1))

    def _candidates(self, t: Turn, url: str, page: Page) -> None:
        """Feeds of the page, and links to other sites that fit the profile. They wait for a person; nothing of them is read."""
        if "find_sources" not in t.s.uses:
            return
        with self.scope(t.b["tenant_id"], t.b["brand_id"]) as conn:
            for href, title in page.feeds[:10]:
                if (u := R.clean_url(href, url)) and S.add(conn, t.b["tenant_id"], t.b["brand_id"], t.s, url=u, name=title or f"Feed of {t.src['name']}", kind="feed",
                                                          found_by="feed_link", found_at=url, evidence=f"the page {url[:300]} names this feed", by=SYSTEM):
                    t.add("candidates")
            for href, words in page.links:
                u = R.clean_url(href, url)
                host = urlsplit(u).hostname if u else None
                if not host or host in t.hosts:
                    continue
                points, _why, category, _r = S.judge(u, words, "", t.s)
                if points >= 45 and category in t.s.categories and S.add(conn, t.b["tenant_id"], t.b["brand_id"], t.s, url=f"https://{host}/", name=words or host, kind="website",
                                                                         found_by="page_link", found_at=url, evidence=f"linked as \"{(words or u)[:200]}\" on {url[:250]}", by=SYSTEM):
                    t.add("candidates")

    def _feed(self, t: Turn, url: str, kind: str) -> None:
        from brain_nexus.sandbox.knowledge_acquisition import CollectorError
        from brain_nexus.sandbox.knowledge_collectors import html_text, next_link, parse_feed, records_to_entries

        seen: set[str] = set()
        following: str | None = url
        lo = t.span[0]
        while following and following not in seen and len(seen) < 50:
            seen.add(following)
            first = following == url
            have = t.src["validators"] if first and t.b["kind"] == "refresh" else {}
            if kind != "youtube_channel" and not self.robots(t, following).can_fetch(AGENT, following):
                raise Wait("ROBOTS_DISALLOWED", "robots.txt does not allow this address", timedelta(days=1), site=True)
            try:
                res = self.get(t, following, etag=have.get("etag"), last_modified=have.get("last_modified"))
                if res.status == 304:
                    t.add("unchanged")
                    return
                if kind == "api":
                    data = sp.parse(res.body, "application/json", res.charset, isolation=self.isolation).data
                    rows = [(e.external_ref, e.title, e.content, e.published_at, None) for e in records_to_entries(data, False)]
                    after = next_link(data)
                else:
                    sp.parse(res.body, "application/xml", res.charset, isolation=self.isolation)
                    f = parse_feed(res.body)
                    rows = [(e.get("link") or e.get("guid"), html_text(e.get("title", "")), html_text(e.get("content") or e.get("summary") or ""), R._time(e.get("published")),
                             R._time(e.get("updated"))) for e in f.entries]
                    after = f.next_url
            except (EgressRefused, sp.ParseRefused, CollectorError) as e:
                raise Wait(e.code, e.message, site=True) from None
            with self.scope(t.b["tenant_id"], t.b["brand_id"]) as conn:
                for ref, title, body, day, changed in rows:
                    link = R.clean_url(ref or "", following)
                    own = None if link and ref and "://" in ref else R.sha(f"{url} {ref or title} {body[:200]}")
                    self._found(conn, t, link if own is None else url, hint=day, changed=changed, title=title, entry=f"{title}\n{body}".strip() or None, key=own)
                if first:
                    import json

                    conn.execute(text("UPDATE ci_sources SET validators=CAST(:v AS jsonb) WHERE source_id=:s"),
                                 {"v": json.dumps({"etag": res.etag, "last_modified": res.last_modified}), "s": t.b["source_id"]})
            days = [r[3] for r in rows if r[3]]
            nxt = R.clean_url(after, following) if after else None
            following = None if not nxt or urlsplit(nxt).hostname != urlsplit(url).hostname or (days and min(days) < lo) else nxt

    # ---- reading pages --------------------------------------------------------------------------------------------------------------------
    def _read(self, t: Turn) -> bool:
        """The open pages of this part. True: some are left for the next turn."""
        step, b = t.b["step"], t.b
        where = {"read": "d.state='found' AND d.hint_at >= :lo AND d.hint_at < :hi", "undated": "d.state='found' AND (d.hint_at IS NULL OR d.hint_at < :lo OR d.hint_at >= :hi)",
                 "recheck": "d.state='read' AND d.entry_text IS NULL AND (d.checked_at IS NULL OR d.checked_at < :since)"}[step]
        since = self.clock() - (timedelta(0) if b["kind"] == "reread" else timedelta(days=min(30, t.s.fresh_days)))
        with self.scope(b["tenant_id"], b["brand_id"]) as conn:
            if step == "recheck":  # what this job looked at already is not looked at again
                since = min(since, conn.execute(text("SELECT created_at FROM ci_jobs WHERE job_id=:j"), {"j": b["job_id"]}).scalar_one())
            rows = conn.execute(text(f"SELECT d.document_id, d.url FROM ci_documents d WHERE d.source_id=:s AND {where} ORDER BY coalesce(d.hint_at, d.modified_at, d.discovered_at) DESC,"
                                     " d.document_id LIMIT :n"), {"s": b["source_id"], "lo": b["window_start"], "hi": b["window_end"], "since": since, "n": self.turn_pages + 1}).all()
        for i, (did, url) in enumerate(rows):
            if i >= self.turn_pages or t.counts.get("_full") or time.monotonic() - t.began > TURN_S:
                return True
            self._page(t, url, str(did))
        return len(rows) > self.turn_pages

    def _doc(self, t: Turn, url: str, did: str | None) -> dict[str, Any] | None:
        with self.scope(t.b["tenant_id"], t.b["brand_id"]) as conn:
            r = conn.execute(text("SELECT * FROM ci_documents WHERE " + ("document_id=:d" if did else "url_key=:k")), {"d": did, "k": R.url_key(url)}).mappings().first()
            return dict(r) if r else None

    def _state(self, t: Turn, d: dict[str, Any], state: str, why: str | None = None, **more: Any) -> None:
        sets = "".join(f", {k}=:{k}" for k in more)
        with self.scope(t.b["tenant_id"], t.b["brand_id"]) as conn:
            conn.execute(text(f"UPDATE ci_documents SET state=:s, state_why=:w, checked_at=:n{sets} WHERE document_id=:d"),
                         {"s": state, "w": why, "n": self.clock(), "d": d["document_id"], **more})
            if state in ("gone", "skipped") and d["version"]:
                F.mark_stale(conn, t.b["tenant_id"], t.b["brand_id"], str(d["document_id"]), None, {"gone": "the page is no longer there"}.get(state, "the page may no longer be kept"), self.clock())
        t.add(state)

    def _page(self, t: Turn, url: str, did: str | None = None) -> Page | None:
        d = self._doc(t, url, did)
        if d is None or d["state"] in ("deleted", "skipped", "gone") or (did is None and d["state"] == "read" and t.b["kind"] != "discovery" and d["entry_text"]):
            return None
        host = urlsplit(d["url"]).hostname or ""
        if d["entry_text"] and (host not in t.hosts or t.src["kind"] in ("youtube_channel", "api")):
            self._keep(t, d, Text((d["title"] or "")[:300], d["entry_text"], "entry-1", "text/plain", published=(d["hint_at"], R.STATED if d["hint_at"] else R.UNKNOWN, "feed" if d["hint_at"] else None),
                                  modified=d["modified_at"]), None)
            return None
        if host not in t.hosts:
            self._state(t, d, "skipped", "HOST_NOT_APPROVED")
            return None
        if not self.robots(t, d["url"]).can_fetch(AGENT, d["url"]):
            self._state(t, d, "skipped", "ROBOTS_DISALLOWED")
            with self.scope(t.b["tenant_id"], t.b["brand_id"]) as conn:
                conn.execute(text("UPDATE ci_sources SET robots='partly' WHERE source_id=:s"), {"s": t.b["source_id"]})
            return None
        known = bool(did and d["version"])  # while links are followed the page itself is needed, also when it did not change
        try:
            res = self.get(t, d["url"], etag=d["etag"] if known else None, last_modified=d["last_modified"] if known else None)
            if res.status == 304:
                self._state(t, d, "read")
                t.add("unchanged")
                return None
            doc = self.read_text(res, d)
        except EgressRefused as e:
            gone = e.status in (404, 410)
            state = "gone" if gone else "skipped" if e.status in (401, 402, 403, 451) or e.code in OF_THE_PAGE else "failed"
            self._state(t, d, state, "NOT_FOUND" if gone else "NOT_PUBLIC" if e.status in (401, 402, 403, 451) else e.code)
            return None
        except (sp.ParseRefused, F.NotReadable) as e:
            self._state(t, d, "failed", e.code[:64])
            return None
        if doc.page is not None and (KEEP_NOT.search(f"{res.robots_tag or ''} {doc.page.meta.get('robots', '')}") or re.search(r'"isAccessibleForFree"\s*:\s*"?false', doc.page.structured, re.I)):
            self._state(t, d, "skipped", "SITE_ASKS_NOT_TO_KEEP" if '"isAccessibleForFree"' not in doc.page.structured else "NEEDS_PAYMENT")
            return doc.page
        self._keep(t, d, doc, res)
        return doc.page

    def read_text(self, res: FetchResult, d: dict[str, Any]) -> Text:
        """The text of one answer, by the readers that the library uses: bounded, untrusted files in a process of their own."""
        now, media = self.clock(), MEDIA.get(res.content_type)
        if media is None:
            raise F.NotReadable("CONTENT_TYPE_REFUSED", "this kind of file is not read")
        if media == "text/html":
            got = sp.parse(res.body, "text/html", res.charset, isolation=self.isolation)
            page = Page()
            page.feed(res.body.decode(res.charset or "utf-8", "replace"))
            page.close()
            body = "\n".join(page.blocks)
            body = body if len(body) >= 80 else got.text
            title = (" ".join(page.title.split()) or got.title or d["title"] or urlsplit(d["url"]).path)[:300]
            return Text(title, sp._clean(body), "html-1", media, got.truncated, R.published(page.meta, page.structured, d["url"], d["hint_at"], body, now),
                        R.modified(page.meta, page.structured, res.last_modified, now), page.lang, page)
        from brain_nexus.memory.feed_work import Failed, read_text

        title = d["title"] or urlsplit(d["url"]).path.rsplit("/", 1)[-1] or urlsplit(d["url"]).hostname or ""
        try:
            got_file = read_text(media, res.body, title[:300], None, "file", isolation=self.isolation)
        except Failed as e:
            raise F.NotReadable(getattr(e, "code", "DOCUMENT_INVALID"), str(e)) from None
        body = "\n".join(b if a == title else f"{a}\n{b}" for a, b in got_file.sections)
        return Text(title[:300], body, got_file.extractor[:40], media, got_file.truncated, R.published({}, "", d["url"], d["hint_at"], body, now), R.modified({}, "", res.last_modified, now))

    def _keep(self, t: Turn, d: dict[str, Any], doc: Text, res: FetchResult | None) -> None:
        """Decide whether the text belongs here; store a version when it is new; take the statements out of it."""
        from brain_nexus.memory.enrichment import NOT_REPORTED, language_of
        from brain_nexus.sandbox.intelligence_collect import instruction_like_text

        body = doc.body.strip()[:1_500_000]
        day, sure, how = doc.published
        base = {"title": doc.title or None, "published_at": day, "published_confidence": sure, "published_how": how, "modified_at": doc.modified or d["modified_at"],
                "etag": res.etag if res else None, "last_modified": res.last_modified if res else None}
        lang = (doc.language.split("-")[0].lower() or language_of(body))[:20]
        low = f"{doc.title}\n{body}".lower()
        why = ("EMPTY" if len(body) < 40 else "CREDENTIAL" if secret_kinds(low if len(low) < 200_000 else low[:200_000]) else
               "LEFT_OUT" if any(re.search(rf"\b{re.escape(x.lower())}\b", low) for x in t.s.leave_out) else
               "LANGUAGE" if t.s.languages and lang not in {x.lower()[:2] for x in t.s.languages} and lang != NOT_REPORTED[:20] else
               "NO_DATE" if day is None and t.s.undated == "leave_out" else None)
        if why:
            return self._state(t, d, "skipped", why, **base)
        if day is not None and not t.span[0] <= day < t.span[1] + timedelta(days=1):
            return self._state(t, d, "outside", "OUT_OF_RANGE", **base)
        digest, finger, now = R.sha(body), R.fingerprint(body), self.clock()
        synthetic = bool(res.record.synthetic_transport) if res else bool(t.src["synthetic"])
        with self.scope(t.b["tenant_id"], t.b["brand_id"]) as conn:
            conn.execute(text("SELECT 1 FROM ci_documents WHERE document_id=:d FOR UPDATE"), {"d": d["document_id"]})
            last = conn.execute(text("SELECT version, text_sha256 FROM ci_document_versions WHERE document_id=:d ORDER BY version DESC LIMIT 1"), {"d": d["document_id"]}).first()
            if last is not None and last[1] == digest:
                v, same = last[0], d["same_as"]
                t.add("unchanged")
            else:
                same = conn.execute(text(
                    "SELECT v.document_id FROM ci_document_versions v JOIN ci_documents x USING (document_id) WHERE v.document_id<>:d AND x.same_as IS NULL AND x.state='read' AND"
                    " x.version=v.version AND (v.text_sha256=:h OR (bit_count((('x' || v.fingerprint)::bit(64)) # (('x' || :f)::bit(64))) <= 3 AND length(v.text) BETWEEN :a AND :z))"
                    " ORDER BY (v.text_sha256=:h) DESC, x.published_at NULLS LAST, v.collected_at LIMIT 1"),
                    {"d": d["document_id"], "h": digest, "f": finger, "a": int(len(body) * 0.9), "z": int(len(body) * 1.1) + 1}).scalar()
                v = (last[0] if last else 0) + 1
                strange = instruction_like_text(low[:200_000])
                kept = bool(t.src["full_text"])
                conn.execute(text(
                    "INSERT INTO ci_document_versions (document_id, tenant_id, brand_id, version, text, text_sha256, fingerprint, media, bytes, language, reader, truncated, extracted,"
                    " extracted_why, flags, synthetic, collected_at) VALUES (:d, :t, :b, :v, :x, :h, :f, :m, :n, :l, :r, :tr, :e, :ew, :fl, :syn, :now)"),
                    {"d": d["document_id"], "t": t.b["tenant_id"], "b": t.b["brand_id"], "v": v, "x": body if kept else "(not kept: the right to keep the text was not given)", "h": digest,
                     "f": finger, "m": doc.media, "n": len(res.body) if res else len(body.encode()), "l": lang, "r": doc.reader, "tr": doc.truncated,
                     "e": "none" if same else "done", "ew": "the same text stands in another page" if same else None,
                     "fl": [x for x, y in (("instruction_like", strange), ("entry_of_a_feed", res is None), ("text_not_kept", not kept)) if y], "syn": synthetic, "now": now})
                if last is not None:
                    F.mark_stale(conn, t.b["tenant_id"], t.b["brand_id"], str(d["document_id"]), body, "the page says something else now", now)
                    t.add("changed")
                if not same:
                    n = F.take_out(conn, t.b["tenant_id"], t.b["brand_id"], t.s, source=t.src, document_id=str(d["document_id"]), version=v, title=doc.title, body=body,
                                   published=day, held="the text speaks to a program, not to a reader" if strange else None, synthetic=synthetic, now=now)
                    t.add("statements", n)
            conn.execute(text(
                "UPDATE ci_documents SET state='read', state_why=:w, version=:v, title=:title, published_at=:published_at, published_confidence=:published_confidence,"
                " published_how=:published_how, modified_at=:modified_at, etag=:etag, last_modified=:last_modified, collected_at=coalesce(collected_at, :now), checked_at=:now,"
                " same_as=:same WHERE document_id=:d"), {**base, "w": "SAME_TEXT" if same else None, "v": v, "now": now, "same": same, "d": d["document_id"]})
        t.add("same" if same and (last is None or last[1] != digest) else "read")


__all__ = ["AGENT", "CONNECTOR", "Page", "Reader", "Text", "Turn", "Wait"]
