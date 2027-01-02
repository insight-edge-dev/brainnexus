"""Checks of approved links (Mission 45, T26; sandbox, pre-T00). Migration 0069.

An approved, current entry of the destination registry is the allowlist: the existing egress-validating fetcher opens exactly
that address (public addresses only, no credentials, at most three redirects, each on the same host or its ``www`` name) and
the answer is stored: name service, HTTPS, redirects, end of the certificate, HTTP status, and whether the page is laid out
for phones, what it says to search engines (``search_page``) and what stands on it for a visitor: the registered notice, buttons, forms
(``page_content``). ``BN_DESTINATION_CHECKS_ENABLED`` is off by default; then every link stays "not checked".

``refusal`` is the one question of the publish gate: a publication that carries a link goes out only when the last check of
that link is healthy and at most ``MAX_AGE`` old. A publication without a link, and one with other links, goes on.
"""

from __future__ import annotations

import json
import os
import re
import ssl
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import Connection, text

from brain_nexus.connectors.egress import (ConnectorEgressPolicy, EgressFetcher, EgressRefused, SocketTransport, db_kill_switch)
from brain_nexus.core.clients import row
from brain_nexus.core.guardian import SYSTEM, ends_soon
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import page_content as PC
from brain_nexus.core.guardian import page_look as PL
from brain_nexus.core.guardian import search_page as SP
from brain_nexus.publishing.destinations import active, norm

SOURCE, CONNECTOR = "destination", "destination_check"
ENABLED_ENV = "BN_DESTINATION_CHECKS_ENABLED"
EVERY, MAX_AGE = timedelta(hours=6), timedelta(hours=24)
STYLE_SECONDS = 30.0  # for all style sheets of a page together
UNHEALTHY, UNCHECKED = "DESTINATION_UNHEALTHY", "DESTINATION_NOT_CHECKED"
_URL = re.compile(r"https?://[^\s<>\"'\\]+", re.IGNORECASE)
_PHONE = re.compile(rb"<meta[^>]+name\s*=\s*[\"']?viewport", re.IGNORECASE)
# The answer came with status 200 but the fetcher does not read such a body: the address itself works.
_ANSWERED = frozenset({"RESPONSE_TOO_LARGE", "CONTENT_TYPE_REFUSED", "ENCODING_REFUSED"})
# Our own side stopped the check: nothing was learned about the address.
_NOT_TRIED = frozenset({"EGRESS_DISABLED", "KILL_SWITCH", "RATE_LIMITED", "REAL_TRANSPORT_IN_TEST", "REAL_RESOLVER_IN_TEST",
                        "NO_POLICY"})
WHY = {"DNS_FAILED": "its name was not found", "DNS_EMPTY": "its name leads nowhere", "TIMEOUT": "it did not answer in time",
       "TRANSPORT_ERROR": "no connection was possible", "CERTIFICATE_INVALID": "its certificate is not valid",
       "HOST_NOT_ALLOWLISTED": "it sends visitors to another website that nobody approved",
       "SCHEME_REFUSED": "it sends visitors to an address without encryption",
       "REDIRECT_REFUSED": "it redirects too often", "REDIRECT_INVALID": "it redirects to nowhere",
       "HTTP_STATUS": "it answers with an error"}


def enabled() -> bool:
    return (os.environ.get(ENABLED_ENV) or "0").strip().lower() in {"1", "true", "yes", "on"}


class _Certificate:
    """A TLS context that keeps the end date of the certificate it verified."""

    def __init__(self) -> None:
        self._ctx = ssl.create_default_context()
        self.ends_at: datetime | None = None

    def wrap_socket(self, sock: Any, *, server_hostname: str) -> Any:
        s = self._ctx.wrap_socket(sock, server_hostname=server_hostname)
        end = (s.getpeercert() or {}).get("notAfter")
        self.ends_at = datetime.fromtimestamp(ssl.cert_time_to_seconds(end), tz=timezone.utc) if end else None
        return s


def _hosts(url: str) -> frozenset[str]:
    h = (urlsplit(url).hostname or "").lower().rstrip(".")
    return frozenset({h, h.removeprefix("www.") if h.startswith("www.") else f"www.{h}"})


