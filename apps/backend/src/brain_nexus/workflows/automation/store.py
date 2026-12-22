"""Automation Studio store + scheduler (Mission 37 lanes F/G; migration 0023; PROPOSED beyond RC4; sandbox, pre-T00).

Deterministic code decides everything here: who may author / approve / run, which version runs, budget and
concurrency, duplicate prevention and schedule slots. Execution itself goes through the **existing** production-run
pipeline via an injected ``executor`` (the router passes one that calls ``ProductionCoordinator.start`` with the
caller's own credentials), so the provider gateway, claim checks, approvals and the publish block all still apply.

Roles
* author: human ``tenant_admin`` / ``brand_editor`` / ``publisher`` in the brand (or tenant-wide);
* approver of a version: a **different** human holding ``sandbox_approver`` or ``tenant_admin`` (DB CHECK too);
* manual run: author roles; test run: author roles (synthetic, latest validated version);
* scheduler tick: the tenant's non-human ``automation_runner`` (a workload identity, never a platform admin) or a
  human ``tenant_admin``.

Guards on every execution: client ``active`` (``onboarding`` only for test runs), brand ``active``, account not
disabled/archived, automation ``active`` with an APPROVED version (manual/schedule), per-run ceiling within the
automation budget, month-to-date ceilings within the account budget and the client spending limit, and concurrent
runs within ``client_entitlements.max_concurrent_runs`` (checked under a per-client row lock, so concurrent requests
cannot overshoot). Duplicate execution is impossible for a schedule slot: the run's idempotency key is
``sched:<schedule_id>:<UTC slot>`` (UNIQUE per tenant).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core import audit
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError, ClientStore, _json, row, target_tenant
from brain_nexus.core.contracts import EventStatus
from brain_nexus.infra.db import Database
from brain_nexus.publishing.accounts import INELIGIBLE_STATUSES  # Mission 38 lane E: suspended accounts too
from brain_nexus.workflows.automation import definition as D
from brain_nexus.workflows.automation import schedule as S

AUTHOR_ROLES = frozenset({"tenant_admin", "brand_editor", "publisher"})
APPROVER_ROLES = frozenset({"sandbox_approver", "tenant_admin"})
RUNNER_ROLE = "automation_runner"
TERMINAL = ("succeeded", "failed", "cancelled", "skipped")
MAX_ATTEMPTS = 3
RUN_STATUS = {"AWAITING_APPROVAL": "awaiting_approval", "AWAITING_EVIDENCE": "awaiting_approval",
              "AWAITING_REVIEW": "awaiting_approval", "COMPLETED": "succeeded", "COMPLETED_WITH_HOLDS": "held",
              "REJECTED": "failed", "FAILED": "failed", "RUNNING": "running"}

Executor = Callable[[Principal, dict[str, Any], dict[str, Any]], dict[str, Any]]


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class AutomationStore:
    db: Database
    settings: Settings

    # ---- helpers ---------------------------------------------------------------------------------------------
    def _audit(self, conn: Connection, tenant: str, brand: str | None, actor: str, event: str, ref: str,
               detail: dict[str, Any]) -> None:
        env = audit.audit_envelope(
            tenant_id=tenant, brand_id=brand, property_id=None, actor_id=actor, event_type=event, task_id=ref,
            correlation_id=ref, idempotency_key=f"{ref}:{event}:{uuid.uuid4()}", payload_ref=f"automation:{ref}",
            status=EventStatus.accepted)
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    @staticmethod
    def _author(p: Principal, tenant: str, brand: str) -> None:
        if is_client(p) or not p.human:
            raise ClientError(403, "FORBIDDEN", "only a human internal author edits automations")
        if p.scope.tenant_id != tenant or p.scope.brand_id not in (None, brand):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        if not p.roles & AUTHOR_ROLES:
            raise ClientError(403, "FORBIDDEN", f"one of the roles {sorted(AUTHOR_ROLES)} is required")

    def _automation(self, conn: Connection, tenant: str, aid: str, *, lock: bool = False) -> dict[str, Any]:
        try:
            uid = uuid.UUID(aid)
        except ValueError:
            raise ClientError(404, "NOT_FOUND", "automation not found") from None
        r = conn.execute(text("SELECT * FROM automations WHERE tenant_id=:t AND automation_id=:a"
                              + (" FOR UPDATE" if lock else "")), {"t": tenant, "a": uid}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "automation not found")
        return row(r)

    def _version(self, conn: Connection, aid: str, version: int) -> dict[str, Any]:
        r = conn.execute(text("SELECT * FROM automation_versions WHERE automation_id=:a AND version=:v"),
                         {"a": uuid.UUID(aid), "v": version}).mappings().first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "automation version not found")
        return row(r)

    def _scoped_check(self, p: Principal, a: dict[str, Any]) -> None:
        if p.scope.brand_id not in (None, a["brand_id"]):
            raise ClientError(404, "NOT_FOUND", "automation not found")

    def _accounts(self, conn: Connection, tenant: str, brand: str) -> dict[str, dict[str, Any]]:
        return {r["account_id"]: dict(r) for r in conn.execute(text(
            "SELECT account_id, platform, status, budget_microcredits, approved_formats FROM social_accounts"
            " WHERE tenant_id=:t AND brand_id=:b"), {"t": tenant, "b": brand}).mappings()}

    def _limits(self, conn: Connection, tenant: str, *, lock: bool = False) -> dict[str, Any]:
        r = conn.execute(text("SELECT * FROM client_entitlements WHERE tenant_id=:t" + (" FOR UPDATE" if lock else "")),
                         {"t": tenant}).mappings().first()
        return dict(r) if r else {"max_automations": 20, "max_concurrent_runs": 2, "spend_limit_microcredits": 0,
                                  "overrides": {}}

    def _validate(self, conn: Connection, tenant: str, brand: str, defn: dict[str, Any]) -> dict[str, Any]:
        lim = self._limits(conn, tenant)
        allowed = set((lim.get("overrides") or {}).get("allowed_providers") or D.PROVIDERS)
        accounts = self._accounts(conn, tenant, brand)
        eligible = {k for k, v in accounts.items() if v["status"] not in INELIGIBLE_STATUSES}
        ceiling = lim["spend_limit_microcredits"] or None
        res = D.validate(defn, ceiling_microcredits=ceiling, allowed_providers=allowed, known_accounts=eligible)
        warnings = []
        if res["estimate"] and any(x["provider"] != "mock" for x in res["estimate"]["lines"]):
            warnings.append({"code": "REAL_PROVIDER_HELD", "message": "real provider execution is not authorized;"
                             " runs use the mock provider until the activation gates pass"})
        res["warnings"] = warnings
        return res

    # ---- automations -----------------------------------------------------------------------------------------
    def templates(self) -> list[dict[str, Any]]:
        out = []
        for tid, t in D.TEMPLATES.items():
            defn = D.template_definition(tid)
            out.append({"template_id": tid, "label": t["label"], "content_format": t["format"],
                        "pipeline": D.FORMAT_PIPELINE[t["format"]], "definition": defn,
                        "estimate": D.estimate(D.Definition.model_validate(defn))})
        return out

    def create(self, p: Principal, tenant_id: str | None, body: dict[str, Any]) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        brand = body["brand_id"]
        self._author(p, tid, brand)
        if body.get("definition") is None:
            try:
                defn = D.template_definition(body["template_id"], **(body.get("settings") or {}))
            except KeyError:
                raise ClientError(422, "TEMPLATE_UNKNOWN", "unknown template") from None
            except Exception as e:  # noqa: BLE001 - bad settings surface as validation
                raise ClientError(422, "VALIDATION_FAILED", f"invalid template settings: {e}") from None
        else:
            defn = body["definition"]
        with self.db.scoped(tid, brand) as conn:
            st = conn.execute(text("SELECT status FROM tenants WHERE tenant_id=:t"), {"t": tid}).scalar()
            if st in ("suspended", "archived"):
                raise ClientError(403, f"CLIENT_{st.upper()}", f"client is {st}")
            b = conn.execute(text("SELECT status FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                             {"b": brand, "t": tid}).scalar()
            if b is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            lim = self._limits(conn, tid, lock=True)
            have = conn.execute(text("SELECT count(*) FROM automations WHERE tenant_id=:t AND status <> 'archived'"),
                                {"t": tid}).scalar_one()
            if have >= lim["max_automations"]:
                raise ClientError(422, "LIMIT_EXCEEDED", "automation limit reached",
                                  {"max_automations": lim["max_automations"]})
            aid = uuid.uuid4()
            conn.execute(text("INSERT INTO automations (automation_id, tenant_id, brand_id, name, template_id,"
                              " cloned_from, created_by) VALUES (:a, :t, :b, :n, :tpl, :c, :u)"),
                         {"a": aid, "t": tid, "b": brand, "n": body["name"], "tpl": body["template_id"],
                          "c": body.get("cloned_from"), "u": p.actor_id})
            self._insert_version(conn, tid, str(aid), 1, defn, p.actor_id)
            self._audit(conn, tid, brand, p.actor_id, "automation.created", str(aid),
                        {"template_id": body["template_id"], "definition_sha256": D.sha256(defn)})
        return self.get(p, tid, str(aid))

    def _insert_version(self, conn: Connection, tid: str, aid: str, version: int, defn: dict[str, Any],
                        actor: str) -> None:
        if len(D.canonical(defn)) > 200_000:
            raise ClientError(413, "DEFINITION_TOO_LARGE", "definition exceeds 200 kB")
        conn.execute(text("INSERT INTO automation_versions (automation_id, version, tenant_id, definition,"
                          " definition_sha256, created_by) VALUES (:a, :v, :t, CAST(:d AS jsonb), :h, :u)"),
                     {"a": uuid.UUID(aid), "v": version, "t": tid, "d": D.canonical(defn), "h": D.sha256(defn),
                      "u": actor})

    def get(self, p: Principal, tenant_id: str | None, aid: str) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid)
            self._scoped_check(p, a)
            a["versions"] = [row(v) for v in conn.execute(text(
                "SELECT version, state, definition_sha256, validation, estimated_cost_microcredits, created_by,"
                " created_at, approved_by, approved_at FROM automation_versions WHERE automation_id=:a"
                " ORDER BY version DESC"), {"a": uuid.UUID(aid)}).mappings()]
            a["latest_definition"] = self._version(conn, aid, a["latest_version"])["definition"]
            a["schedules"] = [row(s) for s in conn.execute(text(
                "SELECT * FROM automation_schedules WHERE tenant_id=:t AND automation_id=:a ORDER BY created_at"),
                {"t": tid, "a": uuid.UUID(aid)}).mappings()]
            a["mandatory_controls"] = D.mandatory_controls()
            return a

    def list(self, p: Principal, tenant_id: str | None, *, brand_id: str | None = None, status: str | None = None,
             q: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        b = p.scope.brand_id or brand_id
        where, args = ["tenant_id=:t"], {"t": tid, "lim": max(1, min(limit, 200)), "off": max(0, offset)}
        if b:
            where.append("brand_id=:b")
            args["b"] = b
        if status:
            where.append("status=:s")
            args["s"] = status
        if q:
            where.append("name ILIKE :q")
            args["q"] = f"%{q[:100]}%"
        w = " AND ".join(where)
        with self.db.scoped(tid, b) as conn:
            total = conn.execute(text(f"SELECT count(*) FROM automations WHERE {w}"), args).scalar_one()
            items = [row(r) for r in conn.execute(text(
                f"SELECT a.*, (SELECT count(*) FROM automation_runs r WHERE r.automation_id=a.automation_id) AS runs,"
                f" (SELECT max(created_at) FROM automation_runs r WHERE r.automation_id=a.automation_id) AS last_run_at"
                f" FROM automations a WHERE {w.replace('tenant_id', 'a.tenant_id').replace('brand_id', 'a.brand_id')}"
                f"{'' if not status else ''} ORDER BY a.created_at DESC LIMIT :lim OFFSET :off"), args).mappings()]
        return {"items": items, "total": total, "limit": args["lim"], "offset": args["off"]}

    def save_version(self, p: Principal, tenant_id: str | None, aid: str, body: dict[str, Any]) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid, lock=True)
            self._author(p, tid, a["brand_id"])
            if a["status"] == "archived":
                raise ClientError(409, "AUTOMATION_ARCHIVED", "an archived automation cannot change")
            if a["latest_version"] != body["expected_latest_version"]:
                raise ClientError(409, "VERSION_CONFLICT", "a newer version exists",
                                  {"latest_version": a["latest_version"]})
            v = a["latest_version"] + 1
            self._insert_version(conn, tid, aid, v, body["definition"], p.actor_id)
            conn.execute(text("UPDATE automations SET latest_version=:v, name=coalesce(:n, name), version=version+1,"
                              " updated_at=now() WHERE automation_id=:a"),
                         {"v": v, "n": body.get("name"), "a": uuid.UUID(aid)})
            self._audit(conn, tid, a["brand_id"], p.actor_id, "automation.version_saved", aid,
                        {"version": v, "definition_sha256": D.sha256(body["definition"])})
        return self.get(p, tid, aid)

    def validate_draft(self, p: Principal, tenant_id: str | None, brand_id: str, defn: dict[str, Any]
                       ) -> dict[str, Any]:
        """Validate without saving (editor live validation)."""
        tid = target_tenant(p, tenant_id)
        self._author(p, tid, brand_id)
        with self.db.scoped(tid, brand_id) as conn:
            return self._validate(conn, tid, brand_id, defn)

    def validate_version(self, p: Principal, tenant_id: str | None, aid: str, version: int) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid)
            self._author(p, tid, a["brand_id"])
            v = self._version(conn, aid, version)
            res = self._validate(conn, tid, a["brand_id"], v["definition"])
            if v["state"] in ("DRAFT", "VALIDATED"):
                conn.execute(text("UPDATE automation_versions SET state=:s, validation=CAST(:val AS jsonb),"
                                  " estimated_cost_microcredits=:e WHERE automation_id=:a AND version=:v"),
                             {"s": "VALIDATED" if res["valid"] else "DRAFT", "val": _json(res),
                              "e": (res["estimate"] or {}).get("ceiling_microcredits"), "a": uuid.UUID(aid),
                              "v": version})
            self._audit(conn, tid, a["brand_id"], p.actor_id, "automation.validated", aid,
                        {"version": version, "valid": res["valid"], "issues": [i["code"] for i in res["issues"]]})
            return {**res, "version": version, "state": "VALIDATED" if res["valid"] else v["state"]}

    def approve_version(self, p: Principal, tenant_id: str | None, aid: str, version: int, note: str
                        ) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        if is_client(p) or not p.human or not p.roles & APPROVER_ROLES:
            raise ClientError(403, "APPROVER_REQUIRED", "a human approver is required")
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid, lock=True)
            if p.scope.tenant_id != tid or p.scope.brand_id not in (None, a["brand_id"]):
                raise ClientError(403, "SCOPE_DENIED", "approval across client or brand boundaries is refused")
            v = self._version(conn, aid, version)
            if v["state"] != "VALIDATED":
                raise ClientError(409, "NOT_VALIDATED", "only a validated version can be approved")
            if v["created_by"] == p.actor_id:
                raise ClientError(403, "SELF_APPROVAL", "the author of a version cannot approve it")
            res = self._validate(conn, tid, a["brand_id"], v["definition"])  # re-validate at approval time
            if not res["valid"]:
                raise ClientError(409, "VALIDATION_FAILED", "the version no longer validates",
                                  {"issues": res["issues"]})
            if a["approved_version"]:
                conn.execute(text("UPDATE automation_versions SET state='SUPERSEDED' WHERE automation_id=:a"
                                  " AND version=:v"), {"a": uuid.UUID(aid), "v": a["approved_version"]})
            conn.execute(text("UPDATE automation_versions SET state='APPROVED', approved_by=:u, approved_at=now()"
                              " WHERE automation_id=:a AND version=:v"),
                         {"u": p.actor_id, "a": uuid.UUID(aid), "v": version})
            conn.execute(text("UPDATE automations SET approved_version=:v, version=version+1, updated_at=now()"
                              " WHERE automation_id=:a"), {"v": version, "a": uuid.UUID(aid)})
            self._audit(conn, tid, a["brand_id"], p.actor_id, "automation.version_approved", aid,
                        {"version": version, "note": note[:500], "definition_sha256": v["definition_sha256"]})
        return self.get(p, tid, aid)

    def set_status(self, p: Principal, tenant_id: str | None, aid: str, to: str, expected_version: int
                   ) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        allowed = {"draft": {"active", "archived"}, "active": {"paused", "archived"},
                   "paused": {"active", "archived"}, "archived": set()}
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid, lock=True)
            self._author(p, tid, a["brand_id"])
            if a["version"] != expected_version:
                raise ClientError(409, "VERSION_CONFLICT", "automation changed since it was read",
                                  {"version": a["version"]})
            if to not in allowed.get(a["status"], set()):
                raise ClientError(409, "INVALID_TRANSITION", f"{a['status']} -> {to} is not allowed")
            if to == "active":
                if not a["approved_version"]:
                    raise ClientError(409, "APPROVAL_REQUIRED", "activate needs an approved version")
                ClientStore.require_executable(conn, tid)
            conn.execute(text("UPDATE automations SET status=:s, version=version+1, updated_at=now()"
                              " WHERE automation_id=:a"), {"s": to, "a": uuid.UUID(aid)})
            if to in ("paused", "archived"):
                conn.execute(text("UPDATE automation_runs SET status='cancelled', error_code=:c, finished_at=now()"
                                  " WHERE automation_id=:a AND status='queued'"),
                                 {"a": uuid.UUID(aid), "c": f"AUTOMATION_{to.upper()}"})
            if to == "archived":
                conn.execute(text("UPDATE automation_schedules SET status='archived', version=version+1,"
                                  " updated_at=now() WHERE automation_id=:a"), {"a": uuid.UUID(aid)})
            self._audit(conn, tid, a["brand_id"], p.actor_id, f"automation.{to}", aid, {"from": a["status"]})
        return self.get(p, tid, aid)

    def clone(self, p: Principal, tenant_id: str | None, aid: str, name: str) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid)
            self._scoped_check(p, a)
            defn = self._version(conn, aid, a["latest_version"])["definition"]
        return self.create(p, tid, {"brand_id": a["brand_id"], "name": name, "template_id": a["template_id"],
                                    "definition": defn, "cloned_from": aid})

    # ---- schedules -------------------------------------------------------------------------------------------
    def add_schedule(self, p: Principal, tenant_id: str | None, aid: str, body: dict[str, Any]) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        try:
            spec = S.validate_spec(body["kind"], body["spec"], body["timezone"])
        except S.ScheduleError as e:
            raise ClientError(422, "SCHEDULE_INVALID", str(e)) from None
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid)
            self._author(p, tid, a["brand_id"])
            if a["status"] == "archived":
                raise ClientError(409, "AUTOMATION_ARCHIVED", "an archived automation cannot be scheduled")
            acc = body.get("account_id")
            if acc is not None:
                accounts = self._accounts(conn, tid, a["brand_id"])
                if acc not in accounts or accounts[acc]["status"] in INELIGIBLE_STATUSES:
                    raise ClientError(422, "ACCOUNT_NOT_ELIGIBLE", "account is not an eligible account of the brand")
            sid = uuid.uuid4()
            nxt = S.next_slot(body["kind"], spec, body["timezone"], _now())
            conn.execute(text("INSERT INTO automation_schedules (schedule_id, tenant_id, brand_id, automation_id,"
                              " account_id, kind, spec, timezone, missed_policy, next_run_at, created_by) VALUES"
                              " (:s, :t, :b, :a, :acc, :k, CAST(:sp AS jsonb), :tz, :m, :n, :u)"),
                         {"s": sid, "t": tid, "b": a["brand_id"], "a": uuid.UUID(aid), "acc": acc, "k": body["kind"],
                          "sp": _json(spec), "tz": body["timezone"], "m": body.get("missed_policy", "skip"),
                          "n": nxt, "u": p.actor_id})
            self._audit(conn, tid, a["brand_id"], p.actor_id, "automation.schedule_added", aid,
                        {"schedule_id": str(sid), "kind": body["kind"], "spec": spec, "timezone": body["timezone"]})
            return row(conn.execute(text("SELECT * FROM automation_schedules WHERE schedule_id=:s"),
                                    {"s": sid}).mappings().one())

    def set_schedule_status(self, p: Principal, tenant_id: str | None, sid: str, to: str, expected_version: int
                            ) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        if to not in ("active", "paused", "archived"):
            raise ClientError(422, "VALIDATION_FAILED", "unknown schedule status")
        with self.db.scoped(tid) as conn:
            try:
                s = conn.execute(text("SELECT * FROM automation_schedules WHERE tenant_id=:t AND schedule_id=:s"
                                      " FOR UPDATE"), {"t": tid, "s": uuid.UUID(sid)}).mappings().first()
            except ValueError:
                s = None
            if s is None:
                raise ClientError(404, "NOT_FOUND", "schedule not found")
            self._author(p, tid, s["brand_id"])
            if s["version"] != expected_version:
                raise ClientError(409, "VERSION_CONFLICT", "schedule changed since it was read",
                                  {"version": s["version"]})
            if s["status"] == "archived":
                raise ClientError(409, "SCHEDULE_ARCHIVED", "an archived schedule is terminal")
            nxt = s["next_run_at"]
            if to == "active" and s["status"] != "active":  # resume: never back-fill the paused period
                nxt = S.next_slot(s["kind"], s["spec"], s["timezone"], _now())
            conn.execute(text("UPDATE automation_schedules SET status=:st, next_run_at=:n, version=version+1,"
                              " updated_at=now() WHERE schedule_id=:s"), {"st": to, "n": nxt, "s": uuid.UUID(sid)})
            self._audit(conn, tid, s["brand_id"], p.actor_id, f"automation.schedule_{to}", str(s["automation_id"]),
                        {"schedule_id": sid})
            return row(conn.execute(text("SELECT * FROM automation_schedules WHERE schedule_id=:s"),
                                    {"s": uuid.UUID(sid)}).mappings().one())

    # ---- runs ------------------------------------------------------------------------------------------------
    def runs(self, p: Principal, tenant_id: str | None, *, automation_id: str | None = None,
             status: str | None = None, brand_id: str | None = None, limit: int = 50, offset: int = 0
             ) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        b = p.scope.brand_id or brand_id
        where, args = ["tenant_id=:t"], {"t": tid, "lim": max(1, min(limit, 200)), "off": max(0, offset)}
        if b:
            where.append("brand_id=:b")
            args["b"] = b
        if automation_id:
            where.append("automation_id=:a")
            try:
                args["a"] = uuid.UUID(automation_id)
            except ValueError:
                raise ClientError(404, "NOT_FOUND", "automation not found") from None
        if status:
            where.append("status=:s")
            args["s"] = status
        w = " AND ".join(where)
        with self.db.scoped(tid, b) as conn:
            total = conn.execute(text(f"SELECT count(*) FROM automation_runs WHERE {w}"), args).scalar_one()
            items = [row(r) for r in conn.execute(text(
                f"SELECT * FROM automation_runs WHERE {w} ORDER BY created_at DESC LIMIT :lim OFFSET :off"),
                args).mappings()]
        return {"items": items, "total": total, "limit": args["lim"], "offset": args["off"]}

    def _guard_and_queue(self, conn: Connection, p: Principal, tid: str, a: dict[str, Any], *, trigger: str,
                         idem: str, account_id: str | None, schedule_id: Any = None,
                         scheduled_for: datetime | None = None, attempt: int = 1) -> tuple[dict[str, Any], bool]:
        """Every execution guard, under the per-client row lock. Returns (run, created)."""
        lim = self._limits(conn, tid, lock=True)  # serializes concurrent run creation per client
        dup = conn.execute(text("SELECT * FROM automation_runs WHERE tenant_id=:t AND idempotency_key=:k"),
                           {"t": tid, "k": idem}).mappings().first()
        if dup is not None:
            return row(dup), False
        test = trigger == "test"
        ClientStore.require_executable(conn, tid, synthetic_test=test)
        bst = conn.execute(text("SELECT status FROM brands WHERE brand_id=:b"), {"b": a["brand_id"]}).scalar()
        if bst != "active":
            raise ClientError(409, "BRAND_NOT_ACTIVE", f"brand is {bst}")
        if test:
            version = conn.execute(text("SELECT max(version) FROM automation_versions WHERE automation_id=:a AND"
                                        " state IN ('VALIDATED','APPROVED')"),
                                   {"a": uuid.UUID(a["automation_id"])}).scalar()
            if version is None:
                raise ClientError(409, "NOT_VALIDATED", "a test run needs a validated version")
        else:
            if a["status"] != "active":
                raise ClientError(409, "AUTOMATION_NOT_ACTIVE", f"automation is {a['status']}")
            version = a["approved_version"]
            if not version:
                raise ClientError(409, "APPROVAL_REQUIRED", "the automation has no approved version")
        v = self._version(conn, a["automation_id"], version)
        res = self._validate(conn, tid, a["brand_id"], v["definition"])
        if not res["valid"]:
            raise ClientError(409, "VALIDATION_FAILED", "the definition no longer validates", {"issues": res["issues"]})
        ceiling = res["estimate"]["ceiling_microcredits"]
        if account_id is not None:
            acc = self._accounts(conn, tid, a["brand_id"]).get(account_id)
            if acc is None or acc["status"] in INELIGIBLE_STATUSES:
                raise ClientError(409, "ACCOUNT_NOT_ELIGIBLE", "account is disabled, archived or not in the brand")
            if acc["budget_microcredits"] is not None:
                used = conn.execute(text(
                    "SELECT coalesce(sum(estimated_cost_microcredits), 0) FROM automation_runs WHERE tenant_id=:t"
                    " AND account_id=:acc AND status NOT IN ('cancelled','skipped')"
                    " AND created_at >= date_trunc('month', now())"), {"t": tid, "acc": account_id}).scalar_one()
                if used + ceiling > acc["budget_microcredits"]:
                    raise ClientError(402, "ACCOUNT_BUDGET_EXCEEDED", "the account's monthly budget would be exceeded",
                                      {"used": int(used), "ceiling": ceiling, "budget": acc["budget_microcredits"]})
        if lim["spend_limit_microcredits"]:
            used = conn.execute(text(
                "SELECT coalesce(sum(estimated_cost_microcredits), 0) FROM automation_runs WHERE tenant_id=:t"
                " AND status NOT IN ('cancelled','skipped') AND created_at >= date_trunc('month', now())"),
                {"t": tid}).scalar_one()
            if used + ceiling > lim["spend_limit_microcredits"]:
                raise ClientError(402, "CLIENT_SPEND_LIMIT_EXCEEDED", "the client's monthly spending limit would be"
                                  " exceeded", {"used": int(used), "ceiling": ceiling,
                                                "limit": lim["spend_limit_microcredits"]})
        active = conn.execute(text("SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND status='running'"),
                              {"t": tid}).scalar_one()
        status = "queued"
        if active >= lim["max_concurrent_runs"] and trigger != "schedule":
            raise ClientError(429, "CONCURRENCY_LIMIT", "the client's concurrent-run limit is reached",
                              {"max_concurrent_runs": lim["max_concurrent_runs"]})
        rid = uuid.uuid4()
        plan = D.compile_plan(v["definition"], res)
        conn.execute(text(
            "INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id, automation_version, schedule_id,"
            " account_id, trigger, scheduled_for, idempotency_key, status, estimated_cost_microcredits, attempt,"
            " detail, created_by) VALUES (:r, :t, :b, :a, :v, :s, :acc, :tr, :sf, :k, :st, :e, :at,"
            " CAST(:d AS jsonb), :u)"),
            {"r": rid, "t": tid, "b": a["brand_id"], "a": uuid.UUID(a["automation_id"]), "v": version,
             "s": schedule_id, "acc": account_id, "tr": trigger, "sf": scheduled_for, "k": idem, "st": status,
             "e": ceiling, "at": attempt, "d": _json({"plan": plan, "warnings": res["warnings"]}), "u": p.actor_id})
        self._audit(conn, tid, a["brand_id"], p.actor_id, "automation.run_queued", str(rid),
                    {"automation_id": a["automation_id"], "version": version, "trigger": trigger,
                     "ceiling_microcredits": ceiling, "idempotency_key": idem})
        r = conn.execute(text("SELECT * FROM automation_runs WHERE run_id=:r"), {"r": rid}).mappings().one()
        return row(r), True

    def start_run(self, p: Principal, tenant_id: str | None, aid: str, body: dict[str, Any], idem: str,
                  executor: Executor | None) -> tuple[dict[str, Any], bool]:
        tid = target_tenant(p, tenant_id)
        trigger = body.get("trigger", "manual")
        if trigger not in ("manual", "test"):
            raise ClientError(422, "VALIDATION_FAILED", "trigger must be manual or test")
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid)
            self._author(p, tid, a["brand_id"])
            self._require_brand_principal(p, executor)
            run, created = self._guard_and_queue(conn, p, tid, a, trigger=trigger, idem=f"api:{idem}",
                                                 account_id=body.get("account_id"))
        if created and executor is not None:
            run = self.execute(p, tid, run["run_id"], executor)
        return run, created

    @staticmethod
    def _require_brand_principal(p: Principal, executor: Executor | None) -> None:
        """Execution runs with the caller's own credentials, and brand memory / production stages accept only a
        brand-scoped principal (least privilege): a tenant-wide principal may configure, never execute."""
        if executor is not None and p.scope.brand_id is None:
            raise ClientError(409, "BRAND_SCOPED_PRINCIPAL_REQUIRED",
                              "execution needs a brand-scoped principal (sign in to the brand, or use its runner)")

    def execute(self, p: Principal, tid: str, run_id: str, executor: Executor) -> dict[str, Any]:
        with self.db.scoped(tid) as conn:
            lim = self._limits(conn, tid, lock=True)
            r = conn.execute(text("SELECT * FROM automation_runs WHERE run_id=:r AND tenant_id=:t FOR UPDATE"),
                             {"r": uuid.UUID(run_id), "t": tid}).mappings().first()
            if r is None or r["status"] != "queued":
                return row(r) if r else {}
            running = conn.execute(text("SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND"
                                        " status='running'"), {"t": tid}).scalar_one()
            if running >= lim["max_concurrent_runs"]:
                return row(r)  # stays queued; the next tick takes it
            ClientStore.require_executable(conn, tid, synthetic_test=r["trigger"] == "test")
            conn.execute(text("UPDATE automation_runs SET status='running', started_at=now() WHERE run_id=:r"),
                         {"r": r["run_id"]})
            run = row(r)
        prop = None
        try:
            with self.db.scoped(tid, run["brand_id"]) as conn:
                prop = conn.execute(text("SELECT property_id FROM properties WHERE tenant_id=:t AND brand_id=:b"
                                         " ORDER BY property_id LIMIT 1"), {"t": tid, "b": run["brand_id"]}).scalar()
            result = executor(p, run["detail"]["plan"], {**run, "property_id": prop})
            status = RUN_STATUS.get(result.get("run_status", "FAILED"), "failed")
            err = None if status != "failed" else result.get("error_code") or result.get("run_status")
        except ClientError as e:
            result, status, err = {"error": e.message}, "failed", e.code
        except Exception as e:  # noqa: BLE001 - recorded, never swallowed silently
            result, status, err = {"error": type(e).__name__}, "failed", "EXECUTION_ERROR"
        with self.db.scoped(tid) as conn:
            conn.execute(text("UPDATE automation_runs SET status=:s, error_code=:e, actual_cost_microcredits=:c,"
                              " detail = detail || CAST(:d AS jsonb), finished_at = CASE WHEN :s IN"
                              " ('succeeded','failed','held','awaiting_approval') THEN now() END"
                              " WHERE run_id=:r AND status='running'"),
                         {"s": status, "e": err, "c": result.get("actual_cost_microcredits"),
                          "d": _json({"result": result}), "r": uuid.UUID(run_id)})
            self._audit(conn, tid, run["brand_id"], p.actor_id, "automation.run_finished", run_id,
                        {"status": status, "error_code": err, "production_run_id": result.get("run_id")})
            return row(conn.execute(text("SELECT * FROM automation_runs WHERE run_id=:r"),
                                    {"r": uuid.UUID(run_id)}).mappings().one())

    def cancel_run(self, p: Principal, tenant_id: str | None, run_id: str, reason: str) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            try:
                r = conn.execute(text("SELECT * FROM automation_runs WHERE run_id=:r AND tenant_id=:t FOR UPDATE"),
                                 {"r": uuid.UUID(run_id), "t": tid}).mappings().first()
            except ValueError:
                r = None
            if r is None:
                raise ClientError(404, "NOT_FOUND", "run not found")
            self._author(p, tid, r["brand_id"])
            if r["status"] in TERMINAL:
                raise ClientError(409, "RUN_FINISHED", f"run is {r['status']}")
            conn.execute(text("UPDATE automation_runs SET status='cancelled', error_code='CANCELLED_BY_USER',"
                              " finished_at=now(), detail = detail || CAST(:d AS jsonb) WHERE run_id=:r"),
                         {"d": _json({"cancel_reason": reason[:500]}), "r": r["run_id"]})
            self._audit(conn, tid, r["brand_id"], p.actor_id, "automation.run_cancelled", run_id,
                        {"from": r["status"], "reason": reason[:500]})
            return row(conn.execute(text("SELECT * FROM automation_runs WHERE run_id=:r"),
                                    {"r": r["run_id"]}).mappings().one())

    def retry_run(self, p: Principal, tenant_id: str | None, run_id: str, executor: Executor | None
                  ) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            try:
                r = conn.execute(text("SELECT * FROM automation_runs WHERE run_id=:r AND tenant_id=:t"),
                                 {"r": uuid.UUID(run_id), "t": tid}).mappings().first()
            except ValueError:
                r = None
            if r is None:
                raise ClientError(404, "NOT_FOUND", "run not found")
            self._author(p, tid, r["brand_id"])
            self._require_brand_principal(p, executor)
            if r["status"] not in ("failed", "held"):
                raise ClientError(409, "NOT_RETRYABLE", "only failed or held runs can be retried")
            if r["attempt"] >= MAX_ATTEMPTS:
                raise ClientError(409, "RETRY_EXHAUSTED", f"at most {MAX_ATTEMPTS} attempts; escalate to a human")
            a = self._automation(conn, tid, str(r["automation_id"]))
            run, _ = self._guard_and_queue(conn, p, tid, a, trigger=r["trigger"] if r["trigger"] != "schedule"
                                           else "manual", idem=f"{r['idempotency_key']}:retry:{r['attempt'] + 1}",
                                           account_id=r["account_id"], schedule_id=r["schedule_id"],
                                           scheduled_for=r["scheduled_for"], attempt=r["attempt"] + 1)
        if executor is not None and run["status"] == "queued":
            run = self.execute(p, tid, run["run_id"], executor)
        return run

    # ---- scheduler -------------------------------------------------------------------------------------------
    def tick(self, p: Principal, tenant_id: str | None, executor: Executor | None, *, now: datetime | None = None,
             max_execute: int | None = None) -> dict[str, Any]:
        """One scheduler pass for one client. Idempotent per slot; safe to call concurrently."""
        tid = target_tenant(p, tenant_id)
        if p.scope.tenant_id != tid:
            raise ClientError(403, "SCOPE_DENIED", "the scheduler runs only inside its own client")
        human_admin = p.human and "tenant_admin" in p.roles and not is_client(p)
        if RUNNER_ROLE not in p.roles and not human_admin:
            raise ClientError(403, "RUNNER_REQUIRED", "role 'automation_runner' (or a human tenant_admin) required")
        self._require_brand_principal(p, executor)
        brand = p.scope.brand_id
        now = now or _now()
        out: dict[str, Any] = {"tenant_id": tid, "brand_id": brand, "now": now.isoformat(), "queued": [], "skipped": [],
                               "missed": 0, "executed": [], "refused": None}
        with self.db.scoped(tid) as conn:
            try:
                ClientStore.require_executable(conn, tid)
            except ClientError as e:
                out["refused"] = e.code
                return out
            due = conn.execute(text(
                "SELECT s.*, a.status AS a_status FROM automation_schedules s JOIN automations a"
                " ON a.automation_id = s.automation_id WHERE s.tenant_id=:t AND s.status='active'"
                " AND (s.next_run_at IS NULL OR s.next_run_at <= :n) AND (CAST(:b AS text) IS NULL OR s.brand_id = :b) ORDER BY s.next_run_at NULLS FIRST, s.schedule_id"
                " FOR UPDATE OF s SKIP LOCKED"), {"t": tid, "n": now, "b": brand}).mappings().all()
            for s in due:
                slot, nxt, missed = S.due(s["kind"], s["spec"], s["timezone"], last_run_at=s["last_run_at"],
                                          next_run_at=s["next_run_at"], now=now, missed_policy=s["missed_policy"])
                out["missed"] += missed
                conn.execute(text("UPDATE automation_schedules SET next_run_at=:n, last_run_at=coalesce(:l,"
                                  " last_run_at), updated_at=now() WHERE schedule_id=:s"),
                             {"n": nxt, "l": slot, "s": s["schedule_id"]})
                if slot is None:
                    continue
                key = f"sched:{s['schedule_id']}:{slot.isoformat()}"
                a = self._automation(conn, tid, str(s["automation_id"]))
                try:
                    with conn.begin_nested():
                        run, created = self._guard_and_queue(conn, p, tid, a, trigger="schedule", idem=key,
                                                             account_id=s["account_id"],
                                                             schedule_id=s["schedule_id"], scheduled_for=slot)
                    if created:
                        out["queued"].append(run["run_id"])
                except (ClientError, IntegrityError) as e:
                    code = getattr(e, "code", "DUPLICATE_SLOT")
                    out["skipped"].append({"schedule_id": str(s["schedule_id"]), "slot": slot.isoformat(),
                                           "reason": code})
            self._audit(conn, tid, None, p.actor_id, "automation.scheduler_tick", tid,
                        {"queued": len(out["queued"]), "skipped": len(out["skipped"]), "missed": out["missed"]})
            queued = conn.execute(text(
                "SELECT run_id, automation_id FROM automation_runs WHERE tenant_id=:t AND status='queued'"
                " AND (CAST(:b AS text) IS NULL OR brand_id = :b) ORDER BY created_at"), {"t": tid, "b": brand}).all()
        if executor is None:
            return out
        # fairness inside a client: round-robin across automations; the client's own concurrency cap bounds it
        by_auto: dict[str, list[str]] = {}
        for rid, aid in queued:
            by_auto.setdefault(str(aid), []).append(str(rid))
        order: list[str] = []
        while any(by_auto.values()):
            for k in list(by_auto):
                if by_auto[k]:
                    order.append(by_auto[k].pop(0))
        for rid in order[: max_execute if max_execute is not None else len(order)]:
            r = self.execute(p, tid, rid, executor)
            out["executed"].append({"run_id": rid, "status": r.get("status")})
        return out
