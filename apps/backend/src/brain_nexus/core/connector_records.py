"""One approved record for each connector (Mission 46, T07, PLAN-08; sandbox, pre-T00). Migration 0117.

It says what the connector may do (``read`` data, ``send`` something), which data that is, the terms of the other side with their address
and the day somebody read them, and until when it may run. One platform administrator records it, another one approves it. The newest
approved record counts until its day ends; a newer one that still waits changes nothing; a stop ends all of them at once.

The code that lets a connector run asks ``refusal`` at every request: ``egress.EgressFetcher`` (pages, feeds, interfaces),
``SourceConnectorGateway.admit`` (figures of Google) and the ways to YouTube. Without a valid record nothing leaves, whatever else is
switched on. When the records cannot be read, that is a no as well.

Not here: the addresses of a client's own pages and of its own systems, because each address is approved by a second person already; the
providers of texts, voices and films (``guardian.plans``: the plan and the test of the right); our own storage and alarms.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, operator_tenant, require_platform_admin, row
from brain_nexus.core.redaction import redact
from brain_nexus.core.separation import is_same_person

ACTS = ("read", "send")
MAX_DAYS = 366  # the terms of a supplier change: nobody approves for longer than a year (PROPOSED)
TERMS_DAYS = 30  # terms read longer ago are read again first (PROPOSED)
UNKNOWN, NONE, ENDED, NOT_THIS = "CONNECTOR_UNKNOWN", "CONNECTOR_NOT_APPROVED", "CONNECTOR_RECORD_ENDED", "CONNECTOR_MAY_NOT"
SENTENCE = {UNKNOWN: "this connector is not in the list of connectors, so it never runs",
            NONE: "no record that a second administrator approved says what this connector may do, under which terms and until when",
            ENDED: "the approved record of this connector has ended; two administrators renew it first",
            NOT_THIS: "the approved record of this connector does not allow this"}
Asker = Callable[[str, str], tuple[str, str] | None]


@dataclass(frozen=True)
class Connector:
    label: str
    does: tuple[str, ...]  # what its code can do at all: a record never allows more
    what: str


_PAGES = "Public pages and feeds of the sources that were registered for the library."
CONNECTORS: dict[str, Connector] = {
    "google_search_console": Connector("Google Search Console", ("read",), "Searches, clicks and position of a client's own site."),
    "google_url_inspection": Connector("Google URL Inspection", ("read",), "Whether the own pages of a client are in the index."),
    "google_rich_results": Connector("Google rich results", ("read",), "Structured data that Google found on the own pages of a client."),
    "google_pagespeed": Connector("Google PageSpeed", ("read",), "Speed and quality of the own pages of a client."),
    "google_keyword_figures": Connector("Google Ads keyword figures", ("read",), "How often keywords are searched in a month."),
    "knowledge_rss": Connector("Feeds of news and articles", ("read",), _PAGES),
    "research_feed": Connector("Feeds of current news and dates", ("read",), "Public feeds that a client's team chose for its research, each address approved by a second person."),
    "knowledge_website_fetch": Connector("Pages of websites", ("read",), _PAGES),
    "knowledge_public_api": Connector("Public interfaces", ("read",), _PAGES),
    "knowledge_youtube_channel": Connector("Feeds of YouTube channels", ("read",), _PAGES),
    "company_research": Connector("Public pages for the company research", ("read",), "Public pages, feeds and documents of the sources that a client's people "
                                  "approved for the history and news of their company. Each source is approved by a second person."),
    "youtube": Connector("YouTube channels of clients", ("read", "send"), "Connect a channel, read its videos and results, upload and change videos."),
    "telegram": Connector("Telegram channels of clients", ("read", "send"), "Connect a channel with a bot, read its name, rights and number of members, post in it."),
    "facebook": Connector("Facebook Pages of clients", ("read", "send"), "Connect a Page, read its name, rights, posts and results, post on it."),
}


# ---- the question ----------------------------------------------------------------------------------------------------------------------
def _rows(conn: Connection, key: str | None = None) -> list[dict[str, Any]]:
    """Every record with its review, newest first. ``stopped``: a stop came after it."""
    return [dict(r) for r in conn.execute(text(
        "SELECT e.*, r.outcome AS decision, r.person_name AS decided_person, r.reason AS decided_reason, r.recorded_by AS decided_by, r.recorded_at AS decided_at,"
        " s.person_name AS stopped_person, s.reason AS stopped_reason, s.recorded_at AS stopped_at, s.seq IS NOT NULL AS stopped"
        " FROM connector_records e LEFT JOIN connector_records r ON r.of_record=e.record_id AND r.kind='review' LEFT JOIN LATERAL (SELECT * FROM"
        " connector_records x WHERE x.tenant_id=e.tenant_id AND x.connector_id=e.connector_id AND x.kind='stop' AND x.seq > e.seq ORDER BY x.seq LIMIT 1)"
        " s ON true WHERE e.tenant_id=:t AND e.kind='record'"
        " AND (CAST(:k AS text) IS NULL OR e.connector_id=:k) ORDER BY e.seq DESC"), {"t": operator_tenant(), "k": key}).mappings()]


def _counts(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The newest approved record nobody stopped, whether or not its day has ended."""
    return next((r for r in rows if r["decision"] == "APPROVED" and not r["stopped"]), None)


