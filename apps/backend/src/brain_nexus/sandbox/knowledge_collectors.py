"""Mission 43 (operator OP-05, OP-06; beyond RC4; sandbox, pre-T00): working paths for every knowledge source type.

Network kinds (``rss``, ``website_fetch``, ``public_api``, ``youtube_channel``) fetch ONLY through
``connectors.egress.EgressFetcher`` (https, per-connector host allowlist, every DNS answer public, pinned address, byte
and time limits, kill switch) with the connector ids ``knowledge_<kind>``. They exist only while
``BN_CONNECTOR_EGRESS_ENABLED`` is on; it ships off and the allowlist ships empty, so by default the acquisition engine
keeps using ``DisabledNetworkCollector`` and nothing leaves the machine. Tests inject a transport or use loopback.

* rss: RSS 2.0 / RSS 1.0 / Atom. Backfill follows RFC 5005 ``next`` / ``prev-archive`` links on the same host.
* website_fetch: the page itself plus same-host sitemap pages changed in the window. ``robots.txt`` is fetched and
  obeyed on every run, on top of the recorded human review (unavailable for a server error = no collection).
* public_api: a public JSON document (list, or an object holding one) with an optional same-host next-page link. No
  credential is ever sent.
* youtube_channel: the channel's public Atom feed. YouTube lists only the most recent videos there, so the run records
  that older videos are not covered.

Imports (``document_upload``, ``licensed_import``, ``social_export``, ``client_knowledge``) take a file a human is
authorized to supply: txt, md, html, csv, json, docx. A PDF or any other type is refused by name, never half-read.

Fetched and imported text is untrusted data: bounded parsing (``safe_parse``), then the engine's own secret and
instruction screens. Nothing here follows a link found in content.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit
from urllib.robotparser import RobotFileParser
from xml.parsers import expat

from brain_nexus.connectors import safe_parse as sp
from brain_nexus.connectors.egress import EgressFetcher, EgressRefused, FetchResult, HostRateLimiter

UTC = timezone.utc
NETWORK_COLLECTORS = ("rss", "website_fetch", "public_api", "youtube_channel")
IMPORT_COLLECTORS = ("document_upload", "licensed_import", "social_export", "client_knowledge")
USER_AGENT = "brain-nexus-connector"
MAX_PAGES = 5
MAX_WEB_PAGES = 20
MAX_IMPORT_BYTES = 2 * 1024 * 1024
MAX_DOCX_XML = 8 * 1024 * 1024
MAX_PART = 12_000
IMPORT_TYPES = {".txt": "text/plain", ".md": "text/markdown", ".html": "text/html", ".htm": "text/html",
                ".csv": "text/csv", ".json": "application/json",
                ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
_LISTS = ("items", "results", "data", "entries", "articles", "posts", "records")
_TITLE = ("title", "name", "headline")
_BODY = ("content", "body", "text", "message", "caption", "description", "summary", "abstract")
_LINK = ("url", "link", "permalink", "html_url", "external_ref", "id")
_TIME = ("published_at", "published", "publishedAt", "created_time", "created_at", "timestamp", "date", "updated_at")
_LIMITER = HostRateLimiter()  # one per process: runs share the per-host limit
_CHANNEL = re.compile(r"^UC[A-Za-z0-9_-]{22}$")


def _err(code: str, message: str) -> Exception:
    from brain_nexus.sandbox.knowledge_acquisition import CollectorError

    return CollectorError(code, message[:300])


def _entry(ref: str | None, title: str, content: str, at: datetime | None, synthetic: bool):
    from brain_nexus.sandbox.knowledge_acquisition import KnowledgeEntry

    title = re.sub(r"\s+", " ", title or "").strip()[:300]
    content = (content or "").strip()[:20000]
    return KnowledgeEntry(external_ref=(ref or None) and ref[:500], title=title or content[:80], content=content or title,
                          published_at=at, synthetic=synthetic)


def _when(v: Any) -> datetime | None:
    from brain_nexus.sandbox.intelligence_collect import _parse_time

    return _parse_time(v)


def html_text(fragment: str) -> str:
    """Plain text of an HTML fragment (scripts, styles and frames dropped). Bounded; never raises on bad markup."""
    if "<" not in (fragment or ""):
        return re.sub(r"\s+", " ", fragment or "").strip()
    try:
        return re.sub(r"\s+", " ", sp.parse_inline(fragment.encode("utf-8"), "text/html", "utf-8")["text"]).strip()
    except sp.ParseRefused as e:
        raise _err(e.code, e.message) from None


# ---- feeds ----------------------------------------------------------------------------------------------------------
@dataclass
class Feed:
    entries: list[dict[str, Any]]
    next_url: str | None
    root: str = ""  # the outermost element: rss, RDF or feed


def _refuse_dtd(*_a: Any) -> None:
    raise sp.ParseRefused("DTD_REFUSED", "XML DOCTYPE / entity declarations are refused")


def parse_feed(data: bytes) -> Feed:
    """RSS / Atom structure of bytes that already passed ``safe_parse`` (which refuses DTDs, depth and size)."""
    p = expat.ParserCreate(namespace_separator=" ")
    p.buffer_text = True
    p.StartDoctypeDeclHandler = p.EntityDeclHandler = p.ExternalEntityRefHandler = _refuse_dtd
    entries: list[dict[str, Any]] = []
    state: dict[str, Any] = {"cur": None, "field": None, "depth": 0, "at": 0, "next": None}
    names = {"title": "title", "description": "summary", "summary": "summary", "encoded": "content",
             "content": "content", "pubDate": "published", "published": "published", "date": "published",
             "updated": "updated", "guid": "guid", "id": "guid", "link": "link"}

    def start(name: str, attrs: dict[str, str]) -> None:
        state["depth"] += 1
        local = name.rsplit(" ", 1)[-1]
        state.setdefault("root", local)
        if local in ("item", "entry"):
            state["cur"] = {}
            return
        if local == "link" and attrs.get("href"):
            rel = attrs.get("rel", "alternate")
            if state["cur"] is not None and rel == "alternate":
                state["cur"].setdefault("link", attrs["href"].strip())
            elif state["cur"] is None and rel in ("next", "prev-archive"):
                state["next"] = state["next"] or attrs["href"].strip()
            return
        if state["cur"] is not None and state["field"] is None and local in names:
            state["field"], state["at"], state["buf"] = names[local], state["depth"], []

    def end(name: str) -> None:
        local = name.rsplit(" ", 1)[-1]
        if state["field"] is not None and state["depth"] == state["at"]:
            value = "".join(state["buf"]).strip()
            if value:
                state["cur"].setdefault(state["field"], value)
            state["field"] = None
        elif local in ("item", "entry") and state["cur"] is not None:
            entries.append(state["cur"])
            state["cur"] = None
        state["depth"] -= 1

    def chars(s: str) -> None:
        if state["field"] is not None:
            state["buf"].append(s)

    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, chars
    try:
        p.Parse(data, True)
    except expat.ExpatError as e:
        raise sp.ParseRefused("XML_INVALID", expat.ErrorString(e.code)) from None
    return Feed(entries, state["next"], state.get("root", ""))


def _in_window(rows: list[Any], since: datetime, until: datetime, limit: int) -> list[Any]:
    """Undated entries, then dated ones oldest first, so a cursor set to the newest stored date never skips one.
    Entries sharing the last date are kept together for the same reason."""
    undated = [e for e in rows if e.published_at is None][:limit]
    dated = sorted((e for e in rows if e.published_at is not None and since < e.published_at <= until),
                   key=lambda e: (e.published_at, e.external_ref or ""))
    room = max(1, limit - len(undated)) if dated else 0
    out = dated[:room]
    out += [e for e in dated[room:] if out and e.published_at == out[-1].published_at]
    return undated + out


# ---- network collectors ---------------------------------------------------------------------------------------------
@dataclass
class NetworkCollector:
    """One run's fetches. ``detail`` and ``network_calls`` are stored with the run (hosts and codes, never bodies)."""

    kind: str
    egress: EgressFetcher
    correlation_id: str | None = None
    isolation: str = "subprocess"
    synthetic: bool = False
    network_calls: int = 0
    detail: dict[str, Any] = field(default_factory=dict)
    position: datetime | None = None  # overrides the cursor for sources without publication dates

    def _get(self, url: str) -> FetchResult:
        self.network_calls += 1
        res = self.egress.fetch(f"knowledge_{self.kind}", url, correlation_id=self.correlation_id)
        self.synthetic = self.synthetic or bool(res.record.synthetic_transport)
        return res

    def _parse(self, res: FetchResult, ctype: str | None = None) -> sp.ParsedDocument:
        return sp.parse(res.body, ctype or res.content_type, res.charset, isolation=self.isolation)

    @staticmethod
    def _same_host(base: str, link: str | None) -> str | None:
        if not link:
            return None
        url = urljoin(base, link)
        a, b = urlsplit(base), urlsplit(url)
        return url if (a.scheme, a.netloc) == (b.scheme, b.netloc) and url != base else None

    def fetch(self, source: dict[str, Any], node: dict[str, Any], since: datetime, until: datetime,
              limit: int) -> list[Any]:
        try:
            out = getattr(self, f"_{self.kind}")(source, since, until, limit)
        except EgressRefused as e:
            raise _err(e.code, e.message) from None
        except sp.ParseRefused as e:
            raise _err(e.code, e.message) from None
        self.detail["synthetic_transport"] = self.synthetic
        return out

    # RSS / Atom
    def _rss(self, source: dict[str, Any], since: datetime, until: datetime, limit: int) -> list[Any]:
        return self._feed(source["url"], since, until, limit)

    def _feed(self, url: str, since: datetime, until: datetime, limit: int) -> list[Any]:
        rows, seen, pages, following = [], set(), 0, url
        while following and pages < MAX_PAGES and following not in seen:
            seen.add(following)
            res = self._get(following)
            self._parse(res, "application/xml")  # DTD, depth, node and size limits, in the isolated parser
            feed = parse_feed(res.body)
            pages += 1
            page = [_entry(e.get("link") or e.get("guid"), html_text(e.get("title", "")),
                           html_text(e.get("content") or e.get("summary") or ""),
                           _when(e.get("published") or e.get("updated")), self.synthetic)
                    for e in feed.entries if e.get("title") or e.get("summary") or e.get("content")]
            rows += page
            dated = [e.published_at for e in page if e.published_at is not None]
            if dated and min(dated) <= since:
                following = None  # the page already reaches past the window
            else:
                following = self._same_host(following, feed.next_url)
        self.detail.update(pages=pages, listed=len(rows), history_complete=following is None)
        return _in_window(rows, since, until, limit)

    # YouTube channel (public Atom feed)
    def _youtube_channel(self, source: dict[str, Any], since: datetime, until: datetime, limit: int) -> list[Any]:
        out = self._feed(channel_feed_url(source["url"]), since, until, limit)
        self.detail["coverage"] = "the public channel feed lists only the most recent videos"
        return out

    # public JSON API
    def _public_api(self, source: dict[str, Any], since: datetime, until: datetime, limit: int) -> list[Any]:
        rows, seen, pages, following = [], set(), 0, source["url"]
        while following and pages < MAX_PAGES and following not in seen:
            seen.add(following)
            doc = self._parse(self._get(following), "application/json")
            pages += 1
            rows += records_to_entries(doc.data, self.synthetic)
            following = self._same_host(following, next_link(doc.data))
        self.detail.update(pages=pages, listed=len(rows), history_complete=following is None)
        return _in_window(rows, since, until, limit)

    # website
    def _robots(self, url: str) -> RobotFileParser:
        parts = urlsplit(url)
        robots = RobotFileParser()
        try:
            res = self._get(f"{parts.scheme}://{parts.netloc}/robots.txt")
        except EgressRefused as e:
            if e.code == "HTTP_STATUS" and re.search(r"status 4\d\d", e.message):
                robots.parse([])  # RFC 9309: a missing robots.txt restricts nothing
                self.detail["robots"] = "absent"
                return robots
            raise _err("ROBOTS_UNAVAILABLE", f"robots.txt could not be read ({e.code}); nothing was collected") from None
        robots.parse(res.body.decode("utf-8", "replace").splitlines())
        self.detail["robots"] = "read"
        return robots

    def _website_fetch(self, source: dict[str, Any], since: datetime, until: datetime, limit: int) -> list[Any]:
        url = source["url"]
        robots = self._robots(url)
        if not robots.can_fetch(USER_AGENT, url):
            raise _err("ROBOTS_DISALLOWED", "robots.txt disallows this page")
        pages: list[tuple[str, datetime | None]] = [(url, None)]
        maps = [m for m in (robots.site_maps() or []) if self._same_host(url, m)][:2]
        if robots.crawl_delay(USER_AGENT):  # a site that asks for a delay gets one page per run
            self.detail["crawl_delay"], maps = str(robots.crawl_delay(USER_AGENT)), []
        prefix = urlsplit(url).path.rsplit("/", 1)[0] + "/"
        listed = []
        for m in maps:
            listed += self._sitemap(m, depth=0)
        skipped = 0
        for loc, changed in sorted(listed, key=lambda x: (x[1] or since, x[0])):
            if loc in {u for u, _ in pages} or not self._same_host(url, loc) or not urlsplit(loc).path.startswith(prefix):
                continue
            if changed is not None and not since < changed <= until:
                continue
            if not robots.can_fetch(USER_AGENT, loc):
                skipped += 1
                continue
            pages.append((loc, changed))
        out = []
        for loc, changed in pages[:min(limit, MAX_WEB_PAGES)]:
            try:
                res = self._get(loc)
            except EgressRefused as e:
                if loc == url or e.code != "HTTP_STATUS":
                    raise
                skipped += 1
                continue
            title, body, at = page_text(res, self._parse(res))
            if body:
                out.append(_entry(loc, title, body, at or changed, self.synthetic))
        left = len(pages) - min(len(pages), limit, MAX_WEB_PAGES)
        self.detail.update(pages=len(out), sitemap_urls=len(listed), skipped=skipped, history_complete=left == 0)
        if left == 0:
            self.position = until  # every change of the window was read; undated pages rely on content dedup
        return out

    def _sitemap(self, url: str, depth: int) -> list[tuple[str, datetime | None]]:
        res = self._get(url)
        self._parse(res, "application/xml")
        kind, rows = parse_sitemap(res.body)
        if kind == "index":
            if depth:
                return []
            return [x for loc, _ in rows[:3] if self._same_host(url, loc) for x in self._sitemap(loc, 1)]
        return rows[:2000]


