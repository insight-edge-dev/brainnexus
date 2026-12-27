"""Official Google figures about own sites and keywords (Mission 45, T07): what each source needs, asks and answers.

Two ways lead to the same rows (``Row``): the interface of Google behind ``SourceConnectorPort`` and ``EgressFetcher`` (switched
off as shipped), and the file a person exports from the Google page. Nothing here stores, decides or opens a connection by itself.
A value Google does not give stays empty; it is never turned into zero.

Verified against the public documentation on 2026-12-27: Search Analytics ``query`` and URL Inspection ``index:inspect`` (POST, OAuth
``webmasters.readonly``), PageSpeed Insights v5 (GET), Google Ads ``generateKeywordHistoricalMetrics`` (v26). Rich results are a part
of the URL Inspection answer; the Rich Results test page has no interface. Google Trends has none that everybody can use (test group).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

from brain_nexus.connectors.egress import _HOST_RE, EgressFetcher, EgressRefused, numeric_host
from brain_nexus.connectors.source_connectors import FetchRequest, Outcome

MAX_FILE = 5 * 1024 * 1024
MAX_ROWS = 20_000
ROWS_PER_DAY = 1000
ADS_VERSION = "v26"
COUNTRIES = {"IN": ("India", 2356), "AE": ("United Arab Emirates", 2784), "GB": ("United Kingdom", 2826), "US": ("United States", 2840)}
ADS_LANGUAGES = {"en": 1000, "hi": 1023}


@dataclass(frozen=True)
class Source:
    key: str
    label: str
    what: str
    subject: str  # site | account | country: what the right is about
    rights: tuple[str, ...]
    unit: str  # day | page | terms: what one request asks for
    host: str | None
    access: str | None  # what kind of access Google needs
    owner: str  # who can give it
    export: str  # how a person gets the file
    daily: int
    fresh_hours: int
    note: str | None = None


_CONSOLE = "A person who owns the site in Search Console gives this application read access."
SOURCES: dict[str, Source] = {s.key: s for s in (
    Source("google_search_console", "Google Search Console", "What people searched when they saw your site, with clicks and position.", "site",
           ("own_site",), "day", "www.googleapis.com", _CONSOLE, "The owner of the site in Search Console",
           "Search Console, Performance, Search results, then Export and Download CSV. Upload the zip file or one of its tables.", 60, 72,
           f"Each day keeps its {ROWS_PER_DAY} most clicked rows. Google shows a day after about three days."),
    Source("google_url_inspection", "Google index state of pages", "Whether Google has your page in its index, and why not.", "site", ("own_site",),
           "page", "searchconsole.googleapis.com", _CONSOLE, "The owner of the site in Search Console",
           "Search Console, Pages, choose a reason, then Export and Download CSV.", 50, 24,
           "It shows what Google stored, not a test of the live page."),
    Source("google_rich_results", "Google rich results of pages", "Which extra results (videos, questions, products) Google found on your page.", "site",
           ("own_site",), "page", "searchconsole.googleapis.com", _CONSOLE, "The owner of the site in Search Console",
           "Search Console, one of the reports under Enhancements, then Export and Download CSV.", 50, 24,
           "Google gives these with the index state of a page. Its Rich Results test page has no interface of its own."),
    Source("google_pagespeed", "Lighthouse for own pages", "Speed, accessibility and technical quality of your page, measured by Google.", "site",
           ("own_site",), "page", "www.googleapis.com", "A key for the PageSpeed interface of Google.", "The owner of the Google project",
           "Open the page in Chrome, then developer tools, Lighthouse, Analyze page load, and Save as JSON.", 25, 24),
    Source("google_keyword_figures", "Keyword figures", "How often a keyword is searched in a month and how contested it is.", "account",
           ("own_account",), "terms", "googleads.googleapis.com", "Access to a Google Ads account and a developer token.",
           "The owner of the Google Ads account",
           "Google Ads, Keyword Planner, Get search volume and forecasts, then download the historical metrics as CSV.", 10, 24 * 28,
           "Without running ads Google gives only ranges, such as 1K to 10K. They are kept as ranges."),
    Source("google_trends", "Google Trends", "How the interest in a term changes over time, compared with its own highest point.", "country",
           ("public_figures",), "terms", None, None, "Google",
           "trends.google.com, compare your terms, then the download arrow over Interest over time.", 1, 24 * 7,
           "Google lets only a test group use an interface for this, so there is only the file."))}


class SourceProblem(ValueError):
    """A sentence for the person: a wrong site, page or file."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


