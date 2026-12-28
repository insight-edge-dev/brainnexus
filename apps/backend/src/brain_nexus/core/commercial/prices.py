"""What a credit costs, what each kind of piece uses, and the terms of the plans (T34, T37, T38; migration 0065).

A NEXUS credit is this application's own unit, not a provider's token. Every figure is entered by a named platform
administrator; a version never changes, and a new one counts from its start only. What was agreed in a running period stays:
a subscription keeps its version until its next period (``subscriptions``), a reservation and an invoice name theirs.
``credit_basis_micropaisa`` (our own cost basis) and the spread never leave the administrator's page. The spread is not a
profit: overheads, taxes, fees and refunds are not in it.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import PLAN_LIMIT_MAX, ClientError, ClientStore, _json, claim, operator_tenant, require_platform_admin, row
from brain_nexus.core.commercial import second
from brain_nexus.core.commercial.common import ARTICLE, EXTRA, PIPELINES, WORK_UNITS, WORK_UNITS_AND_EXTRA, as_operator, audit_row, now_utc, words

SPREAD_NOTE = "price less our own cost basis of one credit; not a profit: overheads, taxes, fees and refunds are not in it"
MAX_CREDITS = 10**15


class AddOn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    add_on_id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,40}$")
    name: str = Field(min_length=3, max_length=120)
    kind: str = Field(pattern=r"^(credits|max_brands|max_accounts|max_automations|max_concurrent_runs)$")
    amount: int = Field(ge=1, le=MAX_CREDITS, description="microcredits, or how much the limit grows")
    price_paisa: int | None = Field(default=None, ge=0, le=10**12, description="null: not decided yet")


class PlanTerms(BaseModel):
    """What a client gets with a plan. A price of null is not decided: nothing is invoiced for it."""

    model_config = ConfigDict(extra="forbid")

    price_month_paisa: int | None = Field(default=None, ge=0, le=10**12)
    price_year_paisa: int | None = Field(default=None, ge=0, le=10**12)
    credits_month_microcredits: int = Field(ge=0, le=MAX_CREDITS)
    credits_year_microcredits: int = Field(ge=0, le=MAX_CREDITS)
    trial_days: int = Field(default=0, ge=0, le=90)
    trial_microcredits: int = Field(default=0, ge=0, le=MAX_CREDITS)
    grace_days: int = Field(default=0, ge=0, le=60)
    unused_credits: str = Field(default="end", pattern=r"^(end|stay)$", description="what happens to them at the end of a period")
    pipelines: list[str] | None = Field(default=None, description="kinds of content; null: all")
    platforms: list[str] | None = Field(default=None, max_length=20, description="null: all")
    add_ons: list[AddOn] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _known(self) -> "PlanTerms":
        if self.pipelines is not None and (not self.pipelines or set(self.pipelines) - set(PIPELINES | ARTICLE)):
            raise ValueError("pipelines must name at least one known kind of content")
        if self.platforms is not None and (not self.platforms or any(not 1 <= len(x) <= 40 for x in self.platforms)):
            raise ValueError("platforms must name at least one platform")
        if len({a.add_on_id for a in self.add_ons}) != len(self.add_ons):
            raise ValueError("two add-ons have the same id")
        if any(a.kind != "credits" and a.amount > PLAN_LIMIT_MAX[a.kind] for a in self.add_ons):
            raise ValueError("an add-on is larger than the highest limit")
        if self.trial_microcredits and not self.trial_days:
            raise ValueError("trial credits need trial days")
        return self


PRICE_COLS = ("version, status, currency, credit_price_micropaisa, credit_basis_micropaisa, charges, effective_from,"
              " rolls_back_to, person_name, reason, recorded_by, recorded_at")


def in_force(conn: Connection, at: datetime) -> dict[str, Any] | None:
    """The version that counts at ``at``: the latest start, then the highest number. A version starts at the earliest when a second
    person approved it. From any scope."""
    with as_operator(conn):
        r = conn.execute(text(f"SELECT {PRICE_COLS} FROM (SELECT e.*, greatest(e.effective_from, d.decided_at) AS counts_from FROM credit_price_versions e"
                              " LEFT JOIN price_decisions d ON d.tenant_id = e.tenant_id AND d.kind = 'CREDIT_PRICE' AND d.ref = e.version::text"
                              f" WHERE e.tenant_id=:o AND {second.counts('CREDIT_PRICE')}) x WHERE counts_from <= :at"
                              " ORDER BY counts_from DESC, version DESC LIMIT 1"),
                         {"o": operator_tenant(), "at": at}).mappings().first()
    return dict(r) if r else None


def terms_of(conn: Connection, plan_id: str) -> dict[str, Any] | None:
    """The newest terms of a plan that count, with its present limits. From any scope."""
    with as_operator(conn):
        r = conn.execute(text(
            "SELECT t.plan_id, t.version, t.terms, t.status, p.name, p.limits, p.active FROM plan_terms t JOIN subscription_plans p"
            f" USING (plan_id) WHERE t.plan_id=:p AND {second.counts('PLAN_TERMS', 't')} ORDER BY t.version DESC LIMIT 1"), {"p": plan_id}).mappings().first()
    return dict(r) if r else None


class Prices:
    def __init__(self, db: Any, settings: Any):
        self.db, self.settings = db, settings

    def _view(self, r: dict[str, Any], current: int | None, second_person: dict[str, Any]) -> dict[str, Any]:
        out = {**row(r), "second": second_person}
        basis = r["credit_basis_micropaisa"]
        out["spread_micropaisa"] = None if basis is None else r["credit_price_micropaisa"] - basis
        out["in_force"] = r["version"] == current
        return out

    def price_versions(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            now = in_force(conn, now_utc())
            by = second.states(conn, "CREDIT_PRICE", p)
            items = [self._view(dict(r), now and now["version"], by[str(r["version"])]) for r in conn.execute(text(
                f"SELECT {PRICE_COLS} FROM credit_price_versions WHERE tenant_id=:o ORDER BY version DESC LIMIT 200"),
                {"o": operator_tenant()}).mappings()]
        return {"items": items, "in_force": now["version"] if now else None, "pipelines": PIPELINES, "work": WORK_UNITS,
                "extra_key": EXTRA, "spread_note": SPREAD_NOTE}

    def add_price(self, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
        """``rolls_back_to``: take the figures of an older version again, as a new version."""
        require_platform_admin(p)
        name, why = words(body["person_name"], "name", 3, 120), words(body["reason"], "reason")
        ClientStore(self.db, self.settings).ensure_operator()
        op = operator_tenant()
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('bn-credit-price'))"))
            last = conn.execute(text("SELECT coalesce(max(version), 0) FROM credit_price_versions WHERE tenant_id=:o"), {"o": op}).scalar_one()
            if body["expected_version"] != last:
                raise ClientError(409, "VERSION_CONFLICT", "somebody entered a newer price; read it first", {"version": last})
            back = body.get("rolls_back_to")
            if back is not None:
                old = conn.execute(text(f"SELECT {PRICE_COLS} FROM credit_price_versions WHERE tenant_id=:o AND version=:v"),
                                   {"o": op, "v": back}).mappings().first()
                if old is None:
                    raise ClientError(404, "NOT_FOUND", "there is no such version")
                figures = {k: old[k] for k in ("status", "credit_price_micropaisa", "credit_basis_micropaisa", "charges")}
            else:
                figures = {k: body.get(k) for k in ("status", "credit_price_micropaisa", "credit_basis_micropaisa", "charges")}
                named = set(figures["charges"] or {})  # work outside a piece may be left out: then it cannot be ordered
                if not figures["credit_price_micropaisa"] or not set(PIPELINES) <= named or named - set(PIPELINES) - set(WORK_UNITS_AND_EXTRA):
                    raise ClientError(422, "VALIDATION_FAILED", "a price and the credits of every kind of piece are needed")
                if any(type(v) is not int or not 1 <= v <= MAX_CREDITS for v in figures["charges"].values()):
                    raise ClientError(422, "VALIDATION_FAILED", "a piece must use more than zero credits")
                if figures["charges"].get(EXTRA, 1) > 100:
                    raise ClientError(422, "VALIDATION_FAILED", "extra work for a piece may use at most 100 percent of its credits")
            start = body.get("effective_from")
            if start is not None and start < now_utc():
                raise ClientError(422, "NOT_BACKWARDS", "a price never counts for the past; choose a later start or none")
            conn.execute(text(
                "INSERT INTO credit_price_versions (tenant_id, version, status, currency, credit_price_micropaisa,"
                " credit_basis_micropaisa, charges, effective_from, rolls_back_to, person_name, reason, recorded_by)"
                " VALUES (:o, :v, :st, 'INR', :pr, :ba, CAST(:c AS jsonb), greatest(coalesce(:e, now()), now()), :rb, :n, :w, :a)"),
                {"o": op, "v": last + 1, "st": figures["status"], "pr": figures["credit_price_micropaisa"],
                 "ba": figures["credit_basis_micropaisa"], "c": _json(figures["charges"]), "e": start, "rb": back, "n": name,
                 "w": why, "a": p.actor_id})
            audit_row(conn, self.settings, op, p.actor_id, "commercial.price_added", f"price:v{last + 1}",
                      {"version": last + 1, "rolls_back_to": back, "person": name, "reason": why, "status": figures["status"],
                       "starts": start.isoformat() if start else "now"})
            second.ask(conn, "CREDIT_PRICE", str(last + 1), name)
        return self.price_versions(p)

    # ---- plan terms --------------------------------------------------------------------------------------------
    def plans(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            plans = [row(r) for r in conn.execute(text(
                "SELECT plan_id, name, limits, active, version FROM subscription_plans ORDER BY plan_id")).mappings()]
            history: dict[str, list[dict[str, Any]]] = {}
            by = second.states(conn, "PLAN_TERMS", p)
            for r in conn.execute(text("SELECT plan_id, version, terms, status, person_name, reason, recorded_by, recorded_at"
                                       " FROM plan_terms ORDER BY version DESC")).mappings():
                history.setdefault(r["plan_id"], []).append({**row(r), "second": by[f"{r['plan_id']}:{r['version']}"]})
        return {"items": [{**x, "terms": next((h for h in history.get(x["plan_id"], []) if h["second"]["state"] in ("not_needed", "approved")), None),
                           "history": history.get(x["plan_id"]) or []} for x in plans], "pipelines": PIPELINES | ARTICLE}

    def set_terms(self, p: Principal, plan_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Terms for new subscriptions and for the next period of running ones that change to this plan."""
        require_platform_admin(p)
        name, why = words(body["person_name"], "name", 3, 120), words(body["reason"], "reason")
        ClientStore(self.db, self.settings).ensure_operator()
        op = operator_tenant()
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            if conn.execute(text("SELECT 1 FROM subscription_plans WHERE plan_id=:p FOR UPDATE"), {"p": plan_id}).first() is None:
                raise ClientError(404, "NOT_FOUND", "plan not found")
            last = conn.execute(text("SELECT coalesce(max(version), 0) FROM plan_terms WHERE plan_id=:p"), {"p": plan_id}).scalar_one()
            if body["expected_version"] != last:
                raise ClientError(409, "VERSION_CONFLICT", "somebody changed these terms; read them first", {"version": last})
            conn.execute(text("INSERT INTO plan_terms (tenant_id, plan_id, version, terms, status, person_name, reason, recorded_by)"
                              " VALUES (:o, :p, :v, CAST(:t AS jsonb), :s, :n, :w, :a)"),
                         {"o": op, "p": plan_id, "v": last + 1, "t": _json(body["terms"]), "s": body["status"], "n": name, "w": why,
                          "a": p.actor_id})
            audit_row(conn, self.settings, op, p.actor_id, "commercial.plan_terms_changed", f"plan:{plan_id}",
                      {"plan_id": plan_id, "version": last + 1, "person": name, "reason": why, "status": body["status"]})
            second.ask(conn, "PLAN_TERMS", f"{plan_id}:{last + 1}", name)
        return self.plans(p)


__all__ = ["AddOn", "PlanTerms", "Prices", "SPREAD_NOTE", "in_force", "terms_of"]