def channel_feed_url(url: str) -> str:
    """The public feed URL of a channel given its feed URL or its ``/channel/<id>`` page."""
    parts = urlsplit(url or "")
    if (parts.hostname or "").lower() not in ("www.youtube.com", "youtube.com"):
        raise _err("CHANNEL_URL_INVALID", "a YouTube channel source needs a www.youtube.com channel or feed URL")
    m = re.match(r"^/channel/([^/]+)/?", parts.path)
    cid = m.group(1) if m else (parse_qs(parts.query).get("channel_id") or [""])[0]
    if not _CHANNEL.match(cid):
        raise _err("CHANNEL_URL_INVALID", "the URL does not name a channel id (UC...)")
    return f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}"


def parse_sitemap(data: bytes) -> tuple[str, list[tuple[str, datetime | None]]]:
    p = expat.ParserCreate(namespace_separator=" ")
    p.buffer_text = True
    p.StartDoctypeDeclHandler = p.EntityDeclHandler = p.ExternalEntityRefHandler = _refuse_dtd
    st: dict[str, Any] = {"kind": "urlset", "field": None, "cur": {}, "buf": []}
    out: list[tuple[str, datetime | None]] = []

    def start(name: str, _a: dict[str, str]) -> None:
        local = name.rsplit(" ", 1)[-1]
        if local == "sitemapindex":
            st["kind"] = "index"
        elif local in ("url", "sitemap"):
            st["cur"] = {}
        elif local in ("loc", "lastmod"):
            st["field"], st["buf"] = local, []

    def end(name: str) -> None:
        local = name.rsplit(" ", 1)[-1]
        if local == st["field"]:
            st["cur"].setdefault(local, "".join(st["buf"]).strip())
            st["field"] = None
        elif local in ("url", "sitemap") and st["cur"].get("loc"):
            out.append((st["cur"]["loc"], _when(st["cur"].get("lastmod"))))

    def chars(s: str) -> None:
        if st["field"]:
            st["buf"].append(s)

    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, chars
    try:
        p.Parse(data, True)
    except expat.ExpatError as e:
        raise sp.ParseRefused("XML_INVALID", expat.ErrorString(e.code)) from None
    return st["kind"], out