def look(url: str, *, transport: Any = None, resolver: Any = None, stopped: Callable[[str], bool] | None = None) -> dict[str, Any]:
    """One check of one address. Never raises: a failure is a result."""
    cert = _Certificate() if transport is None else None
    records: list[Any] = []
    out: dict[str, Any] = {"result": "unhealthy", "code": "OK", "http_status": None, "redirects": None, "final_host": None,
                           "certificate_ends_at": None, "mobile_ready": None, "duration_ms": None, "stand_in": transport is not None}
    body: bytes | None = None
    got: Any = None

    def fetcher(kind: str, keep: list[Any]) -> EgressFetcher:
        return EgressFetcher({CONNECTOR: ConnectorEgressPolicy(CONNECTOR, _hosts(url), content_types=frozenset({kind}), max_redirects=3)},
                             transport=transport or SocketTransport(cert), resolver=resolver,  # type: ignore[arg-type]
                             enabled=enabled(), kill_switch=stopped or (lambda _c: False), recorder=keep.append,
                             record=lambda _key, _act: None)  # a second person approved this very address, so it needs no record of a connector

    try:
        got = fetcher("text/html", records).fetch(CONNECTOR, url)
        body = got.body
        out["result"] = "healthy"
    except EgressRefused as e:
        out["code"] = e.code
        if e.code in _NOT_TRIED:
            out["result"] = "not_checked"
        elif "SSLCertVerificationError" in e.message:
            out["code"] = "CERTIFICATE_INVALID"
    except Exception as e:  # noqa: BLE001 - e.g. an address the policy cannot express
        out["code"] = type(e).__name__[:60]
    if records:
        r = records[-1]
        out.update(http_status=r.status, redirects=r.hops, final_host=r.host, duration_ms=max(0, r.duration_ms))
        if out["code"] in _ANSWERED and r.status == 200:
            out.update(result="healthy", page=out["code"], code="OK")  # it works, but what stands on it was not read
    if out["result"] == "healthy":
        out["mobile_ready"] = bool(_PHONE.search(body)) if body is not None else None
        out["certificate_ends_at"] = cert.ends_at if cert is not None else getattr(transport, "certificate_ends_at", None)
    if got is not None:
        out["search"] = _search(url, got, fetcher)
        out["page"] = _page(got, fetcher)
    return out


def _page(got: Any, fetcher: Callable[[str, list[Any]], EgressFetcher]) -> PC.Page | str:
    """What stands on the page. Not readable is a result: the page is then not read."""
    at = f"https://{got.record.host}{got.record.path}"
    until = time.monotonic() + STYLE_SECONDS

    def style(address: str) -> str | None:
        """A style sheet of the same website, through the same guard. Another website, no answer or no time left: not read."""
        try:
            r = fetcher("text/css", []).fetch(CONNECTOR, address) if time.monotonic() < until else None
            return r.body.decode("utf-8-sig", "replace") if r is not None else None
        except Exception:  # noqa: BLE001 - not readable: whether the notice is seen is then unknown
            return None

    try:
        page = PC.read(at, got.body, charset=got.charset, sent_on=at if got.record.hops else None)
        page.style = PC.style_of(page, style)
        return page
    except Exception:  # noqa: BLE001 - e.g. a page that is no page
        return "UNREADABLE"


def _search(url: str, got: Any, fetcher: Callable[[str, list[Any]], EgressFetcher]) -> dict[str, Any] | None:
    """What the page and the robots.txt of its website say to search engines. A failure here says nothing about the link."""
    def ask(address: str) -> tuple[int | None, str | None]:
        seen: list[Any] = []
        try:
            r = fetcher("text/plain", seen).fetch(CONNECTOR, address)
            return r.status, r.body.decode("utf-8-sig", "replace")
        except Exception:  # noqa: BLE001 - not readable: the page says so
            return (seen[-1].status if seen else None), None

    if got.record.hops:  # the page behind a redirect is the one that is shown
        url = f"https://{got.record.host}{got.record.path}"
    try:
        return SP.points(url, got.body, charset=got.charset, robots_tag=got.robots_tag, robots=SP.robots_of(url, ask))
    except Exception:  # noqa: BLE001 - e.g. a page that is no page
        return None


def links_in(value: Any) -> list[str]:
    """Every link in the content of a publication, in the order found."""
    raw = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return list(dict.fromkeys(u.rstrip(".,;:!?)]}»…") for u in _URL.findall(raw)))


