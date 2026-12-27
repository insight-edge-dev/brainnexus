"""Stored clicks, conversions and reversals of registered journeys (Mission 45; C122, C125, C126, T054, T056;
PROPOSED where it goes beyond them).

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
* A result that names no journey, or a name nobody ever recorded, has an unknown origin: it is stored apart (``unknown_results``),
  listed, and never counted for a piece. What is known and does not hold (ended, withdrawn, no consent) stays refused.
* A visit is qualified only under a definition that a person recorded and another one approved. The event names that definition;
  under a new one the count starts again, and figures of two definitions are never added.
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
NAME = re.compile(r"[a-z0-9][a-z0-9-]{2,59}")  # as a journey is called
KINDS = ("click", "qualified", "conversion", "reversal")
QUALIFIED = "qualified-visit"  # the one subject of the registry ``visit_rule``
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


def _origin_unknown(conn: Connection, tenant: str, brand: str, journey: str | None, kind: str) -> bool:
    """A result without a journey, or with a name nobody ever recorded for this brand."""
    if kind not in ("conversion", "reversal"):
        return False  # a click without its piece says nothing
    return journey is None or conn.execute(text(
        "SELECT 1 FROM registry_entries WHERE tenant_id=:t AND brand_id=:b AND registry='journey' AND subject_key=:j AND NOT synthetic LIMIT 1"),
        {"t": tenant, "b": brand, "j": journey}).first() is None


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
        fields = FIELDS | ({"definition"} if e.get("kind") == "qualified" else set())
        free = {"reverses", "journey", "visit"}
        if set(e) != fields or not all(isinstance(e[k], str) for k in fields - free) or not all(isinstance(e[k], (str, type(None))) for k in free):
            raise ConversionError(400, "EVENT_INVALID", f"an event has exactly these fields: {', '.join(sorted(FIELDS))};"
                                  " a qualified visit also its definition")
        if active is None and e["kind"] != "reversal":
            raise ConversionError(409, "SOURCE_ENDED", "this source was withdrawn: it can only take back a result that was counted")
        v = src["value"]
        return self._store(tenant, brand, journey=e["journey"], visit=e["visit"], kind=e["kind"], at=at, reverses=e["reverses"],
                           via="callback", source=source, provider=v["provider"], account=v["provider_account"],
                           key=e["event_id"], by=f"source:{source}", proof=None, definition=e.get("definition"))

    def record(self, p: Principal, brand: str, *, journey: str | None, visit: str | None, kind: str, occurred_at: datetime,
               evidence_ref: str, reverses: str | None = None, definition: str | None = None) -> dict[str, Any]:
        """An event that a person saw in the records of the page's owner."""
        if not p.human or not p.roles & WRITERS:
            raise ConversionError(403, "FORBIDDEN", "a person with the publisher or brand_editor role records events")
        if "@" in evidence_ref or re.search(r"[0-9]{9,}", evidence_ref):
            raise ConversionError(422, "PERSONAL_DATA", "name the record, never a person: no e-mail address and no long number")
        t = p.scope.tenant_id
        key = f"{journey}/{visit}/{kind}" if journey else "unknown/" + hashlib.sha256(json.dumps(  # the same result once
            [kind, format_utc(occurred_at) if occurred_at.tzinfo else "", evidence_ref.strip(), reverses]).encode()).hexdigest()
        return self._store(t, brand, journey=journey, visit=visit, kind=kind, at=occurred_at, reverses=reverses, via="person",
                           source=None, provider="by-hand", account=f"{t}/{brand}", key=key, by=p.actor_id, proof=evidence_ref,
                           definition=definition)

    def _store(self, tenant: str, brand: str, *, journey: str | None, visit: str | None, kind: str, at: datetime, reverses: str | None,
               via: str, source: str | None, provider: str, account: str, key: str, by: str, proof: str | None,
               definition: str | None = None) -> dict[str, Any]:
        now = self.clock()
        if journey is not None and not NAME.fullmatch(journey):
            raise ConversionError(422, "EVENT_INVALID", "a journey is named as it was recorded; without one, leave the name empty")
        fits = visit is not None and VISIT.fullmatch(visit) or visit is None and journey is None
        if kind not in KINDS or not fits or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,200}", key) or at.tzinfo is None:
            raise ConversionError(422, "EVENT_INVALID", "an event needs its key, a kind, a time with its zone and the code of the"
                                  " visit: 8 to 64 letters and digits, never a number of a person")
        if (kind == "reversal") != (reverses is not None):
            raise ConversionError(422, "EVENT_INVALID", "a reversal, and only a reversal, names the conversion it takes back")
        if (kind == "qualified") != (definition is not None):
            raise ConversionError(422, "EVENT_INVALID", "a qualified visit, and only that, names the definition it was counted under")
        sha = hashlib.sha256(json.dumps([journey, visit, kind, format_utc(at), reverses, proof, *([definition] if definition else [])]
                                        ).encode()).hexdigest()
        try:
            with self.db.scoped(tenant, brand) as conn:
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('event:' || :k))"), {"k": f"{provider}/{account}/{key}"})
                if _origin_unknown(conn, tenant, brand, journey, kind):
                    return self._apart(conn, tenant, brand, reported_as=journey, kind=kind, at=at, reverses=reverses, via=via, provider=provider,
                                       account=account, key=key, by=by, proof=proof, sha=sha, now=now)
                if journey is None:
                    raise ConversionError(422, "EVENT_INVALID", "only a result can come without its journey")
                if self._known(conn, "unknown_results", "result_id", provider, account, key) is not None:
                    raise ConversionError(409, "EVENT_CONFLICT", "this result was recorded before, with an unknown origin")
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('visit:' || :k))"), {"k": f"{tenant}/{brand}/{journey}/{visit}"})
                prior = self._known(conn, "conversion_events", "event_id", provider, account, key, ", synthetic")
                if prior is not None:
                    if prior["body_sha256"] != sha:
                        raise ConversionError(409, "EVENT_CONFLICT", "this event was recorded before with other content")
                    return {"event_id": str(prior["id"]), "kind": prior["kind"], "counted": False, "duplicate": True,
                            "practice": prior["synthetic"], "origin": "known"}
                had = {r["kind"]: dict(r) for r in conn.execute(text(
                    "SELECT event_id, kind, occurred_at, provider, provider_account, provider_event, recorded_via, journey_entry_id, job_id,"
                    " destination, consent_ref, synthetic FROM conversion_events WHERE tenant_id=:t AND brand_id=:b AND journey=:j AND"
                    " visit=:v"), {"t": tenant, "b": brand, "j": journey, "v": visit}).mappings()}
                facts = self._take_back(had, at, reverses, via, provider, account, now) if kind == "reversal" else \
                    self._new(conn, tenant, brand, journey, kind, had, at, via, source, now)
                if kind == "qualified":
                    rule = current(conn, tenant, brand, "visit_rule").get(QUALIFIED)
                    if rule is None:
                        raise ConversionError(409, "DEFINITION_MISSING", "nobody recorded and approved what a qualified visit is")
                    if definition != str(rule["entry_id"]):
                        raise ConversionError(409, "DEFINITION_CHANGED", "this is not the definition of a qualified visit that is in force")
                if kind in had:
                    raise ConversionError(409, "ALREADY_COUNTED", f"this visit already has its {kind}")
                eid = uuid.uuid4()
                conn.execute(text(
                    "INSERT INTO conversion_events (event_id, tenant_id, brand_id, journey, journey_entry_id, job_id, destination,"
                    " consent_ref, recorded_via, provider, provider_account, provider_event, visit, kind, reverses, occurred_at,"
                    " synthetic, recorded_by, evidence_ref, body_sha256, definition_id) VALUES (:e, :t, :b, :j, :journey_entry_id, :job_id, :destination,"
                    " :consent_ref, :via, :p, :a, :k, :v, :kind, :rev, :at, :synthetic, :by, :ev, :sha, CAST(:def AS uuid))"),
                    {**{k: facts[k] for k in ("journey_entry_id", "job_id", "destination", "consent_ref", "synthetic")}, "e": eid,
                     "t": tenant, "b": brand, "j": journey, "via": via, "p": provider, "a": account, "k": key, "v": visit, "kind": kind,
                     "rev": facts.get("event_id"), "at": at, "by": by, "ev": proof, "sha": sha, "def": definition})
                return {"event_id": str(eid), "kind": kind, "counted": True, "duplicate": False, "practice": facts["synthetic"],
                        "origin": "known"}
        except IntegrityError:
            raise ConversionError(409, "ALREADY_COUNTED", "this event is already recorded") from None

    @staticmethod
    def _known(conn: Connection, table: str, key: str, provider: str, account: str, event: str, more: str = "") -> dict[str, Any] | None:
        r = conn.execute(text(f"SELECT {key} AS id, kind, body_sha256{more} FROM {table} WHERE provider=:p AND provider_account=:a AND"
                              " provider_event=:k"), {"p": provider, "a": account, "k": event}).mappings().first()
        return dict(r) if r else None

    def _apart(self, conn: Connection, tenant: str, brand: str, *, reported_as: str | None, kind: str, at: datetime, reverses: str | None,
               via: str, provider: str, account: str, key: str, by: str, proof: str | None, sha: str, now: datetime) -> dict[str, Any]:
        """A result of which nobody knows the piece. It is kept and listed; no figure of a piece or a total changes. The code of the visit
        is not kept: there is nothing it could be joined with."""
        if reported_as and re.search(r"[0-9]{9}", reported_as):
            raise ConversionError(422, "EVENT_INVALID", "this name is not known and may be the number of a person")
        if (prior := self._known(conn, "unknown_results", "result_id", provider, account, key)) is not None:
            if prior["body_sha256"] != sha:
                raise ConversionError(409, "EVENT_CONFLICT", "this result was recorded before with other content")
            return {"event_id": str(prior["id"]), "kind": kind, "counted": False, "duplicate": True, "practice": False, "origin": "unknown"}
        if self._known(conn, "conversion_events", "event_id", provider, account, key) is not None:
            raise ConversionError(409, "EVENT_CONFLICT", "this event was recorded before with other content")
        if not now - MAX_AGE <= at <= now + timedelta(seconds=SKEW_S):
            raise ConversionError(422, "EVENT_TIME", "the time must not be in the future and at most 30 days ago")
        back = None
        if kind == "reversal":
            back = conn.execute(text(
                "SELECT u.result_id, u.occurred_at, EXISTS (SELECT 1 FROM unknown_results r WHERE r.reverses = u.result_id) AS done FROM"
                " unknown_results u WHERE u.tenant_id=:t AND u.brand_id=:b AND u.provider=:p AND u.provider_account=:a AND u.kind='conversion'"
                " AND :r IN (u.provider_event, u.result_id::text)"),
                {"t": tenant, "b": brand, "p": provider, "a": account, "r": reverses}).mappings().first()
            if back is None or at < back["occurred_at"]:
                raise ConversionError(409, "ORDER", "a reversal names an earlier result of unknown origin from the same source")
            if back["done"]:
                raise ConversionError(409, "ALREADY_COUNTED", "this result was already taken back")
        rid = uuid.uuid4()
        conn.execute(text(
            "INSERT INTO unknown_results (result_id, tenant_id, brand_id, kind, reverses, recorded_via, provider, provider_account, provider_event,"
            " reported_as, occurred_at, recorded_by, evidence_ref, body_sha256) VALUES (:i, :t, :b, :kind, :rev, :via, :p, :a, :k, :as, :at, :by,"
            " :ev, :sha)"), {"i": rid, "t": tenant, "b": brand, "kind": kind, "rev": back and back["result_id"], "via": via, "p": provider,
                             "a": account, "k": key, "as": reported_as, "at": at, "by": by, "ev": proof, "sha": sha})
        return {"event_id": str(rid), "kind": kind, "counted": False, "duplicate": False, "practice": False, "origin": "unknown"}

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
        if kind in ("qualified", "conversion") and kind not in had and ("click" not in had or at < had["click"]["occurred_at"]):
            raise ConversionError(409, "ORDER", "a conversion or a qualified visit needs an earlier click of the same visit")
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
            under = [dict(r) for r in conn.execute(text(  # per definition: never one sum over two meanings
                "SELECT e.journey, CASE WHEN e.synthetic THEN 'practice' WHEN e.recorded_via='person' THEN 'by_hand' ELSE 'reported' END AS how,"
                " e.definition_id::text AS definition, count(*) AS visits FROM conversion_events e WHERE e.tenant_id=:t AND e.brand_id=:b AND"
                " e.kind='qualified' AND e.occurred_at >= :s AND e.occurred_at < :e GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"), a).mappings()]
            rule = current(conn, tenant, brand, "visit_rule").get(QUALIFIED)
            now_in_force = str(rule["entry_id"]) if rule else None
            rules = [{"definition": str(r["entry_id"]), "label": r["value"]["label"], "meaning": r["value"]["meaning"],
                      "recorded_at": format_utc(r["created_at"]), "in_force": str(r["entry_id"]) == now_in_force} for r in conn.execute(text(
                          "SELECT entry_id, value, created_at FROM registry_entries WHERE tenant_id=:t AND brand_id=:b AND"
                          " entry_id = ANY(CAST(:ids AS uuid[])) ORDER BY created_at DESC, entry_id"),
                          {**a, "ids": sorted({x["definition"] for x in under} | ({now_in_force} if now_in_force else set()))}).mappings()]
            unknown = self._unknown(conn, a)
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
                             "qualified": [{k: x[k] for k in ("how", "definition", "visits")} for x in under if x["journey"] == name],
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
                "definitions": rules, "unknown": unknown, "events": events,
                "totals": [self._figures(how, {**n, "last_at": None}) for how, n in total.items()],
                "forecast": None, "forecast_note": "No forecast is made. An estimate would be shown apart and never added here."}

    @staticmethod
    def _unknown(conn: Connection, a: dict[str, Any]) -> dict[str, Any]:
        """Results of the period whose piece nobody knows. They are in no other figure."""
        rows = [dict(r) for r in conn.execute(text(
            "SELECT u.result_id, u.recorded_via, u.provider, u.provider_account, u.reported_as, u.occurred_at, u.evidence_ref, EXISTS (SELECT 1"
            " FROM unknown_results r WHERE r.reverses = u.result_id) AS taken_back FROM unknown_results u WHERE u.tenant_id=:t AND u.brand_id=:b"
            " AND u.kind='conversion' AND u.occurred_at >= :s AND u.occurred_at < :e ORDER BY u.occurred_at DESC, u.result_id"), a).mappings()]

        def n(via: str, back: bool) -> int:
            return sum(1 for r in rows if r["recorded_via"] == via and r["taken_back"] is back)

        return {"reported": n("callback", False), "by_hand": n("person", False), "taken_back": sum(1 for r in rows if r["taken_back"]),
                "items": [{"result_id": str(r["result_id"]), "recorded_via": r["recorded_via"], "source": "" if r["recorded_via"] == "person" else
                           f"{r['provider']}, {r['provider_account']}", "reported_as": r["reported_as"], "occurred_at": format_utc(r["occurred_at"]),
                           "evidence_ref": r["evidence_ref"], "taken_back": r["taken_back"]} for r in rows[:50]]}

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


__all__ = ["ConversionError", "Conversions", "KEY_REF", "QUALIFIED", "bind_account", "current", "refusal", "signature"]