def page_text(res: FetchResult, doc: sp.ParsedDocument) -> tuple[str, str, datetime | None]:
    """Title, article text and the stated publication time of a page (no stated time = None)."""
    if doc.kind != "html":
        return doc.title or res.url_host, doc.text, None
    from brain_nexus.sandbox.intelligence_collect import _Html

    h = _Html()
    h.feed(res.body.decode(res.charset or "utf-8", "replace"))
    h.close()
    body = "\n\n".join(h.paras)
    return (doc.title or h.title or res.url_host, body if len(body) >= 80 else doc.text,
            _when(h.meta.get("article:published_time")))


# ---- records (JSON / CSV) -------------------------------------------------------------------------------------------
def _pick(d: dict[str, Any], keys: tuple[str, ...]) -> Any:
    return next((d[k] for k in keys if d.get(k) not in (None, "", [])), None)


def next_link(data: Any) -> str | None:
    if not isinstance(data, dict):
        return None
    v = data.get("next") or data.get("next_url") or data.get("next_page_url")
    links = data.get("links")
    if v is None and isinstance(links, dict):
        v = links.get("next")
    return v if isinstance(v, str) else None


def records_to_entries(data: Any, synthetic: bool) -> list[Any]:
    rows = data if isinstance(data, list) else next(
        (data[k] for k in _LISTS if isinstance(data.get(k), list)), None) if isinstance(data, dict) else None
    if rows is None:
        raise _err("RECORDS_NOT_FOUND", "the document holds no list of records")
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        body, title = _pick(r, _BODY), _pick(r, _TITLE)
        if not isinstance(body, str) and not isinstance(title, str):
            continue
        body = html_text(str(body or title))
        ref = _pick(r, _LINK)
        out.append(_entry(str(ref) if ref is not None else None,
                          html_text(str(title)) if title else re.split(r"(?<=[.!?])\s", body)[0][:200], body,
                          _when(_pick(r, _TIME)), synthetic))
    return out


