"""The rules of the company research that need no database and no network (Mission 48; PROPOSED ADR-0089)."""

from __future__ import annotations

import calendar
import hashlib
import re
from collections.abc import Iterable, Iterator
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

UTC = timezone.utc
PARTS = ("month", "quarter", "year")
FREQUENCY = {"six_hours": timedelta(hours=6), "daily": timedelta(days=1), "weekly": timedelta(days=7), "monthly": timedelta(days=30)}
STATED, DERIVED, ESTIMATED, UNKNOWN = "stated", "derived", "estimated", "unknown"
SURE = {STATED: 3, DERIVED: 2, ESTIMATED: 1, UNKNOWN: 0}
_TRACKING = re.compile(r"^(utm_\w+|gclid|fbclid|msclkid|mc_[ce]id|igshid|ref|ref_src|_ga|yclid)$", re.I)
_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m} | {m.lower(): i for i, m in enumerate(calendar.month_abbr) if m} | {"sept": 9}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))


# ---- parts of time ---------------------------------------------------------------------------------------------------------------------
def at(d: date) -> datetime:
    return datetime.combine(d, time(), UTC)


def part_start(d: date, part: str) -> date:
    if part == "year":
        return d.replace(month=1, day=1)
    if part == "quarter":
        return d.replace(month=(d.month - 1) // 3 * 3 + 1, day=1)
    return d.replace(day=1)


def next_part(d: date, part: str) -> date:
    d = part_start(d, part)
    months = {"month": 1, "quarter": 3, "year": 12}[part]
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(y, m + 1, 1)


def windows(start: datetime, end: datetime, part: str) -> list[tuple[datetime, datetime]]:
    """The parts from ``start`` to ``end`` without a hole and without an overlap; the first and the last may be shorter."""
    out, cur = [], start
    while cur < end:
        nxt = min(at(next_part(cur.astimezone(UTC).date(), part)), end)
        out.append((cur, nxt))
        cur = nxt
    return out


# ---- addresses --------------------------------------------------------------------------------------------------------------------------
def clean_url(url: str, base: str | None = None) -> str | None:
    """One spelling for one page: no fragment, no tracking words, host in small letters, parameters in order. None: not an https page."""
    try:
        u = urlsplit(urljoin(base, url.strip()) if base else url.strip())
        port = u.port
    except ValueError:
        return None
    host = (u.hostname or "").lower().rstrip(".")
    if u.scheme.lower() != "https" or not host or u.username is not None or port not in (None, 443) or re.search(r"[\s\\\x00-\x1f]", url.strip()):
        return None
    query = urlencode(sorted((k, v) for k, v in parse_qsl(u.query, keep_blank_values=True) if not _TRACKING.match(k)))
    path = re.sub(r"/{2,}", "/", u.path) or "/"
    out = urlunsplit(("https", host, path, query, ""))
    return out if len(out) <= 2048 else None


def url_key(url: str) -> str:
    u = urlsplit(url)
    host = (u.hostname or "").removeprefix("www.")
    path = re.sub(r"/(index|default)\.(html?|php|aspx?)$", "/", u.path).rstrip("/")
    return hashlib.sha256(f"{host}{path}?{u.query}".encode()).hexdigest()


# ---- days ------------------------------------------------------------------------------------------------------------------------------
def _day(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d) if 1900 <= y <= 2100 else None
    except ValueError:
        return None


_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DMY = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MONTH})\.?,?\s+(\d{{4}})\b", re.I)
_MDY = re.compile(rf"\b({_MONTH})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)
_MY = re.compile(rf"\b({_MONTH})\.?,?\s+(\d{{4}})\b", re.I)
_QY = re.compile(r"\b(?:Q([1-4])\s*,?\s*(\d{4})|(first|second|third|fourth)\s+quarter\s+(?:of\s+)?(\d{4}))\b", re.I)
_Y = re.compile(r"\b(?:in|since|by|during|until|from)\s+((?:19|20)\d{2})\b", re.I)
_QUARTER = {"first": 1, "second": 2, "third": 3, "fourth": 4}


def _last(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def days_in(text: str) -> tuple[date, date, str] | None:
    """The first day (or month, quarter, year) that a sentence names, as first and last day, and how sure it is. What it does not say in
    full ("last week", "3/4/2020") is not worked out: that is unknown, never a guess."""
    for pat, order in ((_ISO, (1, 2, 3)), (_DMY, (3, 2, 1)), (_MDY, (3, 1, 2))):
        for m in pat.finditer(text):
            mon = m[order[1]]
            d = _day(int(m[order[0]]), int(mon) if mon.isdigit() else _MONTHS[mon.lower()], int(m[order[2]]))
            if d:
                return d, d, STATED
    if (m := _MY.search(text)) and _day(int(m[2]), 1, 1):
        y, mon = int(m[2]), _MONTHS[m[1].lower()]
        return date(y, mon, 1), _last(y, mon), DERIVED
    if (m := _QY.search(text)) and _day(y := int(m[2] or m[4]), 1, 1):
        q = int(m[1] or _QUARTER[m[3].lower()])
        return date(y, q * 3 - 2, 1), _last(y, q * 3), DERIVED
    if (m := _Y.search(text)) and _day(y := int(m[1]), 1, 1):
        return date(y, 1, 1), date(y, 12, 31), ESTIMATED
    return None


def day_in_url(url: str) -> tuple[datetime, str] | None:
    """A day in the path (``/2019/03/04/`` or ``2019-03-04``) is a good hint, a month a weaker one."""
    path = urlsplit(url).path
    if m := re.search(r"(?<!\d)((?:19|20)\d{2})[/-](\d{1,2})[/-](\d{1,2})(?!\d)", path):
        if d := _day(int(m[1]), int(m[2]), int(m[3])):
            return at(d), DERIVED
    if (m := re.search(r"/((?:19|20)\d{2})/(\d{2})(?:/|$)", path)) and (d := _day(int(m[1]), int(m[2]), 1)):
        return at(d), ESTIMATED
    return None


_META = ("article:published_time", "datepublished", "date", "dc.date", "dc.date.issued", "dcterms.issued", "publish-date", "pubdate", "parsely-pub-date")
_CHANGED = ("article:modified_time", "og:updated_time", "datemodified", "dcterms.modified", "last-modified")


def _time(v: Any) -> datetime | None:
    from brain_nexus.sandbox.intelligence_collect import _parse_time

    t = _parse_time(v)
    if t is None and isinstance(v, str) and (d := _ISO.match(v.strip())):
        day = _day(int(d[1]), int(d[2]), int(d[3]))
        t = at(day) if day else None
    return t if t is None or 1900 <= t.year <= 2100 else None


def published(meta: dict[str, str], structured: str, url: str, listed: datetime | None, body: str, now: datetime) -> tuple[datetime | None, str, str | None]:
    """(day, how sure, where it stood). What the page says about itself comes first, then the feed, then its address, then its first lines."""
    for k in _META:
        if (t := _time(meta.get(k))) and t <= now + timedelta(days=1):
            return t, STATED, f"page: {k}"
    if (m := re.search(r'"datePublished"\s*:\s*"([^"]{8,40})"', structured)) and (t := _time(m[1])) and t <= now + timedelta(days=1):
        return t, STATED, "page: structured data"
    if listed is not None and listed <= now + timedelta(days=1):
        return listed, STATED, "feed"
    if found := day_in_url(url):
        return found[0], found[1], "address"
    if (m := re.search(r"(?:published|posted|updated|date)\s*(?:on)?\s*:?\s*(.{6,30})", body[:600], re.I)) and (d := days_in(m[1])) and d[2] == STATED:
        return at(d[0]), DERIVED, "first lines"
    return None, UNKNOWN, None


def modified(meta: dict[str, str], structured: str, header: str | None, now: datetime) -> datetime | None:
    values = [meta.get(k) for k in _CHANGED]
    if m := re.search(r'"dateModified"\s*:\s*"([^"]{8,40})"', structured):
        values.append(m[1])
    return next((t for v in [*values, header] if v and (t := _time(v)) and t <= now + timedelta(days=1)), None)


# ---- likeness ----------------------------------------------------------------------------------------------------------------------------
def words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def sha(text: str) -> str:
    return hashlib.sha256(" ".join(words(text)).encode()).hexdigest()


def fingerprint(text: str) -> str:
    """64 bits (simhash of word triples): texts that differ in a few words differ in a few bits."""
    w = words(text)
    grams = [" ".join(w[i:i + 3]) for i in range(max(1, len(w) - 2))]
    votes = [0] * 64
    for g in set(grams):
        h = int.from_bytes(hashlib.blake2b(g.encode(), digest_size=8).digest())
        for i in range(64):
            votes[i] += 1 if h >> i & 1 else -1
    return f"{sum(1 << i for i in range(64) if votes[i] > 0):016x}"


def alike(a: str, b: str, bits: int = 3) -> bool:
    return (int(a, 16) ^ int(b, 16)).bit_count() <= bits


def sentences(text: str) -> Iterator[tuple[int, str]]:
    """Each sentence with the place where it starts, exactly as it stands in the text."""
    for block in re.finditer(r"[^\n]+", text):
        start = block.start()
        for m in re.finditer(r"\S.*?(?:[.!?।](?=\s+[\"'“(]?[A-Z0-9\u0900-\u097f])|$)", block[0]):
            if m[0].strip():
                yield start + m.start(), m[0].rstrip()


def hosts(urls: Iterable[str]) -> frozenset[str]:
    return frozenset(h for u in urls if (h := (urlsplit(u).hostname or "").lower()))
