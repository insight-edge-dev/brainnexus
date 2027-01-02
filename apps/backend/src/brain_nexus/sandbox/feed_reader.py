"""Current news and dates from a feed, for the research of one brand (Mission 46; sandbox, pre-T00).

The collector ``rss`` of the Intelligence Hub: RSS, Atom, or a calendar file (iCalendar: a list of dates). It reads one address and hands
over single entries; ``intelligence_collect`` stores, screens and compares them as it does for every other source. Nothing here decides that
an entry is true or that something is made of it: an entry is untrusted text of somebody else, and AI reads it only after a person said so.

Nothing is fetched unless all of this holds, asked again at every read:
* ``BN_CONNECTOR_EGRESS_ENABLED`` (off as shipped),
* the approved record of the connector ``research_feed`` (two administrators of the platform, ``core.connector_records``),
* the host stands in the list for this brand (``connector_egress.json``, ``brand_hosts``; ships empty),
* a second person of the client approved exactly this address (``approval`` below; another address needs a new approval).
The way out is ``egress.EgressFetcher``: https only, public addresses only, size, time and redirects bounded, each redirect checked again.
XML goes through ``safe_parse`` first: no DTD, no entities, bounded depth and size, in a process of its own.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from brain_nexus.connectors import safe_parse as sp
from brain_nexus.connectors.egress import EgressRefused
from brain_nexus.core.contracts import format_utc
from brain_nexus.sandbox.intelligence_collect import MAX_ENTRIES_PER_RUN, CollectorError, RawEntry, SourceView, _parse_time
from brain_nexus.sandbox.knowledge_collectors import collection_on, default_egress, egress_enabled, handed_over, html_text, parse_feed, shown_egress

UTC = timezone.utc
CONNECTOR = "research_feed"
NOT_APPROVED = "FEED_NOT_APPROVED"
AHEAD = timedelta(days=370)  # a date further ahead is not taken yet (PROPOSED)
MAX_LINES = 20_000
SENTENCE = {
    "off": "Reading feeds is switched off on this installation.",
    "waiting": "A second person has to approve this address before it is read.",
    "no_record": "Two administrators of the platform have to approve the reader of feeds first.",
    "host_not_listed": "The platform has not opened this website for this brand yet.",
    "no_address": "This source has no address.",
    "ready": "This feed is read.",
}


# ---- may it be read? -------------------------------------------------------------------------------------------------------------------
def approval(row: dict[str, Any]) -> dict[str, Any]:
    """What is recorded about the address of this source: who proposed it, and who approved which one."""
    meta = row.get("metadata")
    meta = json.loads(meta) if isinstance(meta, str) else meta
    return dict((meta or {}).get("feed") or {})


def approved(row: dict[str, Any]) -> bool:
    a = approval(row)
    return bool(row.get("url")) and bool(a.get("approved_by")) and a.get("approved_url") == row["url"]


def state(row: dict[str, Any], egress: Any) -> str:
    """The first thing that is missing, in the order in which people can do something about it."""
    if not row.get("url"):
        return "no_address"
    if not approved(row):
        return "waiting"
    if egress is None:
        return "off"
    if egress.record is not None and egress.record(CONNECTOR, "read") is not None:
        return "no_record"
    policy = egress.policies.get(CONNECTOR)
    if policy is None or not policy.allowed((urlsplit(row["url"]).hostname or "").lower(), row["brand_id"]):
        return "host_not_listed"
    return "ready"


# ---- calendar files --------------------------------------------------------------------------------------------------------------------
def _ics_time(value: str, params: dict[str, str]) -> datetime | None:
    try:
        if re.fullmatch(r"\d{8}", value):
            return datetime.strptime(value, "%Y%m%d").replace(tzinfo=UTC)
        at = datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S")
        zone = UTC if value.endswith("Z") or "TZID" not in params else ZoneInfo(params["TZID"])
        return at.replace(tzinfo=zone).astimezone(UTC)
    except (ValueError, KeyError, OSError, OverflowError):  # an unknown time zone is an unknown time, never a guess
        return None


def _ics_text(value: str) -> str:
    return re.sub(r"\\([nN;,\\])", lambda m: "\n" if m[1] in "nN" else m[1], value).strip()


def parse_dates(text_: str) -> list[dict[str, Any]]:
    """The events of a calendar file. A repeated event gives its first date only: nothing is worked out that the file does not say."""
    lines = re.sub(r"\r?\n[ \t]", "", text_).splitlines()
    if len(lines) > MAX_LINES:
        raise sp.ParseRefused("INPUT_TOO_LARGE", "the calendar has too many lines")
    out: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    inner = 0
    for line in lines:
        head, _, value = line.partition(":")
        name, *rest = head.split(";")
        name = name.strip().upper()
        if name == "BEGIN":
            if value.strip().upper() == "VEVENT":
                cur, inner = {}, 0
            elif cur is not None:
                inner += 1  # an alarm inside an event has texts of its own
        elif name == "END" and cur is not None:
            if value.strip().upper() == "VEVENT":
                out.append(cur)
                cur = None
            else:
                inner -= 1
        elif cur is not None and not inner:
            params = {k.upper(): v.strip('"') for k, _, v in (r.partition("=") for r in rest)}
            if name in ("DTSTART", "DTEND", "LAST-MODIFIED", "DTSTAMP", "CREATED"):
                cur.setdefault(name, _ics_time(value.strip(), params))
                if name == "DTSTART":
                    cur["whole_day"] = re.fullmatch(r"\d{8}", value.strip()) is not None
            elif name in ("SUMMARY", "DESCRIPTION", "LOCATION", "URL", "UID", "STATUS"):
                cur.setdefault(name, _ics_text(value))
    return out


# ---- the reader ------------------------------------------------------------------------------------------------------------------------
def _http(url: str | None, base: str) -> str | None:
    url = urljoin(base, (url or "").strip()) if url else ""
    return url[:500] if urlsplit(url).scheme in ("http", "https") and urlsplit(url).hostname else None


@dataclass
class FeedReader:
    egress: Any
    brand_id: str
    correlation_id: str | None = None
    isolation: str = "subprocess"
    kind: str = "rss"
    synthetic: bool = False
    detail: dict[str, Any] = field(default_factory=dict)

    def fetch(self, source: SourceView, cursor: dict[str, Any], since: datetime, until: datetime) -> list[RawEntry]:
        if not source.url:
            raise CollectorError("NO_ADDRESS", "this source has no address")
        try:
            res = self.egress.fetch(CONNECTOR, source.url, brand_id=self.brand_id, correlation_id=self.correlation_id)
            self.synthetic = bool(res.record.synthetic_transport)
            self.detail = {"host": res.url_host, "bytes": len(res.body), "left_out": {}}
            if res.body.lstrip(b"\xef\xbb\xbf \r\n\t")[:15].upper() == b"BEGIN:VCALENDAR":
                return self._dates(sp.parse(res.body, "text/plain", res.charset, isolation=self.isolation).text, source.url, until)
            sp.parse(res.body, "application/xml", res.charset, isolation=self.isolation)  # refuses DTD, entities, depth and size
            feed = parse_feed(res.body)
            if feed.root not in ("rss", "RDF", "feed"):
                raise sp.ParseRefused("NOT_A_FEED", "the address answers with a document that is not a feed")
            return self._news(feed.entries, source.url, since, until)
        except (EgressRefused, sp.ParseRefused) as e:
            raise CollectorError(e.code, e.message[:300]) from None

    def _left_out(self, why: str) -> None:
        self.detail["left_out"][why] = self.detail["left_out"].get(why, 0) + 1

    def _bound(self, listed: int, found: int) -> None:
        self.detail["listed"] = listed
        if found > MAX_ENTRIES_PER_RUN:
            self.detail["left_out"]["too_many"] = found - MAX_ENTRIES_PER_RUN

    def _entry(self, ref: str, at: datetime | None, sort: datetime, n: int, payload: dict[str, Any], expires: datetime | None = None) -> RawEntry:
        host, own = (urlsplit(payload["url"]).hostname or "").removeprefix("www."), self.detail["host"].removeprefix("www.")
        return RawEntry(external_ref=ref[:200], position=f"{sort.strftime('%Y-%m-%dT%H:%M:%SZ')}#{n:05d}", content_type="application/json",
                        payload=json.dumps({**payload, "published_at": format_utc(at) if at else None, "feed_host": own,
                                            "same_website": host == own or host.endswith("." + own)},  # the source itself, or a list of what others say
                                           ensure_ascii=False, sort_keys=True),
                        published_at=at, synthetic=self.synthetic, expires_at=expires)

    def _news(self, entries: list[dict[str, Any]], base: str, since: datetime, until: datetime) -> list[RawEntry]:
        """Only what says when it was published: without a time nobody can tell whether it is current."""
        found = []
        for e in entries:
            title = html_text(e.get("title", ""))
            at = _parse_time(e.get("published") or e.get("updated"))
            url = _http(e.get("link") or e.get("guid"), base)
            why = "no_title" if not title else "no_address" if url is None else "no_time" if at is None else "time_ahead" if at > until else "too_old" if at <= since else None
            if why:
                self._left_out(why)
                continue
            found.append((at, str(e.get("guid") or url), {"title": title[:300], "text": html_text(e.get("content") or e.get("summary") or "")[:8000], "url": url, "format": "article"}))
        found.sort(key=lambda x: (x[0], x[1]))
        self._bound(len(entries), len(found))
        return [self._entry(ref, at, at, n, p) for n, (at, ref, p) in enumerate(found[-MAX_ENTRIES_PER_RUN:])]  # the newest count

    def _dates(self, text_: str, base: str, until: datetime) -> list[RawEntry]:
        """Dates that are not over. A date ends with its day, so nobody plans for something that has passed."""
        events, found = parse_dates(text_), []
        for e in events:
            start, title = e.get("DTSTART"), (e.get("SUMMARY") or "").strip()
            end = max(filter(None, (e.get("DTEND"), start and start + timedelta(days=1))), default=None)
            why = ("cancelled" if (e.get("STATUS") or "").upper() == "CANCELLED" else "no_title" if not title else "no_time" if start is None else
                   "over" if end <= until else "too_far_ahead" if start > until + AHEAD else None)
            if why:
                self._left_out(why)
                continue
            said = next((e[k] for k in ("LAST-MODIFIED", "CREATED", "DTSTAMP") if e.get(k) and e[k] <= until), None)
            day = f"{start:%Y-%m-%d}" if e["whole_day"] else f"{start:%Y-%m-%d %H:%M} UTC"
            body = " ".join(x for x in (f"Date: {day}.", html_text(e.get("DESCRIPTION") or ""), e.get("LOCATION") and f"Place: {html_text(e['LOCATION'])}") if x)
            found.append((start, str(e.get("UID") or f"{title}|{day}"), said, end,
                          {"title": title[:300], "text": body[:8000], "url": _http(e.get("URL"), base) or base, "format": "date", "item_type": "announcement",
                           "event_starts_at": format_utc(start)}))
        found.sort(key=lambda x: (x[0], x[1]))
        self._bound(len(events), len(found))
        return [self._entry(ref, said, until, n, p, end) for n, (_, ref, said, end, p) in enumerate(found[:MAX_ENTRIES_PER_RUN])]


__all__ = ["CONNECTOR", "FeedReader", "NOT_APPROVED", "SENTENCE", "approval", "approved", "default_egress", "egress_enabled", "parse_dates", "state"]
