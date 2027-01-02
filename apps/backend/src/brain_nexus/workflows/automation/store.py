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

import asyncio
import hashlib
import logging
import re
import uuid
from collections.abc import Collection, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.agents.central_brain.brand_voice import house_language
from brain_nexus.config.settings import Settings
from brain_nexus.core import access_grants, audit, limit_refusals, property_gate
from brain_nexus.core import owner_toggles as OT  # Mission 41 lane H (QA501-Q03-03)
from brain_nexus.core import piece_control  # Mission 45
from brain_nexus.core import takeover as TK
from brain_nexus.core.authz import WHOLE_BRAND, Principal, is_client, property_in_scope
from brain_nexus.core.clients import ClientError, ClientStore, _json, is_platform_admin, require_whole_brand, row, sees_supplier_costs, target_tenant
from brain_nexus.core.commercial import brand_limits, subscriptions, wallet
from brain_nexus.core.contracts import EventStatus, format_utc
from brain_nexus.core.guardian.inventory import blocked as ran_out
from brain_nexus.core.separation import own_accounts, verdict
from brain_nexus.core.spending_budgets import WAIT
from brain_nexus.core.work_control import PAUSED, STOP_STAGES, TAKEN_OVER
from brain_nexus.infra.db import Database
from brain_nexus.publishing.accounts import INELIGIBLE_STATUSES  # Mission 38 lane E: suspended accounts too
from brain_nexus.workflows.automation import definition as D
from brain_nexus.workflows.automation import events as EV
from brain_nexus.workflows.automation import places as PL
from brain_nexus.workflows.automation import routing as R
from brain_nexus.workflows.automation import schedule as S
from brain_nexus.workflows.automation import schedule_proposal as SP
from brain_nexus.workflows.automation import topic_queue as TQ

LOG = logging.getLogger("brain_nexus.automation")
AUTHOR_ROLES = frozenset({"tenant_admin", "brand_editor", "publisher"})
APPROVER_ROLES = frozenset({"sandbox_approver", "tenant_admin"})
RUNNER_ROLE = "automation_runner"
TERMINAL = ("succeeded", "failed", "cancelled", "skipped")
MAX_ATTEMPTS = 3
INELIGIBLE_ACCOUNT = INELIGIBLE_STATUSES  # one definition (publishing.accounts): suspended, disabled, archived
EXECUTED_OK = ("awaiting_approval", "held", "succeeded")
NOT_THEIRS = "This works through an account that does not belong to your property. Somebody who works for the whole brand looks after it."
SCHEDULE_FIELDS = ("kind", "spec", "timezone", "missed_policy", "overlap_policy", "account_id")
# Mission 38: plain-language explanation of failure / skip codes for the run detail and fire history views.
EXPLAIN = {
    "OWNER_TOGGLE_OFF": "an owner switched this client, brand or automation OFF: queued work was cancelled and new "
                        "work is refused until a human switches it back ON and resumes it (ON never resumes by itself)",
    "CLIENT_SUSPENDED": "the client organization is suspended: new execution is refused until it is reactivated",
    "CLIENT_ARCHIVED": "the client organization is archived: nothing new can run",
    "CLIENT_ONBOARDING": "the client is still onboarding: only synthetic test runs are allowed",
    "BRAND_NOT_ACTIVE": "the brand is paused or archived",
    "ACCOUNT_NOT_ELIGIBLE": "the target account is disabled, suspended, archived or not in the brand",
    "AUTOMATION_NOT_ACTIVE": "the automation is not active",
    "APPROVAL_REQUIRED": "the automation has no approved version",
    "ROUTED_TO_HOLD": "a routing rule of the automation holds this run for a person",
    "REQUEST_FORMAT_UNSUPPORTED": "the automation does not produce the requested content format",
    "VALIDATION_FAILED": "the approved definition no longer validates (limits, accounts or providers changed)",
    "ACCOUNT_BUDGET_EXCEEDED": "the account's monthly budget would be exceeded",
    "CLIENT_CREDITS_USED_UP": "the client's credits for this month would not be enough",
    "BRAND_CREDITS_USED_UP": "the brand has reached its limit of credits for this month",
    "SUBSCRIPTION_NOT_STARTED": "the client's subscription waits for its first payment",
    "SUBSCRIPTION_SUSPENDED": "the client's subscription is suspended; nothing new starts until it is paid or restored",
    "SUBSCRIPTION_ENDED": "the client's subscription has ended; nothing new starts",
    "SUBSCRIPTION_MISSING": "the client has no subscription; nothing new starts until the platform team starts one or allows work without one",
    "PLAN_KIND_NOT_INCLUDED": "the client's plan does not include this kind of content",
    "PLAN_PLATFORM_NOT_INCLUDED": "the client's plan does not include this platform",
    "CREDIT_PRICE_UNKNOWN": "no credits are agreed for this kind of content",
    "CLIENT_SPEND_LIMIT_EXCEEDED": "the client's monthly spending limit would be exceeded",
    "AUTOMATION_MONTHLY_BUDGET_EXCEEDED": "the automation's monthly budget limit would be exceeded",
    "AUTOMATION_DAILY_RUN_LIMIT": "the automation reached its maximum runs per day",
    "CONCURRENCY_LIMIT": "the client's concurrent-run limit is reached; the run waits in the queue",
    "MISSED_SLOT": "the slot fired more than 15 minutes late and the missed-run policy is 'skip'",
    "SUPERSEDED_BY_LATER_SLOT": "a later slot is already due; 'run_once' runs only the most recent missed slot",
    "SLOT_NOT_IN_SCHEDULE": "the fired time is not a slot of the current schedule (it changed); nothing ran",
    "SLOT_IN_FUTURE": "the fired time is in the future; nothing ran",
    "SCHEDULE_PAUSED": "the schedule is paused", "SCHEDULE_ARCHIVED": "the schedule is archived",
    "SANDBOX_CADENCE_REFUSED": "the sandbox test cadence is refused in deployed environments",
    "DUPLICATE_SLOT": "this slot already has a run (duplicate fire); it never runs twice",
    "CONTENT_REJECTED": "a person rejected this content; nothing is scheduled",
    "SCHEDULING_HELD": "the content is approved, but its scheduling preparation is held; see the run's stages",
    "CONTINUATION_FAILED": "the run failed after the approval; see the run's stages",
    "EXECUTION_ERROR": "the production pipeline raised an unexpected error; the run can be retried",
    "WORK_PAUSED": "a platform administrator stopped this work; it goes on by itself when the stop ends",
    "BUDGET_WAIT": "a spending limit is reached; it goes on by itself when a new period begins or somebody raises the limit",
    "PIECE_TAKEN_OVER": "a person has taken over this piece; it goes on when it is handed back",
    "PIECE_EDITED": "a person edited the piece; the edited version replaces what this run made",
    "PIECE_STOPPED": "a person took over this piece and stopped it",
    "NEWER_VERSION": "a person already made a newer version of this piece, and that one counts. Open the piece to decide about it or "
                     "to ask for another version",
    "TAKEOVER_ACTIVE": "a human has taken manual control of this brand; automation is blocked until hand-back",
    "TAKEOVER_FENCED": "a manual takeover happened after this run was queued; its result and approval request are void",
    "TOPIC_ALREADY_PLANNED": "this topic is already in the brand's calendar, so nothing was made twice. Give the automation "
                             "several topics, or let it choose from the brand's approved knowledge",
    "TOPIC_NEARLY_PLANNED": "nearly the same subject is already planned on this channel; a person opens the piece and says what this "
                            "one is for, or leaves it",
    "NO_KNOWLEDGE_TOPIC": "no subject could be chosen from the client's approved notes, so nothing was made",
    TQ.NO_TOPIC: "no approved subject is left in the topic queue, so nothing was started and nothing was invented. The next planned time takes"
                 " the first subject that is approved by then",
    "NO_APPROVED_FACTS": "nothing approved that AI may read says anything about this subject, so nothing was written",
    "CANCELLED_BY_USER": "cancelled by a user", "RETRY_EXHAUSTED": "all attempts are used; a human must decide",
    "ESCALATED_CONSECUTIVE_FAILURES": "the schedule was paused after repeated consecutive failures",
    # Mission 40 PB: brand budget and scheduler fairness (one running fire per client)
    "BRAND_BUDGET_EXCEEDED": "the brand's monthly budget would be exceeded",
    "TENANT_BUSY_RETRY": "another scheduled fire of this client was running; this fire waits and retries (fairness:"
                         " one running fire per client)",
    "DEFERRED_TENANT_BUSY": "another scheduled fire of this client kept running through every retry; this slot was"
                            " deferred and nothing ran (recorded, never dropped silently)",
}
# Mission 40 PB: scheduler fairness. At most one running scheduler fire per client (session advisory lock held by the
# fire activity); a second fire of the same client is released at once with a retryable TENANT_BUSY error, so the
# scheduler slot serves other clients, and gives up as DEFERRED_TENANT_BUSY after a bounded number of attempts.
_INSTANT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?[+-]\d\d:\d\d")
_CODE = re.compile(r"[A-Z][A-Z0-9_]{3,60}")
FIRE_LOCK_NAMESPACE = "bn-automation-fire"
TENANT_BUSY_DEFAULT_ATTEMPTS = 8
TENANT_BUSY_DEFAULT_DELAY_S = 30
TENANT_BUSY_MAX_DELAY_S = 300
# Escalation hooks (Mission 38): callables(conn, tenant_id, brand_id, schedule_id, detail) run in the escalation
# transaction, e.g. a notification-record writer once lane E's notification module exists. Empty by default; the
# escalation itself is always recorded (fire row + audit event + paused schedule with a reason).
NO_SUBJECT_LEFT = "NO_SUBJECT_LEFT"  # why an active schedule makes nothing
ESCALATION_HOOKS: list[Callable[..., None]] = []
RUN_STATUS = {"AWAITING_APPROVAL": "awaiting_approval", "AWAITING_EVIDENCE": "awaiting_approval",
              "AWAITING_REVIEW": "awaiting_approval", "COMPLETED": "succeeded", "COMPLETED_WITH_HOLDS": "held",
              "REJECTED": "failed", "FAILED": "failed", "RUNNING": "running"}