@dataclass(frozen=True)
class Row:
    kind: str
    observed_on: date
    subject: dict[str, Any]
    figures: dict[str, Any]

    def key(self, connector: str) -> str:
        return hashlib.sha256(json.dumps([connector, self.kind, self.observed_on.isoformat(), self.subject], sort_keys=True,
                                         ensure_ascii=False).encode()).hexdigest()


@dataclass
class Parsed:
    rows: list[Row] = field(default_factory=list)
    start: date | None = None
    end: date | None = None
    note: str | None = None


# ---- what the right is about ------------------------------------------------------------------------------------------------
def site_host(site: str) -> str:
    return site.removeprefix("sc-domain:") if site.startswith("sc-domain:") else (urlsplit(site).hostname or "")


def clean_subject(source: Source, value: str) -> str:
    """The site, account or country in one spelling; anything else is refused."""
    v = value.strip()
    if source.subject == "country":
        if v.upper() not in COUNTRIES:
            raise SourceProblem("COUNTRY_UNKNOWN", "Choose a country from the list.")
        return v.upper()
    if source.subject == "account":
        digits = re.sub(r"[\s-]", "", v)
        if not re.fullmatch(r"\d{10}", digits):
            raise SourceProblem("ACCOUNT_INVALID", "The number of a Google Ads account has 10 digits, such as 123-456-7890.")
        return digits
    domain = v.lower().startswith("sc-domain:")
    host = v[10:].strip().lower().rstrip(".") if domain else (urlsplit(v if "://" in v else f"https://{v}").hostname or "").lower().rstrip(".")
    if not _HOST_RE.match(host) or "." not in host or numeric_host(host):
        raise SourceProblem("SITE_INVALID", "Write the address of the site, such as https://www.example.com/.")
    if not domain and "://" in v and not v.lower().startswith("https://"):
        raise SourceProblem("SITE_INVALID", "Only sites with https can be connected.")
    return f"sc-domain:{host}" if domain else f"https://{host}/"


def own_page(site: str, page: str) -> str:
    """A page of the registered site; another address is never sent anywhere."""
    page = page.strip()
    try:
        u = urlsplit(page)
        host, port = (u.hostname or "").lower().rstrip("."), u.port
    except ValueError:
        raise SourceProblem("PAGE_INVALID", f"{page[:100]} is not an address.") from None
    want = site_host(site)
    same = host == want or site.startswith("sc-domain:") and host.endswith("." + want)
    if u.scheme != "https" or not same or u.username or u.password or port not in (None, 443) or len(page) > 1000:
        raise SourceProblem("NOT_OWN_PAGE", f"{page[:100]} is not a page of {want}.")
    return page.split("#", 1)[0]


# ---- numbers and days ----------------------------------------------------------------------------------------------------------
def number(v: Any) -> int | float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int | float):
        return int(v) if float(v).is_integer() else float(v)
    s = str(v or "").strip().replace(",", "").replace("\u00a0", "")
    pct = s.endswith("%")
    if not re.fullmatch(r"-?\d+(\.\d+)?", s.rstrip("%").strip()):
        return None
    x = float(s.rstrip("%").strip())
    return round(x / 100, 6) if pct else int(x) if x.is_integer() else x