def last_checks(conn: Connection, tenant: str, brand: str) -> dict[str, dict[str, Any]]:
    """The newest check of every page of the brand. One page has one spelling (``publishing.destinations.norm``): the tracking tags
    of a measured link do not make it another page."""
    return {norm(r["url"]): dict(r) for r in conn.execute(text(
        "SELECT * FROM (SELECT DISTINCT ON (url) * FROM guardian_destination_checks WHERE tenant_id=:t AND brand_id=:b"
        " ORDER BY url, seq DESC) newest ORDER BY seq"),
        {"t": tenant, "b": brand}).mappings()}


def refusal(conn: Connection, tenant: str, brand: str, links: list[str], now: datetime | None = None) -> str | None:
    if not links:
        return None
    at, known = now or datetime.now(timezone.utc), last_checks(conn, tenant, brand)
    why = None
    for u in links:
        c = known.get(norm(u))
        if c is not None and c["result"] == "unhealthy":
            return UNHEALTHY
        if c is not None and c["certificate_ends_at"] is not None and c["certificate_ends_at"] <= at:
            return UNHEALTHY  # healthy when it was looked at, and its certificate has ended since
        if c is None or c["result"] != "healthy" or at - c["checked_at"] > MAX_AGE:
            why = UNCHECKED
    return why


def content_of(conn: Connection, tenant: str, idempotency_key: str, asset_sha256: str) -> list[Any]:
    """What this delivery carries: the content of its publication job (``pub:<job>:<n>``) or of its release by hand
    (``release:<id>``); otherwise of every waiting job of the same file."""
    kind, _, ref = idempotency_key.partition(":")
    ref = ref.partition(":")[0]
    try:
        rid = uuid.UUID(ref) if kind in ("pub", "release") else None
    except ValueError:
        rid = None
    if rid is not None and kind == "pub":
        q = "SELECT content FROM publication_jobs WHERE tenant_id=:t AND job_id=:r"
    elif rid is not None:
        q = ("SELECT j.content FROM publication_jobs j JOIN manual_releases m ON m.job_id = j.job_id WHERE m.tenant_id=:t AND"
             " j.tenant_id=:t AND m.release_id=:r")
    else:
        q = "SELECT content FROM publication_jobs WHERE tenant_id=:t AND asset_sha256=:h ORDER BY created_at DESC LIMIT 20"
    return [r[0] for r in conn.execute(text(q), {"t": tenant, "r": rid, "h": asset_sha256})]