Executor = Callable[[Principal, dict[str, Any], dict[str, Any]], dict[str, Any]]


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---- Mission 40 PB: pure helpers (unit-tested without a database) -----------------------------------------------
def fire_lock_key(tenant_id: str) -> int:
    """Stable signed 64-bit advisory-lock key of one client's scheduler fires (never shared between clients)."""
    digest = hashlib.sha256(f"{FIRE_LOCK_NAMESPACE}:{tenant_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def tenant_busy_policy(get: Callable[[str], str | None] | None = None) -> tuple[int, int]:
    """(attempts, base delay s): ``BN_SCHEDULER_TENANT_BUSY_ATTEMPTS`` (1..10, default 8) and
    ``BN_SCHEDULER_TENANT_BUSY_DELAY_S`` (1..300, default 30). Bounded by the workflow's retry policy."""
    import os

    get = get or os.environ.get

    def num(key: str, default: int, lo: int, hi: int) -> int:
        try:
            v = int((get(key) or "").strip() or default)
        except ValueError:
            v = default
        return max(lo, min(hi, v))
    return (num("BN_SCHEDULER_TENANT_BUSY_ATTEMPTS", TENANT_BUSY_DEFAULT_ATTEMPTS, 1, 10),
            num("BN_SCHEDULER_TENANT_BUSY_DELAY_S", TENANT_BUSY_DEFAULT_DELAY_S, 1, TENANT_BUSY_MAX_DELAY_S))


def busy_retry_delay(attempt: int, base_s: int) -> int:
    """Seconds before the next attempt of a TENANT_BUSY fire: base doubling per attempt, capped at 5 minutes."""
    return int(min(TENANT_BUSY_MAX_DELAY_S, base_s * 2 ** max(0, attempt - 1)))


def _ts(v: Any) -> datetime | None:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    if isinstance(v, str) and v:
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    return None


def run_timing(run: dict[str, Any]) -> dict[str, Any]:
    """Start delay of a scheduled run (actual start vs its nominal slot) and run duration, in seconds.
    Anything the run does not record is ``None`` (shown as "not reported"), never 0."""
    sf, st, fi = _ts(run.get("scheduled_for")), _ts(run.get("started_at")), _ts(run.get("finished_at"))
    return {"scheduled_for": run.get("scheduled_for"), "started_at": run.get("started_at"),
            "finished_at": run.get("finished_at"),
            "start_delay_s": round((st - sf).total_seconds(), 3) if sf and st else None,
            "duration_s": round((fi - st).total_seconds(), 3) if st and fi else None}


def wire_times(v: Any) -> Any:
    """The same record with every stored ISO instant in the wire format (UTC, milliseconds, Z). Found live (Mission 44): the
    page of a scheduled run refused the "+00:00" instants kept in a fire's detail."""
    if isinstance(v, dict):
        return {k: wire_times(x) for k, x in v.items()}
    if isinstance(v, list):
        return [wire_times(x) for x in v]
    if isinstance(v, str) and _INSTANT.fullmatch(v):
        return format_utc(datetime.fromisoformat(v))
    return v


def fire_timing_view(slot: datetime, timing: dict[str, Any]) -> dict[str, Any]:
    """Fire timing: nominal slot, when the activity was first scheduled and when this attempt started, and the
    queueing delay (attempt start - nominal slot) in seconds. Missing instants stay ``None``."""
    sc, st = _ts(timing.get("activity_scheduled_at")), _ts(timing.get("activity_started_at"))
    return {"nominal_slot": slot.isoformat(), "activity_scheduled_at": sc.isoformat() if sc else None,
            "activity_started_at": st.isoformat() if st else None,
            "queue_delay_s": round((st - slot).total_seconds(), 3) if st else None,
            "attempt": timing.get("attempt") if isinstance(timing.get("attempt"), int) else None}


def brand_monthly_budget(settings: Any) -> int | None:
    """``brands.settings.monthly_budget_microcredits`` (validated by core.clients.check_brand_settings); absent or
    malformed -> ``None`` (no brand budget)."""
    if isinstance(settings, str):
        import json

        try:
            settings = json.loads(settings)
        except ValueError:
            return None
    v = settings.get("monthly_budget_microcredits") if isinstance(settings, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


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
        if is_platform_admin(p):
            return  # the Super Admin sets up a client's automations (Mission 44); approving stays with the client's approver
        if p.scope.tenant_id != tenant or p.scope.brand_id not in (None, brand):
            raise ClientError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        if not p.roles & AUTHOR_ROLES:
            raise ClientError(403, "FORBIDDEN", f"one of the roles {sorted(AUTHOR_ROLES)} is required")

    @staticmethod
    def _account_scope(p: Principal, ids: Any) -> None:
        """Mission 39 lane H: an account-scoped member may only name its own social accounts."""
        if p.accounts is None:
            return
        bad = sorted({i for i in (ids or ()) if i} - set(p.accounts))
        if bad:
            raise ClientError(403, "ACCOUNT_SCOPE_DENIED", "account is outside the member's account scope",
                              {"accounts": bad})

    @staticmethod
    def _defn_accounts(defn: Any) -> set[str]:
        if not isinstance(defn, dict):
            return set()
        out = set(((defn.get("settings") or {}).get("account_ids")) or [])
        for n in defn.get("nodes") or []:
            if isinstance(n, dict):
                out |= set(((n.get("config") or {}).get("account_ids")) or [])
        return {x for x in out if isinstance(x, str)}

    @staticmethod
    def _not_theirs(conn: Connection, p: Principal, tid: str, accounts: Collection[Any]) -> str | None:
        """Mission 46: somebody limited to one property changes only what works through accounts of that property alone. What names no
        account belongs to the whole brand. Why this person may not change it; ``None``: the property is no reason."""
        named = {x for x in accounts if x}
        if property_in_scope(p, None):
            return None
        if not named:
            return WHOLE_BRAND
        of = {a: prop for a, prop in conn.execute(text("SELECT account_id, property_id FROM social_accounts WHERE tenant_id=:t AND account_id = ANY(:a)"),
                                                  {"t": tid, "a": sorted(named)}).all()}
        return None if all(property_in_scope(p, of.get(x)) for x in named) else NOT_THEIRS

    def _own_property(self, conn: Connection, p: Principal, tid: str, accounts: Collection[Any]) -> None:
        if (why := self._not_theirs(conn, p, tid, accounts)) is not None:
            raise ClientError(403, "SCOPE_DENIED", why)

    def _say_whose(self, conn: Connection, p: Principal, tid: str, rows: Sequence[dict[str, Any]]) -> None:
        """Schedules and runs say in ``not_yours`` why somebody limited to one property may not change them: their own account counts
        with those of their automation."""
        if property_in_scope(p, None):
            return
        named = {x: self._named(conn, self._automation(conn, tid, x)) for x in {str(r["automation_id"]) for r in rows}}
        why: dict[frozenset[str], str | None] = {}
        for r in rows:
            of = frozenset({*named[str(r["automation_id"])], r["account_id"]} - {None})
            if of not in why:
                why[of] = self._not_theirs(conn, p, tid, of)
            r["not_yours"] = why[of]

    def own_run(self, p: Principal, tenant_id: str | None, run_id: str) -> None:
        """Refuses somebody limited to one property the run of another one. An unknown run is left to what comes next."""
        tid = target_tenant(p, tenant_id)
        try:
            args = {"r": uuid.UUID(run_id), "t": tid, "b": p.scope.brand_id}
        except ValueError:
            return
        with self.db.scoped(tid) as conn:
            r = conn.execute(text("SELECT automation_id, account_id FROM automation_runs WHERE run_id=:r AND tenant_id=:t AND"
                                  " (CAST(:b AS text) IS NULL OR brand_id=:b)"), args).mappings().first()
            if r is not None:
                self._own_property(conn, p, tid, {*self._named(conn, self._automation(conn, tid, str(r["automation_id"]))), r["account_id"]})

    def _named(self, conn: Connection, a: dict[str, Any]) -> set[str]:
        """The accounts named by the version that runs and by the latest one."""
        return {x for v in {a["latest_version"], a["approved_version"]} - {None}
                for x in self._defn_accounts(self._version(conn, a["automation_id"], v)["definition"])}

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

    @staticmethod
    def _toggle_guard(conn: Connection, tid: str, brand: str, automation_id: Any) -> None:
        """Mission 41 lane H (QA501-Q03-03): refuse when an owner OFF applies to the client, the brand, every
        automation or this automation."""
        if (off := OT.off_ref(conn, tid, brand, "automation", str(automation_id))) is not None:
            raise ClientError(409, OT.OFF_CODE, OT.refusal(off), {"toggle": off["event_id"], "scope": off["scope"]})

    @staticmethod
    def _property_guard(conn: Connection, tid: str, brand: str, account_id: str | None, *, test: bool) -> str:
        """Mission 45: the property this automation works for must be active with "content" switched on. The property is the
        account's; without one, the first of the brand that is ready. Returns it."""
        prop = conn.execute(text("SELECT property_id FROM social_accounts WHERE tenant_id=:t AND brand_id=:b AND"
                                 " account_id=:a"), {"t": tid, "b": brand, "a": account_id}).scalar() if account_id else None
        try:
            return property_gate.require(conn, tid, brand, "content", prop, rehearsal=test)
        except property_gate.PropertyRefused as e:
            raise ClientError(e.status, e.code, e.message, e.details) from None

    def owner_toggle_off(self, conn: Connection, tid: str, brand: str | None, automation_id: str | None,
                         toggle: dict[str, Any], actor: str) -> dict[str, Any]:
        """Mission 41 lane H: an owner OFF in the caller's (toggle) transaction. Queued runs in the scope are
        cancelled (``OWNER_TOGGLE_OFF``); active schedules, and cascade-paused ones (the owner's pause replaces the
        cascade cause, so lifting the cascade never resumes them), are paused with ``OWNER_TOGGLE_OFF:<event>``.
        Running runs are in flight: their next gate (provider gateway, delivery gateway) refuses them. Nothing is
        deleted. The caller syncs the returned schedules to Temporal after commit (``_sync``)."""
        self._limits(conn, tid, lock=True)  # serializes with run creation and run start for this client
        args = {"t": tid, "b": brand, "a": uuid.UUID(automation_id) if automation_id else None}
        scope = " AND (CAST(:b AS text) IS NULL OR brand_id = :b) AND (CAST(:a AS uuid) IS NULL OR automation_id = :a)"
        runs = [str(x) for x in conn.execute(text(
            "UPDATE automation_runs SET status='cancelled', error_code=:c, finished_at=now()"
            " WHERE tenant_id=:t AND status='queued'" + scope + " RETURNING run_id"),
            {**args, "c": OT.OFF_CODE}).scalars()]
        sched = conn.execute(text(
            "SELECT schedule_id, status, status_reason FROM automation_schedules WHERE tenant_id=:t AND"
            " (status='active' OR (status='paused' AND status_reason LIKE 'CASCADE:%'))" + scope + " FOR UPDATE"),
            args).mappings().all()
        reason = f"{OT.OFF_CODE}:{toggle['event_id']}"
        for s in sched:
            conn.execute(text("UPDATE automation_schedules SET status='paused', status_reason=:r, version=version+1,"
                              " temporal_state='pending', updated_at=now() WHERE schedule_id=:s"),
                         {"r": reason, "s": s["schedule_id"]})
        running = conn.execute(text("SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND status='running'"
                                    + scope), args).scalar_one()
        detail = {"toggle": toggle["event_id"], "scope": toggle["scope"], "cancelled_runs": runs,
                  "paused_schedules": [str(s["schedule_id"]) for s in sched],
                  "replaced_cascade_causes": [{"schedule_id": str(s["schedule_id"]), "cause": s["status_reason"]}
                                              for s in sched if s["status"] == "paused"],
                  "running_runs_left_to_next_gate": int(running)}
        self._audit(conn, tid, brand, actor, "automation.owner_toggle_off", toggle["event_id"], detail)
        return detail

    def _limits(self, conn: Connection, tenant: str, *, lock: bool = False) -> dict[str, Any]:
        r = conn.execute(text("SELECT * FROM client_entitlements WHERE tenant_id=:t" + (" FOR UPDATE" if lock else "")),
                         {"t": tenant}).mappings().first()
        return dict(r) if r else {"max_automations": 20, "max_concurrent_runs": 2, "spend_limit_microcredits": 0,
                                  "overrides": {}}

    def _sub_workflow_issues(self, conn: Connection, tenant: str, brand: str, defn: dict[str, Any],
                             own: str | None) -> list[dict[str, Any]]:
        """Mission 43: a sub-workflow node names another automation of this brand, and following the approved versions
        never comes back to this automation nor goes deeper than ``after_run.MAX_CHAIN``."""
        from brain_nexus.workflows.automation.after_run import MAX_CHAIN

        def walk(aid: str, depth: int) -> tuple[str, str] | None:
            if aid == own:
                return "SUB_WORKFLOW_CYCLE", "this automation would start itself again"
            if depth > MAX_CHAIN:
                return "SUB_WORKFLOW_DEPTH", f"at most {MAX_CHAIN} automations in a row"
            try:
                a = self._automation(conn, tenant, aid)
            except ClientError:
                a = None
            if a is None or a["brand_id"] != brand or a["status"] == "archived":
                return ("SUB_WORKFLOW_UNKNOWN", "the automation to start is not in this brand, or is archived")
            if not a["approved_version"]:
                return None
            nxt = D.sub_workflows(self._version(conn, aid, a["approved_version"])["definition"])
            return next((x for _, t in nxt if (x := walk(t, depth + 1))), None)

        found = [(node, walk(target, 2)) for node, target in D.sub_workflows(defn)]
        return [{"code": x[0], "message": x[1], "node": node} for node, x in found if x]

    def _validate(self, conn: Connection, tenant: str, brand: str, defn: dict[str, Any],
                  automation_id: str | None = None) -> dict[str, Any]:
        lim = self._limits(conn, tenant)
        allowed = set((lim.get("overrides") or {}).get("allowed_providers") or D.PROVIDERS)
        accounts = self._accounts(conn, tenant, brand)
        eligible = {k for k, v in accounts.items() if v["status"] not in INELIGIBLE_STATUSES}
        ceiling = lim["spend_limit_microcredits"] or None
        res = D.validate(defn, ceiling_microcredits=ceiling, allowed_providers=allowed, known_accounts=eligible)
        subs = self._sub_workflow_issues(conn, tenant, brand, defn, automation_id)
        if subs:
            res["issues"], res["valid"] = [*res["issues"], *subs], False
        warnings = []
        prefs_real = []
        if res["valid"] or res["estimate"]:
            try:
                prefs_real = D.requested_real_providers(defn)
            except Exception:  # noqa: BLE001 - schema issues are already reported
                prefs_real = []
        if (res["estimate"] and any(x["provider"] != "mock" for x in res["estimate"]["lines"])) or prefs_real:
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
        self._account_scope(p, self._defn_accounts(defn))  # Mission 39 lane H
        with limit_refusals.noted(self.db, self.settings, tid, brand, p.actor_id, "max_automations"), self.db.scoped(tid, brand) as conn:
            self._own_property(conn, p, tid, self._defn_accounts(defn))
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
            mine = own_accounts(conn, tid, p, [v["created_by"] for v in a["versions"] if self._why_not(p, tid, a, v, ()) is None])
            named = self._named(conn, a)
            a["names_accounts"], a["not_yours"] = bool(named), self._not_theirs(conn, p, tid, named)  # the page says it before somebody tries
            for v in a["versions"]:
                v.update(verdict(self._why_not(p, tid, a, v, mine) or ("OTHER_PROPERTY" if a["not_yours"] else None)))
            a["latest_definition"] = self._version(conn, aid, a["latest_version"])["definition"]
            a["schedules"] = [self._shown_schedule(conn, tid, s, a["status"]) for s in conn.execute(text(
                "SELECT * FROM automation_schedules WHERE tenant_id=:t AND automation_id=:a ORDER BY created_at"),
                {"t": tid, "a": uuid.UUID(aid)}).mappings().all()]
            self._say_whose(conn, p, tid, a["schedules"])
            a["mandatory_controls"] = D.mandatory_controls()
            a["approval_policy"] = self._approval_policy(conn, tid, a["brand_id"])
            used = self._version(conn, aid, a["approved_version"])["definition"] if a["approved_version"] else a["latest_definition"]
        a["subjects"] = None if is_client(p) else self._subjects(tid, a["brand_id"], used, aid)
        return a

    def _subjects(self, tid: str, brand: str, defn: dict[str, Any], aid: str) -> dict[str, Any] | None:
        """Mission 45: how many subjects the automation can still make, said before it stops for want of one (``None``: it has its
        subject from the person or the event that starts it). Mission 48: those of the topic queue, and how many suggestions wait."""
        from brain_nexus.agents.central_brain import topic_choice
        from brain_nexus.workflows.automation import topic_refill

        s = defn.get("settings") or {}
        listed, pipeline = [str(x) for x in s.get("topic_rotation") or []], D.FORMAT_PIPELINE.get(str(s.get("content_format")))
        if pipeline is None or not (listed or s.get("topic_source") in ("knowledge", "queue")):
            return None
        if s.get("topic_source") != "knowledge":
            with self.db.scoped(tid, brand) as conn:
                return topic_refill.left(conn, tid, brand, aid, defn)
        return topic_choice.subjects_left(self.db, tid, brand, pipeline, listed, s.get("language"))

    # ---- Mission 40 PB: the publication approval policy this automation's runs will meet -----------------------
    @staticmethod
    def _approval_policy(conn: Connection, tid: str, brand: str) -> dict[str, Any]:
        """The brand's, else the client's, ``approval_policy`` (core.approval_decision.effective_policy), shown in the
        Studio. It governs the content (publication) approvals of this automation's runs: ``dual_independent`` needs
        two distinct humans there (Mission 39 lane H). A version approval needs one independent human approver."""
        from brain_nexus.core import approval_decision as AD

        policy, source, _ = AD.effective_policy(conn, tid, brand)
        return {"policy": policy, "source": source, "required_signers": AD.POLICY_SIGNERS[policy]}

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
            if not property_in_scope(p, None):  # a list to choose from says which ones somebody of one property does not start
                for a in items:
                    a["not_yours"] = self._not_theirs(conn, p, tid, self._named(conn, a))
        return {"items": items, "total": total, "limit": args["lim"], "offset": args["off"]}

    def save_version(self, p: Principal, tenant_id: str | None, aid: str, body: dict[str, Any]) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid, lock=True)
            self._author(p, tid, a["brand_id"])
            self._own_property(conn, p, tid, self._named(conn, a))
            self._own_property(conn, p, tid, self._defn_accounts(body["definition"]))
            if a["status"] == "archived":
                raise ClientError(409, "AUTOMATION_ARCHIVED", "an archived automation cannot change")
            if a["latest_version"] != body["expected_latest_version"]:
                raise ClientError(409, "VERSION_CONFLICT", "a newer version exists",
                                  {"latest_version": a["latest_version"]})
            v = a["latest_version"] + 1
            self._account_scope(p, self._defn_accounts(body["definition"]))  # Mission 39 lane H
            self._insert_version(conn, tid, aid, v, body["definition"], p.actor_id)
            conn.execute(text("UPDATE automations SET latest_version=:v, name=coalesce(:n, name), version=version+1,"
                              " updated_at=now() WHERE automation_id=:a"),
                         {"v": v, "n": body.get("name"), "a": uuid.UUID(aid)})
            self._audit(conn, tid, a["brand_id"], p.actor_id, "automation.version_saved", aid,
                        {"version": v, "definition_sha256": D.sha256(body["definition"])})
        return self.get(p, tid, aid)

    def validate_draft(self, p: Principal, tenant_id: str | None, brand_id: str, defn: dict[str, Any],
                       automation_id: str | None = None) -> dict[str, Any]:
        """Validate without saving (editor live validation)."""
        tid = target_tenant(p, tenant_id)
        self._author(p, tid, brand_id)
        with self.db.scoped(tid, brand_id) as conn:
            return self._validate(conn, tid, brand_id, defn, automation_id)

    # ---- Mission 43: compare, restore and test one version ----------------------------------------------------
    def compare_versions(self, p: Principal, tenant_id: str | None, aid: str, base: int, other: int) -> dict[str, Any]:
        """What changes from version ``base`` to ``other``: nodes, connections and settings; layout apart."""
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid)
            self._scoped_check(p, a)
            x, y = self._version(conn, aid, base), self._version(conn, aid, other)
        return {"automation_id": aid, "from_version": base, "to_version": other, "from_state": x["state"],
                "to_state": y["state"], **D.diff(x["definition"], y["definition"])}

    def restore_version(self, p: Principal, tenant_id: str | None, aid: str, version: int, expected_latest: int
                        ) -> dict[str, Any]:
        """An old version becomes a **new draft** at the end of the history. The approved version keeps running, and the
        draft needs validation and an independent approval like any other."""
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid)
            self._author(p, tid, a["brand_id"])
            if version == a["latest_version"]:
                raise ClientError(409, "ALREADY_LATEST", "this version is the latest one already")
            defn = self._version(conn, aid, version)["definition"]
        out = self.save_version(p, tid, aid, {"definition": defn, "expected_latest_version": expected_latest})
        with self.db.scoped(tid) as conn:
            self._audit(conn, tid, a["brand_id"], p.actor_id, "automation.version_restored", aid,
                        {"restored_from": version, "version": out["latest_version"]})
        return out

    def test_version(self, p: Principal, tenant_id: str | None, aid: str, version: int, idem: str,
                     executor: Executor | None) -> tuple[dict[str, Any], bool]:
        """A sandbox test run of exactly this version, a draft included: mock providers, no publication, no follow-up
        automation, and it approves nothing. The version is validated first and refused with its issues."""
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid)
            self._author(p, tid, a["brand_id"])
            self._own_property(conn, p, tid, self._named(conn, a))
            executor, worker = self._who_executes(p, tid, a["brand_id"], executor)
            state = self._version(conn, aid, version)["state"]
        if state == "DRAFT":
            res = self.validate_version(p, tid, aid, version)
            if not res["valid"]:
                raise ClientError(409, "VALIDATION_FAILED", "the draft has problems to fix first",
                                  {"issues": res["issues"]})
        elif state not in ("VALIDATED", "APPROVED"):
            raise ClientError(409, "NOT_TESTABLE", f"version {version} is {state}: restore it as a draft first")
        with self.db.scoped(tid) as conn:
            run, created = self._guard_and_queue(conn, p, tid, self._automation(conn, tid, aid), trigger="test",
                                                 idem=f"api:test:{version}:{idem}", account_id=None, version=version)
        if created and executor is not None:
            run = self.execute(p, tid, run["run_id"], executor)
        elif created and worker:
            self._to_worker(tid, run)
        return run, created

    def validate_version(self, p: Principal, tenant_id: str | None, aid: str, version: int) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid)
            self._author(p, tid, a["brand_id"])
            self._own_property(conn, p, tid, self._named(conn, a))
            v = self._version(conn, aid, version)
            res = self._validate(conn, tid, a["brand_id"], v["definition"], a["automation_id"])
            if v["state"] in ("DRAFT", "VALIDATED"):
                conn.execute(text("UPDATE automation_versions SET state=:s, validation=CAST(:val AS jsonb),"
                                  " estimated_cost_microcredits=:e WHERE automation_id=:a AND version=:v"),
                             {"s": "VALIDATED" if res["valid"] else "DRAFT", "val": _json(res),
                              "e": (res["estimate"] or {}).get("ceiling_microcredits"), "a": uuid.UUID(aid),
                              "v": version})
            self._audit(conn, tid, a["brand_id"], p.actor_id, "automation.validated", aid,
                        {"version": version, "valid": res["valid"], "issues": [i["code"] for i in res["issues"]]})
            return {**res, "version": version, "state": "VALIDATED" if res["valid"] else v["state"]}

    @staticmethod
    def _why_not(p: Principal, tid: str, a: Any, v: Any, mine: Collection[str]) -> str | None:
        """Why this person may not approve the version (None: may): the page and the decision ask the same."""
        from brain_nexus.core import approval_decision as AD

        if v["state"] != "VALIDATED":
            return "NOT_OPEN"
        if p.scope.tenant_id != tid or p.scope.brand_id not in (None, a["brand_id"]):
            return "ROLE"
        try:  # never a workload identity
            AD.check_signer(p, human_required=True, roles=APPROVER_ROLES)
        except AD.DecisionRefused:
            return "ROLE"
        return "OWN_WORK" if v["created_by"] in mine else None

    def approve_version(self, p: Principal, tenant_id: str | None, aid: str, version: int, note: str
                        ) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        if is_client(p) or not p.human or not p.roles & APPROVER_ROLES:
            raise ClientError(403, "APPROVER_REQUIRED", "a human approver is required")
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid, lock=True)
            if p.scope.tenant_id != tid or p.scope.brand_id not in (None, a["brand_id"]):
                raise ClientError(403, "SCOPE_DENIED", "approval across client or brand boundaries is refused")
            self._own_property(conn, p, tid, self._named(conn, a))
            v = self._version(conn, aid, version)
            if v["state"] != "VALIDATED":
                raise ClientError(409, "NOT_VALIDATED", "only a validated version can be approved")
            # Mission 39 lane H: the shared signer rule (core.approval_decision): never a workload identity, and one
            # IdP user is one human across actor ids (the version author's other actor id cannot approve either).
            from brain_nexus.core import approval_decision as AD

            try:
                AD.check_signer(p, human_required=True, roles=APPROVER_ROLES)
            except AD.DecisionRefused as e:
                raise ClientError(e.status, e.code, e.message) from None
            if self._why_not(p, tid, a, v, own_accounts(conn, tid, p, [v["created_by"]])):
                raise ClientError(403, "SELF_APPROVAL", "the author of a version cannot approve it")
            res = self._validate(conn, tid, a["brand_id"], v["definition"], a["automation_id"])  # re-validate at approval time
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
            carried = TQ.carry_over(conn, tid, a["brand_id"], aid, v, p.actor_id)  # Mission 48: its list waits in the topic queue
            self._audit(conn, tid, a["brand_id"], p.actor_id, "automation.version_approved", aid,
                        {"version": version, "note": note[:500], "definition_sha256": v["definition_sha256"], **({"subjects_queued": carried} if carried else {})})
        return self.get(p, tid, aid)

    def set_status(self, p: Principal, tenant_id: str | None, aid: str, to: str, expected_version: int
                   ) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        allowed = {"draft": {"active", "archived"}, "active": {"paused", "archived"},
                   "paused": {"active", "archived"}, "archived": set()}
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid, lock=True)
            self._author(p, tid, a["brand_id"])
            self._own_property(conn, p, tid, self._named(conn, a))
            if a["version"] != expected_version:
                raise ClientError(409, "VERSION_CONFLICT", "automation changed since it was read",
                                  {"version": a["version"]})
            if to not in allowed.get(a["status"], set()):
                raise ClientError(409, "INVALID_TRANSITION", f"{a['status']} -> {to} is not allowed")
            if to == "active":
                if not a["approved_version"]:
                    raise ClientError(409, "APPROVAL_REQUIRED", "activate needs an approved version")
                ClientStore.require_executable(conn, tid, brand=a["brand_id"])
                self._toggle_guard(conn, tid, a["brand_id"], a["automation_id"])  # Mission 41 lane H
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
            sids = [str(x) for x in conn.execute(text("SELECT schedule_id FROM automation_schedules WHERE"
                                                      " automation_id=:a"), {"a": uuid.UUID(aid)}).scalars()]
        self._sync(tid, sids)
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
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid)
            self._author(p, tid, a["brand_id"])
            self._own_property(conn, p, tid, {*self._named(conn, a), body.get("account_id")})
            if not body.get("timezone"):  # Mission 45: the local time of the account, else of the brand
                body = {**body, "timezone": SP.local_timezone(conn, tid, a["brand_id"], body.get("account_id"))[0]}
            spec = self._check_spec(body["kind"], body["spec"], body["timezone"])
            if a["status"] == "archived":
                raise ClientError(409, "AUTOMATION_ARCHIVED", "an archived automation cannot be scheduled")
            acc = body.get("account_id")
            self._account_scope(p, [acc])  # Mission 39 lane H
            if acc is not None:
                accounts = self._accounts(conn, tid, a["brand_id"])
                if acc not in accounts or accounts[acc]["status"] in INELIGIBLE_STATUSES:
                    raise ClientError(422, "ACCOUNT_NOT_ELIGIBLE", "account is not an eligible account of the brand")
            sid = uuid.uuid4()
            nxt = S.next_slot(body["kind"], spec, body["timezone"], _now())
            conn.execute(text("INSERT INTO automation_schedules (schedule_id, tenant_id, brand_id, automation_id,"
                              " account_id, kind, spec, timezone, missed_policy, overlap_policy, synthetic, next_run_at,"
                              " created_by) VALUES (:s, :t, :b, :a, :acc, :k, CAST(:sp AS jsonb), :tz, :m, :o, :syn,"
                              " :n, :u)"),
                         {"s": sid, "t": tid, "b": a["brand_id"], "a": uuid.UUID(aid), "acc": acc, "k": body["kind"],
                          "sp": _json(spec), "tz": body["timezone"], "m": body.get("missed_policy", "skip"),
                          "o": body.get("overlap_policy") or "skip", "syn": body["kind"] == "sandbox_interval",
                          "n": nxt, "u": p.actor_id})
            self._audit(conn, tid, a["brand_id"], p.actor_id, "automation.schedule_added", aid,
                        {"schedule_id": str(sid), "kind": body["kind"], "spec": spec, "timezone": body["timezone"],
                         "overlap_policy": body.get("overlap_policy") or "skip"})
        self._sync(tid, [str(sid)])
        return self._schedule_row(tid, str(sid))

    def _check_spec(self, kind: str, spec: dict[str, Any], tz: str) -> dict[str, Any]:
        from brain_nexus.config.environment import DEPLOYED, canonical_env

        if kind == "sandbox_interval" and canonical_env(self.settings.env) in DEPLOYED:
            raise ClientError(422, "SANDBOX_CADENCE_REFUSED", "the sandbox test cadence is refused in deployed"
                              " environments; use an approved daily, weekly or interval schedule")
        try:
            return S.validate_spec(kind, spec, tz)
        except S.ScheduleError as e:
            raise ClientError(422, "SCHEDULE_INVALID", str(e)) from None

    @staticmethod
    def _shown_schedule(conn: Connection, tid: str, s: Any, automation_status: str) -> dict[str, Any]:
        """The schedule as a page shows it: the real next time and, after a missed one, which and why (``missed``)."""
        out: dict[str, Any] = {**s, "missed": None, "last_skipped": None}
        if s["status"] == "active" and automation_status == "active":
            last = conn.execute(text(
                "SELECT slot, outcome, reason FROM automation_schedule_fires WHERE tenant_id=:t AND schedule_id=:s AND"
                " source <> 'manual' ORDER BY slot DESC, created_at DESC LIMIT 1"),
                {"t": tid, "s": s["schedule_id"]}).mappings().first()
            if last is not None and last["outcome"] == "skipped" and last["reason"] != "MISSED_SLOT":  # Mission 48: it runs, but the last time started nothing
                out["last_skipped"] = row({"at": last["slot"], "code": last["reason"], "why": EXPLAIN.get(last["reason"] or "", "a check refused this start")})
            try:
                out |= S.next_start(s, last, _now())
            except (S.ScheduleError, KeyError, ValueError, TypeError):  # an unreadable old rule is shown as stored
                pass
        if out["missed"]:
            out["missed"] = row(out["missed"])
        return row(out)

    def _schedule_row(self, tid: str, sid: str) -> dict[str, Any]:
        with self.db.scoped(tid) as conn:
            return row(conn.execute(text("SELECT * FROM automation_schedules WHERE tenant_id=:t AND schedule_id=:s"),
                                    {"t": tid, "s": uuid.UUID(sid)}).mappings().one())

    def _lock_schedule(self, conn: Connection, tid: str, sid: str) -> Any:
        try:
            suid = uuid.UUID(sid)
        except ValueError:
            raise ClientError(404, "SCHEDULE_NOT_FOUND", "schedule not found") from None
        s = conn.execute(text("SELECT * FROM automation_schedules WHERE tenant_id=:t AND schedule_id=:s FOR UPDATE"),
                         {"t": tid, "s": suid}).mappings().first()
        if s is None:
            raise ClientError(404, "SCHEDULE_NOT_FOUND", "schedule not found")
        return s

    # ---- Mission 38: Temporal sync ----------------------------------------------------------------------------
    def _sync(self, tid: str, sids: list[str]) -> list[dict[str, Any]]:
        """DB -> Temporal for these schedules (after commit). Never fails the caller: the result is written to
        ``temporal_state`` and ``reconcile`` repairs anything left in ``error``/``pending``."""
        from brain_nexus.workflows.automation import temporal_schedules as TS

        if not sids:
            return []
        if not TS.scheduler_config().sync_enabled:
            return []
        rows = self._sync_rows(tid, sids)
        res = TS.sync_rows(rows)
        self._record_sync(tid, res)
        return res

    def _sync_rows(self, tid: str, sids: list[str] | None) -> list[tuple[dict[str, Any], str]]:
        with self.db.scoped(tid) as conn:
            q = ("SELECT s.*, a.status AS a_status FROM automation_schedules s JOIN automations a"
                 " ON a.automation_id = s.automation_id WHERE s.tenant_id=:t")
            args: dict[str, Any] = {"t": tid}
            if sids is not None:
                q += " AND s.schedule_id = ANY(:ids)"
                args["ids"] = [uuid.UUID(x) for x in sids]
            out = []
            for r in conn.execute(text(q + " ORDER BY s.created_at"), args).mappings():
                d = dict(r)
                out.append((d, d.pop("a_status")))
            return out

    def _record_sync(self, tid: str, res: list[dict[str, Any]]) -> None:
        with self.db.scoped(tid) as conn:
            for x in res:
                conn.execute(text("UPDATE automation_schedules SET temporal_state=:st, temporal_error=CAST(:e AS text),"
                                  " temporal_synced_at = CASE WHEN CAST(:e AS text) IS NULL THEN now() ELSE temporal_synced_at END"
                                  " WHERE tenant_id=:t AND schedule_id=:s"),
                             {"st": x["state"], "e": x["error"], "t": tid, "s": uuid.UUID(x["schedule_id"])})

    def reconcile(self, p: Principal, tenant_id: str | None) -> dict[str, Any]:
        """Repair DB <-> Temporal drift for the caller's client (human tenant_admin or the client's runner)."""
        from brain_nexus.workflows.automation import temporal_schedules as TS

        tid = target_tenant(p, tenant_id)
        if p.scope.tenant_id != tid:
            raise ClientError(403, "SCOPE_DENIED", "reconcile runs only inside its own client")
        if not ((p.human and "tenant_admin" in p.roles and not is_client(p)) or RUNNER_ROLE in p.roles):
            raise ClientError(403, "FORBIDDEN", "a human tenant_admin or the automation_runner is required")
        require_whole_brand(p)
        rows = self._sync_rows(tid, None)
        try:
            rep = TS.reconcile(tid, rows)
        except Exception as e:  # noqa: BLE001 - Temporal unreachable: nothing changed, reported as such
            raise ClientError(503, "TEMPORAL_UNAVAILABLE", f"Temporal is not reachable ({type(e).__name__})"
                              ) from None
        self._record_sync(tid, [x for x in rep["items"] if x["schedule_id"] in {str(r["schedule_id"]) for r, _ in rows}])
        with self.db.scoped(tid) as conn:
            self._audit(conn, tid, None, p.actor_id, "automation.scheduler_reconciled", tid,
                        {k: rep[k] for k in ("created", "updated", "deleted", "absent")} | {"errors": len(rep["errors"])})
        return rep

    def schedule_state(self, p: Principal, tenant_id: str | None, sid: str) -> dict[str, Any]:
        """DB state + Temporal state (present/paused/absent, next action times, recent actions) + recent fires."""
        from brain_nexus.workflows.automation import temporal_schedules as TS

        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            try:
                s = conn.execute(text("SELECT * FROM automation_schedules WHERE tenant_id=:t AND schedule_id=:s"),
                                 {"t": tid, "s": uuid.UUID(sid)}).mappings().first()
            except ValueError:
                s = None
            if s is None or p.scope.brand_id not in (None, s["brand_id"]):
                raise ClientError(404, "SCHEDULE_NOT_FOUND", "schedule not found")
            db = self._shown_schedule(conn, tid, s, conn.execute(text(
                "SELECT status FROM automations WHERE tenant_id=:t AND automation_id=:a"),
                {"t": tid, "a": s["automation_id"]}).scalar_one())
        cfg = TS.scheduler_config()
        temporal = (TS.describe_schedule(tid, sid) if cfg.sync_enabled else
                    {"temporal_schedule_id": TS.temporal_schedule_id(tid, sid), "state": "sync_disabled",
                     "next_action_times": [], "recent_actions": []})
        # The clock still lists a time that passed while it was off; that one is said under "missed", never as next.
        temporal = {**temporal, "next_action_times": S.still_ahead(temporal.get("next_action_times"), _now())}
        return {"schedule": db, "temporal": temporal, "fires": self.fires(p, tid, sid, limit=10)["items"],
                "in_sync": temporal.get("state") == ({"active": "present", "paused": "paused",
                                                      "archived": "absent"}[db["status"]]),
                "synthetic": True}

    def fires(self, p: Principal, tenant_id: str | None, sid: str, *, limit: int = 50, offset: int = 0
              ) -> dict[str, Any]:
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            try:
                s = conn.execute(text("SELECT brand_id FROM automation_schedules WHERE tenant_id=:t AND"
                                      " schedule_id=:s"), {"t": tid, "s": uuid.UUID(sid)}).mappings().first()
            except ValueError:
                s = None
            if s is None or p.scope.brand_id not in (None, s["brand_id"]):
                raise ClientError(404, "SCHEDULE_NOT_FOUND", "schedule not found")
            args = {"t": tid, "s": uuid.UUID(sid), "lim": max(1, min(limit, 200)), "off": max(0, offset)}
            total = conn.execute(text("SELECT count(*) FROM automation_schedule_fires WHERE tenant_id=:t AND"
                                      " schedule_id=:s"), args).scalar_one()
            items = [row(r) for r in conn.execute(text(
                "SELECT * FROM automation_schedule_fires WHERE tenant_id=:t AND schedule_id=:s ORDER BY slot DESC,"
                " created_at DESC LIMIT :lim OFFSET :off"), args).mappings()]
        for it in items:
            it["explanation"] = EXPLAIN.get(it.get("reason") or "")
        return {"items": wire_times(items), "total": total, "limit": args["lim"], "offset": args["off"]}

    def patch_schedule(self, p: Principal, tenant_id: str | None, sid: str, body: dict[str, Any]) -> dict[str, Any]:
        """Versioned schedule update (``expected_version``); re-synced to Temporal. Archived schedules are terminal."""
        tid = target_tenant(p, tenant_id)
        changes = {k: body[k] for k in SCHEDULE_FIELDS if k in body and body[k] is not None}
        if "account_id" in body and body["account_id"] is None and body.get("clear_account"):
            changes["account_id"] = None
        if not changes:
            raise ClientError(422, "VALIDATION_FAILED", "nothing to change")
        self._account_scope(p, [changes.get("account_id")])  # Mission 39 lane H
        with self.db.scoped(tid) as conn:
            s = self._lock_schedule(conn, tid, sid)
            self._author(p, tid, s["brand_id"])
            named = self._named(conn, self._automation(conn, tid, str(s["automation_id"])))
            for acc in (s["account_id"], changes.get("account_id", s["account_id"])):  # what it was and what it becomes
                self._own_property(conn, p, tid, {*named, acc})
            if s["version"] != body["expected_version"]:
                raise ClientError(409, "VERSION_CONFLICT", "schedule changed since it was read",
                                  {"version": s["version"]})
            if s["status"] == "archived":
                raise ClientError(409, "SCHEDULE_ARCHIVED", "an archived schedule is terminal")
            kind = changes.get("kind", s["kind"])
            if (kind == "sandbox_interval") != (s["kind"] == "sandbox_interval"):
                raise ClientError(422, "SCHEDULE_INVALID", "a sandbox test cadence cannot become a real schedule or"
                                  " the reverse; create a new schedule")
            tz = changes.get("timezone", s["timezone"])
            spec = self._check_spec(kind, changes.get("spec", s["spec"]), tz)
            if changes.get("account_id"):
                accounts = self._accounts(conn, tid, s["brand_id"])
                acc = accounts.get(changes["account_id"])
                if acc is None or acc["status"] in INELIGIBLE_ACCOUNT:
                    raise ClientError(422, "ACCOUNT_NOT_ELIGIBLE", "account is not an eligible account of the brand")
            nxt = S.next_slot(kind, spec, tz, _now())
            conn.execute(text(
                "UPDATE automation_schedules SET kind=:k, spec=CAST(:sp AS jsonb), timezone=:tz, missed_policy=:m,"
                " overlap_policy=:o, account_id=:acc, next_run_at=:n, temporal_state='pending', version=version+1,"
                " updated_at=now() WHERE schedule_id=:s"),
                {"k": kind, "sp": _json(spec), "tz": tz, "m": changes.get("missed_policy", s["missed_policy"]),
                 "o": changes.get("overlap_policy", s["overlap_policy"]),
                 "acc": changes["account_id"] if "account_id" in changes else s["account_id"], "n": nxt,
                 "s": s["schedule_id"]})
            self._audit(conn, tid, s["brand_id"], p.actor_id, "automation.schedule_updated", str(s["automation_id"]),
                        {"schedule_id": sid, "changed": sorted(changes), "from_version": s["version"]})
        self._sync(tid, [sid])
        return self._schedule_row(tid, sid)

    def trigger_schedule(self, p: Principal, tenant_id: str | None, sid: str, idem: str,
                         executor: Executor | None) -> tuple[dict[str, Any], bool]:
        """Manual "run now" for a schedule: the existing manual run path (human author, brand-scoped principal,
        every guard), recorded in the schedule's fire history with source ``manual``."""
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            try:
                s = conn.execute(text("SELECT * FROM automation_schedules WHERE tenant_id=:t AND schedule_id=:s"),
                                 {"t": tid, "s": uuid.UUID(sid)}).mappings().first()
            except ValueError:
                s = None
            if s is None or p.scope.brand_id not in (None, s["brand_id"]):
                raise ClientError(404, "SCHEDULE_NOT_FOUND", "schedule not found")
            if s["status"] == "archived":
                raise ClientError(409, "SCHEDULE_ARCHIVED", "an archived schedule is terminal")
        run, created = self.start_run(p, tid, str(s["automation_id"]),
                                      {"trigger": "manual", "account_id": s["account_id"]},
                                      f"sched-trigger:{sid}:{idem}", executor, schedule_id=s["schedule_id"])
        if created:
            slot = datetime.fromisoformat(str(run["created_at"]).replace("Z", "+00:00"))
            with self.db.scoped(tid) as conn:
                self._record_fire(conn, tid, s, slot, "manual", _fire_outcome(run.get("status")),
                                  run.get("error_code"), run["run_id"], run.get("status"), None, {"actor": p.actor_id})
        return run, created

    def _record_fire(self, conn: Connection, tid: str, s: Any, slot: datetime, source: str, outcome: str,
                     reason: str | None, run_id: Any, run_status: str | None, workflow_id: str | None,
                     detail: dict[str, Any] | None = None) -> None:
        conn.execute(text(
            "INSERT INTO automation_schedule_fires (fire_id, tenant_id, brand_id, schedule_id, automation_id, slot,"
            " source, outcome, reason, run_id, run_status, workflow_id, detail) VALUES (:f, :t, :b, :s, :a, :sl, :src,"
            " :o, :r, :run, :rs, :w, CAST(:d AS jsonb)) ON CONFLICT (tenant_id, schedule_id, slot, source) DO UPDATE"
            " SET attempts = least(automation_schedule_fires.attempts + 1, 100),"
            " outcome = CASE WHEN EXCLUDED.outcome = 'duplicate' THEN automation_schedule_fires.outcome"
            "                ELSE EXCLUDED.outcome END,"
            " reason = CASE WHEN EXCLUDED.outcome = 'duplicate' THEN automation_schedule_fires.reason"
            "               ELSE EXCLUDED.reason END,"
            " run_id = coalesce(EXCLUDED.run_id, automation_schedule_fires.run_id),"
            " run_status = coalesce(EXCLUDED.run_status, automation_schedule_fires.run_status),"
            " workflow_id = coalesce(EXCLUDED.workflow_id, automation_schedule_fires.workflow_id),"
            " detail = jsonb_set(automation_schedule_fires.detail || EXCLUDED.detail, '{history}',"
            "   (coalesce(automation_schedule_fires.detail->'history', '[]'::jsonb) || jsonb_build_array("
            "     jsonb_build_object('outcome', automation_schedule_fires.outcome,"
            "                        'reason', automation_schedule_fires.reason,"
            "                        'at', automation_schedule_fires.updated_at)))),"
            " updated_at = now()"),
            {"f": uuid.uuid4(), "t": tid, "b": s["brand_id"], "s": s["schedule_id"], "a": s["automation_id"],
             "sl": slot, "src": source, "o": outcome, "r": reason, "run": uuid.UUID(str(run_id)) if run_id else None,
             "rs": run_status, "w": workflow_id, "d": _json(detail or {})})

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
            self._own_property(conn, p, tid, {*self._named(conn, self._automation(conn, tid, str(s["automation_id"]))), s["account_id"]})
            if s["version"] != expected_version:
                raise ClientError(409, "VERSION_CONFLICT", "schedule changed since it was read",
                                  {"version": s["version"]})
            if s["status"] == "archived":
                raise ClientError(409, "SCHEDULE_ARCHIVED", "an archived schedule is terminal")
            nxt = s["next_run_at"]
            resume = to == "active" and s["status"] != "active"
            if resume:  # Mission 41 lane H: an owner OFF of the scope refuses a resume (ON never resumes by itself)
                self._toggle_guard(conn, tid, s["brand_id"], str(s["automation_id"]))
            if resume:  # resume: never back-fill the paused period
                if s["kind"] == "sandbox_interval":
                    self._check_spec(s["kind"], s["spec"], s["timezone"])
                nxt = S.next_slot(s["kind"], s["spec"], s["timezone"], _now())
            # Mission 40 PB: a human pause of a cascade-paused schedule makes it a human pause (cause cleared), so
            # lifting the cascade later never resumes it (core.schedule_resume only resumes CASCADE:* rows).
            human_hold = to == "paused" and str(s["status_reason"] or "").startswith("CASCADE:")
            conn.execute(text("UPDATE automation_schedules SET status=:st, next_run_at=:n, version=version+1,"
                              " consecutive_failures = CASE WHEN :res THEN 0 ELSE consecutive_failures END,"
                              " status_reason = CASE WHEN :res OR :hold THEN NULL ELSE status_reason END,"
                              " temporal_state='pending', updated_at=now() WHERE schedule_id=:s"),
                         {"st": to, "n": nxt, "s": uuid.UUID(sid), "res": resume, "hold": human_hold})
            self._audit(conn, tid, s["brand_id"], p.actor_id, f"automation.schedule_{to}", str(s["automation_id"]),
                        {"schedule_id": sid, **({"replaced_cascade_cause": s["status_reason"]} if human_hold else {})})
        self._sync(tid, [sid])
        return self._schedule_row(tid, sid)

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
            self._say_whose(conn, p, tid, items)
            held = {} if is_client(p) else held_why(conn, tid, [it["run_id"] for it in items if it["status"] == "held" and not it["error_code"]])
        for it in items:
            if it["run_id"] in held:  # the list says the same reason as the run's own page
                it["error_code"], why = held[it["run_id"]]
                it["detail"] = {**(it.get("detail") or {}), "error": why}
        for it in items:  # Mission 40 PB: start delay vs the nominal slot and run duration (None = not reported)
            it["timing"] = run_timing(it)
        return {"items": [for_reader(p, it) for it in items], "total": total, "limit": args["lim"], "offset": args["off"]}

    # ---- Mission 40 PB: budgets (one definition for the guard and the preflight) --------------------------------
    def _budget_checks(self, conn: Connection, tid: str, a: dict[str, Any], defn: dict[str, Any], ceiling: int,
                       account_ids: list[str], *, test: bool, lim: dict[str, Any]) -> list[dict[str, Any]]:
        """Every limit that bounds one more run, in the guard's order: account budget(s), automation monthly
        budget, automation runs per day, brand monthly budget (``brands.settings.monthly_budget_microcredits``),
        client credits of the month, client spending limit. Month-to-date sums are the reserved ceilings of runs not cancelled / skipped."""
        out: list[dict[str, Any]] = []

        def money(scope: str, ref: str | None, code: str, message: str, limit: int, used: int, key: str
                  ) -> dict[str, Any]:
            return {"scope": scope, "ref": ref, "code": code, "status": 402, "message": message, "limit": int(limit),
                    "reserved": int(used), "ceiling": ceiling, "remaining": max(0, int(limit) - int(used)),
                    "fits": used + ceiling <= limit, "details": {"used": int(used), "ceiling": ceiling, key: int(limit)}}

        accounts = self._accounts(conn, tid, a["brand_id"]) if account_ids else {}
        for acc_id in account_ids:
            acc = accounts.get(acc_id)
            if acc is None or acc["budget_microcredits"] is None:
                continue
            used = conn.execute(text(
                "SELECT coalesce(sum(estimated_cost_microcredits), 0) FROM automation_runs WHERE tenant_id=:t"
                " AND account_id=:acc AND status NOT IN ('cancelled','skipped')"
                " AND created_at >= date_trunc('month', now())"), {"t": tid, "acc": acc_id}).scalar_one()
            out.append(money("account", acc_id, "ACCOUNT_BUDGET_EXCEEDED", "the account's monthly budget would be"
                             " exceeded", acc["budget_microcredits"], used, "budget"))
        dset = (defn.get("settings") or {}) if not test else {}
        bl = {**(dset.get("budget_limits") or {}), "monthly_microcredits": dset.get("monthly_budget_microcredits")}
        if bl.get("monthly_microcredits") is not None:
            used = conn.execute(text(
                "SELECT coalesce(sum(estimated_cost_microcredits), 0) FROM automation_runs WHERE tenant_id=:t"
                " AND automation_id=:a AND status NOT IN ('cancelled','skipped') AND trigger <> 'test'"
                " AND created_at >= date_trunc('month', now())"),
                {"t": tid, "a": uuid.UUID(a["automation_id"])}).scalar_one()
            out.append(money("automation", a["automation_id"], "AUTOMATION_MONTHLY_BUDGET_EXCEEDED",
                             "the automation's monthly budget limit would be exceeded", bl["monthly_microcredits"],
                             used, "limit"))
        if bl.get("max_runs_per_day"):
            today = conn.execute(text(
                "SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND automation_id=:a AND trigger <> 'test'"
                " AND status NOT IN ('cancelled','skipped') AND created_at >= date_trunc('day', now())"),
                {"t": tid, "a": uuid.UUID(a["automation_id"])}).scalar_one()
            out.append({"scope": "automation_runs_per_day", "ref": a["automation_id"],
                        "code": "AUTOMATION_DAILY_RUN_LIMIT", "status": 429,
                        "message": "the automation reached its runs-per-day limit", "limit": int(bl["max_runs_per_day"]),
                        "reserved": int(today), "ceiling": 1,
                        "remaining": max(0, int(bl["max_runs_per_day"]) - int(today)),
                        "fits": today < bl["max_runs_per_day"], "details": {"max_runs_per_day": bl["max_runs_per_day"]}})
        brand_budget = brand_monthly_budget(conn.execute(text(
            "SELECT settings FROM brands WHERE tenant_id=:t AND brand_id=:b"), {"t": tid, "b": a["brand_id"]}).scalar())
        if brand_budget is not None:
            used = conn.execute(text(
                "SELECT coalesce(sum(estimated_cost_microcredits), 0) FROM automation_runs WHERE tenant_id=:t"
                " AND brand_id=:b AND status NOT IN ('cancelled','skipped')"
                " AND created_at >= date_trunc('month', now())"), {"t": tid, "b": a["brand_id"]}).scalar_one()
            out.append(money("brand", a["brand_id"], "BRAND_BUDGET_EXCEEDED", "the brand's monthly budget would be"
                             " exceeded", brand_budget, used, "limit"))
        credits = lim.get("credit_allocation_microcredits") or 0
        sub = None if test else subscriptions.advance(conn, tid)
        if sub is not None and sub["state"] != "expired":  # its wallet decides (``hold_piece``), not the monthly allocation
            credits, free = 0, wallet.available(conn, tid)
            need = int(sub["charges"].get(D.FORMAT_PIPELINE.get((defn.get("settings") or {}).get("content_format") or "")) or 0)
            out.append({"scope": "client_credits", "ref": tid, "code": "CLIENT_CREDITS_USED_UP", "status": 402,
                        "message": "the client's credits are not enough for this piece", "limit": free, "reserved": 0, "ceiling": need,
                        "remaining": free, "fits": need <= free, "details": {"needed": need, "available": free}})
            room = brand_limits.left(conn, tid, a["brand_id"])
            if room is not None:
                out.append({"scope": "brand_credits", "ref": a["brand_id"], "code": "BRAND_CREDITS_USED_UP", "status": 402,
                            "message": "the brand has reached its limit of credits for this month", "limit": room, "reserved": 0, "ceiling": need,
                            "remaining": room, "fits": need <= room, "details": {"needed": need, "available": room}})
        if lim["spend_limit_microcredits"] or credits:
            used = conn.execute(text(
                "SELECT coalesce(sum(estimated_cost_microcredits), 0) FROM automation_runs WHERE tenant_id=:t"
                " AND status NOT IN ('cancelled','skipped') AND created_at >= date_trunc('month', now())"),
                {"t": tid}).scalar_one()
            # Mission 45: the credits a client gets for a month are used here, where a run sets its limit aside. 0 = none
            # given, no limit (like the spending limit). Real money has its own budget at the provider gateway.
            if credits:
                out.append(money("client_credits", tid, "CLIENT_CREDITS_USED_UP", "the client's credits for this month"
                                 " would not be enough", credits, used, "credits"))
            if lim["spend_limit_microcredits"]:
                out.append(money("client", tid, "CLIENT_SPEND_LIMIT_EXCEEDED", "the client's monthly spending limit"
                                 " would be exceeded", lim["spend_limit_microcredits"], used, "limit"))
        return out

    def budget(self, p: Principal, tenant_id: str | None, aid: str, *, account_id: str | None = None
               ) -> dict[str, Any]:
        """Budget preflight: would one more run of this automation be admitted? Read-only (nothing reserved); the
        same checks, in the same order, as the execution guard. The per-run reservation is the validated ceiling of
        the approved version (else the latest validated one, which a test run would use)."""
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid)
            self._scoped_check(p, a)
            version, test = a["approved_version"], False
            if not version:
                version = conn.execute(text("SELECT max(version) FROM automation_versions WHERE automation_id=:a AND"
                                            " state IN ('VALIDATED','APPROVED')"), {"a": uuid.UUID(aid)}).scalar()
                test = True
            out: dict[str, Any] = {"automation_id": aid, "version": version, "basis": "test" if test else "approved",
                                   "ceiling_microcredits": None, "checks": [], "fits": None, "refusal_code": None,
                                   "reservation": "each run reserves its ceiling before execution; nothing is"
                                                  " reserved by this preflight", "synthetic": True}
            if version is None:
                out["refusal_code"] = "NOT_VALIDATED"
                return out
            v = self._version(conn, aid, version)
            res = self._validate(conn, tid, a["brand_id"], v["definition"])
            if not res["valid"] or not res.get("estimate"):
                out["refusal_code"] = "VALIDATION_FAILED"
                return out
            ceiling = res["estimate"]["ceiling_microcredits"]
            if account_id is not None:
                self._account_scope(p, [account_id])
                accounts = [account_id]
            else:
                sched = {r for r in conn.execute(text(
                    "SELECT DISTINCT account_id FROM automation_schedules WHERE tenant_id=:t AND automation_id=:a"
                    " AND status <> 'archived' AND account_id IS NOT NULL"), {"t": tid, "a": uuid.UUID(aid)}).scalars()}
                accounts = sorted(self._defn_accounts(v["definition"]) | sched)
            checks = self._budget_checks(conn, tid, a, v["definition"], ceiling, accounts, test=test,
                                         lim=self._limits(conn, tid))
        first = next((c for c in checks if not c["fits"]), None)
        out.update(ceiling_microcredits=ceiling, fits=first is None, refusal_code=first["code"] if first else None,
                   checks=[{k: c[k] for k in ("scope", "ref", "code", "limit", "reserved", "ceiling", "remaining",
                                               "fits")} for c in checks])
        return out

    def _guard_and_queue(self, conn: Connection, p: Principal, tid: str, a: dict[str, Any], *, trigger: str,
                         idem: str, account_id: str | None, schedule_id: Any = None,
                         scheduled_for: datetime | None = None, attempt: int = 1, topic: str | None = None,
                         event: dict[str, Any] | None = None, version: int | None = None, priority: int | None = None,
                         repeats: dict[str, Any] | None = None) -> tuple[dict[str, Any], bool]:
        """Every execution guard, under the per-client row lock. Returns (run, created). Mission 43: ``topic`` fixes
        the run's topic (a content request, or a retry of the same topic); ``event`` records what started it;
        ``version`` picks the version of a **test** run (any other run takes the approved one). ``repeats`` (Mission 48): the run this one is a
        further attempt of; with ``topic`` it keeps the subject that run took from the topic queue, else it takes the next one."""
        lim = self._limits(conn, tid, lock=True)  # serializes concurrent run creation per client
        dup = conn.execute(text("SELECT * FROM automation_runs WHERE tenant_id=:t AND idempotency_key=:k"),
                           {"t": tid, "k": idem}).mappings().first()
        if dup is not None:
            return row(dup), False
        test = trigger == "test"
        ClientStore.require_executable(conn, tid, synthetic_test=test, brand=a["brand_id"])
        bst = conn.execute(text("SELECT status FROM brands WHERE brand_id=:b"), {"b": a["brand_id"]}).scalar()
        if bst != "active":
            raise ClientError(409, "BRAND_NOT_ACTIVE", f"brand is {bst}")
        TK.ensure_row(conn, tid, a["brand_id"])  # Mission 38: manual takeover fence (QA501-Q01-02)
        fence = TK.state(conn, tid, a["brand_id"])
        if fence["active"]:
            raise ClientError(409, TK.ACTIVE, "a human has taken manual control of this brand",
                              {"fence": int(fence["fence"])})
        self._toggle_guard(conn, tid, a["brand_id"], a["automation_id"])  # Mission 41 lane H (QA501-Q03-03)
        prop = self._property_guard(conn, tid, a["brand_id"], account_id, test=test)
        if not test and (why := ran_out(conn, tid, a["brand_id"])) is not None:  # Mission 45 (T25)
            raise ClientError(409, why, "something this client's work depends on ran out and its renewal is not recorded")
        if test and version is not None:
            if self._version(conn, a["automation_id"], version)["state"] not in ("VALIDATED", "APPROVED"):
                raise ClientError(409, "NOT_VALIDATED", "a test run needs a validated version")
        elif test:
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
        if trigger == "schedule" and conn.execute(text(  # Mission 47: one piece waits for the budget, not one more with each slot
                "SELECT 1 FROM automation_runs WHERE tenant_id=:t AND automation_id=:a AND status='queued' AND error_code=:e LIMIT 1"),
                {"t": tid, "a": uuid.UUID(str(a["automation_id"])), "e": WAIT}).first() is not None:
            raise ClientError(409, WAIT, EXPLAIN[WAIT])
        v = self._version(conn, a["automation_id"], version)
        targets = self._defn_accounts(v["definition"])
        if account_id is None and len(targets) == 1:  # the one account this automation is for (Mission 44, D-38)
            account_id = next(iter(targets))
        self._account_scope(p, self._defn_accounts(v["definition"]) | {account_id} if account_id else
                            self._defn_accounts(v["definition"]))  # Mission 39 lane H
        res = self._validate(conn, tid, a["brand_id"], v["definition"], a["automation_id"])
        if not res["valid"]:
            raise ClientError(409, "VALIDATION_FAILED", "the definition no longer validates", {"issues": res["issues"]})
        ceiling = res["estimate"]["ceiling_microcredits"]
        if account_id is not None:
            acc = self._accounts(conn, tid, a["brand_id"]).get(account_id)
            if acc is None or acc["status"] in INELIGIBLE_STATUSES:
                raise ClientError(409, "ACCOUNT_NOT_ELIGIBLE", "account is disabled, archived or not in the brand")
        # Mission 40 PB: one ordered list of budget checks, shared with the budget preflight (``budget``); the run's
        # ceiling is reserved by the INSERT below, so the next run's month-to-date sums already include it.
        for chk in self._budget_checks(conn, tid, a, v["definition"], ceiling, [account_id] if account_id else [],
                                       test=test, lim=lim):
            if not chk["fits"]:
                raise ClientError(chk["status"], chk["code"], chk["message"], chk["details"])
        active = conn.execute(text("SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND status='running'"),
                              {"t": tid}).scalar_one()
        status = "queued"
        if active >= lim["max_concurrent_runs"] and trigger not in ("schedule", "event"):  # those wait in the queue
            raise ClientError(429, "CONCURRENCY_LIMIT", "the client's concurrent-run limit is reached",
                              {"max_concurrent_runs": lim["max_concurrent_runs"]})
        rid = uuid.uuid4()
        plan = D.compile_plan(v["definition"], res)
        house_language(conn, tid, a["brand_id"], v["definition"], plan)
        if plan.get("narration"):  # Mission 39 lane J: voice consent recorded per run (re-checked before any request)
            nar = plan["narration"]
            if nar.get("voice_id") and nar["requested_provider"] == "elevenlabs":
                from brain_nexus.media import voice_tasks
                from brain_nexus.media.studio_library import in_force_in

                why = voice_tasks.consent_problem(nar["voice_id"], brand_id=a["brand_id"], language=nar["language"],
                                                  use="narration", consents=in_force_in(conn, tid, a["brand_id"])[1])
                nar["consent"] = "IN_FORCE" if why is None else why.split(":", 1)[0]
                if why is not None:
                    nar["consent_note"] = why.split(":", 1)[1].strip()
        n = conn.execute(text("SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND automation_id=:a"
                              " AND trigger <> 'test'"), {"t": tid, "a": uuid.UUID(a["automation_id"])}).scalar_one()
        requested_format = (event or {}).get("content_format")
        if R.route(plan, trigger=trigger, event=(event or {}).get("event"), at=scheduled_for or _now(),
                   run_number=int(n) + 1, requested_format=requested_format).get("hold"):
            raise ClientError(409, "ROUTED_TO_HOLD", f"the routing rule {plan['routing']['rule']!r} holds this run for a person")
        if not requested_format and not ((plan.get("routing") or {}).get("then") or {}).get("content_format"):
            self._learned_format(tid, a, plan, conn)
        if requested_format and D.FORMAT_PIPELINE.get(requested_format) != plan["pipeline"]:
            raise ClientError(409, "REQUEST_FORMAT_UNSUPPORTED", "this automation does not produce the requested format")
        if event is not None:
            plan["event_context"] = {k: v for k, v in event.items() if v is not None}
        queued: dict[str, Any] | None = None  # Mission 48: the subject this run takes from the topic queue
        if topic is not None and (was := ((repeats or {}).get("detail") or {}).get("plan", {}).get("queued_topic")) is not None:
            queued = TQ.again(conn, tid, was["topic_id"], repeats["run_id"])
            topic = None  # somebody took it out, or another run has it: this attempt takes the next one
        if topic is not None:
            plan["topic_hint"] = plan["pipeline_inputs"]["topic"] = topic
            plan.pop("topic_selection", None)
        elif queued is not None or (not plan.get("topic_selection") and (plan.get("topic_from") == "queue" or plan.get("topic_rotation"))):
            queued = self._subject_of_run(conn, tid, a, plan, prop, int(n), test=test, queued=queued)
        elif plan.get("topic_rotation"):  # the n-th non-test run takes topic n, or the next one that is not nearly planned already
            from brain_nexus.agents.central_brain import topic_choice

            made = ((plan.get("routing") or {}).get("then") or {}).get("content_format")
            busy = [] if test else topic_choice.planned_on(conn, tid, a["brand_id"], D.FORMAT_PIPELINE.get(made or "", plan["pipeline"]))
            at, passed = topic_choice.next_open(plan["topic_rotation"], int(n), busy)
            plan["topic_hint"] = plan["pipeline_inputs"]["topic"] = plan["topic_rotation"][at]
            plan["topic_rotation_index"] = at
            if passed:
                plan["topics_passed_over"] = passed
        if not test:  # Mission 45: the client's credits for this piece are held in the same transaction
            platform = self._accounts(conn, tid, a["brand_id"])[account_id]["platform"] if account_id is not None else None
            routed = ((plan.get("routing") or {}).get("then") or {}).get("content_format")
            subscriptions.hold_piece(conn, tid, a["brand_id"], idem, D.FORMAT_PIPELINE.get(routed or "", plan["pipeline"]), p.actor_id,
                                     work_kind="automation_run", platform=platform)
        conn.execute(text(
            "INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id, automation_version, schedule_id,"
            " account_id, trigger, scheduled_for, idempotency_key, status, estimated_cost_microcredits, attempt,"
            " detail, created_by, priority) VALUES (:r, :t, :b, :a, :v, :s, :acc, :tr, :sf, :k, :st, :e, :at,"
            " CAST(:d AS jsonb), :u, :pr)"),
            {"r": rid, "t": tid, "b": a["brand_id"], "a": uuid.UUID(a["automation_id"]), "v": version,
             "s": schedule_id, "acc": account_id, "tr": trigger, "sf": scheduled_for, "k": idem, "st": status,
             "e": ceiling, "at": attempt, "u": p.actor_id,
             "pr": PL.priority_of(trigger, event) if priority is None else priority,  # Mission 45 (T09)
             "d": _json({"plan": plan, "warnings": res["warnings"], "takeover_fence": int(fence["fence"])})})
        self._audit(conn, tid, a["brand_id"], p.actor_id, "automation.run_queued", str(rid),
                    {"automation_id": a["automation_id"], "version": version, "trigger": trigger,
                     "ceiling_microcredits": ceiling, "idempotency_key": idem})
        if queued is not None and not test:
            TQ.take(conn, queued["topic_id"], rid)
        r = conn.execute(text("SELECT * FROM automation_runs WHERE run_id=:r"), {"r": rid}).mappings().one()
        return row(r), True

    @staticmethod
    def _subject_of_run(conn: Connection, tid: str, a: dict[str, Any], plan: dict[str, Any], prop: str, n: int, *, test: bool,
                        queued: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Mission 48 (B-18): the subject of this run, written into its plan: the next approved one of the topic queue. An automation with a list has its
        list there and goes round it again as before when nothing is left; what a person took out of the queue does not come back. Without a subject the
        run is refused with a plain reason. A test only looks and uses nothing up."""
        from brain_nexus.agents.central_brain import topic_choice

        aid, brand, listed = str(a["automation_id"]), a["brand_id"], plan.get("topic_rotation") or []
        made = ((plan.get("routing") or {}).get("then") or {}).get("content_format")
        pipeline, passed = D.FORMAT_PIPELINE.get(made or "", plan["pipeline"]), []
        if queued is None:
            if not test:
                TQ.tidy(conn, tid, brand, planned=False)
            queued, passed = TQ.pick(conn, tid, brand, aid, pipeline=pipeline, language=plan["context_only"]["language"], properties=[prop],
                                     bound=plan.get("topic_from") != "queue", peek=test)
        if queued is not None:
            plan["topic_hint"] = plan["pipeline_inputs"]["topic"] = queued["subject"]
            plan["queued_topic"] = {k: queued[k] for k in ("topic_id", "source", "reason", "refs", "proposed_by", "decided_by")}
            if queued["subject"] in listed:
                plan["topic_rotation_index"] = listed.index(queued["subject"])
        else:
            out = TQ.struck(conn, tid, brand, aid) if listed else set()
            listed = [t for t in listed if topic_choice.topic_key(t) not in out]
            if listed:  # the n-th non-test run takes topic n, or the next one that is not nearly planned already
                at, passed = topic_choice.next_open(listed, n, [] if test else topic_choice.planned_on(conn, tid, brand, pipeline))
                plan["topic_hint"] = plan["pipeline_inputs"]["topic"] = listed[at]
                plan["topic_rotation_index"] = plan["topic_rotation"].index(listed[at])
            elif not (test and plan.get("topic_hint")):
                raise ClientError(409, TQ.NO_TOPIC, TQ.why_none(conn, tid, brand, aid, passed))
        if passed:
            plan["topics_passed_over"] = passed
        return queued

    def _look_after_topics(self, tid: str, brand: str, aid: str, *, empty: bool = False) -> None:
        """Mission 48: after a start, the topic queue of this automation is brought in order and filled up with suggestions. Never fails the start."""
        from brain_nexus.workflows.automation import topic_refill

        try:
            topic_refill.after_start(self.db, self.settings, tid, brand, aid, empty=empty)
        except Exception:  # noqa: BLE001 - the run stands; the next start tries again
            LOG.exception("the topic queue of automation %s could not be looked after", aid)

    def _learned_format(self, tid: str, a: dict[str, Any], plan: dict[str, Any], conn: Connection) -> None:
        """Mission 44: with ``format_source = learning`` the brand's ACTIVE strategy shares decide the format of this
        run (deterministic: the format furthest behind its share). A request or a routing rule goes first; without a
        learned share the definition's own format stays, and the plan says so."""
        sel = plan.get("format_selection")
        if not sel:
            return
        from brain_nexus.memory import active_learning

        learned = active_learning.active(self.db, tid, a["brand_id"], plan["context_only"]["language"])
        made = {r[0]: int(r[1]) for r in conn.execute(text(
            "SELECT detail->'plan'->'format_selection'->>'content_format', count(*) FROM automation_runs WHERE"
            " tenant_id=:t AND automation_id=:a AND trigger <> 'test' AND"
            " detail->'plan'->'format_selection'->>'content_format' IS NOT NULL GROUP BY 1"),
            {"t": tid, "a": uuid.UUID(a["automation_id"])})}
        pick = active_learning.pick_format((learned or {}).get("formats") or {}, set(sel["possible"]), made)
        if pick is None:
            sel.update(content_format=sel["own"], learned=False,
                       reason="no approved format learning this automation can follow: its own format is used")
            return
        refs = [{k: r[k] for k in ("ref", "basis", "basis_label", "synthetic")} for r in learned["records"]
                if "format" in r["uses"]]
        sel.update(pick, learned=True, learning_used=refs, changed=pick["content_format"] != sel["own"],
                   reason=f"approved learning gives {pick['content_format']} a share of {pick['share']};"
                          f" {pick['produced']} earlier run(s) of this automation made it")
        plan["pipeline"] = plan["pipeline_inputs"]["pipeline"] = D.FORMAT_PIPELINE[pick["content_format"]]

    def start_run(self, p: Principal, tenant_id: str | None, aid: str, body: dict[str, Any], idem: str,
                  executor: Executor | None, *, schedule_id: Any = None) -> tuple[dict[str, Any], bool]:
        tid = target_tenant(p, tenant_id)
        trigger = body.get("trigger", "manual")
        if trigger not in ("manual", "test"):
            raise ClientError(422, "VALIDATION_FAILED", "trigger must be manual or test")
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid)
            self._author(p, tid, a["brand_id"])
            self._own_property(conn, p, tid, {*self._named(conn, a), body.get("account_id")})
            executor, worker = self._who_executes(p, tid, a["brand_id"], executor)
            run, created = self._guard_and_queue(conn, p, tid, a, trigger=trigger, idem=f"api:{idem}",
                                                 account_id=body.get("account_id"), schedule_id=schedule_id)
        if created and run["detail"]["plan"].get("queued_topic") and trigger != "test":
            self._look_after_topics(tid, a["brand_id"], aid)
        if created and executor is not None:
            run = self.execute(p, tid, run["run_id"], executor)
        elif created and worker:
            self._to_worker(tid, run)
        return run, created

    def queue_requested_run(self, p: Principal, tenant_id: str | None, brand_id: str, automation_id: str, topic: str, *,
                            idempotency_key: str, language: str | None = None, content_format: str | None = None
                            ) -> str:
        """Mission 43: an internal author accepts a content request with one automation of the brand. Queues one run for
        exactly this topic and returns its run id; the request record itself belongs to the caller.

        Refused: a client or non-author principal, another brand or client, an inactive or unapproved automation, a
        suspended client, takeover, owner OFF, budget, a format or language the automation does not produce, and a topic
        that looks like a credential or like instructions to a model. The same key returns the same run; the same key
        with another automation or topic is a conflict. The queued run is handed to Temporal after the commit; without
        Temporal the scheduler tick takes it."""
        from brain_nexus.core.redaction import secret_kinds
        from brain_nexus.sandbox.intelligence_collect import instruction_like_text
        from brain_nexus.workflows.automation.runner_identity import runner_principal

        tid = target_tenant(p, tenant_id)
        self._author(p, tid, brand_id)
        topic = " ".join("".join(ch if ord(ch) >= 32 else " " for ch in topic or "").split())
        if not 3 <= len(topic) <= 200:
            raise ClientError(422, "VALIDATION_FAILED", "topic must be 3-200 characters")
        if not 1 <= len((idempotency_key or "").strip()) <= 120:
            raise ClientError(422, "VALIDATION_FAILED", "idempotency_key must be 1-120 characters")
        if content_format is not None and content_format not in D.FORMAT_PIPELINE:
            raise ClientError(422, "VALIDATION_FAILED", "unknown content format", {"formats": sorted(D.FORMAT_PIPELINE)})
        if secret_kinds(topic):
            raise ClientError(422, "SECRET_REFUSED", "the topic looks like it contains a credential")
        if instruction_like_text(topic):
            raise ClientError(409, "REQUEST_QUARANTINED", "the topic looks like instructions to a model")
        key = idempotency_key.strip()
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, automation_id)
            if a["brand_id"] != brand_id:
                raise ClientError(404, "NOT_FOUND", "automation not found in this brand")
            self._own_property(conn, p, tid, self._named(conn, a))
            if language is not None and a["approved_version"]:
                made = (self._version(conn, a["automation_id"], a["approved_version"])["definition"].get("settings") or {}
                        ).get("language") or "en"
                if made.split("-")[0].lower() != language.split("-")[0].lower():
                    raise ClientError(409, "REQUEST_LANGUAGE_UNSUPPORTED", "this automation does not produce the requested"
                                                                           " language", {"automation_language": made})
            run, created = self._guard_and_queue(
                conn, runner_principal(tid, brand_id, "content-request"), tid, a, trigger="event",
                idem=f"event:content_request:{brand_id}:{key}", account_id=None, topic=topic,
                event={"event": "content_request", "reference": key, "content_format": content_format,
                       "language": language})
            if (str(run["automation_id"]), run["detail"]["plan"].get("topic_hint")) != (a["automation_id"], topic):
                raise ClientError(409, "IDEMPOTENCY_CONFLICT", "this key was used for another request")
            if created:
                self._audit(conn, tid, brand_id, p.actor_id, "automation.request_accepted", str(run["run_id"]),
                            {"automation_id": a["automation_id"], "reference": key})
        if created:
            from brain_nexus.workflows.automation.runs import start_run_workflow

            start_run_workflow(tid, str(run["run_id"]))
        return str(run["run_id"])

    @staticmethod
    def _require_brand_principal(p: Principal, executor: Executor | None) -> None:
        """Execution runs with the caller's own credentials, and brand memory / production stages accept only a
        brand-scoped principal (least privilege): a tenant-wide principal may configure, never execute."""
        if executor is not None and p.scope.brand_id is None:
            raise ClientError(409, "BRAND_SCOPED_PRINCIPAL_REQUIRED",
                              "A run is carried out for one brand only, and this account works for the whole client")

    @classmethod
    def _who_executes(cls, p: Principal, tid: str, brand_id: str | None, executor: Executor | None
                      ) -> tuple[Executor | None, bool]:
        """(executor, worker). A person who works for the whole client (owner, manager) and the Super Admin start a run of
        a brand (Mission 44), but it never runs with their wide rights: the core worker carries it out as the workload
        identity of this one brand. Without a worker setup the refusal stays."""
        from brain_nexus.config.settings import load_worker_config
        from brain_nexus.core.client_read import is_whole_client
        from brain_nexus.workflows.automation import temporal_schedules as TS

        wide = is_platform_admin(p) or (is_whole_client(p) and p.scope.tenant_id == tid)
        if (executor is not None and wide and
                TS.scheduler_config().sync_enabled and load_worker_config().dispatch == "queue"):
            return None, True
        cls._require_brand_principal(p, executor)
        return executor, False

    @staticmethod
    def _to_worker(tid: str, run: dict[str, Any]) -> None:
        from brain_nexus.workflows.automation.runs import start_run_workflow

        if run.get("status") == "queued":
            start_run_workflow(tid, str(run["run_id"]))  # Temporal away: the scheduler tick takes the queued run

    @staticmethod
    def _others_first(conn: Connection, tid: str, brand: str, free: int) -> bool:
        """Mission 44: the brands of a client share its places but no brand fills them all: one that already has a run
        going leaves the last places to brands that wait and have none. Only recent waiting runs count, so a run that
        got stuck never blocks another brand."""
        rows = conn.execute(text(
            "SELECT brand_id, count(*) FILTER (WHERE status = 'running') AS going, count(*) FILTER (WHERE status ="
            " 'queued' AND created_at > now() - interval '15 minutes') AS waiting FROM automation_runs WHERE"
            " tenant_id=:t AND status IN ('running', 'queued') GROUP BY brand_id"), {"t": tid}).mappings().all()
        mine = next((x["going"] for x in rows if x["brand_id"] == brand), 0)
        return bool(mine) and sum(1 for x in rows if x["brand_id"] != brand and x["waiting"] and not x["going"]) >= free

    def execute(self, p: Principal, tid: str, run_id: str, executor: Executor, *, durable: bool = False,
                resume: bool = False) -> dict[str, Any]:
        """``durable`` (Mission 43): a Temporal workflow runs this and retries a failure under the automation's
        failure policy, so a schedule's failure counts once, after its last attempt. ``resume`` (Mission 44, D-43): the
        worker that had started this run died; every guard is read again and the run goes on. ``RunBusy`` when it did not."""
        from brain_nexus.workflows.automation.execution import RunBusy

        with self.db.scoped(tid) as conn:
            lim = self._limits(conn, tid, lock=True)
            r = conn.execute(text("SELECT * FROM automation_runs WHERE run_id=:r AND tenant_id=:t FOR UPDATE"),
                             {"r": uuid.UUID(run_id), "t": tid}).mappings().first()
            resumed = resume and r is not None and r["status"] == "running"
            if r is None or (r["status"] != "queued" and not resumed):
                return row(r) if r else {}
            running = conn.execute(text("SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND"
                                        " status='running'"), {"t": tid}).scalar_one()
            if not resumed and PL.why_wait(conn, tid, dict(r), running=running, client_limit=lim["max_concurrent_runs"],
                                           lock=True) is not None:
                return row(r)  # stays queued; the next tick or its own workflow tries again (Mission 45, T09)
            if not resumed and self._others_first(conn, tid, r["brand_id"], lim["max_concurrent_runs"] - running):
                return row(r)  # Mission 44: a place another brand of the client waits for
            try:
                ClientStore.require_executable(conn, tid, synthetic_test=r["trigger"] == "test", brand=r["brand_id"],
                                               new_work=False)
            except ClientError as e:
                if e.code == PAUSED:  # Mission 45: it waits in the queue until a person ends the stop
                    return self._wait_for_resume(conn, r["run_id"])
                if not resumed:
                    raise
                conn.execute(text("UPDATE automation_runs SET status='held', error_code=:e, finished_at=now()"
                                  " WHERE run_id=:r"), {"e": e.code, "r": r["run_id"]})  # half done and not allowed to go on
                self._audit(conn, tid, r["brand_id"], p.actor_id, "automation.run_held", str(r["run_id"]),
                            {"at": "resume", "code": e.code})
                return row(conn.execute(text("SELECT * FROM automation_runs WHERE run_id=:r"),
                                        {"r": r["run_id"]}).mappings().one())
            if piece_control.held_by(conn, tid, automation_run_id=r["run_id"]) is not None:  # Mission 45
                return self._wait_for_resume(conn, r["run_id"], code=TAKEN_OVER)
            if TK.is_stale(conn, tid, r["brand_id"], dict(r), lock="share"):  # queued before a takeover: never runs
                conn.execute(text("UPDATE automation_runs SET status='held', error_code=:e, finished_at=now()"
                                  " WHERE run_id=:r"), {"e": TK.FENCED, "r": r["run_id"]})
                self._audit(conn, tid, r["brand_id"], p.actor_id, "automation.run_fenced", str(r["run_id"]),
                            {"at": "start", "run_fence": TK.run_fence(dict(r))})
                return row(conn.execute(text("SELECT * FROM automation_runs WHERE run_id=:r"),
                                        {"r": r["run_id"]}).mappings().one())
            if (off := OT.off_ref(conn, tid, r["brand_id"], "automation", str(r["automation_id"]))) is not None:
                # Mission 41 lane H: queued before an owner OFF (or raced it): never starts
                conn.execute(text("UPDATE automation_runs SET status='cancelled', error_code=:e, finished_at=now()"
                                  " WHERE run_id=:r"), {"e": OT.OFF_CODE, "r": r["run_id"]})
                self._audit(conn, tid, r["brand_id"], p.actor_id, "automation.run_cancelled", str(r["run_id"]),
                            {"at": "start", "code": OT.OFF_CODE, "toggle": off["event_id"], "scope": off["scope"]})
                return row(conn.execute(text("SELECT * FROM automation_runs WHERE run_id=:r"),
                                        {"r": r["run_id"]}).mappings().one())
            # Mission 45: the property was switched off, or the person who started this lost the brand, while it waited
            stop, prop = None, None
            try:
                prop = self._property_guard(conn, tid, r["brand_id"], r["account_id"], test=r["trigger"] == "test")
                if not access_grants.still_has_brand(conn, tid, r["created_by"], r["brand_id"]):
                    stop = "ACCESS_WITHDRAWN"
            except ClientError as e:
                stop = e.code
            if stop:
                conn.execute(text("UPDATE automation_runs SET status=:s, error_code=:e, finished_at=now() WHERE run_id=:r"),
                             {"s": "held" if resumed else "cancelled", "e": stop, "r": r["run_id"]})
                self._audit(conn, tid, r["brand_id"], p.actor_id, "automation.run_cancelled", str(r["run_id"]),
                            {"at": "start", "code": stop})
                return row(conn.execute(text("SELECT * FROM automation_runs WHERE run_id=:r"),
                                        {"r": r["run_id"]}).mappings().one())
            conn.execute(text("UPDATE automation_runs SET status='running', error_code=NULL, started_at = CASE WHEN :again"
                              " THEN started_at ELSE now() END WHERE run_id=:r"),
                         {"r": r["run_id"], "again": resumed or r["started_at"] is not None})
            if resumed:
                self._audit(conn, tid, r["brand_id"], p.actor_id, "automation.run_resumed", str(r["run_id"]),
                            {"reason": "the worker that had started this run stopped"})
            run = row(r)
        try:
            result = executor(p, run["detail"]["plan"], {**run, "property_id": prop})
            if (halt := (result.get("waiting_for") or {}).get("stage")) in (*STOP_STAGES, "budget"):  # it goes on from there afterwards
                with self.db.scoped(tid) as conn:
                    self._audit(conn, tid, run["brand_id"], p.actor_id, "automation.run_paused", run_id,
                                {"production_run_id": result.get("run_id"), "stage": halt})
                    return self._wait_for_resume(conn, run_id, result, WAIT if halt == "budget" else PAUSED if halt == "paused" else TAKEN_OVER)
            status = RUN_STATUS.get(result.get("run_status", "FAILED"), "failed")
            if result.get("routine") and result.get("run_status") == "AWAITING_EVIDENCE":  # Mission 47: it waits for no person
                status = "succeeded"
            err = None if status != "failed" else result.get("error_code") or result.get("run_status")
        except RunBusy:
            raise
        except ClientError as e:
            result, status, err = {"error": e.message}, "failed", e.code
        except Exception as e:  # noqa: BLE001 - recorded, never swallowed silently
            LOG.exception("automation run %s failed: %s", run_id, type(e).__name__)
            result, status, err = {"error": type(e).__name__}, "failed", "EXECUTION_ERROR"
        with self.db.scoped(tid) as conn:
            # Mission 38 fence: a takeover that committed while this run was in flight (stale worker) voids its
            # outcome and the approval it requested; FOR SHARE serializes with take()'s FOR UPDATE on the fence row.
            if TK.is_stale(conn, tid, run["brand_id"], run, lock="share"):
                TK.revoke_pending(conn, TK.waiting_approval_id({"result": result}), p.actor_id,
                                  "manual takeover happened while the automated run was in flight")
                result = {**result, "takeover": {"fenced": True, "outcome_was": status}}
                status, err = "held", TK.FENCED
                self._audit(conn, tid, run["brand_id"], p.actor_id, "automation.run_fenced", run_id,
                            {"at": "finish", "run_fence": TK.run_fence(run)})
            conn.execute(text("UPDATE automation_runs SET status=:s, error_code=:e, actual_cost_microcredits=:c,"
                              " detail = detail || CAST(:d AS jsonb), finished_at = CASE WHEN :s IN"
                              " ('succeeded','failed','held','awaiting_approval') THEN now() END"
                              " WHERE run_id=:r AND status='running'"),
                         {"s": status, "e": err, "c": result.get("actual_cost_microcredits"),
                          "d": _json({"result": result}), "r": uuid.UUID(run_id)})
            self._audit(conn, tid, run["brand_id"], p.actor_id, "automation.run_finished", run_id,
                        {"status": status, "error_code": err, "production_run_id": result.get("run_id")})
            conn.execute(text("UPDATE automation_schedule_fires SET outcome=:o, run_status=:s,"
                              " reason = CASE WHEN :o = 'failed' THEN :e ELSE reason END, updated_at=now()"
                              " WHERE tenant_id=:t AND run_id=:r"),
                         {"o": _fire_outcome(status), "s": status, "e": err, "t": tid, "r": uuid.UUID(run_id)})
            escalation = None
            if run.get("schedule_id") and run["trigger"] == "schedule" and not (
                    durable and status == "failed" and EV.retry_delay({**run, "detail": {**run["detail"], "result": result}}) is not None):
                escalation = self._failure_bookkeeping(conn, tid, run, status, err, p.actor_id, result)
            out = row(conn.execute(text("SELECT * FROM automation_runs WHERE run_id=:r"),
                                   {"r": uuid.UUID(run_id)}).mappings().one())
        if escalation:
            out["escalation"] = escalation
            self._sync(tid, [str(run["schedule_id"])])
        if (run["detail"].get("plan") or {}).get("after_run"):  # Mission 43: brand memory and the next automation
            from brain_nexus.workflows.automation.after_run import finish

            followed = finish(self, tid, run_id)
            if followed:
                out["detail"] = {**out["detail"], "after_run": followed}
        return out

    @staticmethod
    def _wait_for_resume(conn: Connection, run_id: Any, result: dict[str, Any] | None = None, code: str = PAUSED
                         ) -> dict[str, Any]:
        conn.execute(text("UPDATE automation_runs SET status='queued', error_code=:e, detail = detail || CAST(:d AS jsonb)"
                          " WHERE run_id=:r AND status IN ('queued', 'running')"),
                     {"e": code, "d": _json({"result": result} if result else {}), "r": uuid.UUID(str(run_id))})
        return row(conn.execute(text("SELECT * FROM automation_runs WHERE run_id=:r"),
                                {"r": uuid.UUID(str(run_id))}).mappings().one())

    def _failure_bookkeeping(self, conn: Connection, tid: str, run: dict[str, Any], status: str, err: str | None,
                             actor: str, result: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Consecutive failures per schedule; at the threshold the schedule is paused with a reason (escalation)."""
        from brain_nexus.workflows.automation.temporal_schedules import scheduler_config

        sid = uuid.UUID(str(run["schedule_id"]))
        if status == "held" and str((result or {}).get("held_by")) in ("TOPIC_ALREADY_PLANNED", "TOPIC_NEARLY_PLANNED"):
            # Mission 48 (R3.17): it stays switched on, and its page says that it makes nothing until somebody gives it a subject
            conn.execute(text("UPDATE automation_schedules SET consecutive_failures=0, status_reason=:none, updated_at=now() WHERE schedule_id=:s AND status='active'"),
                         {"s": sid, "none": NO_SUBJECT_LEFT})
            return None
        if status in EXECUTED_OK:
            conn.execute(text("UPDATE automation_schedules SET consecutive_failures=0, status_reason=nullif(status_reason, :none) WHERE schedule_id=:s"),
                         {"s": sid, "none": NO_SUBJECT_LEFT})
            return None
        if status != "failed":
            return None
        n = conn.execute(text("UPDATE automation_schedules SET consecutive_failures = consecutive_failures + 1"
                              " WHERE schedule_id=:s RETURNING consecutive_failures, status"), {"s": sid}).first()
        limit = scheduler_config().max_consecutive_failures
        if ((run.get("detail") or {}).get("plan", {}).get("failure_policy") or {}).get("on_exhausted") == "pause_schedule":
            limit = 1  # Mission 43: this automation pauses its schedule as soon as its own attempts are used up
        if n is None or n[0] < limit or n[1] != "active":
            return None
        detail = {"schedule_id": str(sid), "consecutive_failures": int(n[0]), "threshold": limit,
                  "last_error_code": err, "last_run_id": str(run["run_id"]), "action": "schedule_paused",
                  "notification": "hook" if ESCALATION_HOOKS else "audit_only"}
        conn.execute(text("UPDATE automation_schedules SET status='paused', status_reason=:r, version=version+1,"
                          " temporal_state='pending', updated_at=now() WHERE schedule_id=:s"),
                     {"r": "ESCALATED_CONSECUTIVE_FAILURES", "s": sid})
        conn.execute(text("UPDATE automation_schedule_fires SET escalated=true, updated_at=now()"
                          " WHERE tenant_id=:t AND run_id=:r"), {"t": tid, "r": uuid.UUID(str(run["run_id"]))})
        self._audit(conn, tid, run["brand_id"], actor, "automation.schedule_escalated", str(run["automation_id"]),
                    detail)
        for hook in ESCALATION_HOOKS:
            hook(conn, tid, run["brand_id"], str(sid), detail)
        return detail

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
            self._own_property(conn, p, tid, {*self._named(conn, self._automation(conn, tid, str(r["automation_id"]))), r["account_id"]})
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
            self._own_property(conn, p, tid, {*self._named(conn, self._automation(conn, tid, str(r["automation_id"]))), r["account_id"]})
            executor, worker = self._who_executes(p, tid, r["brand_id"], executor)
            if r["status"] not in ("failed", "held"):
                raise ClientError(409, "NOT_RETRYABLE", "only failed or held runs can be retried")
            if piece_control.newer_version(self.db, tid, r["brand_id"], r["run_id"]):  # Mission 46: it would stand in front of that version, as held
                raise ClientError(409, "NEWER_VERSION", EXPLAIN["NEWER_VERSION"])
            piece_control.require_free(conn, tid, automation_run_id=r["run_id"])  # Mission 45
            if r["attempt"] >= MAX_ATTEMPTS:
                raise ClientError(409, "RETRY_EXHAUSTED", f"at most {MAX_ATTEMPTS} attempts; escalate to a human")
            a = self._automation(conn, tid, str(r["automation_id"]))
            # Mission 46: what was asked for is asked for again: the request with its subject, or the subject of a list that failed.
            # A run that was held takes the next subject of the list; an automation changed since then follows its new version.
            plan = (r["detail"] or {}).get("plan") or {}
            event = plan.get("event_context")
            same = event or (plan.get("topic_rotation") or plan.get("queued_topic")) and r["status"] == "failed" and r["automation_version"] == a["approved_version"]
            run, created = self._guard_and_queue(conn, p, tid, a, trigger=r["trigger"] if r["trigger"] != "schedule"
                                           else "manual", idem=f"{r['idempotency_key']}:retry:{r['attempt'] + 1}",
                                           account_id=r["account_id"], schedule_id=r["schedule_id"],
                                           scheduled_for=r["scheduled_for"], attempt=r["attempt"] + 1, priority=int(r["priority"]),
                                           event=event, topic=plan.get("topic_hint") if same and not plan.get("topic_selection") else None,
                                           repeats=dict(r))
        if executor is not None and run["status"] == "queued":
            run = self.execute(p, tid, run["run_id"], executor)
        elif created and worker:
            self._to_worker(tid, run)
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
        require_whole_brand(p)
        brand = p.scope.brand_id
        executor, worker = self._who_executes(p, tid, brand, executor)
        now = now or _now()
        out: dict[str, Any] = {"tenant_id": tid, "brand_id": brand, "now": now.isoformat(), "queued": [], "skipped": [],
                               "missed": 0, "executed": [], "refused": None}
        topics: dict[str, tuple[str, bool]] = {}  # Mission 48: automations whose topic queue was used, and whether it was empty
        with self.db.scoped(tid) as conn:
            try:
                ClientStore.require_executable(conn, tid, brand=brand)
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
                        if run["detail"]["plan"].get("queued_topic"):
                            topics.setdefault(a["automation_id"], (a["brand_id"], False))
                    self._record_fire(conn, tid, s, slot, "api_tick", "queued" if created else "duplicate",
                                      None if created else "DUPLICATE_SLOT", run["run_id"], run["status"], None)
                except (ClientError, IntegrityError) as e:
                    code = getattr(e, "code", "DUPLICATE_SLOT")
                    if code == TQ.NO_TOPIC:
                        topics[a["automation_id"]] = (a["brand_id"], True)
                    out["skipped"].append({"schedule_id": str(s["schedule_id"]), "slot": slot.isoformat(),
                                           "reason": code})
                    self._record_fire(conn, tid, s, slot, "api_tick",
                                      "duplicate" if code == "DUPLICATE_SLOT" else "skipped", code, None, None, None)
            self._audit(conn, tid, None, p.actor_id, "automation.scheduler_tick", tid,
                        {"queued": len(out["queued"]), "skipped": len(out["skipped"]), "missed": out["missed"]})
            queued = conn.execute(text(
                "SELECT run_id, automation_id, priority FROM automation_runs WHERE tenant_id=:t AND status='queued'"
                " AND coalesce(error_code, '') <> :w AND (CAST(:b AS text) IS NULL OR brand_id = :b) ORDER BY priority, created_at"),
                {"t": tid, "b": brand, "w": WAIT}).all()
        for aid, (of, empty) in topics.items():
            self._look_after_topics(tid, of, aid, empty=empty)
        if executor is None and not worker:
            return out
        # fairness inside a client: urgent work first (Mission 45, T09), then round-robin across automations; the client's
        # own concurrency cap bounds it
        order: list[str] = []
        for level in range(4):
            by_auto: dict[str, list[str]] = {}
            for rid, aid, pr in queued:
                if pr == level:
                    by_auto.setdefault(str(aid), []).append(str(rid))
            while any(by_auto.values()):
                for k in list(by_auto):
                    if by_auto[k]:
                        order.append(by_auto[k].pop(0))
        for rid in order[: max_execute if max_execute is not None else len(order)]:
            if worker:  # each run goes to the workload identity of its own brand; the answer names them as queued
                self._to_worker(tid, {"run_id": rid, "status": "queued"})
                continue
            r = self.execute(p, tid, rid, executor)
            out["executed"].append({"run_id": rid, "status": r.get("status")})
        return out

    # ---- Mission 38: Temporal-fired execution ------------------------------------------------------------------
    def fire(self, tid: str, sid: str, slot: datetime, *, source: str = "temporal", workflow_id: str | None = None,
             executor_factory: Callable[[Principal], Any] | None = None, now: datetime | None = None,
             timing: dict[str, Any] | None = None, lateness_ref: datetime | None = None) -> dict[str, Any]:
        """Run exactly one schedule slot for one client. Called only by the scheduler activity (never over HTTP).

        Tenant comes from the Temporal Schedule (created by this code); the schedule row is read under that tenant's
        forced RLS, so a schedule id of another client resolves to nothing. Brand and account come from the row.
        Duplicate-proof: ``sched:<schedule_id>:<slot>`` (UNIQUE) under the per-client lock, shared with the API tick.
        ``executor_factory(principal)`` yields the executor inside a runner workload session.

        Mission 40 PB: ``timing`` (from the activity: ``activity_scheduled_at``, ``activity_started_at``, ``attempt``)
        is recorded on the fire row as ``detail.timing`` with the queueing delay (actual activity start vs the nominal
        slot) and, once executed, the run's start delay and duration. ``lateness_ref`` (the first attempt's
        scheduling time, for retried activities) is the instant the slot-lateness policy is judged at, so the
        scheduler's own bounded retries (TENANT_BUSY fairness deferral) never turn an on-time slot into MISSED_SLOT."""
        from brain_nexus.config.environment import DEPLOYED, canonical_env
        from brain_nexus.workflows.automation.runner_identity import runner_principal

        now = now or _now()
        slot = slot.astimezone(timezone.utc)
        policy_now = min(now, lateness_ref.astimezone(timezone.utc)) if lateness_ref else now
        fire_timing = fire_timing_view(slot, timing) if timing else None
        out: dict[str, Any] = {"tenant_id": tid, "schedule_id": sid, "slot": slot.isoformat(), "source": source,
                               "outcome": "skipped", "reason": None, "run_id": None, "run_status": None,
                               "escalated": False, "synced": None}
        try:
            suid = uuid.UUID(sid)
        except ValueError:
            return {**out, "outcome": "refused", "reason": "SCHEDULE_NOT_FOUND"}
        run: dict[str, Any] | None = None
        with self.db.scoped(tid) as conn:
            try:
                s = conn.execute(text("SELECT * FROM automation_schedules WHERE tenant_id=:t AND schedule_id=:s"
                                      " FOR UPDATE"), {"t": tid, "s": suid}).mappings().first()
            except Exception:  # noqa: BLE001 - unknown client: RLS / FK refusal is "not found"
                s = None
            if s is None:  # another client's schedule id, or deleted: nothing is built, nothing runs
                out.update(outcome="refused", reason="SCHEDULE_NOT_FOUND", synced="remove")
            else:
                reason = None
                if s["production_enabled"]:  # impossible (DB CHECK); defence in depth
                    reason = "PRODUCTION_SCHEDULE_REFUSED"
                elif s["status"] != "active":
                    reason = f"SCHEDULE_{s['status'].upper()}"
                elif s["kind"] == "sandbox_interval" and canonical_env(self.settings.env) in DEPLOYED:
                    reason = "SANDBOX_CADENCE_REFUSED"
                else:
                    reason = self._slot_policy(s, slot, policy_now)
                principal = runner_principal(tid, s["brand_id"], sid)
                out["schedule_status"] = s["status"]
                if reason is None:
                    a = self._automation(conn, tid, str(s["automation_id"]))
                    try:
                        with conn.begin_nested():
                            run, created = self._guard_and_queue(
                                conn, principal, tid, a, trigger="schedule",
                                idem=f"sched:{s['schedule_id']}:{slot.isoformat()}", account_id=s["account_id"],
                                schedule_id=s["schedule_id"], scheduled_for=slot)
                        out.update(run_id=str(run["run_id"]), run_status=run["status"],
                                   outcome="queued" if created else "duplicate",
                                   reason=None if created else "DUPLICATE_SLOT")
                    except ClientError as e:
                        reason = e.code
                    except IntegrityError:
                        reason = "DUPLICATE_SLOT"
                if reason is not None:
                    out.update(outcome="duplicate" if reason == "DUPLICATE_SLOT" else "skipped", reason=reason)
                if reason is None or reason not in ("SLOT_NOT_IN_SCHEDULE", "SLOT_IN_FUTURE") and \
                        not reason.startswith("SCHEDULE_"):
                    nxt = S.next_slot(s["kind"], s["spec"], s["timezone"], max(now, slot))
                    conn.execute(text("UPDATE automation_schedules SET next_run_at=:n, last_run_at = CASE WHEN"
                                      " last_run_at IS NULL OR last_run_at < :l THEN :l ELSE last_run_at END,"
                                      " updated_at=now() WHERE schedule_id=:s"),
                                 {"n": nxt, "l": slot, "s": suid})
                self._record_fire(conn, tid, s, slot, source, out["outcome"], out["reason"], out["run_id"],
                                  out["run_status"], workflow_id, {"timing": fire_timing} if fire_timing else None)
                if fire_timing:
                    out["timing"] = fire_timing
                self._audit(conn, tid, s["brand_id"], principal.actor_id, "automation.schedule_fired", sid,
                            {"slot": slot.isoformat(), "source": source, "outcome": out["outcome"],
                             "reason": out["reason"], "run_id": out["run_id"], "workflow_id": workflow_id})
        if s is None:
            self._remove_temporal(tid, sid)
            return out
        if out["reason"] == TQ.NO_TOPIC or (out["outcome"] == "queued" and run is not None and run["detail"]["plan"].get("queued_topic")):
            self._look_after_topics(tid, s["brand_id"], str(s["automation_id"]), empty=out["reason"] == TQ.NO_TOPIC)
        # execute this slot's run (also a queued or half-done run left by a crashed earlier attempt of this fire)
        again = bool(timing and int(timing.get("attempt") or 1) > 1)
        if run is not None and (run["status"] == "queued" or (again and run["status"] == "running")) and executor_factory is not None:
            with executor_factory(principal) as executor:
                r = self.execute(principal, tid, str(run["run_id"]), executor, durable=source == "temporal", resume=again)
                if source == "temporal" and r.get("status") == "failed":
                    out["retry_in_s"] = EV.retry_delay(r)  # Mission 43: the workflow retries after this delay
                out.update(run_status=r.get("status"), outcome=_fire_outcome(r.get("status")),
                           reason=r.get("error_code") if r.get("status") == "failed" else
                           (r.get("error_code") or "CONCURRENCY_LIMIT" if r.get("status") == "queued" else None))
                if r.get("escalation"):
                    out["escalated"] = True
                if fire_timing is not None:  # Mission 40 PB: the run's own start delay and duration
                    rt = run_timing(r)
                    fire_timing = {**fire_timing, "run_start_delay_s": rt["start_delay_s"],
                                   "run_duration_s": rt["duration_s"]}
                    out["timing"] = fire_timing
                    with self.db.scoped(tid) as conn:
                        conn.execute(text(
                            "UPDATE automation_schedule_fires SET detail = jsonb_set(detail, '{timing}',"
                            " CAST(:tm AS jsonb)), updated_at=now() WHERE tenant_id=:t AND schedule_id=:s AND"
                            " slot=:sl AND source=:src"), {"tm": _json(fire_timing), "t": tid, "s": suid, "sl": slot,
                                                            "src": source})
                # the client's concurrency cap may have left earlier slots queued: take them now (oldest first)
                for rid in self._queued_schedule_runs(tid, s["brand_id"], exclude=str(run["run_id"]))[:3]:
                    self.execute(principal, tid, rid, executor)
        if not out["escalated"]:  # roll the materialized Temporal window forward (escalation already re-synced)
            res = self._sync(tid, [sid]) if source == "temporal" else []
            out["synced"] = res[0]["state"] if res else None
        return out

    # ---- Mission 40 PB: scheduler fairness (one running fire per client) ----------------------------------------
    @contextmanager
    def tenant_fire_lock(self, tid: str) -> Iterator[bool]:
        """Try to take the client's single scheduler-fire slot for the duration of one fire: a session advisory lock
        on its own connection (idle, never inside an open transaction). Yields whether it was taken. Released on
        exit; if the worker dies, PostgreSQL drops the lock with the session."""
        key = fire_lock_key(tid)
        conn = self.db.engine.connect()
        got = False
        try:
            got = bool(conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": key}).scalar())
            conn.commit()
            yield got
        finally:
            try:
                if got:
                    conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})
                    conn.commit()
            except Exception:  # noqa: BLE001 - discard the session: PostgreSQL releases its locks
                conn.invalidate()
            finally:
                conn.close()

    def record_tenant_busy(self, tid: str, sid: str, slot: datetime, *, workflow_id: str | None, attempt: int,
                           max_attempts: int, retry_in_s: int | None, final: bool,
                           timing: dict[str, Any] | None = None) -> dict[str, Any]:
        """Record a fire that found another fire of its client running: ``queued`` / ``TENANT_BUSY_RETRY`` while it
        retries, ``skipped`` / ``DEFERRED_TENANT_BUSY`` when the bounded retries are used up (audited; the
        schedule rolls forward to its next slot exactly as for any recorded skip). Never silent."""
        from brain_nexus.workflows.automation.runner_identity import runner_principal

        slot = slot.astimezone(timezone.utc)
        reason = "DEFERRED_TENANT_BUSY" if final else "TENANT_BUSY_RETRY"
        outcome = "skipped" if final else "queued"
        out = {"tenant_id": tid, "schedule_id": sid, "slot": slot.isoformat(), "source": "temporal",
               "outcome": outcome, "reason": reason, "run_id": None, "run_status": None, "escalated": False,
               "synced": None, "attempt": attempt, "max_attempts": max_attempts}
        try:
            suid = uuid.UUID(sid)
        except ValueError:
            return {**out, "outcome": "refused", "reason": "SCHEDULE_NOT_FOUND"}
        busy = {"attempt": attempt, "max_attempts": max_attempts, "retry_in_s": None if final else retry_in_s}
        detail: dict[str, Any] = {"tenant_busy": busy}
        if timing:
            detail["timing"] = fire_timing_view(slot, timing)
        with self.db.scoped(tid) as conn:
            s = conn.execute(text("SELECT * FROM automation_schedules WHERE tenant_id=:t AND schedule_id=:s"
                                  " FOR UPDATE"), {"t": tid, "s": suid}).mappings().first()
            if s is None:
                return {**out, "outcome": "refused", "reason": "SCHEDULE_NOT_FOUND"}
            self._record_fire(conn, tid, s, slot, "temporal", outcome, reason, None, None, workflow_id, detail)
            if final:
                now = _now()
                conn.execute(text("UPDATE automation_schedules SET next_run_at=:n, last_run_at = CASE WHEN"
                                  " last_run_at IS NULL OR last_run_at < :l THEN :l ELSE last_run_at END,"
                                  " updated_at=now() WHERE schedule_id=:s"),
                             {"n": S.next_slot(s["kind"], s["spec"], s["timezone"], max(now, slot)), "l": slot,
                              "s": suid})
                self._audit(conn, tid, s["brand_id"], runner_principal(tid, s["brand_id"], sid).actor_id,
                            "automation.schedule_fire_deferred", sid,
                            {"slot": slot.isoformat(), "reason": reason, "workflow_id": workflow_id, **busy})
        return out

    def _queued_schedule_runs(self, tid: str, brand: str, *, exclude: str) -> list[str]:
        with self.db.scoped(tid) as conn:
            return [str(x) for x in conn.execute(text(
                "SELECT run_id FROM automation_runs WHERE tenant_id=:t AND brand_id=:b AND status='queued'"
                " AND coalesce(error_code, '') <> :w AND trigger='schedule' AND run_id <> :x ORDER BY created_at"),
                {"t": tid, "b": brand, "w": WAIT, "x": uuid.UUID(exclude)}).scalars()]

    def _remove_temporal(self, tid: str, sid: str) -> None:
        from brain_nexus.workflows.automation import temporal_schedules as TS

        if not TS.scheduler_config().sync_enabled:
            return
        try:
            asyncio.run(TS.TemporalScheduleSync().remove(tid, sid))
        except Exception:  # noqa: BLE001 - reconcile removes it later
            pass

    @staticmethod
    def _slot_policy(s: Any, slot: datetime, now: datetime) -> str | None:
        """Deterministic slot checks at fire time: legitimacy, lateness and the missed-run policy."""
        if slot > now + timedelta(minutes=2):
            return "SLOT_IN_FUTURE"
        if slot not in S.slots_between(s["kind"], s["spec"], s["timezone"], slot - timedelta(seconds=1), slot):
            return "SLOT_NOT_IN_SCHEDULE"
        if now - slot <= S.ON_TIME:
            return None
        if s["missed_policy"] == "skip":
            return "MISSED_SLOT"
        if S.slots_between(s["kind"], s["spec"], s["timezone"], slot, now):
            return "SUPERSEDED_BY_LATER_SLOT"
        return None

    # ---- Mission 38: run detail ------------------------------------------------------------------------------
    def run_detail(self, p: Principal, tenant_id: str | None, run_id: str) -> dict[str, Any]:
        """One run with stage-level progress of its production run, failure detail and recovery controls."""
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            try:
                r = conn.execute(text("SELECT * FROM automation_runs WHERE tenant_id=:t AND run_id=:r"),
                                 {"t": tid, "r": uuid.UUID(run_id)}).mappings().first()
            except ValueError:
                r = None
            if r is None or p.scope.brand_id not in (None, r["brand_id"]):
                raise ClientError(404, "RUN_NOT_FOUND", "run not found")
            run = row(r)
            self._say_whose(conn, p, tid, [run])
            fire = conn.execute(text("SELECT slot, source, outcome, reason, workflow_id, attempts, escalated,"
                                     " detail->'timing' AS timing, detail->'history' AS history FROM"
                                     " automation_schedule_fires WHERE tenant_id=:t AND run_id=:r ORDER BY created_at"
                                     " LIMIT 1"), {"t": tid, "r": r["run_id"]}).mappings().first()
        result = (run.get("detail") or {}).get("result") or {}
        prod_id = result.get("run_id")
        if prod_id is None:  # the result names the production run once it has ended; while it works, its key names this run
            with self.db.scoped(tid, run["brand_id"]) as conn:
                prod_id = conn.execute(text("SELECT execution_id::text FROM brain_executions WHERE tenant_id=:t AND"
                                            " idempotency_key=:k"),
                                       {"t": tid, "k": f"production-b9c:automation:{run['run_id']}"}).scalar()
        simulated = not result.get("paid")
        progress: dict[str, Any] = {"production_run_id": prod_id, "stages": [], "counts": {}, "run_status": None,
                                    "waiting_for": result.get("waiting_for")}
        if prod_id:
            try:
                from brain_nexus.agents.central_brain.production_b9c import KIND, ProductionCoordinator
                from brain_nexus.agents.central_brain.production_b9c import simulated as is_simulated
                from brain_nexus.agents.central_brain.service import CentralBrain

                prow = CentralBrain(self.db, self.settings).store.get(tid, run["brand_id"], prod_id)
                if prow is not None and (prow.get("objective") or {}).get("kind") == KIND:
                    simulated = is_simulated(prow)
                    view = ProductionCoordinator.view(prow)
                    client = is_client(p)
                    progress["run_status"] = view.get("run_status")
                    finished = view.get("run_status") not in (None, "PLANNED", "QUEUED", "RUNNING")
                    progress["stages"] = [_stage_view(st, finished, client) for st in view.get("stages") or []]
                    for st in progress["stages"]:
                        progress["counts"][st["status"]] = progress["counts"].get(st["status"], 0) + 1
            except Exception as e:  # noqa: BLE001 - progress is reported as unavailable, never invented
                progress["error"] = type(e).__name__
        code = run.get("error_code")
        held = next((st for st in progress["stages"] if st["status"] == "held" and st.get("reason")), None)
        if code is None and run["status"] == "held" and held:  # a held run says why at the top, not only in its stages
            code, why = _why_held(str(held["reason"]))
            result = {**result, "error": why}
        failure = None if not code else {"error_code": code, "explanation": EXPLAIN.get(code, "see the stage"
                                                                                       " detail of the production run"),
                                         "message": result.get("error")}
        human_author = not is_client(p) and p.human and (bool(p.roles & AUTHOR_ROLES) or is_platform_admin(p))
        ended = run["status"] in ("failed", "held")
        newer = ended and piece_control.newer_version(self.db, tid, run["brand_id"], run["run_id"])
        retry_ok = ended and not newer and run["attempt"] < MAX_ATTEMPTS
        controls = {
            "retry": {"allowed": retry_ok and human_author, "attempt": run["attempt"], "max_attempts": MAX_ATTEMPTS,
                      "attempts_left": max(0, MAX_ATTEMPTS - run["attempt"]),
                      "reason": None if retry_ok else "NEWER_VERSION" if newer else ("RETRY_EXHAUSTED" if run["attempt"] >= MAX_ATTEMPTS and
                                                       run["status"] in ("failed", "held") else "NOT_RETRYABLE"),
                      "endpoint": f"POST /sandbox/v1/automations/runs/{run_id}/retry"},
            "cancel": {"allowed": run["status"] not in TERMINAL and human_author,
                       "endpoint": f"POST /sandbox/v1/automations/runs/{run_id}/cancel"}}
        run["synthetic"] = simulated
        if is_client(p):
            run["detail"] = {"result": {"published": result.get("published", False)}}
        run = for_reader(p, run)
        fire_view = wire_times(row(fire)) if fire else None
        if fire_view is not None:  # Mission 40 PB: explain the fire's reason and its earlier attempts
            fire_view["explanation"] = EXPLAIN.get(fire_view.get("reason") or "")
            fire_view["history"] = [{**h, "explanation": EXPLAIN.get(h.get("reason") or "")}
                                    for h in (fire_view.get("history") or []) if isinstance(h, dict)]
        return {"run": run, "status": run["status"], "production_run_id": prod_id, "stages": progress["stages"],
                "progress": progress, "failure": failure, "controls": controls,
                "fire": fire_view, "timing": run_timing(run), "synthetic": simulated, "published": False}

    def version(self, p: Principal, tenant_id: str | None, aid: str, version: int) -> dict[str, Any]:
        """One version row with its full definition (Studio version diff)."""
        tid = target_tenant(p, tenant_id)
        with self.db.scoped(tid) as conn:
            a = self._automation(conn, tid, aid)
            self._scoped_check(p, a)
            v = self._version(conn, aid, version)
        return {k: v[k] for k in ("automation_id", "version", "state", "definition", "definition_sha256", "validation",
                                  "estimated_cost_microcredits", "created_by", "created_at", "approved_by",
                                  "approved_at") if k in v}


