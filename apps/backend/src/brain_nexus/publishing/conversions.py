"""Stored clicks, conversions and reversals of registered journeys (Mission 45; official operations journey-enroll,
callback-enroll, conversion and conversion-count; PROPOSED where it goes beyond them).

A journey says how a published piece leads to a result: the piece, the registered page its text links to, the source that
reports what happens there, and the recorded consent to measure it. A person records it and another one approves it
(``publishing.registries``). An event counts only if all of that holds at the moment it arrives.

* ``receive``: a website or shop reports an event. It signs the exact bytes with its key; the application knows only the NAME
  of the key (an environment variable of the API). Without the key nothing is accepted.
* ``record``: a person records an event with its evidence. It is counted apart, never as a reported one.
* One event counts once: the provider's event key is unique, and a visit has one click, one conversion and one reversal.
* A visit is a random code of the website. Nothing about a person is asked for, and unknown fields are refused.
* After a journey, its source or its consent ended, one thing is still accepted: taking back a result that was counted, from the
  same source and for the same visit. Nothing new is ever counted (``_take_back``).
* Events of a piece that only the stand-in "published" are practice and never add to the real figures.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import uuid
from collections.abc import Callable, Mapping
from datetime import date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.core import evidence
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import format_utc
from brain_nexus.infra.db import Database
from brain_nexus.memory import revocation
from brain_nexus.publishing import destinations

KEY_REF = re.compile(r"BN_CALLBACK_KEY_[A-Z0-9_]{1,40}")
VISIT = re.compile(r"(?!\+?[0-9_-]+$)[A-Za-z0-9_-]{8,64}")  # a code with letters: never a telephone or card number
KINDS = ("click", "conversion", "reversal")
WRITERS = frozenset({"publisher", "brand_editor"})
MAX_AGE = timedelta(days=30)
SKEW_S = 300
MIN_KEY = 32
FIELDS = {"event_id", "journey", "visit", "kind", "occurred_at", "reverses"}


class ConversionError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def signature(raw: bytes, timestamp: str, key: str) -> str:
    return hmac.new(key.encode("utf-8"), timestamp.encode("ascii", "replace") + b"." + raw, hashlib.sha256).hexdigest()


def current(conn: Connection, tenant: str, brand: str, registry: str) -> dict[str, dict[str, Any]]:
    """The approved, current entries of one registry by subject. Needs the brand's own scope."""
    rows = conn.execute(text(
        "SELECT DISTINCT ON (e.subject_key) e.entry_id, e.subject_key, e.action, e.value, e.created_at, r.decision FROM"
        " registry_entries e LEFT JOIN registry_reviews r ON r.entry_id = e.entry_id WHERE e.tenant_id=:t AND e.brand_id=:b"
        " AND e.registry=:r AND NOT e.synthetic ORDER BY e.subject_key, e.created_at DESC, e.entry_id DESC"),
        {"t": tenant, "b": brand, "r": registry}).mappings().all()
    return {r["subject_key"]: dict(r) for r in rows if r["action"] == "RECORD" and r["decision"] == "APPROVED"}


def kept(conn: Connection, tenant: str, brand: str, registry: str, subject: str) -> dict[str, Any] | None:
    """The last entry a second person approved, also when it was withdrawn or replaced since. Only good for taking back."""
    r = conn.execute(text(
        "SELECT e.entry_id, e.value FROM registry_entries e JOIN registry_reviews r ON r.entry_id = e.entry_id AND r.decision='APPROVED'"
        " WHERE e.tenant_id=:t AND e.brand_id=:b AND e.registry=:r AND e.subject_key=:s AND e.action='RECORD' AND NOT e.synthetic"
        " ORDER BY e.created_at DESC, e.entry_id DESC LIMIT 1"), {"t": tenant, "b": brand, "r": registry, "s": subject}).mappings().first()
    return dict(r) if r else None