def refusal(conn: Connection, key: str, act: str, today: date | None = None) -> tuple[str, str] | None:
    """``conn`` carries the claim of the operator. None: this connector may do this now."""
    if key not in CONNECTORS:
        return UNKNOWN, SENTENCE[UNKNOWN]
    r = _counts(_rows(conn, key))
    code = (NONE if r is None else ENDED if r["until"] < (today or datetime.now(timezone.utc).date()) else
            NOT_THIS if act not in r["may"] or act not in CONNECTORS[key].does else None)
    return None if code is None else (code, SENTENCE[code])


def asker(db: Any) -> Asker:
    """The question as the code that lets a connector run asks it: with a transaction of its own, and no answer is a no."""

    def ask(key: str, act: str) -> tuple[str, str] | None:
        try:
            with db.scoped(operator_tenant()) as conn:
                return refusal(conn, key, act)
        except Exception:  # noqa: BLE001 - fail closed
            return NONE, "the records of the connectors could not be read, so nothing was sent"

    return ask


# ---- the records -----------------------------------------------------------------------------------------------------------------------
def _state(rows: list[dict[str, Any]], today: date) -> str:
    r = _counts(rows)
    if r is not None:
        return "ended" if r["until"] < today else "ends_soon" if r["until"] < today + timedelta(days=30) else "approved"
    if not rows:
        return "none"
    return "stopped" if rows[0]["stopped"] else "waiting" if rows[0]["decision"] is None else "refused"