def for_reader(p: Principal, run: dict[str, Any]) -> dict[str, Any]:
    """A run without what the suppliers took for it, unless this person may see that (``sees_supplier_costs``). The most it may use of the
    client's own credits stays."""
    if sees_supplier_costs(p):
        return run

    def of(x: Any) -> Any:
        if isinstance(x, dict):
            return {k: of(v) for k, v in x.items() if k not in ("actual_cost_microcredits", "cost_microcredits")}
        return [of(v) for v in x] if isinstance(x, list) else x

    return {**run, "actual_cost_microcredits": None, **({"detail": of(run["detail"])} if "detail" in run else {})}


def _why_held(reason: str) -> tuple[str, str]:
    code, _, why = reason.partition(": ")
    return (code, why) if _CODE.fullmatch(code) and why else ("STAGE_HELD", reason)


def held_why(conn: Connection, tid: str, run_ids: Sequence[str]) -> dict[str, tuple[str, str]]:
    """The reason of runs that were held without an error of their own: what their first held step says (code, words)."""
    if not run_ids:
        return {}
    return {str(r[0]): _why_held(str(r[1])) for r in conn.execute(text(
        "SELECT r.run_id, (SELECT x.s->>'reason' FROM jsonb_array_elements(CASE WHEN jsonb_typeof(e.result->'stages') = 'array' THEN e.result->'stages'"
        " ELSE '[]' END) WITH ORDINALITY x(s, n) WHERE x.s->>'status' IN ('HELD', 'BLOCKED') AND coalesce(x.s->>'reason', '') <> '' ORDER BY x.n LIMIT 1)"
        " FROM automation_runs r JOIN brain_executions e ON e.tenant_id = r.tenant_id AND e.brand_id = r.brand_id AND e.execution_id::text ="
        " r.detail->'result'->>'run_id' WHERE r.tenant_id = :t AND r.status = 'held' AND r.error_code IS NULL AND r.run_id::text = ANY(:r)"),
        {"t": tid, "r": [str(x) for x in run_ids]}) if r[1]}


