"""Multi-client management (Mission 37 lane B/C; migration 0023_multi_client; sandbox, pre-T00; PROPOSED beyond RC4).

Deterministic code owns every decision here (never an agent): who may create or change a client, lifecycle
transitions, entitlement limits, and whether a client may execute anything.

Authority model
* **Platform administrator** (``platform_admin``): a human, internal principal whose membership is tenant-wide in the
  configured *platform operator* tenant (``BN_PLATFORM_OPERATOR_TENANT``, default ``platform-operator``). On an OIDC
  session the role needs MFA on every request (``core.oidc.DEFAULT_PRIVILEGED_ROLES``). It can create clients, change
  their lifecycle, plans and limits, and read cross-client *aggregates*. It never gets a database bypass: listing
  organizations uses the SELECT-only ``tenants_platform_read`` policy, and every per-client number is read in that
  client's own RLS scope. Every platform action is written to the operator's audit chain **and** the client's chain
  in the same transaction.
* **Client administrator** (``tenant_admin`` on a tenant-wide membership): manages its own brands and settings only.
* Everything else is read-only inside the principal's own tenant/brand scope.

Execution guard: ``require_executable`` refuses new automation/content execution for a client that is not ``active``
(``CLIENT_SUSPENDED`` / ``CLIENT_ARCHIVED`` / ``CLIENT_ONBOARDING``; onboarding clients may run *synthetic tests*).
Suspension never deletes anything: queued automation runs are cancelled with ``CLIENT_SUSPENDED`` and in-flight runs are
reported for reconciliation (they finish or fail under their own contracts).
"""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core import audit, brand_words, language_guides, limit_refusals
from brain_nexus.core.authz import WHOLE_BRAND, Principal, is_client, property_in_scope
from brain_nexus.core.contracts import EventStatus, format_utc
from brain_nexus.infra.db import Database

PLATFORM_ADMIN_ROLE = "platform_admin"
# Mission 43: a missing scope selection has its own codes (it used to share VALIDATION_FAILED with every rejected body)
CLIENT_REQUIRED = "CLIENT_REQUIRED"  # a platform administrator did not name the client
BRAND_REQUIRED = "BRAND_REQUIRED"    # a principal of several brands did not name the brand
CLIENT_ADMIN_ROLE = "tenant_admin"
STATUSES = ("onboarding", "active", "suspended", "archived")
TRANSITIONS: dict[str, frozenset[str]] = {
    "onboarding": frozenset({"active", "suspended", "archived"}),
    "active": frozenset({"suspended"}),
    "suspended": frozenset({"active", "archived"}),
    "archived": frozenset(),
}
BRAND_STATUSES = ("active", "paused", "archived")
# What a plan can set, with the highest value the client's row accepts (CHECK constraints of 0023)
PLAN_LIMIT_MAX = {"max_brands": 1000, "max_accounts": 10000, "max_automations": 10000, "max_concurrent_runs": 100}
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")
SETTINGS_KEYS = frozenset({"default_language", "default_timezone", "industry", "regulated", "approval_policy",
                           "brand_voice", "content_pillars", "notification_channels", "knowledge_base_enabled",
                           "team_roster_required"})  # Mission 38 lane E: roster enforcement (core.team.overlay)
APPROVAL_POLICIES = ("single_independent", "dual_independent")
# Mission 38 lane E: per-brand policies (validated; "" clears a key). Mission 39 lane H: approval_policy is enforced by
# core.approval_decision (dual_independent = two distinct humans; docs/sandbox/ONBOARDING_AND_APPROVALS.md).
# Mission 45: the brand's own colours, by the role they have in a layout (core.brand_basics.look)
LOOK_KEYS = {f"color_{r}": r for r in ("primary", "secondary", "accent", "text", "background")}
HEX_COLOUR = re.compile(r"^#[0-9A-Fa-f]{6}$")
BRAND_SETTINGS_KEYS = frozenset({"approval_policy", "language", "tone", "timezone", "audience", "brand_voice",
                                 "content_pillars",
                                 "words",  # Mission 45: the brand's word list (core.brand_words)
                                 "language_guides",  # Mission 45: per language and region (core.language_guides)
                                 "monthly_budget_microcredits",  # Mission 40 PB: brand budget (run guard)
                                 *LOOK_KEYS})
MAX_BRAND_BUDGET = 10**15
LANGUAGE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$")
_TEXT_LIMITS = {"tone": 200, "audience": 1000, "brand_voice": 500}


class ClientError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def operator_tenant() -> str:
    return os.environ.get("BN_PLATFORM_OPERATOR_TENANT", "platform-operator")


def is_platform_admin(p: Principal) -> bool:
    return (PLATFORM_ADMIN_ROLE in p.roles and p.human and not is_client(p)
            and p.scope.tenant_id == operator_tenant() and p.scope.brand_id is None)


def is_client_person(p: Principal) -> bool:
    """Mission 45: somebody signed in for a client organization (a browser session outside the operator tenant). Which
    AI services the platform uses, and what they cost it, is not for them. Development tokens are not people."""
    return p.session_id is not None and p.scope.tenant_id != operator_tenant()


def sees_supplier_costs(p: Principal) -> bool:
    """What the suppliers cost is for the platform. Nobody signed in for a client sees it, also not its administrator. A platform
    administrator who looks at one client (``client_read.narrow``) keeps seeing it."""
    return is_platform_admin(p) or p.roles == frozenset({"platform_client_reader"}) or (bool(p.roles & ClientStore.INTERNAL_COST_ROLES) and not is_client(p) and not is_client_person(p))


def require_platform_admin(p: Principal) -> None:
    if PLATFORM_ADMIN_ROLE not in p.roles:
        raise ClientError(403, "PLATFORM_ADMIN_REQUIRED", "only a platform administrator can do this")
    if is_client(p) or not p.human:
        raise ClientError(403, "FORBIDDEN", "only a human internal principal may administer the platform")
    if p.scope.tenant_id != operator_tenant() or p.scope.brand_id is not None:
        raise ClientError(403, "PLATFORM_SCOPE_REQUIRED",
                          "platform administration needs a tenant-wide membership in the platform operator tenant")


def require_client_admin(p: Principal, tenant_id: str) -> None:
    if is_platform_admin(p):
        return
    if p.scope.tenant_id != tenant_id:
        raise ClientError(403, "SCOPE_DENIED", "client is outside the authenticated scope")
    if CLIENT_ADMIN_ROLE not in p.roles or is_client(p) or not p.human:
        raise ClientError(403, "CLIENT_ADMIN_REQUIRED", "a human 'tenant_admin' is required")
    if p.scope.brand_id is not None:
        raise ClientError(403, "ADMIN_SCOPE_REQUIRED", "client administration needs a tenant-wide membership")