def day(v: Any) -> date | None:
    s = str(v or "").strip()
    for cut, fmt in ((10, "%Y-%m-%d"), (7, "%Y-%m")):
        try:
            return datetime.strptime(s[:cut], fmt).date()
        except ValueError:
            continue
    return None


# ---- files a person exported ------------------------------------------------------------------------------------------------------
def _decode(data: bytes) -> str:
    for bom, enc in ((b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16"), (b"\xef\xbb\xbf", "utf-8-sig")):
        if data.startswith(bom):
            return data.decode(enc)
    return data.decode("utf-8")


def _table(text_: str) -> list[list[str]]:
    head = next((ln for ln in text_.splitlines() if "\t" in ln or "," in ln or ";" in ln), "")
    delimiter = max("\t,;", key=head.count)
    out = []
    for r in csv.reader(io.StringIO(text_), delimiter=delimiter):
        if any(c.strip() for c in r):
            out.append([c.strip() for c in r])
        if len(out) > MAX_ROWS + 50:
            raise SourceProblem("FILE_TOO_LONG", f"The file has more than {MAX_ROWS} rows. Export a shorter time.")
    return out


def tables(name: str, data: bytes) -> dict[str, list[list[str]]]:
    """The tables of an export: a zip of CSV files or one CSV. Names are lower case without the ending."""
    if len(data) > MAX_FILE:
        raise SourceProblem("FILE_TOO_LARGE", "The file is larger than 5 MB.")
    try:
        if not data.startswith(b"PK"):
            return {name.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower(): _table(_decode(data))}
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            files = [i for i in z.infolist() if i.filename.lower().endswith(".csv")]
            if len(files) > 20 or sum(i.file_size for i in files) > 4 * MAX_FILE:
                raise SourceProblem("FILE_TOO_LARGE", "The zip file holds too much.")
            out = {}
            for i in files:
                with z.open(i) as f:  # the stated size is not trusted
                    raw = f.read(4 * MAX_FILE + 1)
                if len(raw) > 4 * MAX_FILE:
                    raise SourceProblem("FILE_TOO_LARGE", "The zip file holds too much.")
                out[i.filename.rsplit("/", 1)[-1][:-4].lower()] = _table(_decode(raw))
            return out
    except (UnicodeDecodeError, csv.Error, zipfile.BadZipFile, NotImplementedError, RuntimeError) as e:
        raise SourceProblem("FILE_NOT_READABLE", "This file cannot be read. Upload the file as Google gave it.") from e


NOT_KNOWN = SourceProblem("COLUMNS_UNKNOWN", "The columns of this file are not known. Export it with the language of the Google page set to English.")
_DIMENSION = {"top queries": "query", "query": "query", "queries": "query", "top pages": "page", "page": "page", "pages": "page", "country": "country",
              "device": "device", "date": "day"}


def _console(t: dict[str, list[list[str]]], site: str, seen: date) -> Parsed:
    out = Parsed()
    period = next((r[1] for rows in (t.get("filters"),) if rows for r in rows if len(r) > 1 and r[0].lower() == "date"), None)
    for rows in t.values():
        head = [h.lower() for h in rows[0]] if rows else []
        dim = _DIMENSION.get(head[0]) if head else None
        if dim is None or "clicks" not in head or "impressions" not in head:
            continue
        at = {n: head.index(n) for n in ("clicks", "impressions", "ctr", "position") if n in head}
        for r in rows[1:]:
            if len(r) < len(head):
                continue
            on = day(r[0]) if dim == "day" else seen
            if on is None:
                continue
            fig = {n: number(r[i]) for n, i in at.items()}
            out.rows.append(Row("search_day" if dim == "day" else f"search_{dim}", on, {} if dim == "day" else {dim: r[0], "period": period}, fig))
    days = [r.observed_on for r in out.rows if r.kind == "search_day"]
    out.start, out.end = (min(days), max(days)) if days else (None, None)
    out.note = f"Totals of: {period}." if period else None if days else "The file does not say which time the totals are for."
    return out


def _pages(kind: str) -> Callable[[dict[str, list[list[str]]], str, date], Parsed]:
    def read(t: dict[str, list[list[str]]], site: str, seen: date) -> Parsed:
        out, foreign = Parsed(), 0
        issue = next((r[1] for r in t.get("metadata") or [] if len(r) > 1 and r[0].lower() == "issue"), None)
        for name, rows in t.items():
            head = [h.lower() for h in rows[0]] if rows else []
            if name == "metadata" or "url" not in head:
                continue
            at = {n: head.index(c) for n, cs in (("page", ("url",)), ("item", ("item name",)), ("last_crawl", ("last crawled",)), (
                "verdict", ("verdict", "status", "result")), ("reason", ("reason", "coverage", "issue"))) for c in cs if c in head}
            for r in rows[1:]:
                got = {n: r[i] for n, i in at.items() if i < len(r) and r[i]}
                try:
                    page = own_page(site, got.get("page", ""))
                except SourceProblem:
                    foreign += 1
                    continue
                subject = {"page": page} | ({"item": got["item"]} if "item" in got else {}) | ({"reason": got.get("reason") or issue} if got.get(
                    "reason") or issue else {})
                crawl = day(got.get("last_crawl"))
                out.rows.append(Row(kind, seen, subject, {"verdict": got.get("verdict"), "reason": got.get("reason") or issue,
                                                          "last_crawl": crawl.isoformat() if crawl else None}))
        out.note = f"{foreign} rows were left out: their pages are not of this site." if foreign else None
        return out

    return read


def lighthouse_row(rep: Any, site: str, seen: date | None = None) -> Row:
    """One Lighthouse report, from the interface or saved in Chrome."""
    if not isinstance(rep, dict) or not isinstance(rep.get("categories"), dict) or not rep.get("lighthouseVersion"):
        raise SourceProblem("NO_LIGHTHOUSE_REPORT", "This is not a Lighthouse report. Save it in Chrome as JSON.")
    page = own_page(site, str(rep.get("finalDisplayedUrl") or rep.get("finalUrl") or rep.get("requestedUrl") or ""))
    if isinstance(rep.get("runtimeError"), dict) and rep["runtimeError"].get("code") not in (None, "NO_ERROR"):
        raise SourceProblem("LIGHTHOUSE_FAILED", "Lighthouse could not load the page, so the report has no figures.")
    audits = rep.get("audits") if isinstance(rep.get("audits"), dict) else {}

    def score(k: str) -> int | None:
        s = (rep["categories"].get(k) or {}).get("score")
        return round(s * 100) if isinstance(s, int | float) else None

    def value(k: str, digits: int = 0) -> float | int | None:
        n = (audits.get(k) or {}).get("numericValue")
        return (round(n, digits) if digits else round(n)) if isinstance(n, int | float) else None

    on = day(rep.get("fetchTime")) or seen
    if on is None:
        raise SourceProblem("NO_DATE", "The report has no date.")
    form = (rep.get("configSettings") or {}).get("formFactor") or (rep.get("configSettings") or {}).get("emulatedFormFactor")
    return Row("page_quality", on, {"page": page, "device": str(form or "not reported"), "at": str(rep.get("fetchTime") or "")[:19]}, {
        "performance": score("performance"), "accessibility": score("accessibility"), "best_practices": score("best-practices"), "seo": score("seo"),
        "largest_paint_ms": value("largest-contentful-paint"), "blocking_ms": value("total-blocking-time"),
        "layout_shift": value("cumulative-layout-shift", 3), "lighthouse": str(rep["lighthouseVersion"])[:20]})


def _trends(t: dict[str, list[list[str]]], site: str, seen: date) -> Parsed:
    out = Parsed()
    for rows in t.values():
        i = next((i for i, r in enumerate(rows) if r[0].lower() in ("day", "week", "month", "time") and len(r) > 1), None)
        if i is None:
            continue
        step, terms = rows[i][0].lower(), []
        for h in rows[i][1:]:
            m = re.fullmatch(r"(.+?):\s*\((.+)\)", h)
            terms.append((m.group(1), m.group(2)) if m else (h, None))
        for r in rows[i + 1:]:
            if (on := day(r[0])) is None:
                continue
            for (term, region), v in zip(terms, r[1:], strict=False):
                out.rows.append(Row("interest", on, {"term": term, "region": region, "step": step},
                                    {"interest": number(v), "below_one": True} if v.strip().startswith("<") else {"interest": number(v)}))
    days = [r.observed_on for r in out.rows]
    out.start, out.end = (min(days), max(days)) if days else (None, None)
    out.note = "100 is the highest point of the compared terms in this time, not a number of searches."
    return out


def _keywords(t: dict[str, list[list[str]]], site: str, seen: date) -> Parsed:
    out = Parsed()
    for rows in t.values():
        i = next((i for i, r in enumerate(rows) if r[0].lower() == "keyword" and any("monthly searches" in h.lower() for h in r)), None)
        if i is None:
            continue
        head = [h.lower() for h in rows[i]]
        vol = next(j for j, h in enumerate(head) if "monthly searches" in h)
        comp = head.index("competition") if "competition" in head else None
        index = next((j for j, h in enumerate(head) if h.startswith("competition (indexed")), None)
        for r in rows[i + 1:]:
            if len(r) <= vol or not r[0]:
                continue
            v = number(r[vol])
            out.rows.append(Row("keyword", seen, {"term": r[0]}, {
                "monthly_searches": v, "range": r[vol] if v is None and re.search(r"\d", r[vol]) else None,
                "competition": (r[comp] or None) if comp is not None and comp < len(r) else None,
                "competition_index": number(r[index]) if index is not None and index < len(r) else None}))
    return out


_READ: dict[str, Callable[[dict[str, list[list[str]]], str, date], Parsed]] = {
    "google_search_console": _console, "google_url_inspection": _pages("index_state"), "google_rich_results": _pages("rich_result"),
    "google_trends": _trends, "google_keyword_figures": _keywords}


def read_export(source: str, name: str, data: bytes, subject: str, exported_on: date) -> Parsed:
    """The rows of a file a person exported. ``exported_on`` is the day of figures that carry no own day."""
    if not data:
        raise SourceProblem("FILE_EMPTY", "The file is empty.")
    if source == "google_pagespeed":
        if len(data) > MAX_FILE:
            raise SourceProblem("FILE_TOO_LARGE", "The file is larger than 5 MB.")
        try:
            rep = json.loads(_decode(data))
        except ValueError as e:
            raise SourceProblem("NO_LIGHTHOUSE_REPORT", "This is not a Lighthouse report. Save it in Chrome as JSON.") from e
        r = lighthouse_row(rep.get("lighthouseResult", rep) if isinstance(rep, dict) else rep, subject)
        return Parsed([r], r.observed_on, r.observed_on)
    out = _READ[source](tables(name, data), subject, exported_on)
    if not out.rows:
        raise NOT_KNOWN if not out.note or "left out" not in out.note else SourceProblem("NOT_OWN_PAGE", "No page in this file belongs to this site.")
    if any(r.observed_on > exported_on for r in out.rows):
        raise SourceProblem("DATE_WRONG", "The file holds days after the day of the export. Check the day you entered.")
    if len(out.rows) > MAX_ROWS:
        raise SourceProblem("FILE_TOO_LONG", f"The file has more than {MAX_ROWS} rows. Export a shorter time.")
    return out


# ---- the interface of Google ---------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Ask:
    """One request: a day, a page or up to 50 terms."""

    day: date | None = None
    page: str | None = None
    terms: tuple[str, ...] = ()
    country: str = "IN"
    language: str = "en"


def request_of(source: str, subject: str, ask: Ask, access: dict[str, str]) -> dict[str, Any]:
    """``{url, method, json_body, secret_headers}``. The access goes into a header, never into the address."""
    bearer = {"Authorization": f"Bearer {access.get('token', '')}"}
    if source == "google_search_console":
        assert ask.day is not None
        d = ask.day.isoformat()
        return {"url": f"https://www.googleapis.com/webmasters/v3/sites/{quote(subject, safe='')}/searchAnalytics/query", "method": "POST",
                "json_body": {"startDate": d, "endDate": d, "dimensions": ["query", "page"], "rowLimit": ROWS_PER_DAY, "dataState": "final"},
                "secret_headers": bearer}
    if source in ("google_url_inspection", "google_rich_results"):
        return {"url": "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect", "method": "POST",
                "json_body": {"inspectionUrl": own_page(subject, ask.page or ""), "siteUrl": subject}, "secret_headers": bearer}
    if source == "google_pagespeed":
        q = [("url", own_page(subject, ask.page or "")), ("strategy", "mobile"), *(("category", c) for c in ("performance", "accessibility", "best-practices", "seo"))]
        return {"url": f"https://www.googleapis.com/pagespeedonline/v5/runPagespeed?{urlencode(q)}", "method": "GET",
                "secret_headers": {"X-Goog-Api-Key": access.get("token", "")}}
    if source == "google_keyword_figures":
        return {"url": f"https://googleads.googleapis.com/{ADS_VERSION}/customers/{subject}:generateKeywordHistoricalMetrics", "method": "POST",
                "json_body": {"keywords": list(ask.terms), "language": f"languageConstants/{ADS_LANGUAGES[ask.language]}",
                              "geoTargetConstants": [f"geoTargetConstants/{COUNTRIES[ask.country][1]}"], "keywordPlanNetwork": "GOOGLE_SEARCH"},
                "secret_headers": {**bearer, "developer-token": access.get("developer_token", "")}}
    raise SourceProblem("NOT_OFFERED", "Google offers no interface for this.")


def rows_of(source: str, subject: str, ask: Ask, answer: Any, seen: date) -> list[Row]:
    """The rows of an answer. An answer of another shape is an error, never an empty result."""
    if not isinstance(answer, dict):
        raise SourceProblem("ANSWER_NOT_READABLE", "The answer of Google had an unknown form.")
    if source == "google_search_console":
        rows = answer.get("rows", [])
        if not isinstance(rows, list) or "responseAggregationType" not in answer and "rows" not in answer:
            raise SourceProblem("ANSWER_NOT_READABLE", "The answer of Google had an unknown form.")
        return [Row("search_query_page", ask.day or seen, {"query": str(r["keys"][0]), "page": str(r["keys"][1])},
                    {k: number(r.get(k)) for k in ("clicks", "impressions", "ctr", "position")}) for r in rows]
    if source in ("google_url_inspection", "google_rich_results"):
        res = answer["inspectionResult"]
        if source == "google_url_inspection":
            i = res["indexStatusResult"]
            crawl = day(i.get("lastCrawlTime"))
            return [Row("index_state", seen, {"page": ask.page}, {
                "verdict": i.get("verdict"), "reason": i.get("coverageState"), "robots": i.get("robotsTxtState"), "indexing": i.get("indexingState"),
                "fetch": i.get("pageFetchState"), "last_crawl": crawl.isoformat() if crawl else None, "google_address": i.get("googleCanonical")})]
        rich = res.get("richResultsResult")  # absent: Google found none on the page
        items = [x for d in (rich or {}).get("detectedItems") or [] for x in d.get("items") or []]
        issues = [x for i in items for x in i.get("issues") or []]
        return [Row("rich_result", seen, {"page": ask.page}, {
            "verdict": rich.get("verdict") if rich else "NONE_FOUND", "types": [d.get("richResultType") for d in (rich or {}).get("detectedItems") or []],
            "errors": sum(x.get("severity") == "ERROR" for x in issues), "warnings": sum(x.get("severity") == "WARNING" for x in issues),
            "reason": "; ".join(dict.fromkeys(str(x.get("issueMessage")) for x in issues))[:300] or None})]
    if source == "google_pagespeed":
        return [lighthouse_row(answer.get("lighthouseResult"), subject, seen)]
    return [Row("keyword", seen, {"term": str(r["text"]), "country": ask.country, "language": ask.language}, {
        "monthly_searches": number(m.get("avgMonthlySearches")), "range": None, "competition": m.get("competition"),
        "competition_index": number(m.get("competitionIndex"))})
        for r in answer.get("results") or [] for m in [r.get("keywordMetrics") or {}]]


# the code of a failed fetch -> (outcome of the port, stored code, sentence)
def _failure(e: EgressRefused) -> tuple[Outcome, str, str]:
    if e.code == "HTTP_STATUS":
        if e.status in (401, 403):
            return "UNAVAILABLE", "ACCESS_REFUSED", "Google did not accept the access. The owner has to connect it again or give the right."
        if e.status == 429:
            return "RATE_LIMITED", "RATE_LIMITED", "Google asked to slow down."
        if e.status == 404:
            return "UNAVAILABLE", "NOT_FOUND_THERE", "Google does not know this site, page or account."
        return "FAILED", "SOURCE_FAILED", f"Google answered with an error ({e.status})."
    if e.code == "RATE_LIMITED":
        return "RATE_LIMITED", "RATE_LIMITED", "The limit of this installation is reached for the moment."
    if e.code in ("TIMEOUT", "TRANSPORT_ERROR", "DNS_FAILED", "DNS_EMPTY"):
        return "UNAVAILABLE", "NOT_REACHED", "Google could not be reached."
    return "REFUSED", e.code if re.fullmatch(r"[A-Z][A-Z0-9_]{2,63}", e.code) else "REFUSED", "A safety rule of this installation stopped the request."


class GoogleAdapter:
    """One source of one right behind ``SourceConnectorPort``. ``code`` and ``synthetic`` describe the last request."""

    kind = "real"

    def __init__(self, source: str, subject: str, ask: Ask, access: dict[str, str], fetcher: EgressFetcher, *, brand_id: str, seen: date):
        self.connector_id, self.subject, self.ask, self.access, self.fetcher = source, subject, ask, access, fetcher
        self.brand_id, self.seen, self.code, self.synthetic = brand_id, seen, "NOT_ASKED", fetcher.transport is not None

    def fetch(self, req: FetchRequest, attempt: int) -> tuple[Outcome, tuple[dict[str, Any], ...], str]:
        try:
            r = self.fetcher.fetch(self.connector_id, brand_id=self.brand_id, **request_of(self.connector_id, self.subject, self.ask, self.access))
        except EgressRefused as e:
            outcome, self.code, said = _failure(e)
            return outcome, (), said
        self.synthetic = r.record.synthetic_transport
        try:
            rows = rows_of(self.connector_id, self.subject, self.ask, json.loads(r.body), self.seen)
        except SourceProblem as e:
            self.code = e.code
            return "FAILED", (), e.message
        except (ValueError, KeyError, TypeError, IndexError, AttributeError):
            self.code = "ANSWER_NOT_READABLE"
            return "FAILED", (), "The answer of Google had an unknown form."
        self.code = "RECEIVED"
        return "FETCHED", tuple({"row": x} for x in rows), f"{len(rows)} rows"


__all__ = ["Ask", "COUNTRIES", "GoogleAdapter", "Parsed", "Row", "SOURCES", "Source", "SourceProblem", "clean_subject", "own_page", "read_export",
           "request_of", "rows_of", "site_host"]