# ---- authorized imports ---------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Extracted:
    entries: list[Any]
    media_type: str
    extractor: str
    char_count: int
    truncated: bool


def _parts(name: str, body: str) -> list[tuple[str, str]]:
    """(title, text) parts: markdown headings start a part; a long part is split at paragraph ends."""
    sections: list[tuple[str, list[str]]] = [(name, [])]
    for line in body.splitlines():
        m = re.match(r"^#{1,3}\s+(.{1,200})$", line)
        if m:
            sections.append((m.group(1).strip(), []))
        else:
            sections[-1][1].append(line)
    out: list[tuple[str, str]] = []
    for title, lines in sections:
        cur, n = "", 0
        for para in re.split(r"\n\s*\n", "\n".join(lines).strip()):
            while para:
                piece, para = para[:MAX_PART], para[MAX_PART:]
                if cur and len(cur) + len(piece) + 2 > MAX_PART:
                    n += 1
                    out.append((f"{title} (part {n})", cur))
                    cur = ""
                cur = f"{cur}\n\n{piece}".strip()
        if cur:
            out.append((f"{title} (part {n + 1})" if n else title, cur))
    return out


def docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            info = z.getinfo("word/document.xml")
            if info.file_size > MAX_DOCX_XML:
                raise _err("DOCUMENT_TOO_LARGE", "the document's text part is too large")
            with z.open(info) as f:
                xml = f.read(MAX_DOCX_XML + 1)
    except (zipfile.BadZipFile, KeyError, RuntimeError, NotImplementedError, EOFError):
        raise _err("DOCUMENT_INVALID", "the file is not a readable Word document") from None
    if len(xml) > MAX_DOCX_XML:
        raise _err("DOCUMENT_TOO_LARGE", "the document's text part is too large")
    p = expat.ParserCreate(namespace_separator=" ")
    p.StartDoctypeDeclHandler = p.EntityDeclHandler = p.ExternalEntityRefHandler = _refuse_dtd
    st: dict[str, Any] = {"t": False, "style": "", "buf": []}
    out: list[str] = []

    def start(name: str, attrs: dict[str, str]) -> None:
        local = name.rsplit(" ", 1)[-1]
        if local == "p":
            st["buf"], st["style"] = [], ""
        elif local == "pStyle":
            st["style"] = next((v for k, v in attrs.items() if k.endswith("val")), "")
        elif local == "t":
            st["t"] = True
        elif local in ("tab", "br"):
            st["buf"].append(" ")

    def end(name: str) -> None:
        local = name.rsplit(" ", 1)[-1]
        if local == "t":
            st["t"] = False
        elif local == "p" and (line := "".join(st["buf"]).strip()):
            out.append(f"# {line}" if st["style"].lower().startswith(("heading", "title")) else line)

    def chars(s: str) -> None:
        if st["t"]:
            st["buf"].append(s)

    p.StartElementHandler, p.EndElementHandler, p.CharacterDataHandler = start, end, chars
    try:
        p.Parse(xml, True)
    except expat.ExpatError as e:
        raise _err("DOCUMENT_INVALID", expat.ErrorString(e.code)) from None
    except sp.ParseRefused as e:
        raise _err(e.code, e.message) from None
    return "\n\n".join(out)