class ConnectorRecords:
    def __init__(self, db: Any, settings: Any):
        self.db, self.store = db, ClientStore(db, settings)

    def _person(self, p: Principal, key: str, *texts: str) -> None:
        require_platform_admin(p)
        if key not in CONNECTORS:
            raise ClientError(404, "NOT_FOUND", "there is no such connector")
        if any(redact(t) != t for t in texts):
            raise ClientError(422, "SECRET_REFUSED", "the text looks like it contains a key or a password")
        self.store.ensure_operator()

    @staticmethod
    def _lock(conn: Connection, key: str) -> None:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('connector-record:' || :k))"), {"k": key})

    def record(self, p: Principal, key: str, *, may: list[str], what: str, terms_url: str, terms_read_on: date, terms: str, until: date, person_name: str) -> dict[str, Any]:
        self._person(p, key, what, terms_url, terms, person_name)
        today = datetime.now(timezone.utc).date()
        acts = [a for a in ACTS if a in may]
        host = urlsplit(terms_url)
        if not acts or set(may) - set(CONNECTORS[key].does):
            raise ClientError(422, "VALIDATION_FAILED", f"may: this connector can only {' and '.join(CONNECTORS[key].does)}")
        if host.scheme != "https" or "." not in (host.hostname or "") or host.username or any(c.isspace() for c in terms_url):
            raise ClientError(422, "VALIDATION_FAILED", "terms_url: the https address where the terms stand")
        if not today - timedelta(days=TERMS_DAYS) <= terms_read_on <= today + timedelta(days=1):
            raise ClientError(422, "VALIDATION_FAILED", f"terms_read_on: read the terms again if that was more than {TERMS_DAYS} days ago")
        if not today <= until <= today + timedelta(days=MAX_DAYS):
            raise ClientError(422, "VALIDATION_FAILED", f"until: a day from today on, at most {MAX_DAYS} days from now")
        with self.db.scoped(operator_tenant()) as conn:
            self._lock(conn, key)
            if any(r["decision"] is None and not r["stopped"] for r in _rows(conn, key)):
                raise ClientError(409, "ALREADY_WAITING", "a record of this connector waits for the second person already; decide about it first")
            i = uuid.uuid4()
            conn.execute(text(
                "INSERT INTO connector_records (record_id, tenant_id, connector_id, kind, may, what, terms_url, terms_read_on, terms, until, person_name, recorded_by)"
                " VALUES (:i, :t, :k, 'record', :m, :w, :u, :d, :c, :e, :n, :by)"),
                {"i": i, "t": operator_tenant(), "k": key, "m": acts, "w": what.strip(), "u": terms_url, "d": terms_read_on, "c": terms.strip(), "e": until,
                 "n": person_name.strip(), "by": p.actor_id})
            self.store._audit(conn, operator_tenant(), p.actor_id, "connector.recorded", key, {"record_id": str(i), "may": acts, "until": until.isoformat()})
            return self._view(conn, key, p)

    def review(self, p: Principal, key: str, *, record_id: str, approve: bool, person_name: str, reason: str) -> dict[str, Any]:
        self._person(p, key, person_name, reason)
        with self.db.scoped(operator_tenant()) as conn:
            self._lock(conn, key)
            r = next((x for x in _rows(conn, key) if str(x["record_id"]) == record_id), None)
            if r is None:
                raise ClientError(404, "NOT_FOUND", "there is no such record")
            if r["decision"] or r["stopped"]:
                raise ClientError(409, "ALREADY_DECIDED", "this record does not wait for a second person")
            if is_same_person(conn, operator_tenant(), p, r["recorded_by"]):
                raise ClientError(403, "SELF_APPROVAL", "somebody else than the person who recorded it must decide")
            if approve and r["until"] < datetime.now(timezone.utc).date():
                raise ClientError(409, ENDED, "its last day is over; record it again")
            self._add(conn, key, p, person_name, reason, "review", r["record_id"], "APPROVED" if approve else "REFUSED")
            self.store._audit(conn, operator_tenant(), p.actor_id, "connector.reviewed", key, {"record_id": record_id, "approved": approve, "recorded_by": r["recorded_by"]})
            return self._view(conn, key, p)

    def stop(self, p: Principal, key: str, *, person_name: str, reason: str) -> dict[str, Any]:
        """One person is enough to stop: from now on every request is refused until a new record is approved."""
        self._person(p, key, person_name, reason)
        with self.db.scoped(operator_tenant()) as conn:
            self._lock(conn, key)
            if not any(not r["stopped"] and r["decision"] != "REFUSED" for r in _rows(conn, key)):
                raise ClientError(409, "NOTHING_TO_STOP", "no record of this connector counts or waits")
            self._add(conn, key, p, person_name, reason, "stop")
            self.store._audit(conn, operator_tenant(), p.actor_id, "connector.stopped", key, {"reason": reason.strip()})
            return self._view(conn, key, p)

    @staticmethod
    def _add(conn: Connection, key: str, p: Principal, name: str, reason: str, kind: str, of: Any = None, outcome: str | None = None) -> None:
        conn.execute(text("INSERT INTO connector_records (tenant_id, connector_id, kind, of_record, outcome, reason, person_name, recorded_by) VALUES"
                          " (:t, :k, :x, :o, :d, :r, :n, :by)"),
                     {"t": operator_tenant(), "k": key, "x": kind, "o": of, "d": outcome, "r": reason.strip(), "n": " ".join(name.split()), "by": p.actor_id})

    def read(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            return {"items": [self._view(conn, k, p) for k in CONNECTORS]}

    @staticmethod
    def _view(conn: Connection, key: str, p: Principal) -> dict[str, Any]:
        rows, c = _rows(conn, key), CONNECTORS[key]
        now = _counts(rows)
        waits = next((r for r in rows if r["decision"] is None and not r["stopped"]), None)

        def one(r: Mapping[str, Any] | None) -> dict[str, Any] | None:
            if r is None:
                return None
            keep = ("may", "what", "terms_url", "terms_read_on", "terms", "until", "person_name", "recorded_by", "recorded_at", "decision", "decided_person",
                    "decided_reason", "decided_by", "decided_at", "stopped_person", "stopped_reason", "stopped_at")
            return {**row({k: r[k] for k in keep}), "record_id": str(r["record_id"])}

        return {"connector_id": key, "label": c.label, "does": list(c.does), "about": c.what, "state": _state(rows, datetime.now(timezone.utc).date()),
                "counts": one(now), "waits": one(waits), "you_may_decide": waits is not None and not is_same_person(conn, operator_tenant(), p, waits["recorded_by"]),
                "history": [one(r) for r in rows[:10]]}


__all__ = ["ACTS", "CONNECTORS", "Asker", "Connector", "ConnectorRecords", "ENDED", "MAX_DAYS", "NONE", "NOT_THIS", "SENTENCE", "TERMS_DAYS", "UNKNOWN", "asker", "refusal"]