def _job(conn: Connection, tenant: str, brand: str, job_id: str) -> dict[str, Any] | None:
    r = conn.execute(text(
        "SELECT j.job_id, j.platform, j.account_id, j.state, j.synthetic, j.content, j.approval_id, j.receipt,"
        " (SELECT min(e.created_at) FROM publication_job_events e WHERE e.tenant_id=j.tenant_id AND e.job_id=j.job_id AND"
        " e.state='PUBLISHED') AS published_at FROM publication_jobs j WHERE j.tenant_id=:t AND j.brand_id=:b AND"
        " j.job_id=CAST(:j AS uuid)"), {"t": tenant, "b": brand, "j": job_id}).mappings().first()
    return dict(r) if r else None


def _practice(job: Mapping[str, Any]) -> bool:
    return bool(job["synthetic"]) or (job["receipt"] or {}).get("synthetic") is not False


def refusal(conn: Connection, tenant: str, brand: str, v: Mapping[str, Any], today: date) -> tuple[str, str] | None:
    """Why this journey does not count now: (code, sentence) or None. Asked when it is recorded, when it is approved and for
    every event."""
    job = _job(conn, tenant, brand, v["job_id"])
    if job is None:
        return "PIECE_NOT_FOUND", "this publication does not exist for this brand"
    if job["state"] != "PUBLISHED" or job["published_at"] is None:
        return "PIECE_NOT_PUBLISHED", "a journey starts with a published piece that has its receipt"
    if evidence.expired(job["receipt"]):
        return "RECEIPT_EXPIRED", "the confirmation of this publication ran out"
    if job["approval_id"] and revocation.approval_block(conn, brand, job["approval_id"]):
        return "PIECE_WITHDRAWN", "the approval of this piece was withdrawn"
    page = destinations.norm(v["destination"])
    if page not in destinations.active(conn, tenant, brand):
        return destinations.NOT_REGISTERED, "the page of this journey is not registered and approved"
    if page not in {destinations.norm(x) for x in destinations.links(job["content"])}:
        return "LINK_NOT_IN_PIECE", "the published text does not link to this page"
    if v["consent"] not in current(conn, tenant, brand, "consent"):
        return "CONSENT_MISSING", "the consent to measure is not recorded and approved, or it was withdrawn"
    if v.get("source"):
        src = current(conn, tenant, brand, "callback_source").get(v["source"])
        if src is None:
            return "SOURCE_NOT_REGISTERED", "the source that reports is not registered and approved"
        if destinations.norm(src["value"]["destination"]) != page:
            return "SOURCE_OF_ANOTHER_PAGE", "the source reports about another page"
    if date.fromisoformat(v["expires_on"]) < today:
        return "JOURNEY_EXPIRED", "the journey has ended"
    return None


def bind_account(conn: Connection, tenant: str, brand: str, provider: str, account: str) -> bool:
    """One account at a provider belongs to one brand of the whole installation. False: it belongs to somebody else."""
    a = {"p": provider, "a": account, "t": tenant, "b": brand}
    conn.execute(text("INSERT INTO callback_accounts (provider, provider_account, tenant_id, brand_id) VALUES (:p, :a, :t, :b)"
                      " ON CONFLICT DO NOTHING"), a)
    return conn.execute(text("SELECT 1 FROM callback_accounts WHERE provider=:p AND provider_account=:a AND tenant_id=:t AND"
                             " brand_id=:b"), a).first() is not None


