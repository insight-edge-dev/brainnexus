"""Stored clicks, conversions and reversals of registered journeys (Mission 45; C122, C125, C126, T054, T056;
PROPOSED where it goes beyond them).

A journey says how a published piece leads to a result: the piece, the registered page its text links to, the source that
reports what happens there, and the recorded consent to measure it. A person records it and another one approves it
(``publishing.registries``). An event counts only if all of that holds at the moment it arrives.

* ``receive``: a website or shop reports an event. It signs the exact bytes with its key; the application knows only the NAME
  of the key (an environment variable of the API). Without the key nothing is accepted.
* ``record``: a person records an event with its evidence. It is counted apart, never as a reported one.
* One event counts once: the provider's event key is unique, and a visit has one event of each kind. Which events fit a visit, a journey
  and a time is decided by the plain functions of ``result_rules``.
* A visit can come through several pieces before its result (TR05-04). The website then reports each click under the same code. The result
  counts once, for the piece it was reported for; every other piece clicked before it, at most four weeks, is named as having helped
  (``_helped``). A piece that helped has no result of its own from it: the sum of all pieces stays the number of results.
* A visit is a random code of the website. Nothing about a person is asked for, and unknown fields are refused.
* After a journey, its source or its consent ended, one thing is still accepted: taking back a result that was counted, from the
  same source and for the same visit. Nothing new is ever counted (``_take_back``).
* Events of a piece that only the stand-in "published" are practice and never add to the real figures.
* A result that names no journey, or a name nobody ever recorded, has an unknown origin: it is stored apart (``unknown_results``),
  listed, and never counted for a piece. What is known and does not hold (ended, withdrawn, no consent) stays refused.
* A visit can ask not to be measured (``opt_out``; C126): the page reports it, or a person records it. From then on none of its events is
  shown or counted anywhere (all readers use the view ``counted_visits``) and nothing new of it is accepted. It is never too late for that.
* Which registered pages a visit opens (``page``; C127) is kept apart from the counted events, only where the consent names it, and shown as
  sums (``page_path``).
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

from brain_nexus.core.authz import Principal, property_in_scope
from brain_nexus.core.contracts import format_utc
from brain_nexus.infra.db import Database
from brain_nexus.memory import revocation
from brain_nexus.publishing import destinations, estimate, made_public, page_path, progress
from brain_nexus.publishing import result_rules as rules

KEY_REF = re.compile(r"BN_CALLBACK_KEY_[A-Z0-9_]{1,40}")
VISIT = re.compile(r"(?!\+?[0-9_-]+$)[A-Za-z0-9_-]{8,64}")  # a code with letters: never a telephone or card number
NAME = re.compile(r"[a-z0-9][a-z0-9-]{2,59}")  # as a journey is called
KINDS = tuple(rules.STEPS)
OPT_OUT = "opt_out"  # no step of a visit: it ends the measuring of it
QUALIFIED = "qualified-visit"  # the one subject of the registry ``visit_rule``
WRITERS = frozenset({"publisher", "brand_editor"})
MAX_AGE = rules.MAX_AGE  # per kind; the reason is written there
SKEW_S = rules.SKEW_S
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
        "SELECT j.job_id, j.platform, j.account_id, j.state, j.synthetic, j.content, j.approval_id, j.platform_ref, j.receipt,"
        " (SELECT min(e.created_at) FROM publication_job_events e WHERE e.tenant_id=j.tenant_id AND e.job_id=j.job_id AND"
        " e.state='PUBLISHED') AS published_at FROM publication_jobs j WHERE j.tenant_id=:t AND j.brand_id=:b AND"
        " j.job_id=CAST(:j AS uuid)"), {"t": tenant, "b": brand, "j": job_id}).mappings().first()
    return dict(r) if r else None


def _practice(job: Mapping[str, Any]) -> bool:
    return bool(job["synthetic"]) or (job["receipt"] or {}).get("synthetic") is not False


def _approved(conn: Connection, tenant: str, brand: str, approval_id: Any) -> bool:
    """The approval a piece was published with still stands. That its own last day passed since does not matter: it was good when the
    piece went out. A piece that names no approval has none that could fall."""
    if approval_id is None:
        return True
    decision = conn.execute(text("SELECT decision FROM approvals WHERE approval_id=:a AND tenant_id=:t AND brand_id=:b"),
                            {"a": approval_id, "t": tenant, "b": brand}).scalar()
    return decision == "GO" and revocation.approval_block(conn, brand, approval_id) is None


def _ground(conn: Connection, tenant: str, brand: str, v: Mapping[str, Any]) -> rules.Ground:
    """Reads what a journey names, as it is now."""
    job, page = _job(conn, tenant, brand, v["job_id"]), destinations.norm(v["destination"])
    source = current(conn, tenant, brand, "callback_source").get(v["source"]) if v.get("source") else None
    practice, ref, opened = job is not None and _practice(job), v["job_id"], None
    if job is not None and not practice and progress.private(job["receipt"]):
        opened = made_public.confirmed(conn, tenant, [(brand, ref)]).get(ref, {}).get("public_at")
    return rules.Ground(
        piece=job, practice=practice, approved=job is not None and _approved(conn, tenant, brand, job["approval_id"]),
        removed=progress.called_back(conn, tenant, [(brand, ref)]).get(ref) == "WITHDRAWN",
        public_since=rules.public_since(job["receipt"], job["published_at"], opened, practice) if job else None,
        linked=job is not None and page in {destinations.norm(x) for x in destinations.links(job["content"])},
        page=page in destinations.active(conn, tenant, brand), consent=current(conn, tenant, brand, "consent").get(v["consent"]),
        source=source, source_page=source is not None and destinations.norm(source["value"]["destination"]) == page)


def refusal(conn: Connection, tenant: str, brand: str, v: Mapping[str, Any], today: date) -> tuple[str, str] | None:
    """Why nothing new counts for this journey now: (code, sentence) or None. Needs the brand's own scope."""
    return rules.fault(v, _ground(conn, tenant, brand, v), today)


