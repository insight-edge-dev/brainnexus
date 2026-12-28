"""Countries, licences, sources of market data and kinds of instruments: what a named person put on record (Mission 47, PROPOSED ADR-0081;
migration 0130; beyond RC4, pre-T00).

All of it is data. A new country or a new kind of instrument needs no change of the program.

* A **country** starts as "not verified": no record, nothing regulated is eligible there. This program brings no statement about the law of any
  country. One signed-in person fills in one page: the official sources, the licence that is needed, the notices, what is allowed and how it is
  approved, who the qualified adviser is and what the adviser confirmed in writing, and an end date. That is all part 6 of the amendment names.
* It can be saved without the confirmation: then it is a draft and counts for nothing. The newest confirmed version counts; a withdrawal counts at once.
* What a person states (a qualification, a registration number, what an adviser wrote) is kept **as stated**. Nothing here checked it.
* A licence belongs to one client, and no other client sees it. Everything else belongs to the platform.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain.financial_classes import REGULATED
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import CLIENT_ADMIN_ROLE, ClientError, ClientStore, is_client, is_platform_admin, operator_tenant, row
from brain_nexus.core.market_data import FRESH_S
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.infra.db import Database

REVIEWER = "financial_reviewer"
SOON = timedelta(days=30)  # a reminder, never a stop
Kind = Literal["jurisdiction", "market_data", "asset_class", "licence"]
AssetClass = Annotated[str, Field(pattern=r"^[a-z][a-z_]{1,39}$")]
Group = Literal["education", "market_news", "market_analysis", "technical_analysis", "commentary", "recommendation", "trading_signal", "promotion"]
Answer = Literal["yes", "no", "not_known"]
Words = Annotated[str, Field(max_length=1500)]
STATES = {"draft": "Draft, counts for nothing", "authorized": "On record", "ended": "Its time is over", "withdrawn": "Withdrawn"}
STATEMENT = ("I compared this with the official sources and with what the adviser wrote. It is what I state in my own name. "
             "I know that it does not replace a licence.")


class _Value(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @model_validator(mode="after")
    def _no_secret(self) -> _Value:
        if secret_kinds(json.dumps(self.model_dump(mode="json"), ensure_ascii=False)):
            raise ValueError("this contains something that looks like a password or key")
        return self


class OfficialSource(_Value):
    title: str = Field(min_length=3, max_length=200)
    url: str = Field(max_length=500, pattern=r"^https://[^\s@]+$")
    looked_on: date


class CountryRules(_Value):
    """What was written down about one country. An answer nobody knows stays "not_known", and that holds what depends on it."""
    languages: list[Annotated[str, Field(pattern=r"^[a-z]{2,3}$")]] = Field(default_factory=list, max_length=20)
    kinds: dict[Group, Literal["each_piece", "policy", "not_allowed"]] = Field(
        default_factory=dict, description="each_piece: a qualified person approves every piece; policy: a qualified person approves the policy once. A kind that is missing is not decided")
    licence_for: list[Group] = Field(default_factory=list, max_length=8, description="kinds that need a licence here besides signals, recommendations and promotions, which always do")
    asset_classes: list[AssetClass] = Field(default_factory=list, max_length=40)
    licences_needed: Words = ""
    disclosures: Words = ""
    requirements: Words = ""
    advertising_limits: Words = ""
    promotion_limits: Words = ""
    publishing_limits: Words = ""
    reaches_viewers_elsewhere: Answer = Field(default="not_known", description="its rules also count for a piece that somebody can see there although it is aimed elsewhere, or the other way round")
    limited_audience: Answer = Field(default="not_known", description="its rules ask that only certain people can see the piece")
    sources: list[OfficialSource] = Field(default_factory=list, max_length=20)


class PriceSource(_Value):
    provider: str = Field(min_length=2, max_length=120)
    licence: str = Field(min_length=3, max_length=300, description="contract or licence, by its number or name")
    may_show: Answer = Field(default="not_known", description="the licence allows showing the prices to the public")
    asset_classes: list[AssetClass] = Field(min_length=1, max_length=40)
    exchanges: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(min_length=1, max_length=60)
    attribution: str | None = Field(default=None, max_length=200, description="the words the licence asks for beside a price")


class InstrumentKind(_Value):
    name: str = Field(min_length=2, max_length=60)
    fresh_seconds: int = Field(ge=1, le=604800, description="how old a market price may be when a signal goes out")


class Licence(_Value):
    country: str = Field(pattern=r"^[A-Z]{2}$")
    holder: str = Field(min_length=3, max_length=200, description="the person or company that is responsible")
    what: str = Field(min_length=3, max_length=200)
    number: str = Field(min_length=1, max_length=120)
    authority: str = Field(min_length=2, max_length=200)
    register_url: str = Field(max_length=500, pattern=r"^https://[^\s@]+$", description="where the public register shows it")
    kinds: list[Group] = Field(min_length=1, max_length=8)
    asset_classes: list[AssetClass] = Field(min_length=1, max_length=40)


class Adviser(_Value):
    name: str = Field(min_length=3, max_length=120)
    qualification: str = Field(min_length=3, max_length=300, description="as stated")
    confirmation: str = Field(min_length=10, max_length=2000, description="which letter or message, of which day, and what it confirms")


MODELS: dict[str, type[_Value]] = {"jurisdiction": CountryRules, "market_data": PriceSource, "asset_class": InstrumentKind, "licence": Licence}


def sha(value: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def missing(kind: str, v: dict[str, Any], adviser: Adviser | None, ends_on: date | None) -> list[str]:
    """What a confirmation cannot do without: for a country exactly what part 6 names. An answer that is not known may stay."""
    if kind == "market_data":
        return [] if v["may_show"] == "yes" else ["the right to show the prices to the public"]
    if kind != "jurisdiction":
        return []
    names = {"languages": "the languages", "kinds": "what is allowed", "sources": "an official source", "licences_needed": "which licence or registration is needed", "disclosures": "which notices are needed"}
    out = [w for k, w in names.items() if not v[k]]
    if not v["asset_classes"] and any(v["kinds"].get(k) in ("each_piece", "policy") for k in REGULATED):
        out.append("which kinds of instruments")
    return out + (["the written confirmation of the adviser"] if adviser is None else []) + (["an end date"] if ends_on is None else [])


# ---- reading ---------------------------------------------------------------------------------------------------------------------------
@contextmanager
def _of_platform(conn: Connection) -> Iterator[None]:
    """The records of the platform hold no client data; they are read in its own scope, and the scope of the caller comes back."""
    was = conn.execute(text("SELECT coalesce(current_setting('app.tenant_id', true), ''), coalesce(current_setting('app.brand_id', true), '')")).one()
    put = text("SELECT set_config('app.tenant_id', :t, true), set_config('app.brand_id', :b, true)")
    conn.execute(put, {"t": operator_tenant(), "b": ""})
    try:
        yield
    except DBAPIError:
        raise  # the transaction is over and both settings with it
    except BaseException:
        conn.execute(put, {"t": was[0], "b": was[1]})
        raise
    conn.execute(put, {"t": was[0], "b": was[1]})


_ROWS = ("SELECT r.*, e.event, e.person_name, e.person_role, e.adviser_name, e.adviser_qualification, e.adviser_confirmation, e.valid_until, e.reason, e.created_at AS decided_at"
         " FROM finance_records r LEFT JOIN LATERAL (SELECT * FROM finance_record_events x WHERE x.record_id = r.record_id ORDER BY x.seq DESC LIMIT 1) e ON true"
         " WHERE r.tenant_id = :t AND r.kind = :k ORDER BY r.subject_key, r.version DESC")


def _state(r: Any, now: datetime) -> str:
    if r["event"] != "authorized":
        return r["event"] or "draft"
    return "authorized" if r["valid_until"] is None or r["valid_until"] > now else "ended"


def _book(conn: Connection, tenant: str, kind: str, now: datetime) -> dict[str, dict[str, Any]]:
    """Per subject: every version, the newest one that is no draft, its state, and its value while it counts. An older one never comes back."""
    out: dict[str, dict[str, Any]] = {}
    for r in conn.execute(text(_ROWS), {"t": tenant, "k": kind}).mappings():
        v = {**r, "state": _state(r, now)}
        s = out.setdefault(r["subject_key"], {"decided": None, "versions": []})
        s["versions"].append(v)
        if s["decided"] is None and r["event"] is not None:
            s["decided"] = v
    for s in out.values():
        s["state"] = s["decided"]["state"] if s["decided"] else "draft"
        s["value"] = s["decided"]["value"] if s["state"] == "authorized" else None
    return out


def _platform_book(conn: Connection, kind: str, now: datetime | None) -> dict[str, dict[str, Any]]:
    with _of_platform(conn):
        return _book(conn, operator_tenant(), kind, now or datetime.now(timezone.utc))


def countries(conn: Connection, now: datetime | None = None) -> dict[str, dict[str, Any]]:
    """Every country somebody wrote something down about: ``{"state", "value"}``. A country that is not in it is not verified."""
    return _platform_book(conn, "jurisdiction", now)


def data_source(conn: Connection, source_key: str, now: datetime | None = None) -> dict[str, Any] | None:
    """What is on record now for a source of market data, or nothing."""
    return (_platform_book(conn, "market_data", now).get(source_key) or {}).get("value")


def freshness(conn: Connection, now: datetime | None = None) -> dict[str, int]:
    """Every kind of instrument with its limit. A withdrawn kind is gone, also one the program brings."""
    book = _platform_book(conn, "asset_class", now)
    return {**{k: v for k, v in FRESH_S.items() if (book.get(k) or {}).get("state", "draft") == "draft"}, **{k: s["value"]["fresh_seconds"] for k, s in book.items() if s["value"]}}


def licences(conn: Connection, tenant: str, brand: str | None, now: datetime | None = None) -> list[dict[str, Any]]:
    """The licences in force of this client that count for this brand. ``conn`` is in the scope of the client."""
    book = _book(conn, tenant, "licence", now or datetime.now(timezone.utc))
    return [s["value"] for s in book.values() if s["value"] and s["decided"]["for_brand"] in (None, brand)]


# ---- people ----------------------------------------------------------------------------------------------------------------------------
_SAID = {"FINANCE_NOT_OPEN": "a newer version exists, or nothing is in force; load the page again", "FINANCE_VERSION": "somebody else saved a version in between; load the page again",
         "FINANCE_ADVISER": "a country needs the qualified adviser, what the adviser confirmed in writing, and an end date"}


def refused(e: DBAPIError, known: dict[str, str]) -> ClientError:
    said = str(getattr(e, "orig", e))
    for code, words in known.items():
        if code in said:
            return ClientError(409, code, words)
    if getattr(getattr(e, "orig", None), "sqlstate", None) in ("23514", "23505", "23503", "42501"):
        return ClientError(409, "NOT_POSSIBLE", "the database refused these values")
    raise e


def of_platform_team(p: Principal) -> bool:
    """The Super Admin, or the financial reviewer of the platform's own team. Never a program."""
    return is_platform_admin(p) or (p.human and REVIEWER in p.roles and p.scope.tenant_id == operator_tenant() and p.scope.brand_id is None and not is_client(p))