def extract_document(filename: str, data: bytes, *, max_items: int, isolation: str = "subprocess") -> Extracted:
    """Entries of one supplied file. Refuses by name what it cannot read completely."""
    name = re.split(r"[\\/]", filename or "")[-1].strip()[:200]
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    media = IMPORT_TYPES.get(ext)
    if media is None:
        raise _err("UNSUPPORTED_DOCUMENT_TYPE", "supported files: " + ", ".join(sorted(IMPORT_TYPES))
                   + ("; export the PDF's text first" if ext == ".pdf" else ""))
    if not data:
        raise _err("DOCUMENT_EMPTY", "the file is empty")
    if len(data) > MAX_IMPORT_BYTES:
        raise _err("DOCUMENT_TOO_LARGE", f"the file exceeds {MAX_IMPORT_BYTES} bytes")
    stem = name.rsplit(".", 1)[0] or name
    try:
        if ext == ".json":
            entries = records_to_entries(sp.parse(data, "application/json", "utf-8", isolation=isolation).data, False)
        elif ext == ".csv":
            entries = _csv_entries(data)
        else:
            if ext == ".docx":
                body = docx_text(data)
            else:
                body = sp.parse(data, "text/html" if media == "text/html" else "text/plain", "utf-8",
                                isolation=isolation).text
            entries = [_entry(f"document:{name}#{i}", t, b, None, False) for i, (t, b) in
                       enumerate(_parts(stem, body), 1)]
    except sp.ParseRefused as e:
        raise _err(e.code, e.message) from None
    if not entries:
        raise _err("DOCUMENT_EMPTY", "no text was found in the file")
    kept = entries[:max_items]
    return Extracted(kept, media, f"m43-{ext[1:]}-v1", sum(len(e.content) for e in kept), len(entries) > len(kept))


