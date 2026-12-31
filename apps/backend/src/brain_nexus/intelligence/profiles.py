"""What a company wants to know about itself and its market, and from which day on (Mission 48; PROPOSED ADR-0089).

Every change is a new version; the one before stays readable. A later first day never deletes what was read: those texts are only shown as
outside of the range, and they are back when the range is wide again. Nobody's profile starts a request: that needs approved sources, the
record of two administrators for the connector and the research worker."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, is_platform_admin, require_client_admin, require_whole_brand, row
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.taxonomy import audit_both, audit_event, authorized_roots, authorized_set, brand_principal, decorate, node_index
from brain_nexus.intelligence import rules as R

UTC = timezone.utc
SYSTEM = "system:company-research"
Short = str
Use = Literal["find_sources", "read_history", "look_again", "model_reading", "suggest_topics"]
USES: dict[str, str] = {"find_sources": "looking for new addresses", "read_history": "reading the history", "look_again": "looking at sources again", "model_reading": "reading by a model",
                        "suggest_topics": "suggesting subjects for content"}
WORK_USE = {"history": "read_history", "refresh": "look_again", "reread": "look_again", "discovery": "find_sources"}


class CiProfileIn(BaseModel):
    """The settings of one company. No key, no password and no price stands here."""

    model_config = ConfigDict(extra="forbid")
    history_from: date
    history_to: date | None = None  # None: up to today, and it moves along
    part: Literal["month", "quarter", "year"] = "month"
    frequency: Literal["manual", "six_hours", "daily", "weekly", "monthly"] = "manual"
    description: str | None = Field(default=None, max_length=2000)            # for people who decide; no rule reads it
    industry: str | None = Field(default=None, max_length=120)
    sub_industries: list[Short] = Field(default_factory=list, max_length=20)  # with the industry: an address that names one fits better
    audience: list[Short] = Field(default_factory=list, max_length=20)        # goes with every idea for content
    website: str | None = Field(default=None, max_length=2048)
    domains: list[Short] = Field(default_factory=list, max_length=20)
    names: list[Short] = Field(default_factory=list, max_length=20)          # how the company is written
    products: list[Short] = Field(default_factory=list, max_length=60)
    people: list[Short] = Field(default_factory=list, max_length=60)
    competitors: list[Short] = Field(default_factory=list, max_length=40)
    regulators: list[Short] = Field(default_factory=list, max_length=20)
    topics: list[Short] = Field(default_factory=list, max_length=60)
    leave_out: list[Short] = Field(default_factory=list, max_length=60)      # words whose texts are not kept
    leave_out_domains: list[Short] = Field(default_factory=list, max_length=60)  # and everything below them: never proposed, approved or read
    languages: list[Short] = Field(default_factory=list, max_length=20)      # empty: every language
    regions: list[Short] = Field(default_factory=list, max_length=40)        # an address that names one fits better
    categories: list[Literal["company", "competitor", "partner", "regulator", "industry", "news", "social"]] = Field(
        default_factory=lambda: ["company", "competitor", "regulator", "industry", "news"])
    uses: list[Use] = Field(default_factory=lambda: ["find_sources", "read_history", "look_again", "model_reading", "suggest_topics"])  # what this research may do
    node_id: str | None = Field(default=None, max_length=64)                 # the subject its facts belong to in the library
    undated: Literal["keep", "leave_out"] = "keep"
    fresh_days: int = Field(default=365, ge=1, le=3650)                      # how long a fact is good without a new look
    keep_text_days: int = Field(default=1095, ge=30, le=3650)                # how long the words of a page are kept
    depth: int = Field(default=2, ge=0, le=5)                                # links followed on a site without a list of its pages
    pages_per_source: int = Field(default=500, ge=1, le=100_000)
    pages_history: int = Field(default=20_000, ge=1, le=1_000_000)
    pages_month: int = Field(default=10_000, ge=1, le=1_000_000)
    money_month_microcredits: int = Field(default=0, ge=0, le=1_500_000_000)  # for reading by a model; 0: never, only the fixed rules read

    @field_validator("domains", "names", "products", "people", "competitors", "regulators", "topics", "leave_out", "languages", "regions", "domains", "leave_out_domains",
                     "sub_industries", "audience")
    @classmethod
    def _words(cls, v: list[str]) -> list[str]:
        out = list(dict.fromkeys(" ".join(x.split())[:120] for x in v if x.strip()))
        if secret_kinds(" ".join(out)):
            raise ValueError("a field looks like it contains a credential")
        return out

    @field_validator("description", "industry")
    @classmethod
    def _said(cls, v: str | None) -> str | None:
        v = v.strip() if v else None
        if v and secret_kinds(v):
            raise ValueError("a field looks like it contains a credential")
        return v or None

    @field_validator("uses", "categories")
    @classmethod
    def _once(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(v))

    @field_validator("domains", "leave_out_domains")
    @classmethod
    def _hosts(cls, v: list[str]) -> list[str]:
        for h in v:
            if R.clean_url(f"https://{h.lower()}/") is None or "/" in h or "." not in h:
                raise ValueError("a domain is only a name such as example.com")
        return [h.lower() for h in v]

    @field_validator("website")
    @classmethod
    def _site(cls, v: str | None) -> str | None:
        if v is not None and (v := R.clean_url(v)) is None:
            raise ValueError("the website starts with https://")
        return v

    @model_validator(mode="after")
    def _range(self) -> CiProfileIn:
        if self.history_from.year < 1900 or self.history_from > date.today() or (self.history_to and self.history_to < self.history_from):
            raise ValueError("the history starts on a day that has been, and ends after it starts")
        for h in (*self.domains, *([urlsplit(self.website).hostname or ""] if self.website else [])):
            if self.left_out(h):
                raise ValueError(f"{h} belongs to the company and is left out at the same time")
        return self

    def left_out(self, host: str | None) -> bool:
        """The domain, or one below it, is among those that are never read."""
        h = (host or "").lower().removeprefix("www.")
        return any(h == d or h.endswith("." + d) for d in (x.removeprefix("www.") for x in self.leave_out_domains))


@dataclass
class Research:
    """What every part shares: who may read, who may change, and the scope of one company."""

    db: Any
    settings: Any
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))

    def reader(self, p: Principal, tenant: str, brand: str) -> None:
        if not is_platform_admin(p):
            brand_principal(p, tenant, brand)

    def writer(self, p: Principal, tenant: str, brand: str) -> None:
        self.reader(p, tenant, brand)
        require_whole_brand(p)
        if not (p.scope.tenant_id == tenant and p.scope.brand_id == brand and "brand_editor" in p.roles and p.human and not is_client(p)):
            require_client_admin(p, tenant)
        if not p.human:
            raise ClientError(403, "HUMAN_REQUIRED", "a person decides")

    def may_write(self, p: Principal, tenant: str, brand: str) -> bool:
        try:
            self.writer(p, tenant, brand)
        except ClientError:
            return False
        return True

    @contextmanager
    def scope(self, tenant: str, brand: str) -> Iterator[Connection]:
        with self.db.scoped(tenant, brand) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"), {"b": brand, "t": tenant}).first() is None:
                raise ClientError(404, "NOT_FOUND", "this brand does not exist")
            yield conn

    def audit(self, conn: Connection, p: Principal | None, tenant: str, brand: str, event: str, ref: str, detail: dict[str, Any], *, ok: bool = True) -> None:
        if p is None:
            audit_event(conn, self.settings, tenant=tenant, actor=SYSTEM, event_type=f"client.research.{event}", ref=ref, detail=detail, brand=brand, ok=ok)
        else:
            audit_both(conn, self.settings, p, tenant, f"client.research.{event}", ref, detail, brand=brand)

    @staticmethod
    def profile(conn: Connection, *, lock: bool = False) -> dict[str, Any] | None:
        r = conn.execute(text(
            "SELECT p.profile_id, p.tenant_id, p.brand_id, p.status, p.version, p.next_refresh_at, p.last_refresh_at, p.created_by, p.created_at, p.updated_at,"
            " v.history_from, v.history_to, v.part, v.frequency, v.config, v.created_by AS version_by, v.created_at AS version_at FROM ci_profiles p"
            " JOIN ci_profile_versions v ON v.tenant_id=p.tenant_id AND v.brand_id=p.brand_id AND v.version=p.version" + (" FOR UPDATE OF p" if lock else ""))).mappings().first()
        return None if r is None else {**dict(r), "settings": CiProfileIn.model_validate(r["config"])}

    def need_profile(self, conn: Connection, *, lock: bool = False) -> dict[str, Any]:
        p = self.profile(conn, lock=lock)
        if p is None:
            raise ClientError(409, "NO_PROFILE", "write down first what this company wants to know and from which day on")
        return p


def need_use(s: CiProfileIn, use: str) -> None:
    if use not in s.uses:
        raise ClientError(409, "USE_OFF", f"{USES[use]} is switched off in the profile of this company")


def window(pr: dict[str, Any], now: datetime) -> tuple[datetime, datetime]:
    """The range as it is today: with no last day it ends now."""
    end = R.at(pr["history_to"]) + timedelta(days=1) if pr["history_to"] else now
    return R.at(pr["history_from"]), max(min(end, now), R.at(pr["history_from"]) + timedelta(seconds=1))


class Profiles(Research):
    def read(self, p: Principal, tenant: str, brand: str) -> dict[str, Any]:
        self.reader(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            pr = self.profile(conn)
            log = [row(r) for r in conn.execute(text("SELECT version, changed, created_by, created_at, history_from, history_to FROM ci_profile_versions"
                                                     " ORDER BY version DESC LIMIT 50")).mappings()]
        return {"profile": self.view(pr) if pr else None, "versions": log, "may_change": self.may_write(p, tenant, brand)}

    def view(self, pr: dict[str, Any]) -> dict[str, Any]:
        lo, hi = window(pr, self.clock())
        return {**row({k: v for k, v in pr.items() if k not in ("settings", "config")}), "settings": pr["settings"].model_dump(mode="json"),
                "range": {"from": lo.date().isoformat(), "to": hi.date().isoformat(), "moves_along": pr["history_to"] is None,
                          "parts": len(R.windows(lo, hi, pr["part"]))}}

    def save(self, p: Principal, tenant: str, brand: str, body: CiProfileIn, *, expected_version: int | None = None) -> dict[str, Any]:
        """The first profile or a new version. ``expected_version``: refused when somebody else changed it in between."""
        self.writer(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('ci-profile:' || :b, 0))"), {"b": brand})
            if body.node_id:
                index = node_index(conn)
                if body.node_id not in index or decorate(index, body.node_id)["effective_status"] != "active" or \
                        body.node_id not in authorized_set(index, authorized_roots(conn, tenant)):
                    raise ClientError(422, "NICHE_NOT_AUTHORIZED", "this subject is not open for the client")
            old = self.profile(conn, lock=True)
            if old is not None and expected_version is not None and old["version"] != expected_version:
                raise ClientError(409, "VERSION_CONFLICT", "somebody changed the profile in the meantime; read it again")
            new, before = body.model_dump(mode="json"), old["settings"].model_dump(mode="json") if old else {}
            changed = sorted(k for k in new if new[k] != before.get(k)) if old else []
            if old is not None and not changed:
                return {"profile": self.view(old), "changed": []}
            v = old["version"] + 1 if old else 1
            conn.execute(text("INSERT INTO ci_profile_versions (tenant_id, brand_id, version, history_from, history_to, part, frequency, config, changed, created_by)"
                              " VALUES (:t, :b, :v, :f, :e, :part, :fr, CAST(:c AS jsonb), :ch, :a)"),
                         {"t": tenant, "b": brand, "v": v, "f": body.history_from, "e": body.history_to, "part": body.part, "fr": body.frequency,
                          "c": json.dumps(new), "ch": changed, "a": p.actor_id})
            due = None if body.frequency == "manual" else self.clock() + R.FREQUENCY[body.frequency]
            if old is None:
                conn.execute(text("INSERT INTO ci_profiles (tenant_id, brand_id, version, next_refresh_at, created_by) VALUES (:t, :b, 1, :n, :a)"),
                             {"t": tenant, "b": brand, "n": due, "a": p.actor_id})
            else:
                conn.execute(text("UPDATE ci_profiles SET version=:v, updated_at=now(), next_refresh_at=CASE WHEN :same THEN next_refresh_at ELSE CAST(:n AS"
                                  " timestamptz) END"), {"v": v, "n": due, "same": old["frequency"] == body.frequency})
            stopped = self._switch(conn, body, p.actor_id)
            self.audit(conn, p, tenant, brand, "profile_saved", brand, {**stopped, "version": v, "changed": changed, "history_from": new["history_from"], "history_to": new["history_to"]})
            pr = self.need_profile(conn)
        return {"profile": self.view(pr), "changed": changed}

    @staticmethod
    def _switch(conn: Connection, s: CiProfileIn, actor: str) -> dict[str, int]:
        """What the new version no longer allows ends its turn now: open work is paused, a source below a domain that is left out is paused. Nothing is deleted."""
        off = [k for k, use in WORK_USE.items() if use not in s.uses]
        jobs = conn.execute(text("UPDATE ci_jobs SET state='paused', reason='switched off in the profile', changed_by=:a, updated_at=now() WHERE kind = ANY(:k) AND state IN ('running',"
                                 " 'budget')"), {"a": actor, "k": off}).rowcount if off else 0
        shut = [r[0] for r in conn.execute(text("SELECT source_id, host FROM ci_sources WHERE state='approved'")) if s.left_out(r[1])] if s.leave_out_domains else []
        if shut:
            conn.execute(text("UPDATE ci_sources SET state='paused' WHERE source_id = ANY(:i)"), {"i": shut})
        return {k: n for k, n in (("work_paused", jobs), ("sources_paused", len(shut))) if n}

    def set_status(self, p: Principal, tenant: str, brand: str, status: str, reason: str) -> dict[str, Any]:
        """Pause: nothing new is read; what is approved stays usable. Archive: the same, and it disappears from the lists of work."""
        self.writer(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            pr = self.need_profile(conn, lock=True)
            if status == pr["status"]:
                return {"profile": self.view(pr)}
            due = None
            if status == "active" and pr["frequency"] != "manual":
                due = self.clock() + R.FREQUENCY[pr["frequency"]]
            conn.execute(text("UPDATE ci_profiles SET status=:s, updated_at=now(), next_refresh_at=:n"), {"s": status, "n": due})
            self.audit(conn, p, tenant, brand, "profile_status", brand, {"from": pr["status"], "to": status, "reason": reason})
            pr = self.need_profile(conn)
        return {"profile": self.view(pr)}


__all__ = ["CiProfileIn", "Profiles", "Research", "SYSTEM", "USES", "WORK_USE", "need_use", "window"]