def require_whole_brand(p: Principal) -> None:
    """Mission 46: what stops, starts, continues or sets something for a whole brand is for people of the whole brand or the platform.
    Somebody limited to one property is refused; the refusal is in the audit chain (``access_refusals.Refusals.whole_brand``)."""
    if not property_in_scope(p, None):
        raise ClientError(403, "SCOPE_DENIED", WHOLE_BRAND)


def target_tenant(p: Principal, tenant_id: str | None) -> str:
    """The client a request addresses: a platform admin must name it; anyone else is pinned to its own tenant."""
    if is_platform_admin(p):
        if not tenant_id:
            raise ClientError(422, CLIENT_REQUIRED, "tenant_id is required for a platform administrator")
        return tenant_id
    if tenant_id not in (None, p.scope.tenant_id):
        raise ClientError(403, "SCOPE_DENIED", "client is outside the authenticated scope")
    return p.scope.tenant_id


def _iso(v: Any) -> Any:
    if isinstance(v, datetime):
        return format_utc(v)
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, uuid.UUID):
        return str(v)
    return v


def row(r: Any) -> dict[str, Any]:
    return {k: (list(v) if isinstance(v, (list, tuple)) else _iso(v)) for k, v in dict(r).items()}


def claim(conn: Connection, tenant_id: str, brand_id: str | None = None, *, platform: bool = False) -> None:
    """Switch this transaction's RLS claim (``SET LOCAL`` semantics; dies with the transaction)."""
    conn.execute(text("SELECT set_config('app.tenant_id', :t, true), set_config('app.brand_id', :b, true),"
                      " set_config('app.platform_admin', :p, true)"),
                 {"t": tenant_id, "b": brand_id or "", "p": "on" if platform else ""})


def _check_settings(settings: dict[str, Any]) -> dict[str, Any]:
    unknown = set(settings) - SETTINGS_KEYS
    if unknown:
        raise ClientError(422, "VALIDATION_FAILED", "unknown client settings", {"unknown": sorted(unknown)})
    pol = settings.get("approval_policy")
    if pol is not None and pol not in APPROVAL_POLICIES:
        raise ClientError(422, "VALIDATION_FAILED", "approval_policy must be one of " + ", ".join(APPROVAL_POLICIES))
    tz = settings.get("default_timezone")
    if tz is not None:
        from zoneinfo import ZoneInfo

        try:
            ZoneInfo(str(tz))
        except Exception:  # noqa: BLE001 - any unknown zone is a validation failure
            raise ClientError(422, "VALIDATION_FAILED", "default_timezone is not an IANA time zone") from None
    rr = settings.get("team_roster_required")
    if rr is not None and not isinstance(rr, bool):
        raise ClientError(422, "VALIDATION_FAILED", "team_roster_required must be a boolean")
    return settings


# Mission 38: the only tenant fields a platform administrator's client listing exposes (no settings, no content).
PLATFORM_LIST_FIELDS = ("tenant_id", "name", "display_name", "status", "status_reason", "plan_id", "version",
                        "created_at", "updated_at")
# Fields of the shared plan catalogue any authenticated principal may read (no prices exist; no audit fields).
PLAN_CATALOGUE_FIELDS = ("plan_id", "name", "description", "entitlements", "limits", "price_status")


def _is_tz(tz: Any) -> bool:
    from zoneinfo import ZoneInfo

    try:
        ZoneInfo(str(tz))
        return True
    except Exception:  # noqa: BLE001 - any unknown zone is a validation failure
        return False