def _csv_entries(data: bytes) -> list[Any]:
    try:
        rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
    except (UnicodeDecodeError, csv.Error):
        raise _err("DOCUMENT_INVALID", "the CSV file must be UTF-8 with a header row") from None
    low = [{str(k).strip().lower(): v for k, v in r.items() if k is not None and isinstance(v, str)} for r in rows]
    if not low or not any(k in low[0] for k in (*_BODY, *_TITLE)):
        raise _err("RECORDS_NOT_FOUND", "the CSV header needs a title and/or content column")
    return records_to_entries(low, False)


def egress_enabled(get: Callable[[str], str | None] | None = None) -> bool:
    import os

    from brain_nexus.connectors.egress import ENABLE_ENV

    return ((get or os.environ.get)(ENABLE_ENV) or "0").strip().lower() in {"1", "true", "yes", "on"}


def handed_over(get: Callable[[str], str | None] | None = None) -> bool:
    """Mission 48 (B-16): this program has no way out and the research worker has one, so a collection is given to its queue."""
    import os

    return not egress_enabled(get) and ((get or os.environ.get)("BN_RESEARCH_COLLECTION") or "0").strip().lower() in {"1", "true", "yes", "on"}


def collection_on(get: Callable[[str], str | None] | None = None) -> bool:
    """Approved addresses are read on this installation, here or by the research worker."""
    return egress_enabled(get) or handed_over(get)