def named_person(p: Principal, full_name: str) -> str:
    """A confirmation comes from a signed-in person with a name, never from a program that an AI or test session started."""
    from brain_nexus.connectors.activation_b91 import valid_full_name
    from brain_nexus.core.human_session import is_agent_session

    if not p.human:
        raise ClientError(403, "PERSON_REQUIRED", "a person confirms this")
    if is_agent_session(os.environ):
        raise ClientError(409, "AGENT_OR_CI_SESSION", "the program was started by an AI or test session, in which nobody approves anything")
    if not valid_full_name(full_name):
        raise ClientError(422, "FULL_NAME_REQUIRED", "give your first and last name")
    return " ".join(full_name.split())


def key_of(conn: Connection, p: Principal) -> str:
    from brain_nexus.core.approval_decision import human_key

    return human_key(conn, p.scope.tenant_id, p.actor_id, p.user_id) or f"actor:{p.actor_id}"


class FinanceRecords:
    def __init__(self, db: Database, settings: Any):
        self.db, self.settings, self._clients = db, settings, ClientStore(db, settings)

    def _where(self, p: Principal, kind: str, tenant_id: str | None) -> str:
        """The organization the record belongs to. Refused before anything is read."""
        if kind != "licence":
            if not of_platform_team(p):
                raise ClientError(403, "PLATFORM_ONLY", "this is kept by the platform")
            return operator_tenant()
        if of_platform_team(p):
            if not tenant_id:
                raise ClientError(422, "CLIENT_REQUIRED", "name the client this licence belongs to")
            return tenant_id
        if tenant_id not in (None, p.scope.tenant_id):
            raise ClientError(403, "SCOPE_DENIED", "client is outside the authenticated scope")
        if not p.human or CLIENT_ADMIN_ROLE not in p.roles or is_client(p) or p.scope.brand_id is not None:
            raise ClientError(403, "CLIENT_ADMIN_REQUIRED", "the administrator of the client keeps its licences")
        return p.scope.tenant_id

    @staticmethod
    def _shown(v: dict[str, Any], now: datetime) -> dict[str, Any]:
        by = None if v["event"] is None else row({k: v[k] for k in ("event", "person_name", "adviser_name", "adviser_qualification", "adviser_confirmation", "valid_until", "reason", "decided_at")})
        return row({"record_id": v["record_id"], "version": v["version"], "state": v["state"], "state_label": STATES[v["state"]], "value": v["value"], "for_brand": v["for_brand"], "written_at": v["created_at"],
                    "decision": by, "ends_soon": v["state"] == "authorized" and v["valid_until"] is not None and v["valid_until"] < now + SOON})

    def view(self, p: Principal, kind: Kind, tenant_id: str | None = None) -> dict[str, Any]:
        from brain_nexus.core.market_data import connected

        where, now = self._where(p, kind, tenant_id), datetime.now(timezone.utc)
        with self.db.scoped(where) as conn:
            if kind == "licence" and conn.execute(text("SELECT 1 FROM tenants WHERE tenant_id = :t"), {"t": where}).first() is None:
                raise ClientError(404, "NOT_FOUND", "client not found")
            book = _book(conn, where, kind, now)
        items = []
        for k, s in sorted(book.items()):
            versions = [self._shown(v, now) for v in s["versions"][:20]]
            items.append({"subject_key": k, "state": s["state"], "state_label": STATES[s["state"]], "newest": versions[0],
                          "in_force": self._shown(s["decided"], now) if s["value"] else None, "versions": versions})
        return {"kind": kind, "items": items, "statement": STATEMENT, "connected_sources": connected() if kind == "market_data" else [], "built_in": FRESH_S if kind == "asset_class" else {}}

    def save(self, p: Principal, kind: Kind, subject_key: str, value: dict[str, Any], *, confirm: bool, full_name: str | None = None, adviser: dict[str, Any] | None = None, ends_on: date | None = None,
             tenant_id: str | None = None, brand_id: str | None = None) -> dict[str, Any]:
        """A new version, on one page. ``confirm=False`` saves a draft; ``confirm=True`` puts it on record in the name of the person."""
        where, now = self._where(p, kind, tenant_id), datetime.now(timezone.utc)
        if not p.human:
            raise ClientError(403, "PERSON_REQUIRED", "a person writes this")
        body = MODELS[kind].model_validate(value).model_dump(mode="json")
        told = Adviser.model_validate(adviser) if adviser else None
        ok = {"jurisdiction": r"[A-Z]{2}", "asset_class": r"[a-z][a-z_]{1,39}", "market_data": r"[a-z][a-z0-9-]{1,79}", "licence": r"[A-Z]{2}:.{1,110}"}[kind]
        if not re.fullmatch(ok, subject_key) or kind == "licence" and not subject_key.startswith(body["country"] + ":"):
            raise ClientError(422, "VALIDATION_FAILED", "this name does not fit")
        if any(date.fromisoformat(s["looked_on"]) > now.date() + timedelta(days=1) for s in body.get("sources", ())):
            raise ClientError(422, "VALIDATION_FAILED", "the day somebody looked at a source does not lie in the future")
        name = until = None
        if confirm:
            name = named_person(p, full_name or "")
            if (gaps := missing(kind, body, told, ends_on)):
                raise ClientError(409, "RECORD_INCOMPLETE", "this is still missing: " + "; ".join(gaps), {"missing": gaps})
            until = datetime.combine(ends_on, time(23, 59, 59), timezone.utc) if ends_on else None
            if until and until <= now:
                raise ClientError(422, "VALIDATION_FAILED", "the end date lies in the past")
        self._clients.ensure_operator()
        rid = uuid.uuid4()
        try:
            with self.db.scoped(where) as conn:
                if brand_id and conn.execute(text("SELECT 1 FROM brands WHERE tenant_id = :t AND brand_id = :b"), {"t": where, "b": brand_id}).first() is None:
                    raise ClientError(404, "NOT_FOUND", "brand not found")
                conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('finance:' || :s))"), {"s": f"{where}{kind}{subject_key}"})
                n = conn.execute(text("SELECT coalesce(max(version), 0) + 1 FROM finance_records WHERE tenant_id = :t AND kind = :k AND subject_key = :s"), {"t": where, "k": kind, "s": subject_key}).scalar_one()
                me = key_of(conn, p)
                conn.execute(text("INSERT INTO finance_records (record_id, tenant_id, for_brand, kind, subject_key, version, value, value_sha256, written_by, written_key)"
                                  " VALUES (:i, :t, :b, :k, :s, :n, CAST(:v AS jsonb), :h, :a, :me)"),
                             {"i": rid, "t": where, "b": brand_id, "k": kind, "s": subject_key, "n": n, "v": json.dumps(body, ensure_ascii=False), "h": sha(body), "a": p.actor_id, "me": me})
                if confirm:
                    self._event(conn, p, where, rid, "authorized", sha(body), name, me, until=until, adviser=told)
                self._clients._audit(conn, where, p.actor_id, "finance_record.authorized" if confirm else "finance_record.draft", str(rid),
                                     {"kind": kind, "subject": subject_key, "version": n, "value_sha256": sha(body), "valid_until": until.isoformat() if until else None})
        except DBAPIError as e:
            raise refused(e, _SAID) from None
        return self.view(p, kind, tenant_id)

    @staticmethod
    def _event(conn: Connection, p: Principal, where: str, rid: uuid.UUID, event: str, value_sha: str, name: str | None, me: str, *, until: datetime | None = None, adviser: Adviser | None = None,
               reason: str | None = None) -> None:
        role = "platform_admin" if is_platform_admin(p) else REVIEWER if of_platform_team(p) else CLIENT_ADMIN_ROLE
        conn.execute(text("INSERT INTO finance_record_events (tenant_id, record_id, event, value_sha256, person_name, person_role, adviser_name, adviser_qualification, adviser_confirmation, valid_until,"
                          " reason, actor_id, actor_key) VALUES (:t, :i, :e, :h, :n, :r, :an, :aq, :ac, :u, :w, :a, :me)"),
                     {"t": where, "i": rid, "e": event, "h": value_sha, "n": name, "r": role, "an": adviser and adviser.name, "aq": adviser and adviser.qualification, "ac": adviser and adviser.confirmation,
                      "u": until, "w": reason, "a": p.actor_id, "me": me})

    def withdraw(self, p: Principal, kind: Kind, record_id: uuid.UUID, *, reason: str, full_name: str, tenant_id: str | None = None) -> dict[str, Any]:
        """It stops counting at once. Nothing that was written is deleted."""
        where, name = self._where(p, kind, tenant_id), named_person(p, full_name)
        if secret_kinds(reason):
            raise ClientError(422, "SECRET_REFUSED", "this contains something that looks like a password or key")
        try:
            with self.db.scoped(where) as conn:
                r = conn.execute(text("SELECT * FROM finance_records WHERE record_id = :i AND tenant_id = :t AND kind = :k"), {"i": record_id, "t": where, "k": kind}).mappings().first()
                if r is None:
                    raise ClientError(404, "NOT_FOUND", "this record was not found")
                self._event(conn, p, where, record_id, "withdrawn", r["value_sha256"], name, key_of(conn, p), reason=reason)
                self._clients._audit(conn, where, p.actor_id, "finance_record.withdrawn", str(record_id), {"kind": kind, "subject": r["subject_key"], "version": r["version"]})
        except DBAPIError as e:
            raise refused(e, _SAID) from None
        return self.view(p, kind, tenant_id)


__all__ = ["Adviser", "AssetClass", "CountryRules", "PriceSource", "FinanceRecords", "Group", "InstrumentKind", "Kind", "Licence", "STATEMENT", "STATES", "OfficialSource", "countries", "data_source", "freshness", "key_of",
           "licences", "missing", "named_person", "of_platform_team", "refused", "sha"]