class Destinations:
    def __init__(self, db: Any, *, transport: Any = None, resolver: Any = None):
        self.db, self.transport, self.resolver = db, transport, resolver

    def approved(self, tenant: str, brand: str) -> list[str]:
        """The pages a post may lead to, also those approved for one property only: what may be linked is checked."""
        with self.db.scoped(tenant, brand) as conn:
            return [x["url"] for x in active(conn, tenant, brand).values()]

    def check_one(self, tenant: str, brand: str, url: str, actor: str = SYSTEM) -> dict[str, Any]:
        """The caller has made sure that ``url`` is approved. No transaction is open while the address is asked."""
        r = look(url, transport=self.transport, resolver=self.resolver, stopped=db_kill_switch(self.db))
        search, page = r.pop("search", None), r.pop("page", None)
        with self.db.scoped(tenant, brand) as conn:
            if r["result"] == "healthy":  # an address that does not work stops every post already
                entry = active(conn, tenant, brand).get(norm(url)) or {}
                PC.store(conn, tenant, brand, url, PC.facts(url, page, entry.get("notice")), r["stand_in"])
            if search is not None:
                SP.store(conn, tenant, brand, url, search, r["stand_in"])
            conn.execute(text(
                "INSERT INTO guardian_destination_checks (tenant_id, brand_id, url, result, code, http_status, redirects, final_host,"
                " certificate_ends_at, mobile_ready, duration_ms, stand_in, checked_by) VALUES (:t, :b, :u, :result, :code,"
                " :http_status, :redirects, :final_host, :certificate_ends_at, :mobile_ready, :duration_ms, :stand_in, :by)"),
                {"t": tenant, "b": brand, "u": url, "by": actor, **r})
        return r

    @staticmethod
    def findings(tenant: str, brand: str, url: str, c: dict[str, Any], now: datetime) -> list[AL.Finding]:
        host = urlsplit(url).hostname or url
        base = {"link": "/platform/guardian/links", "subject_type": "destination", "subject_id": url[:200], "brand_id": brand}
        fp = f"destination:{brand}:{url}"[:290]
        out = []
        if c["result"] == "unhealthy":
            why = WHY.get(c["code"], f"the check answered {c['code']}")
            out.append(AL.Finding(SOURCE, "destination.unhealthy", fp, "critical", f"The website {host} has a problem",
                                  f"{url}: {why}" + (f" (status {c['http_status']})" if c["code"] == "HTTP_STATUS" else "") +
                                  ". New posts with this link wait; everything else goes on.",
                                  "Repair the page or approve another link, then check it again.", **base))
        elif c["result"] == "healthy" and c["certificate_ends_at"] is not None and ends_soon.step(c["certificate_ends_at"], now):
            days = max(0, (c["certificate_ends_at"] - now).days)
            out.append(AL.Finding(SOURCE, "destination.certificate", f"{fp}:cert", "critical" if days <= 3 else "warning",
                                  f"The certificate of {host} {ends_soon.in_words(c['certificate_ends_at'], now)}",
                                  f"It ends on {c['certificate_ends_at']:%Y-%m-%d}. After that visitors see a warning and new posts"
                                  " with this link wait.", "Renew the certificate of the website.", **base,
                                  level=ends_soon.step(c["certificate_ends_at"], now)))
        return out

    def check_due(self, tenant: str, brand: str, now: datetime | None = None, *, limit: int = 25) -> dict[str, int]:
        """Check what is due; alerts follow the newest check of every approved link. While checks are switched off nothing is
        asked and no alert is opened or closed: the page says so."""
        at, urls = now or datetime.now(timezone.utc), self.approved(tenant, brand)
        asked = 0
        with self.db.scoped(tenant, brand) as conn:
            last = last_checks(conn, tenant, brand)
        if enabled():
            for u in urls:
                c = last.get(norm(u))
                if asked < limit and len(u) <= 500 and (c is None or c["result"] == "not_checked" or at - c["checked_at"] >= EVERY):
                    self.check_one(tenant, brand, u)
                    asked += 1
        with self.db.scoped(tenant, brand) as conn:
            last = last_checks(conn, tenant, brand)
            found = [f for u in urls if (c := last.get(norm(u))) is not None for f in self.findings(tenant, brand, u, c, at)]
            keep = [f"destination:{brand}:{u}"[:290] + s for u in urls for s in ("", ":cert")
                    if (c := last.get(norm(u))) is None or c["result"] == "not_checked"]
            others = [r[0] for r in conn.execute(text("SELECT fingerprint FROM guardian_alerts WHERE tenant_id=:t AND source=:s AND"
                                                      " state='open' AND brand_id IS DISTINCT FROM :b"),
                                                 {"t": tenant, "s": SOURCE, "b": brand})]
            AL.settle(conn, tenant, SOURCE, found, keep=[*keep, *others], how="the link works again or is no longer in use")
        return {"links": len(urls), "asked": asked, "problems": len(found)}

    def list(self, tenant: str, brand: str, now: datetime | None = None) -> list[dict[str, Any]]:
        at, urls = now or datetime.now(timezone.utc), self.approved(tenant, brand)
        with self.db.scoped(tenant, brand) as conn:
            last = last_checks(conn, tenant, brand)
            search = SP.newest(conn, tenant, brand, urls, at, MAX_AGE)
            looks = PL.looks(conn, tenant, brand, urls)
            pages, read, own = active(conn, tenant, brand), PC.newest(conn, tenant, brand, urls), PC.own_sites(conn, tenant, brand)
        out = []
        for u in urls:
            c = last.get(norm(u))
            old = c is not None and at - c["checked_at"] > MAX_AGE
            state = "not_checked" if c is None or old else c["result"]
            out.append({"url": u, "brand_id": brand, "state": state, "may_be_published": state == "healthy", "search": search.get(u),
                        "content": PC.view(u, read.get(norm(u)), pages, at, own, looks.get(norm(u))),
                        "reason": None if state == "healthy" else "The last check is too old." if old else
                        "It was never checked." if c is None else WHY.get(c["code"], c["code"]) if state == "unhealthy" else
                        "Checks are switched off." if c["code"] == "EGRESS_DISABLED" else f"The check did not run ({c['code']}).",
                        "last_check": {k: v for k, v in row(c).items() if k not in ("seq", "tenant_id", "brand_id", "url")} if c else None})
        return out


__all__ = ["Destinations", "ENABLED_ENV", "UNCHECKED", "UNHEALTHY", "content_of", "enabled", "links_in", "look", "refusal"]