def collect_queue() -> str:
    """The queue of the research worker when it does the collecting, else ``""``."""
    from brain_nexus.config.settings import load_worker_config

    return load_worker_config(for_api=False).research_queue if handed_over() else ""


def shown_egress(db: Any) -> EgressFetcher | None:
    """Only to say what is allowed and what is missing: it asks nobody."""
    if not handed_over():
        return default_egress(db)
    from brain_nexus.connectors.egress import db_kill_switch, load_policies
    from brain_nexus.core.connector_records import asker

    return EgressFetcher(load_policies(), kill_switch=db_kill_switch(db), rate_limiter=_LIMITER, record=asker(db), enabled=False)


def default_egress(db: Any) -> EgressFetcher | None:
    """The configured fetcher, or None while egress is off (the shipped state)."""
    if not egress_enabled():
        return None
    from brain_nexus.connectors.egress import db_kill_switch, load_policies
    from brain_nexus.core.connector_records import asker

    return EgressFetcher(load_policies(), kill_switch=db_kill_switch(db), rate_limiter=_LIMITER, record=asker(db))


def backoff(failures: int) -> timedelta:
    """Wait after ``failures`` consecutive failures: 5 minutes doubling up to one day."""
    return min(timedelta(minutes=5 * 2 ** max(0, min(failures, 12) - 1)), timedelta(days=1))


__all__ = ["Extracted", "IMPORT_COLLECTORS", "IMPORT_TYPES", "MAX_IMPORT_BYTES", "NETWORK_COLLECTORS",
           "NetworkCollector", "backoff", "channel_feed_url", "collect_queue", "collection_on", "default_egress", "docx_text",
           "egress_enabled", "handed_over", "shown_egress",
           "extract_document", "html_text", "parse_feed", "parse_sitemap", "records_to_entries"]