def bind_account(conn: Connection, tenant: str, brand: str, provider: str, account: str) -> bool:
    """Keeps an account of a provider for this brand; False when another brand has it. The row of another brand cannot be read here, so
    the primary key of the table answers: the first one stays, and afterwards the own row is there or it is not."""
    row = {"p": provider, "a": account, "t": tenant, "b": brand}
    conn.execute(text("INSERT INTO measured_accounts (provider, account_name, tenant_id, brand_id) VALUES (:p, :a, :t, :b)"
                      " ON CONFLICT DO NOTHING"), row)
    return conn.execute(text("SELECT 1 FROM measured_accounts WHERE provider=:p AND account_name=:a AND tenant_id=:t AND brand_id=:b"),
                        row).first() is not None


def _must(bad: rules.Refusal | None) -> None:
    if bad is not None:
        raise ConversionError(*bad)


def _ack(event_id: Any, kind: str, *, practice: bool, origin: str, counted: bool = False, duplicate: bool = False) -> dict[str, Any]:
    return {"event_id": str(event_id), "kind": kind, "counted": counted, "duplicate": duplicate, "practice": practice, "origin": origin}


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
        page, step = e.get("page"), e.pop("step", None) if e.get("kind") == page_path.KIND else None
        fields = FIELDS | ({"definition"} if e.get("kind") == "qualified" else {"page"} if e.get("kind") == page_path.KIND else set())
        free = {"reverses", "journey", "visit"}
        if e.get("kind") == page_path.KIND and type(step) is not int:
            raise ConversionError(400, "EVENT_INVALID", "a page has its number within the visit: step, from 1")
        if set(e) != fields or not all(isinstance(e[k], str) for k in fields - free) or not all(isinstance(e[k], (str, type(None))) for k in free):
            raise ConversionError(400, "EVENT_INVALID", f"an event has exactly these fields: {', '.join(sorted(FIELDS))};"
                                  " a qualified visit also its definition, a page also page and step")
        if active is None and e["kind"] not in ("reversal", OPT_OUT):
            raise ConversionError(409, "SOURCE_ENDED", "this source was withdrawn: it can only take back a result that was counted, or report that a"
                                  " visit asked not to be measured")
        v = src["value"]
        return self._store(tenant, brand, journey=e["journey"], visit=e["visit"], kind=e["kind"], at=at, reverses=e["reverses"],
                           via="callback", source=source, provider=v["provider"], account=v["provider_account"],
                           key=e["event_id"], by=f"source:{source}", proof=None, definition=e.get("definition"),
                           page=(page, step) if page is not None and step is not None else None)

    def record(self, p: Principal, brand: str, *, journey: str | None, visit: str | None, kind: str, occurred_at: datetime,
               evidence_ref: str, reverses: str | None = None, definition: str | None = None) -> dict[str, Any]:
        """An event that a person saw in the records of the page's owner."""
        if not p.human or not p.roles & WRITERS:
            raise ConversionError(403, "FORBIDDEN", "a person with the publisher or brand_editor role records events")
        if "@" in evidence_ref or re.search(r"[0-9]{9,}", evidence_ref):
            raise ConversionError(422, "PERSONAL_DATA", "name the record, never a person: no e-mail address and no long number")
        t = p.scope.tenant_id
        if not property_in_scope(p, None):  # a result belongs to the property of its publication, one without a journey to the whole brand
            from brain_nexus.publishing.registries.store import NOT_YOURS, theirs

            with self.db.scoped(t, brand) as conn:
                if journey is None or not theirs(conn, p, brand, "journey", journey):
                    raise ConversionError(403, "SCOPE_DENIED", NOT_YOURS)
        key = f"{journey}/{visit}/{kind}" if journey else "unknown/" + hashlib.sha256(json.dumps(  # the same result once
            [kind, format_utc(occurred_at) if occurred_at.tzinfo else "", evidence_ref.strip(), reverses]).encode()).hexdigest()
        return self._store(t, brand, journey=journey, visit=visit, kind=kind, at=occurred_at, reverses=reverses, via="person",
                           source=None, provider="by-hand", account=f"{t}/{brand}", key=key, by=p.actor_id, proof=evidence_ref,
                           definition=definition)

    def _store(self, tenant: str, brand: str, *, journey: str | None, visit: str | None, kind: str, at: datetime, reverses: str | None,
               via: str, source: str | None, provider: str, account: str, key: str, by: str, proof: str | None,
               definition: str | None = None, page: tuple[str, int] | None = None) -> dict[str, Any]:
        now = self.clock()
        if journey is not None and not NAME.fullmatch(journey):
            raise ConversionError(422, "EVENT_INVALID", "a journey is named as it was recorded; without one, leave the name empty")
        if kind == OPT_OUT:
            if journey is None or visit is None or reverses or definition:
                raise ConversionError(422, "EVENT_INVALID", "a visit that asks not to be measured names its journey and its code, and nothing else")
        elif kind == page_path.KIND:
            if page is None or journey is None or visit is None or reverses:  # only a website reports pages: people see none
                raise ConversionError(422, "EVENT_INVALID", "the website reports a page with its journey, its visit and its place in it")
        else:
            _must(rules.fields(kind, reverses=reverses, definition=definition))
        fits = visit is not None and VISIT.fullmatch(visit) or visit is None and journey is None
        if not fits or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,200}", key) or at.tzinfo is None:
            raise ConversionError(422, "EVENT_INVALID", "an event needs its key, a time with its zone and the code of the visit: 8 to 64"
                                  " letters and digits, never a number of a person")
        sha = hashlib.sha256(json.dumps([journey, visit, kind, format_utc(at), reverses, proof, *([definition] if definition else [])]
                                        ).encode()).hexdigest()
        if page is not None:
            sha = page_path.sha(str(journey), str(visit), page[0], page[1], at)
        try:
            with self.db.scoped(tenant, brand) as conn:
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('event:' || :k))"), {"k": f"{provider}/{account}/{key}"})
                if (earlier := self._earlier(conn, provider, account, key)) is not None:
                    _must(rules.repeated(earlier["body_sha256"], sha))
                    return _ack(earlier["id"], kind, practice=earlier["synthetic"], origin=earlier["origin"], duplicate=True)
                if kind == OPT_OUT:
                    return self._opt_out(conn, tenant, brand, journey=str(journey), visit=str(visit), at=at, via=via, source=source, provider=provider,
                                         account=account, key=key, by=by, proof=proof, sha=sha, now=now)
                if _origin_unknown(conn, tenant, brand, journey, kind):
                    return self._apart(conn, tenant, brand, reported_as=journey, kind=kind, at=at, reverses=reverses, via=via, provider=provider,
                                       account=account, key=key, by=by, proof=proof, sha=sha, now=now)
                if journey is None:
                    raise ConversionError(422, "EVENT_INVALID", "only a result can come without its journey")
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('visit:' || :k))"), {"k": f"{tenant}/{brand}/{visit}"})
                if self._opted_out(conn, tenant, brand, journey, str(visit)) is not None:
                    raise ConversionError(409, "VISIT_OPTED_OUT", "this visit asked not to be measured; nothing about it is stored any more")
                every = self._visit(conn, tenant, brand, str(visit))
                seen, others = {e["kind"]: e for e in every if e["journey"] == journey}, [e for e in every if e["journey"] != journey]
                if page is not None:
                    return self._page(conn, tenant, brand, journey=journey, visit=str(visit), page=page, seen=seen, at=at, via=via, source=source,
                                      provider=provider, account=account, key=key, by=by, sha=sha, now=now)
                if rules.STEPS[kind].after == "conversion":
                    facts = self._take_back(seen, at, reverses, via, provider, account, now)
                else:
                    facts = self._new(conn, tenant, brand, journey, kind, seen, at, via, source, now)
                    _must(rules.once(others, kind, provider, account, facts["synthetic"]))
                if rules.STEPS[kind].carries == "definition":
                    rule = current(conn, tenant, brand, "visit_rule").get(QUALIFIED)
                    _must(rules.definition(definition, str(rule["entry_id"]) if rule else None))
                eid = uuid.uuid4()
                conn.execute(text(
                    "INSERT INTO visit_events (event_id, tenant_id, brand_id, journey, journey_entry_id, job_id, destination,"
                    " consent_entry, recorded_via, provider, account_name, report_key, visit, kind, takes_back, occurred_at,"
                    " synthetic, recorded_by, evidence_ref, body_sha256, definition_id) VALUES (:e, :t, :b, :j, :journey_entry_id, :job_id, :destination,"
                    " :consent_entry, :via, :p, :a, :k, :v, :kind, :rev, :at, :synthetic, :by, :ev, :sha, CAST(:def AS uuid))"),
                    {**facts, "e": eid, "t": tenant, "b": brand, "j": journey, "via": via, "p": provider, "a": account, "k": key, "v": visit,
                     "kind": kind, "at": at, "by": by, "ev": proof, "sha": sha, "def": definition})
                return _ack(eid, kind, practice=facts["synthetic"], origin="known", counted=True)
        except IntegrityError:
            raise ConversionError(409, "ALREADY_COUNTED", "this event is already recorded") from None

    @staticmethod
    def _earlier(conn: Connection, provider: str, account: str, key: str) -> dict[str, Any] | None:
        """What is stored under this key of the provider. One key is one event, whether its origin is known or not."""
        r = conn.execute(text(
            "SELECT event_id AS id, body_sha256, synthetic, 'known' AS origin FROM visit_events WHERE provider=:p AND account_name=:a AND"
            " report_key=:k UNION ALL SELECT result_id, body_sha256, false, 'unknown' FROM unknown_results WHERE provider=:p AND"
            " account_name=:a AND report_key=:k UNION ALL SELECT opt_out_id, body_sha256, false, 'known' FROM visit_opt_outs WHERE provider=:p AND"
            " account_name=:a AND report_key=:k UNION ALL SELECT page_event_id, body_sha256, synthetic, 'known' FROM visit_pages WHERE provider=:p AND"
            " account_name=:a AND report_key=:k LIMIT 1"), {"p": provider, "a": account, "k": key}).mappings().first()
        return dict(r) if r else None

    @staticmethod
    def _visit(conn: Connection, tenant: str, brand: str, visit: str) -> list[dict[str, Any]]:
        """The stored events of a visit in every journey (the table holds one of each kind per journey)."""
        return [dict(r) for r in conn.execute(text("SELECT * FROM visit_events WHERE tenant_id=:t AND brand_id=:b AND visit=:v"),
                                              {"t": tenant, "b": brand, "v": visit}).mappings()]

    @staticmethod
    def _opted_out(conn: Connection, tenant: str, brand: str, journey: str, visit: str) -> Any:
        return conn.execute(text("SELECT opt_out_id FROM visit_opt_outs WHERE tenant_id=:t AND brand_id=:b AND journey=:j AND visit=:v"),
                            {"t": tenant, "b": brand, "j": journey, "v": visit}).scalar()

    def _opt_out(self, conn: Connection, tenant: str, brand: str, *, journey: str, visit: str, at: datetime, via: str, source: str | None,
                 provider: str, account: str, key: str, by: str, proof: str | None, sha: str, now: datetime) -> dict[str, Any]:
        """The visit is not measured any more. It only takes figures away, so it is accepted whatever became of the journey, its source or its
        consent, however late, and also before the first event of the visit."""
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('visit:' || :k))"), {"k": f"{tenant}/{brand}/{visit}"})
        entry = kept(conn, tenant, brand, "journey", journey)
        if entry is None:
            raise ConversionError(404, "JOURNEY_NOT_REGISTERED", "no approved journey has this name")
        every = self._visit(conn, tenant, brand, visit)
        seen = {e["kind"]: e for e in every if e["journey"] == journey}
        if via == "callback" and entry["value"].get("source") != source and not any(
                (e["provider"], e["account_name"]) == (provider, account) for e in seen.values()):
            raise ConversionError(409, "SOURCE_OF_ANOTHER_JOURNEY", "this source does not report for this journey")
        if via == "person" and not seen:
            raise ConversionError(409, "ORDER", "no event of this visit is recorded")
        if at > now + timedelta(seconds=SKEW_S):
            raise ConversionError(422, "EVENT_TIME", "this time is in the future")
        practice = any(e["synthetic"] for e in seen.values())
        if (done := self._opted_out(conn, tenant, brand, journey, visit)) is not None:
            return _ack(done, OPT_OUT, practice=practice, origin="known", duplicate=True)
        oid = uuid.uuid4()
        # the same visit through other pieces is not measured either: each of its journeys keeps the word
        also = sorted({e["journey"] for e in every} - {journey})
        rows = [(oid, journey, key), *((uuid.uuid4(), j, "with/" + hashlib.sha256(f"{key}/{j}".encode()).hexdigest()) for j in also
                                       if self._opted_out(conn, tenant, brand, j, visit) is None)]
        conn.execute(text(
            "INSERT INTO visit_opt_outs (opt_out_id, tenant_id, brand_id, journey, visit, recorded_via, provider, account_name, report_key,"
            " occurred_at, recorded_by, evidence_ref, body_sha256) VALUES (:i, :t, :b, :j, :v, :via, :p, :a, :k, :at, :by, :ev, :sha)"),
            [{"i": i, "t": tenant, "b": brand, "j": j, "v": visit, "via": via, "p": provider, "a": account, "k": k, "at": at,
              "by": by, "ev": proof, "sha": sha} for i, j, k in rows])
        return _ack(oid, OPT_OUT, practice=practice, origin="known")

    @staticmethod
    def _page(conn: Connection, tenant: str, brand: str, *, journey: str, visit: str, page: tuple[str, int], seen: rules.Visit, at: datetime, via: str,
              source: str | None, provider: str, account: str, key: str, by: str, sha: str, now: datetime) -> dict[str, Any]:
        """One registered page that the visit opened. The journey, its consent and its source hold now, as for every new event."""
        entry = current(conn, tenant, brand, "journey").get(journey)
        if entry is None:
            raise ConversionError(404, "JOURNEY_NOT_REGISTERED", "no approved journey has this name")
        v = entry["value"]
        ground = _ground(conn, tenant, brand, v)
        if (bad := rules.fault(v, ground, now.astimezone(timezone.utc).date())) is not None:
            raise ConversionError(409, *bad)
        _must(rules.reporter(v, via, source))
        _must(rules.timing("click", at, now, ground.public_since))
        _must(page_path.refusal(page[0], page[1], at, landing=v["destination"], job_id=v["job_id"], click=seen.get("click"), consent=ground.consent,
                                known=destinations.active(conn, tenant, brand), used=page_path.used(conn, tenant, brand, journey, visit)))
        assert ground.consent is not None  # refusal() asked for it
        eid = uuid.uuid4()
        page_path.store(conn, {"id": eid, "t": tenant, "b": brand, "j": journey, "entry": entry["entry_id"], "v": visit, "step": page[1],
                               "landing": v["destination"], "page": page[0], "at": at, "consent": str(ground.consent["entry_id"]),
                               "synthetic": ground.practice, "p": provider, "a": account, "k": key, "by": by, "sha": sha})
        return _ack(eid, page_path.KIND, practice=ground.practice, origin="known", counted=True)

    def _apart(self, conn: Connection, tenant: str, brand: str, *, reported_as: str | None, kind: str, at: datetime, reverses: str | None,
               via: str, provider: str, account: str, key: str, by: str, proof: str | None, sha: str, now: datetime) -> dict[str, Any]:
        """A result of which nobody knows the piece. It is kept and listed; no figure of a piece or a total changes. The code of the visit
        is not kept: there is nothing it could be joined with."""
        if reported_as and re.search(r"[0-9]{9}", reported_as):
            raise ConversionError(422, "EVENT_INVALID", "this name is not known and may be the number of a person")
        _must(rules.timing(kind, at, now))
        back = None
        if kind == "reversal":
            back = conn.execute(text(
                "SELECT u.result_id, u.occurred_at, EXISTS (SELECT 1 FROM unknown_results r WHERE r.takes_back = u.result_id) AS done FROM"
                " unknown_results u WHERE u.tenant_id=:t AND u.brand_id=:b AND u.provider=:p AND u.account_name=:a AND u.kind='conversion'"
                " AND :r IN (u.report_key, u.result_id::text)"),
                {"t": tenant, "b": brand, "p": provider, "a": account, "r": reverses}).mappings().first()
            if back is None or at < back["occurred_at"]:
                raise ConversionError(409, "ORDER", "a reversal names an earlier result of unknown origin from the same source")
            if back["done"]:
                raise ConversionError(409, "ALREADY_COUNTED", "this result was already taken back")
        rid = uuid.uuid4()
        conn.execute(text(
            "INSERT INTO unknown_results (result_id, tenant_id, brand_id, kind, takes_back, recorded_via, provider, account_name, report_key,"
            " reported_as, occurred_at, recorded_by, evidence_ref, body_sha256) VALUES (:i, :t, :b, :kind, :rev, :via, :p, :a, :k, :as, :at, :by,"
            " :ev, :sha)"), {"i": rid, "t": tenant, "b": brand, "kind": kind, "rev": back and back["result_id"], "via": via, "p": provider,
                             "a": account, "k": key, "as": reported_as, "at": at, "by": by, "ev": proof, "sha": sha})
        return _ack(rid, kind, practice=False, origin="unknown")

    @staticmethod
    def _new(conn: Connection, tenant: str, brand: str, journey: str, kind: str, seen: rules.Visit, at: datetime, via: str,
             source: str | None, now: datetime) -> dict[str, Any]:
        """What is stored about a click, a qualified visit or a result that counts, or the refusal. All of it is read now."""
        entry = current(conn, tenant, brand, "journey").get(journey)
        if entry is None:
            raise ConversionError(404, "JOURNEY_NOT_REGISTERED", "no approved journey has this name")
        v = entry["value"]
        ground = _ground(conn, tenant, brand, v)
        if (bad := rules.fault(v, ground, now.astimezone(timezone.utc).date())) is not None:
            raise ConversionError(409, *bad)
        _must(rules.reporter(v, via, source))
        _must(rules.follows(seen, kind, at, via, v["job_id"]))
        _must(rules.timing(kind, at, now, ground.public_since))
        return {"journey_entry_id": entry["entry_id"], "job_id": v["job_id"], "destination": v["destination"], "synthetic": ground.practice,
                "consent_entry": str(ground.consent["entry_id"]) if ground.consent else "", "rev": None}

    @staticmethod
    def _take_back(seen: rules.Visit, at: datetime, reverses: str | None, via: str, provider: str, account: str,
                   now: datetime) -> dict[str, Any]:
        """A counted result is taken back whatever became of its journey. What is stored about it comes from the result, and the report adds
        only its time."""
        _must(rules.undone(seen, reverses, at, via, provider, account))
        _must(rules.timing("reversal", at, now))
        result = seen["conversion"]
        return {**{k: result[k] for k in ("journey_entry_id", "job_id", "destination", "synthetic", "consent_entry")}, "rev": result["event_id"]}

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
                " counted_visits r WHERE r.takes_back = e.event_id)) AS taken_back, max(e.occurred_at) AS last_at FROM"
                " counted_visits e WHERE e.tenant_id=:t AND e.brand_id=:b AND e.occurred_at >= :s AND e.occurred_at < :e"
                " GROUP BY 1, 2"), a).mappings()}
            under = [dict(r) for r in conn.execute(text(  # per definition: never one sum over two meanings
                "SELECT e.journey, CASE WHEN e.synthetic THEN 'practice' WHEN e.recorded_via='person' THEN 'by_hand' ELSE 'reported' END AS how,"
                " e.definition_id::text AS definition, count(*) AS visits FROM counted_visits e WHERE e.tenant_id=:t AND e.brand_id=:b AND"
                " e.kind='qualified' AND e.occurred_at >= :s AND e.occurred_at < :e GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"), a).mappings()]
            rule = current(conn, tenant, brand, "visit_rule").get(QUALIFIED)
            now_in_force = str(rule["entry_id"]) if rule else None
            rules = [{"definition": str(r["entry_id"]), "label": r["value"]["label"], "meaning": r["value"]["meaning"],
                      "recorded_at": format_utc(r["created_at"]), "in_force": str(r["entry_id"]) == now_in_force} for r in conn.execute(text(
                          "SELECT entry_id, value, created_at FROM registry_entries WHERE tenant_id=:t AND brand_id=:b AND"
                          " entry_id = ANY(CAST(:ids AS uuid[])) ORDER BY created_at DESC, entry_id"),
                          {**a, "ids": sorted({x["definition"] for x in under} | ({now_in_force} if now_in_force else set()))}).mappings()]
            unknown = self._unknown(conn, a)
            helped = self._helped(conn, a)
            opted_out = conn.execute(text("SELECT count(DISTINCT visit) FROM visit_opt_outs WHERE tenant_id=:t AND brand_id=:b AND occurred_at >= :s AND"
                                          " occurred_at < :e"), a).scalar_one()
            journeys = current(conn, tenant, brand, "journey")
            for name in ({j for j, _ in figures} | {x[k] for x in helped for k in ("piece", "journey")}) - set(journeys):  # ended or withdrawn: what was counted stays visible
                r = conn.execute(text("SELECT e.value FROM counted_visits c JOIN registry_entries e ON e.entry_id ="
                                      " c.journey_entry_id WHERE c.tenant_id=:t AND c.brand_id=:b AND c.journey=:j LIMIT 1"),
                                 {**a, "j": name}).mappings().one()
                journeys[name] = {"value": r["value"], "ended": True}
            rows, paths = [], page_path.sums(conn, tenant, brand, a["s"], a["e"])
            for name, j in sorted(journeys.items()):
                v, job = j["value"], _job(conn, tenant, brand, j["value"]["job_id"])
                bad = ("JOURNEY_WITHDRAWN", "this journey was withdrawn or replaced") if j.get("ended") else refusal(
                    conn, tenant, brand, v, self.clock().date())
                rows.append({"journey": name, "name": v["name"], "platform": job["platform"], "job_id": v["job_id"],
                             "piece": _title(job), "destination": v["destination"], "source": v.get("source"),
                             "expires_on": v["expires_on"], "practice": _practice(job), "stopped": bad and bad[1],
                             "paths": paths.get(name, []),
                             "helped": [{"how": how, "results": n} for how in ("reported", "by_hand", "practice")
                                        if (n := sum(x["results"] for x in helped if (x["piece"], x["how"]) == (name, how)))],
                             "helped_by": [{"how": x["how"], "journey": x["piece"], "name": journeys[x["piece"]]["value"]["name"], "results": x["results"]}
                                           for x in helped if x["journey"] == name],
                             "qualified": [{k: x[k] for k in ("how", "definition", "visits")} for x in under if x["journey"] == name],
                             "figures": [self._figures(how, figures[(name, how)]) for how in ("reported", "by_hand", "practice")
                                         if (name, how) in figures]})
            sources = [{"source": k, "provider": s["value"]["provider"], "provider_account": s["value"]["provider_account"],
                        "destination": s["value"]["destination"], "key_ref": s["value"]["key_ref"],
                        "key_present": self._key(s["value"]["key_ref"]) is not None}
                       for k, s in sorted(current(conn, tenant, brand, "callback_source").items())]
            events = [{**dict(r), "event_id": str(r["event_id"]), "occurred_at": format_utc(r["occurred_at"])} for r in conn.execute(text(
                "SELECT event_id, journey, visit, kind, occurred_at, recorded_via, synthetic AS practice, evidence_ref FROM"
                " counted_visits WHERE tenant_id=:t AND brand_id=:b AND occurred_at >= :s AND occurred_at < :e"
                " ORDER BY occurred_at DESC, event_id LIMIT 50"), a).mappings()]
            estimates = estimate.view(conn, tenant, brand, self.clock())
        total = {how: {k: sum(int(r[k]) for (_, h), r in figures.items() if h == how) for k in ("clicks", "conversions", "taken_back")}
                 for how in ("reported", "by_hand", "practice")}
        return {"brand_id": brand, "start": start.isoformat(), "end": end.isoformat(), "journeys": rows, "sources": sources,
                "definitions": rules, "unknown": unknown, "opted_out": int(opted_out), "events": events,
                "totals": [self._figures(how, {**n, "last_at": None}) for how, n in total.items()],
                "estimates": estimates}

    @staticmethod
    def _helped(conn: Connection, a: dict[str, Any]) -> list[dict[str, Any]]:
        """Which other pieces a visit came through before a result of the period: ``piece`` helped, ``journey`` has the result. Several pieces
        may have helped with one result, so these numbers are never added to a figure and never to each other."""
        return [dict(r) for r in conn.execute(text(
            "SELECT h.journey AS piece, e.journey, CASE WHEN e.synthetic THEN 'practice' WHEN e.recorded_via='person' THEN 'by_hand' ELSE 'reported' END"
            " AS how, count(DISTINCT e.event_id) AS results FROM counted_visits e JOIN counted_visits h ON h.tenant_id=e.tenant_id AND h.brand_id=e.brand_id"
            " AND h.visit=e.visit AND h.provider=e.provider AND h.account_name=e.account_name AND h.synthetic=e.synthetic AND h.kind='click' AND"
            " h.job_id<>e.job_id AND h.occurred_at <= e.occurred_at AND h.occurred_at >= e.occurred_at - CAST(:w AS interval) WHERE e.tenant_id=:t AND"
            " e.brand_id=:b AND e.kind='conversion' AND e.occurred_at >= :s AND e.occurred_at < :e AND NOT EXISTS (SELECT 1 FROM counted_visits r WHERE"
            " r.takes_back=e.event_id) GROUP BY 1, 2, 3 ORDER BY 2, 3, 1"), {**a, "w": rules.NEW_EVENT_LIMIT}).mappings()]

    @staticmethod
    def _unknown(conn: Connection, a: dict[str, Any]) -> dict[str, Any]:
        """Results of the period whose piece nobody knows. They are in no other figure."""
        rows = [dict(r) for r in conn.execute(text(
            "SELECT u.result_id, u.recorded_via, u.provider, u.account_name, u.reported_as, u.occurred_at, u.evidence_ref, EXISTS (SELECT 1"
            " FROM unknown_results r WHERE r.takes_back = u.result_id) AS taken_back FROM unknown_results u WHERE u.tenant_id=:t AND u.brand_id=:b"
            " AND u.kind='conversion' AND u.occurred_at >= :s AND u.occurred_at < :e ORDER BY u.occurred_at DESC, u.result_id"), a).mappings()]

        def n(via: str, back: bool) -> int:
            return sum(1 for r in rows if r["recorded_via"] == via and r["taken_back"] is back)

        return {"reported": n("callback", False), "by_hand": n("person", False), "taken_back": sum(1 for r in rows if r["taken_back"]),
                "items": [{"result_id": str(r["result_id"]), "recorded_via": r["recorded_via"], "source": "" if r["recorded_via"] == "person" else
                           f"{r['provider']}, {r['account_name']}", "reported_as": r["reported_as"], "occurred_at": format_utc(r["occurred_at"]),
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