def check_brand_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Validate per-brand policies. Returns the changes; a value of ``None`` means "clear this key"."""
    unknown = set(settings) - BRAND_SETTINGS_KEYS
    if unknown:
        raise ClientError(422, "VALIDATION_FAILED", "unknown brand settings",
                          {"unknown": sorted(unknown), "allowed": sorted(BRAND_SETTINGS_KEYS)})
    out: dict[str, Any] = {}
    for k, v in settings.items():
        if v is None or v == "":
            out[k] = None
            continue
        if k == "content_pillars":
            if not (isinstance(v, list) and len(v) <= 20 and all(isinstance(x, str) and 1 <= len(x) <= 80
                                                                   for x in v)):
                raise ClientError(422, "VALIDATION_FAILED", "content_pillars must be up to 20 short strings")
        elif k in ("words", "language_guides"):
            try:
                v = (brand_words if k == "words" else language_guides).clean(v) or None
            except ValueError as e:
                raise ClientError(422, "VALIDATION_FAILED", str(e)) from None
        elif k == "monthly_budget_microcredits":  # Mission 40 PB: whole microcredits (a digit string is accepted)
            if isinstance(v, str) and v.strip().isdigit():
                v = int(v.strip())
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= MAX_BRAND_BUDGET:
                raise ClientError(422, "VALIDATION_FAILED", "monthly_budget_microcredits must be a whole number"
                                  f" from 0 to {MAX_BRAND_BUDGET}")
        elif not isinstance(v, str):
            raise ClientError(422, "VALIDATION_FAILED", f"{k} must be a string")
        elif k == "approval_policy" and v not in APPROVAL_POLICIES:
            raise ClientError(422, "VALIDATION_FAILED", "approval_policy must be one of " + ", ".join(APPROVAL_POLICIES))
        elif k == "language" and not LANGUAGE.match(v):
            raise ClientError(422, "VALIDATION_FAILED", "language must be a language tag such as 'en' or 'hi-IN'")
        elif k == "timezone" and not _is_tz(v):
            raise ClientError(422, "VALIDATION_FAILED", "timezone is not an IANA time zone")
        elif k in LOOK_KEYS:
            if not HEX_COLOUR.match(v):
                raise ClientError(422, "VALIDATION_FAILED", f"{k} must be a colour such as #1A2B3C")
            v = v.upper()
        elif k in _TEXT_LIMITS and len(v) > _TEXT_LIMITS[k]:
            raise ClientError(422, "VALIDATION_FAILED", f"{k} is longer than {_TEXT_LIMITS[k]} characters")
        out[k] = v
    return out


def _merge_brand_settings(cur: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    merged = {**cur, **changes}
    return {k: v for k, v in merged.items() if v is not None}


@dataclass
class ClientStore:
    db: Database
    settings: Settings

    # ---- audit -----------------------------------------------------------------------------------------------
    def _audit(self, conn: Connection, tenant: str, actor: str, event_type: str, ref: str, detail: dict[str, Any],
               *, brand: str | None = None, ok: bool = True) -> None:
        env = audit.audit_envelope(
            tenant_id=tenant, brand_id=brand, property_id=None, actor_id=actor, event_type=event_type, task_id=ref,
            correlation_id=ref, idempotency_key=f"{ref}:{event_type}:{uuid.uuid4()}", payload_ref=f"client:{ref}",
            status=EventStatus.accepted if ok else EventStatus.rejected)
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    def _audit_both(self, conn: Connection, p: Principal, tenant: str, event_type: str, detail: dict[str, Any],
                    *, brand: str | None = None) -> None:
        """Client chain always; operator chain too when a platform admin acted (same transaction)."""
        claim(conn, tenant, brand)
        self._audit(conn, tenant, p.actor_id, event_type, tenant, detail, brand=brand)
        if is_platform_admin(p) and tenant != operator_tenant():
            claim(conn, operator_tenant())
            self._audit(conn, operator_tenant(), p.actor_id, event_type, tenant, {**detail, "client": tenant})
            claim(conn, tenant, brand)

    def ensure_operator(self) -> None:
        with self.db.scoped(operator_tenant()) as conn:
            self.ensure_operator_in(conn)

    @staticmethod
    def ensure_operator_in(conn: Connection) -> None:
        conn.execute(text("INSERT INTO tenants (tenant_id, name, status, display_name, settings)"
                          " VALUES (:t, 'Platform operator', 'active', 'Platform operator',"
                          " '{\"kind\": \"platform_operator\"}'::jsonb) ON CONFLICT (tenant_id) DO NOTHING"),
                     {"t": operator_tenant()})

    # ---- reads -----------------------------------------------------------------------------------------------
    def _tenant(self, conn: Connection, tenant_id: str) -> dict[str, Any]:
        r = conn.execute(text("SELECT tenant_id, name, display_name, status, status_reason, plan_id, settings,"
                              " paid_execution_enabled, publishing_enabled, version, created_by, created_at,"
                              " updated_at FROM tenants WHERE tenant_id=:t"), {"t": tenant_id}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "client not found")
        return row(r)

    def get(self, p: Principal, tenant_id: str) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        if is_platform_admin(p) and tid != operator_tenant():
            self._audit_platform_read(p, "platform.client.viewed", {"client": tid})
        with self.db.scoped(tid) as conn:
            out = self._tenant(conn, tid)
            ent = conn.execute(text("SELECT * FROM client_entitlements WHERE tenant_id=:t"),
                               {"t": tid}).mappings().first()
            out["entitlements"] = row(ent) if ent else None
            out["brands"] = [row(b) for b in conn.execute(text(
                "SELECT brand_id, name, status, settings, version, created_at FROM brands WHERE tenant_id=:t"
                " ORDER BY brand_id"), {"t": tid}).mappings()]
            if p.scope.brand_id is not None:
                out["brands"] = [b for b in out["brands"] if b["brand_id"] == p.scope.brand_id]
            return out

    def tenant_ids(self) -> list[str]:
        """Internal: ids of all client organizations (Mission 38: only via the 0029 directory function)."""
        with self.db.scoped(operator_tenant()) as conn:
            return self.tenant_ids_in(conn)

    @staticmethod
    def tenant_ids_in(conn: Connection) -> list[str]:
        claim(conn, operator_tenant(), platform=True)
        return [r[0] for r in conn.execute(text("SELECT * FROM platform_client_ids(:op)"), {"op": operator_tenant()})]

    def _audit_platform_read(self, p: Principal, event_type: str, detail: dict[str, Any]) -> None:
        """Mission 38: every platform-administrator read of client data is recorded in the operator chain."""
        with self.db.scoped(operator_tenant()) as conn:
            self._audit(conn, operator_tenant(), p.actor_id, event_type, operator_tenant(), detail)

    def list_clients(self, p: Principal, *, status: str | None = None, q: str | None = None, limit: int = 50,
                     offset: int = 0) -> dict[str, Any]:
        require_platform_admin(p)
        if status is not None and status not in STATUSES:
            raise ClientError(422, "VALIDATION_FAILED", "unknown status")
        limit = max(1, min(limit, 200))
        # Mission 38: the 0029 directory function returns only the administration fields (PLATFORM_LIST_FIELDS);
        # the app role can no longer read other clients' tenant rows directly.
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            got = [dict(r) for r in conn.execute(text(
                "SELECT * FROM platform_client_directory(:op, :q, :s, :lim, :off)"),
                {"op": operator_tenant(), "q": q[:100] if q else None, "s": status, "lim": limit,
                 "off": max(0, offset)}).mappings()]
            total = got[0]["total"] if got else conn.execute(text(
                "SELECT count(*) FROM platform_client_directory(:op, :q, :s, 1, 0)"),
                {"op": operator_tenant(), "q": q[:100] if q else None, "s": status}).scalar_one()
        rows = [row({k: r[k] for k in PLATFORM_LIST_FIELDS}) for r in got]
        for r in rows:  # per-client counts in the client's own RLS scope
            r["counts"] = self._counts(r["tenant_id"])
        self._audit_platform_read(p, "platform.clients.listed", {"q": q[:100] if q else None, "status": status,
                                                                  "limit": limit, "offset": max(0, offset),
                                                                  "returned": len(rows)})
        return {"items": rows, "total": total, "limit": limit, "offset": max(0, offset)}

    def _counts(self, tenant_id: str) -> dict[str, Any]:
        from brain_nexus.core.properties import CONNECTED  # a real connection counts too, not only one of the stand-in

        with self.db.scoped(tenant_id) as conn:
            one = lambda sql: conn.execute(text(sql), {"t": tenant_id}).scalar_one()  # noqa: E731
            return {
                "brands": one("SELECT count(*) FROM brands WHERE tenant_id=:t AND status <> 'archived'"),
                "accounts": one("SELECT count(*) FROM social_accounts WHERE tenant_id=:t AND status <> 'archived'"),
                "connected_accounts": one(f"SELECT count(*) FROM social_accounts a WHERE a.tenant_id=:t AND {CONNECTED}"),
                "automations": one("SELECT count(*) FROM automations WHERE tenant_id=:t AND status <> 'archived'"),
                "running_runs": one("SELECT count(*) FROM automation_runs WHERE tenant_id=:t"
                                    " AND status IN ('queued','running')"),
                "failed_runs": one("SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND status='failed'"),
                "pending_approvals": one("SELECT count(*) FROM approvals WHERE tenant_id=:t AND decision='PENDING'"),
                "members": one("SELECT count(*) FROM tenant_memberships WHERE tenant_id=:t AND active"),
            }

    # ---- create / onboarding ---------------------------------------------------------------------------------
    def create(self, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        tid = body["tenant_id"]
        if not SLUG.match(tid) or tid == operator_tenant():
            raise ClientError(422, "VALIDATION_FAILED", "tenant_id must be a lowercase slug (2-63 chars)")
        settings = _check_settings(dict(body.get("settings") or {}))
        brands = body.get("brands") or []
        plan_id = body.get("plan_id")
        self.ensure_operator()
        with self.db.scoped(tid) as conn:
            plan = None
            if plan_id is not None:
                plan = conn.execute(text("SELECT plan_id, limits, active FROM subscription_plans WHERE plan_id=:p"),
                                    {"p": plan_id}).mappings().first()
                if plan is None or not plan["active"]:
                    raise ClientError(422, "PLAN_UNAVAILABLE", "plan not found or inactive")
            limits = dict(plan["limits"]) if plan else {}
            lim = {k: int(body.get(k, limits.get(k, d))) for k, d in
                   (("max_brands", 3), ("max_accounts", 20), ("max_automations", 20), ("max_concurrent_runs", 2))}
            if len(brands) > lim["max_brands"]:
                raise ClientError(422, "LIMIT_EXCEEDED", "more brands than the client's brand limit")
            try:
                conn.execute(text(
                    "INSERT INTO tenants (tenant_id, name, display_name, status, plan_id, settings, created_by)"
                    " VALUES (:t, :n, :n, 'onboarding', :p, CAST(:s AS jsonb), :a)"),
                    {"t": tid, "n": body["display_name"], "p": plan_id, "s": _json(settings), "a": p.actor_id})
            except IntegrityError:
                raise ClientError(409, "CLIENT_EXISTS", "a client with this tenant_id already exists") from None
            conn.execute(text(
                "INSERT INTO client_entitlements (tenant_id, plan_id, credit_allocation_microcredits,"
                " spend_limit_microcredits, max_brands, max_accounts, max_automations, max_concurrent_runs, updated_by)"
                " VALUES (:t, :p, :c, :s, :mb, :ma, :mau, :mc, :a)"),
                {"t": tid, "p": plan_id, "c": int(body.get("credit_allocation_microcredits", 0)),
                 "s": int(body.get("spend_limit_microcredits", 0)), "mb": lim["max_brands"],
                 "ma": lim["max_accounts"], "mau": lim["max_automations"], "mc": lim["max_concurrent_runs"],
                 "a": p.actor_id})
            for b in brands:
                self._insert_brand(conn, tid, b, p.actor_id)
            self._event(conn, tid, None, "onboarding", body.get("reason") or "client created", p.actor_id)
            self._audit_both(conn, p, tid, "client.created",
                             {"plan_id": plan_id, "brands": [b["brand_id"] for b in brands], "limits": lim})
        return self.get(p, tid)

    def _insert_brand(self, conn: Connection, tid: str, b: dict[str, Any], actor: str) -> None:
        bid = b["brand_id"]
        if not SLUG.match(bid):
            raise ClientError(422, "VALIDATION_FAILED", "brand_id must be a lowercase slug (2-63 chars)")
        settings = _merge_brand_settings({}, check_brand_settings(dict(b.get("settings") or {})))
        try:
            with conn.begin_nested():
                conn.execute(text("INSERT INTO brands (brand_id, tenant_id, name, settings) VALUES (:b, :t, :n,"
                                  " CAST(:s AS jsonb))"),
                             {"b": bid, "t": tid, "n": b["name"], "s": _json(settings)})
        except IntegrityError:
            raise ClientError(409, "BRAND_EXISTS", f"brand {bid!r} already exists") from None
        from brain_nexus.core import access_grants, properties  # Mission 45: both use this module

        properties.insert(conn, tid, bid, {"name": b["name"], "regulated": b.get("regulated")}, actor, property_id=f"{bid}-main")
        access_grants.include_new_brand(conn, tid, bid, actor)

    def _event(self, conn: Connection, tid: str, frm: str | None, to: str, reason: str, actor: str,
               detail: dict[str, Any] | None = None) -> None:
        conn.execute(text("INSERT INTO tenant_lifecycle_events (event_id, tenant_id, from_status, to_status, reason,"
                          " actor_id, detail) VALUES (:e, :t, :f, :to, :r, :a, CAST(:d AS jsonb))"),
                     {"e": uuid.uuid4(), "t": tid, "f": frm, "to": to, "r": reason[:500], "a": actor,
                      "d": _json(detail or {})})

    # ---- edit ------------------------------------------------------------------------------------------------
    def update(self, p: Principal, tenant_id: str, body: dict[str, Any]) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        if "plan_id" in body and not is_platform_admin(p):
            raise ClientError(403, "PLATFORM_ADMIN_REQUIRED", "only a platform administrator changes the plan")
        if tid == operator_tenant() and (body.get("settings") or {}).get("team_roster_required"):
            raise ClientError(409, "PLATFORM_ADMIN_NOT_IN_TEAM", "the platform organization cannot require a team list: it"
                              " would lock out its administrators")  # Mission 45
        with self.db.scoped(tid) as conn:
            cur = self._tenant(conn, tid)
            if cur["status"] == "archived":
                raise ClientError(409, "CLIENT_ARCHIVED", "an archived client cannot be edited")
            if cur["version"] != body["expected_version"]:
                raise ClientError(409, "VERSION_CONFLICT", "client changed since it was read",
                                  {"version": cur["version"]})
            if body.get("plan_id", cur["plan_id"]) != cur["plan_id"]:  # Mission 45: its limits would silently stay
                raise ClientError(409, "PLAN_CHANGE_NEEDS_CONFIRMATION", "a new plan changes the limits: read them first and"
                                  " confirm them (POST /platform/clients/{tenant_id}/plan)")
            settings = cur["settings"]
            if body.get("settings") is not None:
                settings = {**settings, **_check_settings(dict(body["settings"]))}
            conn.execute(text("UPDATE tenants SET display_name=:n, settings=CAST(:s AS jsonb),"
                              " version=version+1, updated_at=now() WHERE tenant_id=:t"),
                         {"n": body.get("display_name") or cur["display_name"], "s": _json(settings), "t": tid})
            self._audit_both(conn, p, tid, "client.updated", {"fields": sorted(k for k in body
                                                                              if k != "expected_version")})
        return self.get(p, tid)

    def set_limits(self, p: Principal, tenant_id: str, body: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        fields = ("credit_allocation_microcredits", "spend_limit_microcredits", "max_brands", "max_accounts",
                  "max_automations", "max_concurrent_runs")
        with self.db.scoped(tenant_id) as conn:
            self._tenant(conn, tenant_id)
            cur = conn.execute(text("SELECT * FROM client_entitlements WHERE tenant_id=:t FOR UPDATE"),
                               {"t": tenant_id}).mappings().first()
            if cur is None:
                raise ClientError(404, "NOT_FOUND", "client has no entitlements row")
            if cur["version"] != body["expected_version"]:
                raise ClientError(409, "VERSION_CONFLICT", "limits changed since they were read",
                                  {"version": cur["version"]})
            new = {f: int(body[f]) if body.get(f) is not None else cur[f] for f in fields}
            conn.execute(text(
                "UPDATE client_entitlements SET credit_allocation_microcredits=:credit_allocation_microcredits,"
                " spend_limit_microcredits=:spend_limit_microcredits, max_brands=:max_brands,"
                " max_accounts=:max_accounts, max_automations=:max_automations,"
                " max_concurrent_runs=:max_concurrent_runs, overrides=CAST(:o AS jsonb), version=version+1,"
                " updated_by=:a, updated_at=now() WHERE tenant_id=:t"),
                {**new, "o": _json(body.get("overrides") or cur["overrides"]), "a": p.actor_id, "t": tenant_id})
            self._audit_both(conn, p, tenant_id, "client.limits_changed",
                             {"before": {f: cur[f] for f in fields}, "after": new})
        return self.get(p, tenant_id)

    # ---- plan change (Mission 45) ------------------------------------------------------------------------------
    def _plan_change(self, conn: Connection, tid: str, plan_id: str | None) -> tuple[dict[str, Any], dict[str, Any]]:
        """What the change would do, read in this transaction. A plan sets only the limits it names; everything else, and
        all of it when the client gets no plan, stays as it is."""
        cur = self._tenant(conn, tid)
        if cur["status"] == "archived":
            raise ClientError(409, "CLIENT_ARCHIVED", "an archived client cannot be edited")
        ent = conn.execute(text("SELECT * FROM client_entitlements WHERE tenant_id=:t FOR UPDATE"),
                           {"t": tid}).mappings().first()
        if ent is None:
            raise ClientError(404, "NOT_FOUND", "client has no entitlements row")
        plan = None
        if plan_id is not None:
            plan = conn.execute(text("SELECT plan_id, name, limits, active, version FROM subscription_plans WHERE plan_id=:p"),
                                {"p": plan_id}).mappings().first()
            if plan is None or not plan["active"]:
                raise ClientError(422, "PLAN_UNAVAILABLE", "plan not found or inactive")
        if plan and any(not 0 <= int(v) <= PLAN_LIMIT_MAX.get(k, 0) for k, v in plan["limits"].items()):
            raise ClientError(422, "PLAN_UNAVAILABLE", "a limit of this plan is out of range; correct the plan first")
        used = {"max_brands": "brands", "max_accounts": "social_accounts", "max_automations": "automations"}
        limits = []
        for f in PLAN_LIMIT_MAX:
            now = conn.execute(text(f"SELECT count(*) FROM {used[f]} WHERE tenant_id=:t AND status <> 'archived'"),
                               {"t": tid}).scalar_one() if f in used else None
            new = int(plan["limits"].get(f, ent[f])) if plan else ent[f]
            limits.append({"limit": f, "old": ent[f], "new": new, "in_use": now, "too_low": now is not None and now > new})
        return ({"tenant_id": tid, "old_plan_id": cur["plan_id"], "new_plan_id": plan_id,
                 "new_plan_name": plan["name"] if plan else None, "client_version": cur["version"],
                 "limits_version": ent["version"], "limits": limits,
                 "changes": sum(x["old"] != x["new"] for x in limits)}, dict(ent))

    def plan_preview(self, p: Principal, tenant_id: str, plan_id: str | None) -> dict[str, Any]:
        """The old and the new limits, side by side. Changes nothing."""
        require_platform_admin(p)
        with self.db.scoped(tenant_id) as conn:
            return self._plan_change(conn, tenant_id, plan_id)[0]

    def change_plan(self, p: Principal, tenant_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """The plan and its limits together, only as they were shown: ``confirmed_limits`` are the new values the person
        read. A plan, a client or limits that changed in between are refused. What a client already has stays, also above
        a lower limit; only new ones are refused then."""
        require_platform_admin(p)
        with self.db.scoped(tenant_id) as conn:
            ch, ent = self._plan_change(conn, tenant_id, body["plan_id"])
            if conn.execute(text("SELECT 1 FROM client_subscriptions WHERE tenant_id=:t AND state <> 'expired'"), {"t": tenant_id}).first():
                raise ClientError(409, "SUBSCRIPTION_DECIDES_PLAN", "this client has a subscription; change the plan there, so that the"
                                  " price, the credits and the limits stay together")
            if (ch["client_version"], ch["limits_version"]) != (body["expected_client_version"], body["expected_limits_version"]):
                raise ClientError(409, "VERSION_CONFLICT", "the client or its limits changed since they were read",
                                  {"client_version": ch["client_version"], "limits_version": ch["limits_version"]})
            new = {x["limit"]: x["new"] for x in ch["limits"]}
            if body["confirmed_limits"] != new:
                raise ClientError(409, "PLAN_LIMITS_CHANGED", "the limits of the plan are not the ones that were confirmed;"
                                  " read them again", {"limits": new})
            if ch["old_plan_id"] == ch["new_plan_id"] and not ch["changes"]:
                raise ClientError(409, "NOTHING_TO_CHANGE", "the client has this plan and its limits already")
            conn.execute(text("UPDATE tenants SET plan_id=:p, version=version+1, updated_at=now() WHERE tenant_id=:t"),
                         {"p": body["plan_id"], "t": tenant_id})
            conn.execute(text(
                "UPDATE client_entitlements SET plan_id=:p, max_brands=:max_brands, max_accounts=:max_accounts,"
                " max_automations=:max_automations, max_concurrent_runs=:max_concurrent_runs, version=version+1,"
                " updated_by=:a, updated_at=now() WHERE tenant_id=:t"),
                {**new, "p": body["plan_id"], "a": p.actor_id, "t": tenant_id})
            self._audit_both(conn, p, tenant_id, "client.plan_changed", {
                "plan_before": ch["old_plan_id"], "plan_after": ch["new_plan_id"], "reason": body["reason"][:500],
                "before": {f: ent[f] for f in PLAN_LIMIT_MAX}, "after": new})
        return self.get(p, tenant_id)

    # ---- lifecycle -------------------------------------------------------------------------------------------
    def transition(self, p: Principal, tenant_id: str, to: str, reason: str, expected_version: int) -> dict[str, Any]:
        require_platform_admin(p)
        if to not in STATUSES:
            raise ClientError(422, "VALIDATION_FAILED", "unknown status")
        with self.db.scoped(tenant_id) as conn:
            cur = conn.execute(text("SELECT status, version FROM tenants WHERE tenant_id=:t FOR UPDATE"),
                               {"t": tenant_id}).mappings().first()
            if cur is None or tenant_id == operator_tenant():
                raise ClientError(404, "NOT_FOUND", "client not found")
            if cur["version"] != expected_version:
                raise ClientError(409, "VERSION_CONFLICT", "client changed since it was read",
                                  {"version": cur["version"]})
            if to not in TRANSITIONS[cur["status"]]:
                raise ClientError(409, "INVALID_TRANSITION", f"{cur['status']} -> {to} is not allowed",
                                  {"allowed": sorted(TRANSITIONS[cur["status"]])})
            detail: dict[str, Any] = {}
            if to in ("suspended", "archived"):
                running = conn.execute(text("SELECT count(*) FROM automation_runs WHERE tenant_id=:t"
                                            " AND status='running'"), {"t": tenant_id}).scalar_one()
                if to == "archived" and running:
                    raise ClientError(409, "RUNS_IN_FLIGHT", "archive needs every run reconciled first",
                                      {"running": running})
                cancelled = conn.execute(text(
                    "UPDATE automation_runs SET status='cancelled', error_code='CLIENT_SUSPENDED', finished_at=now()"
                    " WHERE tenant_id=:t AND status='queued' RETURNING run_id"), {"t": tenant_id}).all()
                detail = {"cancelled_queued_runs": len(cancelled), "in_flight_runs": running}
                # Mission 39 lane H: every live session of the client ends now (validation refuses new ones too).
                from brain_nexus.core.identity_store import revoke_sessions_where

                detail["revoked_sessions"] = revoke_sessions_where(conn, self.settings, tenant_id, by=p.actor_id,
                                                                   cause=f"client {to}")
            if to == "archived":
                conn.execute(text("UPDATE automation_schedules SET status='archived', version=version+1,"
                                  " updated_at=now() WHERE tenant_id=:t AND status <> 'archived'"), {"t": tenant_id})
            # Mission 38 lane E: every schedule of the client is re-synced to Temporal after commit (suspension,
            # reactivation and archive change what may fire; fire-time guards enforce it regardless).
            sync_ids = [str(r[0]) for r in conn.execute(text(
                "SELECT schedule_id FROM automation_schedules WHERE tenant_id=:t"), {"t": tenant_id})]
            conn.execute(text("UPDATE tenants SET status=:s, status_reason=:r, version=version+1, updated_at=now()"
                              " WHERE tenant_id=:t"), {"s": to, "r": reason[:500], "t": tenant_id})
            if to == "active":  # Mission 40 PB: causes that cleared while the client was not active resume now
                from brain_nexus.core.schedule_resume import resume_cleared

                resumed = resume_cleared(conn, tenant_id, actor=p.actor_id, tenant_wide=True,
                                         audit_fn=lambda c, b, ev, ref, d: self._audit(c, tenant_id, p.actor_id, ev,
                                                                                     ref, d, brand=b))
                if resumed:
                    detail["auto_resumed_schedules"] = len(resumed)
            self._event(conn, tenant_id, cur["status"], to, reason, p.actor_id, detail)
            self._audit_both(conn, p, tenant_id, f"client.{to}", {"from": cur["status"], "reason": reason, **detail})
            # Mission 38 lane E: in-app notification in the same transaction (no email/SMS).
            from brain_nexus.core.notifications import notify

            kind, sev, title = {
                "suspended": ("client.suspended", "critical", "Client suspended: new execution is refused"),
                "active": ("client.reactivated" if cur["status"] == "suspended" else "client.activated", "info",
                           "Client reactivated" if cur["status"] == "suspended" else "Client activated"),
                "archived": ("client.archived", "warning", "Client archived"),
                "onboarding": ("client.onboarding", "info", "Client in onboarding")}[to]
            extra = (f"; {detail['cancelled_queued_runs']} queued run(s) cancelled, {detail['in_flight_runs']} in"
                     f" flight for reconciliation") if "cancelled_queued_runs" in detail else ""
            if detail.get("auto_resumed_schedules"):  # Mission 40 PB
                extra += f"; {detail['auto_resumed_schedules']} cascade-paused schedule(s) resumed"
            notify(conn, tenant_id, kind, sev, title, f"{cur['status']} -> {to}: {reason[:300]}{extra}", "client",
                   tenant_id)
        from brain_nexus.core.schedule_sync import sync_after_cascade, sync_collection_after_lifecycle

        sync_after_cascade(self.db, self.settings, tenant_id, sync_ids)
        # Mission 41 Lane G (finding 8): the client's research and knowledge collection schedules follow its status
        # (paused while suspended or archived, resumed on reactivation); never raises, fire-time refusal stays
        sync_collection_after_lifecycle(self.db, tenant_id)
        out = self.get(p, tenant_id)
        out["reconciliation"] = detail
        return out

    def lifecycle_events(self, p: Principal, tenant_id: str) -> list[dict[str, Any]]:
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            return [row(r) for r in conn.execute(text(
                "SELECT event_id, from_status, to_status, reason, actor_id, detail, created_at"
                " FROM tenant_lifecycle_events WHERE tenant_id=:t ORDER BY created_at DESC, event_id"),
                {"t": tid}).mappings()]

    # ---- brands ----------------------------------------------------------------------------------------------
    def add_brand(self, p: Principal, tenant_id: str, body: dict[str, Any]) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        with limit_refusals.noted(self.db, self.settings, tid, None, p.actor_id, "max_brands"), self.db.scoped(tid) as conn:
            t = self._tenant(conn, tid)
            if t["status"] == "archived":
                raise ClientError(409, "CLIENT_ARCHIVED", "an archived client cannot add brands")
            limit = conn.execute(text("SELECT max_brands FROM client_entitlements WHERE tenant_id=:t"),
                                 {"t": tid}).scalar()
            have = conn.execute(text("SELECT count(*) FROM brands WHERE tenant_id=:t AND status <> 'archived'"),
                                {"t": tid}).scalar_one()
            if limit is not None and have >= limit:
                raise ClientError(422, "LIMIT_EXCEEDED", "brand limit reached", {"max_brands": limit})
            self._insert_brand(conn, tid, body, p.actor_id)
            self._audit_both(conn, p, tid, "client.brand_added", {"brand_id": body["brand_id"]},
                             brand=body["brand_id"])
        return self.brand(p, tid, body["brand_id"])

    def brand(self, p: Principal, tenant_id: str, brand_id: str) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        if p.scope.brand_id not in (None, brand_id):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        with self.db.scoped(tid, brand_id) as conn:
            r = conn.execute(text("SELECT brand_id, tenant_id, name, status, settings, version, created_at, updated_at"
                                  " FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                             {"b": brand_id, "t": tid}).mappings().first()
            if r is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            out = row(r)
            out["properties"] = [row(x) for x in conn.execute(text(
                "SELECT property_id, slug, risk_class, coalesce(name, slug) AS name, kind, status FROM properties WHERE tenant_id=:t"
                " AND brand_id=:b ORDER BY property_id"), {"t": tid, "b": brand_id}).mappings()]
            return out

    def update_brand(self, p: Principal, tenant_id: str, brand_id: str, body: dict[str, Any]) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        require_client_admin(p, tid)
        status = body.get("status")
        if status is not None and status not in BRAND_STATUSES:
            raise ClientError(422, "VALIDATION_FAILED", "unknown brand status")
        with self.db.scoped(tid, brand_id) as conn:
            cur = conn.execute(text("SELECT name, status, settings, version FROM brands WHERE brand_id=:b"
                                    " AND tenant_id=:t FOR UPDATE"), {"b": brand_id, "t": tid}).mappings().first()
            if cur is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            if cur["status"] == "archived":
                raise ClientError(409, "BRAND_ARCHIVED", "an archived brand cannot be changed")
            if cur["version"] != body["expected_version"]:
                raise ClientError(409, "VERSION_CONFLICT", "brand changed since it was read",
                                  {"version": cur["version"]})
            settings = _merge_brand_settings(cur["settings"], check_brand_settings(dict(body.get("settings") or {})))
            conn.execute(text("UPDATE brands SET name=:n, status=:s, settings=CAST(:st AS jsonb), version=version+1,"
                              " updated_at=now() WHERE brand_id=:b AND tenant_id=:t"),
                         {"n": body.get("name") or cur["name"], "s": status or cur["status"], "st": _json(settings),
                          "b": brand_id, "t": tid})
            paused: list[str] = []
            if status in ("paused", "archived"):
                # Mission 39 lane J: the cause is recorded so a brand un-pause can lift exactly this cascade
                paused = [str(r[0]) for r in conn.execute(text(
                    "UPDATE automation_schedules SET status='paused', status_reason=:cause, version=version+1,"
                    " updated_at=now() WHERE tenant_id=:t AND brand_id=:b AND status='active'"
                    " RETURNING schedule_id"), {"t": tid, "b": brand_id, "cause": f"CASCADE:BRAND_{status.upper()}"})]
            elif status == "active" and cur["status"] == "paused":
                from brain_nexus.core.schedule_resume import resume_cleared

                paused = resume_cleared(conn, tid, actor=p.actor_id, brand_id=brand_id,
                                        audit_fn=lambda c, b, ev, ref, d: self._audit(c, tid, p.actor_id, ev, ref, d,
                                                                                    brand=b))
            self._audit_both(conn, p, tid, "client.brand_updated",
                             {"brand_id": brand_id, "status": status or cur["status"]}, brand=brand_id)
        from brain_nexus.core.schedule_sync import sync_after_cascade  # Mission 38: after commit, never blocks

        sync_after_cascade(self.db, self.settings, tid, paused)
        return self.brand(p, tid, brand_id)

    # ---- plans -----------------------------------------------------------------------------------------------
    def plan_catalogue(self, p: Principal) -> list[dict[str, Any]]:
        """Mission 38: the non-sensitive shared catalogue (active plans, PLAN_CATALOGUE_FIELDS) for any principal."""
        with self.db.scoped(p.scope.tenant_id) as conn:
            return [row(r) for r in conn.execute(text(
                f"SELECT {', '.join(PLAN_CATALOGUE_FIELDS)} FROM subscription_plans WHERE active"
                " ORDER BY plan_id")).mappings()]

    def plans(self, p: Principal) -> list[dict[str, Any]]:
        """Full plan records (incl. inactive plans and versions) for platform administrators."""
        require_platform_admin(p)
        with self.db.scoped(p.scope.tenant_id) as conn:
            return [row(r) for r in conn.execute(text(
                "SELECT plan_id, name, description, entitlements, limits, price_status, active, version, created_at,"
                " updated_at FROM subscription_plans ORDER BY plan_id")).mappings()]

    def upsert_plan(self, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        if not SLUG.match(body["plan_id"]):
            raise ClientError(422, "VALIDATION_FAILED", "plan_id must be a lowercase slug")
        bad = set(body.get("limits") or {}) - set(PLAN_LIMIT_MAX)
        if bad:
            raise ClientError(422, "VALIDATION_FAILED", "unknown plan limits", {"unknown": sorted(bad)})
        over = {k: PLAN_LIMIT_MAX[k] for k, v in (body.get("limits") or {}).items() if not 0 <= v <= PLAN_LIMIT_MAX[k]}
        if over:  # Mission 45: such a plan could never be given to a client
            raise ClientError(422, "VALIDATION_FAILED", "a plan limit is out of range", {"highest": over})
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            cur = conn.execute(text("SELECT version FROM subscription_plans WHERE plan_id=:p FOR UPDATE"),
                               {"p": body["plan_id"]}).first()
            args = {"p": body["plan_id"], "n": body["name"], "d": body.get("description"),
                    "e": _json(body.get("entitlements") or {}), "l": _json(body.get("limits") or {}),
                    "act": body.get("active", True), "a": p.actor_id}
            if cur is None:
                conn.execute(text("INSERT INTO subscription_plans (plan_id, name, description, entitlements, limits,"
                                  " active, created_by) VALUES (:p, :n, :d, CAST(:e AS jsonb), CAST(:l AS jsonb),"
                                  " :act, :a)"), args)
            else:
                if cur[0] != body.get("expected_version"):
                    raise ClientError(409, "VERSION_CONFLICT", "plan changed since it was read", {"version": cur[0]})
                conn.execute(text("UPDATE subscription_plans SET name=:n, description=:d, entitlements=CAST(:e AS"
                                  " jsonb), limits=CAST(:l AS jsonb), active=:act, version=version+1, updated_at=now()"
                                  " WHERE plan_id=:p"), args)
            self._audit(conn, operator_tenant(), p.actor_id, "platform.plan_saved", body["plan_id"],
                        {"plan_id": body["plan_id"], "price_status": "PENDING_OWNER"})
            r = conn.execute(text("SELECT * FROM subscription_plans WHERE plan_id=:p"),
                             {"p": body["plan_id"]}).mappings().one()
            return row(r)

    # ---- commercial: usage + spending summaries (lane J) -------------------------------------------------------
    INTERNAL_COST_ROLES = frozenset({"tenant_admin", "billing_approver", "account_owner"})

    def usage(self, p: Principal, tenant_id: str, *, month: str | None = None) -> dict[str, Any]:
        """Client / brand / account / automation spending summaries for one month (``YYYY-MM``, default current).

        Automation numbers are the **reserved ceilings** of runs (estimates, never prices) and the actual cost the
        provider gateway recorded (mock runs record none: shown as ``None``, never 0). Supplier (provider) cost is
        returned only to those who may see it (``sees_supplier_costs``); everyone else gets ``supplier_costs: None``."""
        from brain_nexus.core.access_grants import require_analyst  # Mission 45: it uses this module

        tid = target_tenant(p, tenant_id)
        require_analyst(p)
        if month is not None and not re.match(r"^20[0-9]{2}-(0[1-9]|1[0-2])$", month):
            raise ClientError(422, "VALIDATION_FAILED", "month must be YYYY-MM")
        internal = sees_supplier_costs(p)
        b = p.scope.brand_id
        args = {"t": tid, "m": f"{month}-01" if month else None, "b": b}
        win = ("created_at >= coalesce(CAST(:m AS date), date_trunc('month', now())::date) AND created_at <"
               " coalesce(CAST(:m AS date), date_trunc('month', now())::date) + interval '1 month'")
        bf = "(CAST(:b AS text) IS NULL OR brand_id = :b)"
        with self.db.scoped(tid, b) as conn:
            ent = conn.execute(text("SELECT credit_allocation_microcredits, spend_limit_microcredits FROM"
                                    " client_entitlements WHERE tenant_id=:t"), {"t": tid}).first()
            if p.brands is not None:  # Mission 45: the limits belong to the whole client, the sums below to chosen brands
                ent = None

            def grouped(col: str) -> list[dict[str, Any]]:
                return [row(r) for r in conn.execute(text(
                    f"SELECT {col} AS key, count(*) AS runs, coalesce(sum(estimated_cost_microcredits), 0) AS"
                    f" reserved_ceiling_microcredits, CASE WHEN count(actual_cost_microcredits) = 0 THEN NULL ELSE"
                    f" sum(actual_cost_microcredits) END AS actual_cost_microcredits FROM automation_runs WHERE"
                    f" tenant_id=:t AND {bf} AND status NOT IN ('cancelled','skipped') AND {win} GROUP BY {col}"
                    f" ORDER BY {col}"), args).mappings()]
            by_brand, by_account, by_automation = grouped("brand_id"), grouped("account_id"), grouped(
                "automation_id")
            from brain_nexus.connectors import client_spend
            from brain_nexus.core.generation_activation import price_list

            allowed = client_spend.closed(None, self.settings, conn, price_list()) is None and client_spend.in_force(conn, tid)
            wallets = [row(r) for r in conn.execute(text(
                f"SELECT brand_id, granted_microcredits, available_microcredits, reserved_microcredits,"
                f" consumed_microcredits FROM credit_wallets WHERE tenant_id=:t AND brand_id IS NOT NULL AND {bf} ORDER BY brand_id"),
                args).mappings()]
            supplier = None
            if internal:
                supplier = [row(r) for r in conn.execute(text(
                    f"SELECT provider_id, operation, count(*) AS requests, sum(CASE WHEN synthetic OR provider_id ="
                    f" 'mock' THEN 1 ELSE 0 END) AS mock_requests, CASE WHEN count(cost_microcredits) = 0 THEN NULL"
                    f" ELSE sum(cost_microcredits) END AS cost_microcredits FROM provider_requests WHERE tenant_id=:t"
                    f" AND {bf} AND {win} GROUP BY provider_id, operation ORDER BY provider_id, operation"),
                    args).mappings()]
            else:  # what the gateway recorded for an automation is a supplier's cost as well
                for x in (*by_brand, *by_account, *by_automation):
                    x["actual_cost_microcredits"] = None
        reserved = sum(int(x["reserved_ceiling_microcredits"]) for x in by_brand)
        limit = int(ent[1]) if ent else None
        alerts = []
        if limit:
            pct = reserved * 100 // limit
            for th in (50, 80, 100):
                if pct >= th:
                    alerts.append({"code": f"SPEND_{th}_PCT", "message": f"reserved ceilings reached {th}% of the"
                                   " monthly spending limit", "percent": pct})
        return {"tenant_id": tid, "month": month, "brand_scope": b,
                "credit_allocation_microcredits": int(ent[0]) if ent else None, "spend_limit_microcredits": limit,
                "reserved_ceiling_microcredits": reserved, "by_brand": by_brand, "by_account": by_account,
                "by_automation": by_automation, "wallets": wallets, "supplier_costs": supplier,
                "supplier_costs_visible": internal, "alerts": alerts, "prices": "PENDING_OWNER",
                "real_spend_authorized": allowed, "limits_withheld": p.brands is not None}

    # ---- execution guard -------------------------------------------------------------------------------------
    @staticmethod
    def require_executable(conn: Connection, tenant_id: str, *, synthetic_test: bool = False, brand: str | None = None,
                           new_work: bool = True) -> None:
        """``new_work``: nothing new starts under a subscription that is over, suspended or not started (Mission 45); work that
        was accepted before is finished. A test run is free and needs none."""
        st = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tenant_id}).scalar()
        if st is None:
            raise ClientError(404, "NOT_FOUND", "client not found")
        if st == "active" or (st == "onboarding" and synthetic_test):
            from brain_nexus.core import work_control

            work_control.require_running(conn, tenant_id, brand)  # Mission 45: a person stopped all, this client or brand
            if new_work and not synthetic_test:
                from brain_nexus.core.commercial import subscriptions

                subscriptions.allowed(conn, tenant_id)
            return
        raise ClientError(403, f"CLIENT_{st.upper()}", f"client is {st}: new execution is refused")

    # ---- platform overview -----------------------------------------------------------------------------------
    def overview(self, p: Principal) -> dict[str, Any]:
        require_platform_admin(p)
        self._audit_platform_read(p, "platform.overview.viewed", {})
        with self.db.scoped(operator_tenant()) as conn:
            claim(conn, operator_tenant(), platform=True)
            by_status = {s: 0 for s in STATUSES}
            for s, n in conn.execute(text("SELECT status, n FROM platform_client_status_counts(:op)"),
                                     {"op": operator_tenant()}):
                by_status[s] = n
            plans = conn.execute(text("SELECT count(*) FROM subscription_plans WHERE active")).scalar_one()
        totals: dict[str, int] = {}
        provider = {"mock": 0, "real": 0, "cost_microcredits_real": 0}
        credits = {"allocated_microcredits": 0, "spend_limit_microcredits": 0}
        from brain_nexus.core.command_overview import READS

        recent: list[dict[str, Any]] = []
        for tid in self.tenant_ids():
            for k, v in self._counts(tid).items():
                totals[k] = totals.get(k, 0) + v
            with self.db.scoped(tid) as conn:
                for mode_mock, n, cost in conn.execute(text(
                        "SELECT provider_id = 'mock' OR synthetic, count(*), coalesce(sum(cost_microcredits), 0)"
                        " FROM provider_requests WHERE tenant_id=:t GROUP BY 1"), {"t": tid}):
                    provider["mock" if mode_mock else "real"] += n
                    if not mode_mock:
                        provider["cost_microcredits_real"] += int(cost)
                e = conn.execute(text("SELECT credit_allocation_microcredits, spend_limit_microcredits FROM"
                                      " client_entitlements WHERE tenant_id=:t"), {"t": tid}).first()
                if e:
                    credits["allocated_microcredits"] += int(e[0])
                    credits["spend_limit_microcredits"] += int(e[1])
                for r in conn.execute(text("SELECT event->'envelope'->>'event_type' AS event_type,"
                                           " event->'envelope'->>'actor_id' AS actor_id, created_at FROM audit_log"
                                           " WHERE tenant_id=:t AND event->'envelope'->>'event_type' !~ :reads"
                                           " ORDER BY chain_index DESC LIMIT 5"),
                                      {"t": tid, "reads": READS}).mappings():
                    recent.append({"tenant_id": tid, **row(r)})
        recent.sort(key=lambda r: r["created_at"], reverse=True)
        return {"clients": {"total": sum(by_status.values()), **by_status}, "active_plans": plans,
                "totals": totals, "provider_requests": provider, "credits": credits, "recent_audit": recent[:25]}


def _json(obj: Any) -> str:
    import json

    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