class Conversions:
    def __init__(self, db: Database, environ: Mapping[str, str] | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.db, self.environ, self.clock = db, os.environ if environ is None else environ, clock

    def _key(self, ref: str) -> str | None:
        k = self.environ.get(ref, "") if KEY_REF.fullmatch(ref) else ""
        return k if len(k) >= MIN_KEY else None

    # ---- an event ----------------------------------------------------------------------------------------
    def receive(self, tenant: str, brand: str, source: str, raw: bytes, timestamp: str | None, sent: str | None) -> dict[str, Any]:
        """One signed report of a source. Whoever cannot sign learns only that the report was not accepted."""
        no = ConversionError(401, "CALLBACK_NOT_ACCEPTED", "unknown source, or the signature does not fit")
        with self.db.scoped(tenant, brand) as conn:
            active = current(conn, tenant, brand, "callback_source").get(source)
            src = active or kept(conn, tenant, brand, "callback_source", source)
        if src is None:
            raise no
        key = self._key(src["value"]["key_ref"])
        if key is None:
            raise ConversionError(503, "CALLBACK_KEY_NOT_CONFIGURED", "this server has no key for the source; nothing is accepted")
        if not timestamp or not re.fullmatch(r"[0-9]{10}", timestamp) or not re.fullmatch(r"[0-9a-f]{64}", sent or ""):
            raise no
        if not hmac.compare_digest(signature(raw, timestamp, key), sent or ""):
            raise no
        if abs(self.clock().timestamp() - int(timestamp)) > SKEW_S:
            raise ConversionError(401, "CALLBACK_TOO_OLD", "the report was signed more than five minutes ago")
        try:
            e = json.loads(raw.decode("utf-8"))
            at = datetime.fromisoformat(str(e["occurred_at"]).replace("Z", "+00:00"))
        except (UnicodeDecodeError, ValueError, KeyError, TypeError):
            raise ConversionError(400, "EVENT_INVALID", "the report is not a valid event") from None
        if set(e) != FIELDS or not all(isinstance(e[k], str) for k in FIELDS - {"reverses"}) or not isinstance(e["reverses"], (str, type(None))):
            raise ConversionError(400, "EVENT_INVALID", f"an event has exactly these fields: {', '.join(sorted(FIELDS))}")
        if active is None and e["kind"] != "reversal":
            raise ConversionError(409, "SOURCE_ENDED", "this source was withdrawn: it can only take back a result that was counted")
        v = src["value"]
        return self._store(tenant, brand, journey=e["journey"], visit=e["visit"], kind=e["kind"], at=at, reverses=e["reverses"],
                           via="callback", source=source, provider=v["provider"], account=v["provider_account"],
                           key=e["event_id"], by=f"source:{source}", proof=None)

    def record(self, p: Principal, brand: str, *, journey: str, visit: str, kind: str, occurred_at: datetime,
               evidence_ref: str, reverses: str | None = None) -> dict[str, Any]:
        """An event that a person saw in the records of the page's owner."""
        if not p.human or not p.roles & WRITERS:
            raise ConversionError(403, "FORBIDDEN", "a person with the publisher or brand_editor role records events")
        if "@" in evidence_ref or re.search(r"[0-9]{9,}", evidence_ref):
            raise ConversionError(422, "PERSONAL_DATA", "name the record, never a person: no e-mail address and no long number")
        t = p.scope.tenant_id
        return self._store(t, brand, journey=journey, visit=visit, kind=kind, at=occurred_at, reverses=reverses, via="person",
                           source=None, provider="by-hand", account=f"{t}/{brand}", key=f"{journey}/{visit}/{kind}",
                           by=p.actor_id, proof=evidence_ref)

    def _store(self, tenant: str, brand: str, *, journey: str, visit: str, kind: str, at: datetime, reverses: str | None,
               via: str, source: str | None, provider: str, account: str, key: str, by: str, proof: str | None) -> dict[str, Any]:
        now = self.clock()
        if kind not in KINDS or not VISIT.fullmatch(visit) or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,200}", key) or at.tzinfo is None:
            raise ConversionError(422, "EVENT_INVALID", "an event needs its key, a kind, a time with its zone and the code of the"
                                  " visit: 8 to 64 letters and digits, never a number of a person")
        if (kind == "reversal") != (reverses is not None):
            raise ConversionError(422, "EVENT_INVALID", "a reversal, and only a reversal, names the conversion it takes back")
        sha = hashlib.sha256(json.dumps([journey, visit, kind, format_utc(at), reverses, proof]).encode()).hexdigest()
        try:
            with self.db.scoped(tenant, brand) as conn:
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('visit:' || :k))"), {"k": f"{tenant}/{brand}/{journey}/{visit}"})
                prior = conn.execute(text("SELECT event_id, kind, body_sha256, synthetic FROM conversion_events WHERE provider=:p"
                                          " AND provider_account=:a AND provider_event=:k"),
                                     {"p": provider, "a": account, "k": key}).mappings().first()
                if prior is not None:
                    if prior["body_sha256"] != sha:
                        raise ConversionError(409, "EVENT_CONFLICT", "this event was recorded before with other content")
                    return {"event_id": str(prior["event_id"]), "kind": prior["kind"], "counted": False, "duplicate": True,
                            "practice": prior["synthetic"]}
                had = {r["kind"]: dict(r) for r in conn.execute(text(
                    "SELECT event_id, kind, occurred_at, provider, provider_account, provider_event, recorded_via, journey_entry_id, job_id,"
                    " destination, consent_ref, synthetic FROM conversion_events WHERE tenant_id=:t AND brand_id=:b AND journey=:j AND"
                    " visit=:v"), {"t": tenant, "b": brand, "j": journey, "v": visit}).mappings()}
                facts = self._take_back(had, at, reverses, via, provider, account, now) if kind == "reversal" else \
                    self._new(conn, tenant, brand, journey, kind, had, at, via, source, now)
                if kind in had:
                    raise ConversionError(409, "ALREADY_COUNTED", f"this visit already has its {kind}")
                eid = uuid.uuid4()
                conn.execute(text(
                    "INSERT INTO conversion_events (event_id, tenant_id, brand_id, journey, journey_entry_id, job_id, destination,"
                    " consent_ref, recorded_via, provider, provider_account, provider_event, visit, kind, reverses, occurred_at,"
                    " synthetic, recorded_by, evidence_ref, body_sha256) VALUES (:e, :t, :b, :j, :journey_entry_id, :job_id, :destination,"
                    " :consent_ref, :via, :p, :a, :k, :v, :kind, :rev, :at, :synthetic, :by, :ev, :sha)"),
                    {**{k: facts[k] for k in ("journey_entry_id", "job_id", "destination", "consent_ref", "synthetic")}, "e": eid,
                     "t": tenant, "b": brand, "j": journey, "via": via, "p": provider, "a": account, "k": key, "v": visit, "kind": kind,
                     "rev": facts.get("event_id"), "at": at, "by": by, "ev": proof, "sha": sha})
                return {"event_id": str(eid), "kind": kind, "counted": True, "duplicate": False, "practice": facts["synthetic"]}
        except IntegrityError:
            raise ConversionError(409, "ALREADY_COUNTED", "this event is already recorded") from None

    @staticmethod
    def _new(conn: Connection, tenant: str, brand: str, journey: str, kind: str, had: dict[str, Any], at: datetime, via: str,
             source: str | None, now: datetime) -> dict[str, Any]:
        """A click or a result: everything about its journey must hold now."""
        entry = current(conn, tenant, brand, "journey").get(journey)
        if entry is None:
            raise ConversionError(404, "JOURNEY_NOT_REGISTERED", "no approved journey has this name")
        v = entry["value"]
        if via == "callback" and v.get("source") != source:
            raise ConversionError(409, "SOURCE_OF_ANOTHER_JOURNEY", "this source does not report for this journey")
        if (bad := refusal(conn, tenant, brand, v, now.date())):
            raise ConversionError(409, *bad)
        job = _job(conn, tenant, brand, v["job_id"])
        assert job is not None  # ``refusal`` found it
        seen = (job["receipt"] or {}).get("observed_at")  # a post by hand: when the person saw it
        start = datetime.fromisoformat(seen.replace("Z", "+00:00")) if isinstance(seen, str) else job["published_at"]
        if not max(start, now - MAX_AGE) <= at <= now + timedelta(seconds=SKEW_S):
            raise ConversionError(422, "EVENT_TIME", "the time must be after the publication, not in the future and at most 30 days ago")
        if kind not in had and any(r["recorded_via"] != via for r in had.values()):
            raise ConversionError(409, "MIXED_SOURCES", "the other events of this visit came another way")
        if kind == "conversion" and kind not in had and ("click" not in had or at < had["click"]["occurred_at"]):
            raise ConversionError(409, "ORDER", "a conversion needs an earlier click of the same visit")
        return {"journey_entry_id": entry["entry_id"], "job_id": job["job_id"], "destination": v["destination"],
                "consent_ref": v["consent"], "synthetic": _practice(job)}

    @staticmethod
    def _take_back(had: dict[str, Any], at: datetime, reverses: str | None, via: str, provider: str, account: str,
                   now: datetime) -> dict[str, Any]:
        """A result that was counted is taken back, by whoever reported it. This needs no journey that is still open: it can only
        lower a figure, and everything about the event comes from the stored result, never from the report."""
        sale = had.get("conversion")
        if sale is None:
            raise ConversionError(409, "ORDER", "a reversal needs an earlier conversion of the same visit")
        if sale["recorded_via"] != via:
            raise ConversionError(409, "MIXED_SOURCES", "the other events of this visit came another way")
        if (sale["provider"], sale["provider_account"]) != (provider, account):
            raise ConversionError(409, "SOURCE_OF_ANOTHER_JOURNEY", "another source reported this conversion")
        if reverses not in (sale["provider_event"], str(sale["event_id"])):
            raise ConversionError(409, "ORDER", "the reversal names another conversion")
        if at < sale["occurred_at"]:
            raise ConversionError(409, "ORDER", "a reversal comes after its conversion")
        if not now - MAX_AGE <= at <= now + timedelta(seconds=SKEW_S):
            raise ConversionError(422, "EVENT_TIME", "the time must not be in the future and at most 30 days ago")
        return sale

    # ---- reading -----------------------------------------------------------------------------------------
    def report(self, tenant: str, brand: str, start: date, end: date) -> dict[str, Any]:
        """The figures of a period (days in UTC, both included). A conversion that was taken back later is not counted."""
        if end < start or (end - start).days > 366:
            raise ConversionError(422, "VALIDATION_FAILED", "the period is one day to one year")
        a = {"t": tenant, "b": brand, "s": datetime.combine(start, time.min, timezone.utc),
             "e": datetime.combine(end + timedelta(days=1), time.min, timezone.utc)}
        with self.db.scoped(tenant, brand) as conn:
            figures = {(r["journey"], r["how"]): r for r in conn.execute(text(
                "SELECT e.journey, CASE WHEN e.synthetic THEN 'practice' WHEN e.recorded_via='person' THEN 'by_hand' ELSE"
                " 'reported' END AS how, count(*) FILTER (WHERE e.kind='click') AS clicks, count(*) FILTER (WHERE"
                " e.kind='conversion') AS conversions, count(*) FILTER (WHERE e.kind='conversion' AND EXISTS (SELECT 1 FROM"
                " conversion_events r WHERE r.reverses = e.event_id)) AS taken_back, max(e.occurred_at) AS last_at FROM"
                " conversion_events e WHERE e.tenant_id=:t AND e.brand_id=:b AND e.occurred_at >= :s AND e.occurred_at < :e"
                " GROUP BY 1, 2"), a).mappings()}
            journeys = current(conn, tenant, brand, "journey")
            for name in {j for j, _ in figures} - set(journeys):  # ended or withdrawn: what was counted stays visible
                r = conn.execute(text("SELECT e.value FROM conversion_events c JOIN registry_entries e ON e.entry_id ="
                                      " c.journey_entry_id WHERE c.tenant_id=:t AND c.brand_id=:b AND c.journey=:j LIMIT 1"),
                                 {**a, "j": name}).mappings().one()
                journeys[name] = {"value": r["value"], "ended": True}
            rows = []
            for name, j in sorted(journeys.items()):
                v, job = j["value"], _job(conn, tenant, brand, j["value"]["job_id"])
                bad = ("JOURNEY_WITHDRAWN", "this journey was withdrawn or replaced") if j.get("ended") else refusal(
                    conn, tenant, brand, v, self.clock().date())
                rows.append({"journey": name, "name": v["name"], "platform": job["platform"], "job_id": v["job_id"],
                             "piece": _title(job), "destination": v["destination"], "source": v.get("source"),
                             "expires_on": v["expires_on"], "practice": _practice(job), "stopped": bad and bad[1],
                             "figures": [self._figures(how, figures[(name, how)]) for how in ("reported", "by_hand", "practice")
                                         if (name, how) in figures]})
            sources = [{"source": k, "provider": s["value"]["provider"], "provider_account": s["value"]["provider_account"],
                        "destination": s["value"]["destination"], "key_ref": s["value"]["key_ref"],
                        "key_present": self._key(s["value"]["key_ref"]) is not None}
                       for k, s in sorted(current(conn, tenant, brand, "callback_source").items())]
            events = [{**dict(r), "event_id": str(r["event_id"]), "occurred_at": format_utc(r["occurred_at"])} for r in conn.execute(text(
                "SELECT event_id, journey, visit, kind, occurred_at, recorded_via, synthetic AS practice, evidence_ref FROM"
                " conversion_events WHERE tenant_id=:t AND brand_id=:b AND occurred_at >= :s AND occurred_at < :e"
                " ORDER BY occurred_at DESC, event_id LIMIT 50"), a).mappings()]
        total = {how: {k: sum(int(r[k]) for (_, h), r in figures.items() if h == how) for k in ("clicks", "conversions", "taken_back")}
                 for how in ("reported", "by_hand", "practice")}
        return {"brand_id": brand, "start": start.isoformat(), "end": end.isoformat(), "journeys": rows, "sources": sources,
                "events": events, "totals": [self._figures(how, {**n, "last_at": None}) for how, n in total.items()],
                "forecast": None, "forecast_note": "No forecast is made. An estimate would be shown apart and never added here."}

    @staticmethod
    def _figures(how: str, r: Mapping[str, Any]) -> dict[str, Any]:
        n = int(r["conversions"]) - int(r["taken_back"])
        return {"how": how, "clicks": int(r["clicks"]), "conversions": n, "taken_back": int(r["taken_back"]),
                "last_at": format_utc(r["last_at"]) if r["last_at"] else None}

    def choices(self, tenant: str, brand: str) -> dict[str, Any]:
        """What a new journey can be made of: the published pieces with their registered links, sources and consents."""
        with self.db.scoped(tenant, brand) as conn:
            pages = destinations.active(conn, tenant, brand)
            jobs = conn.execute(text("SELECT job_id, platform, content, synthetic, receipt FROM publication_jobs WHERE tenant_id=:t AND"
                                     " brand_id=:b AND state='PUBLISHED' ORDER BY updated_at DESC LIMIT 200"),
                                {"t": tenant, "b": brand}).mappings().all()
            pieces = []
            for j in jobs:
                found = [pages[n]["url"] for x in destinations.links(j["content"]) if (n := destinations.norm(x)) in pages]
                if found:
                    pieces.append({"job_id": str(j["job_id"]), "platform": j["platform"], "title": _title(j),
                                   "practice": _practice(j), "destinations": found})
            src = current(conn, tenant, brand, "callback_source")
            return {"pieces": pieces, "destinations": sorted(x["url"] for x in pages.values()),
                    "sources": [{"source": k, "destination": s["value"]["destination"]} for k, s in sorted(src.items())],
                    "consents": sorted(current(conn, tenant, brand, "consent"))}


def _title(job: Mapping[str, Any]) -> str:
    c = job["content"] or {}
    return str(c.get("title") or c.get("text") or "").strip().split("\n")[0][:120] or "No title"


__all__ = ["ConversionError", "Conversions", "KEY_REF", "bind_account", "current", "refusal", "signature"]