def _fire_outcome(status: str | None) -> str:
    if status in EXECUTED_OK:
        return "executed"
    if status == "failed":
        return "failed"
    if status == "queued":
        return "queued"
    return "duplicate" if status in ("running",) else "skipped"


# Production stage state -> Studio stage status (lane D contract): running | succeeded | completed | skipped |
# awaiting_approval | held | failed. The raw state stays in ``production_status``.
_STAGE_STATUS = {"PASS": "succeeded", "HELD": "held", "BLOCKED": "held", "FAILED": "failed",
                 "WAITING": "awaiting_approval", "NOT_APPLICABLE": "skipped"}
_STAGE_EXPLAIN = {"held": "held by a deterministic gate (see the reason); a human or owner decision is needed",
                  "failed": "the stage failed; the run can be retried within the attempt limit",
                  "awaiting_approval": "waiting for an independent human approval",
                  "skipped": "not applicable to this pipeline, or not reached"}


def _stage_view(st: dict[str, Any], finished: bool, client: bool) -> dict[str, Any]:
    raw = st.get("status") or "PENDING"
    status = _STAGE_STATUS.get(raw) or ("skipped" if finished else "running")
    err = st.get("error") or {}
    code = err.get("code") or err.get("error_code") if isinstance(err, dict) else None
    out = {"stage": st.get("key"), "index": st.get("index"), "name": st.get("name"), "status": status,
           "production_status": raw, "started_at": st.get("started_at"), "finished_at": st.get("finished_at"),
           "error_code": code if status in ("failed", "held") else None,
           "explanation": (EXPLAIN.get(code or "") or _STAGE_EXPLAIN.get(status)) if status != "succeeded" else None}
    if not client:
        out.update(reason=st.get("reason"), duration_ms=st.get("duration_ms"))
    return out
