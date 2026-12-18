"""Activities for ContentTaskWorkflow (PROTOTYPE). All provider use goes via ProviderGateway."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass

from sqlalchemy import text
from temporalio import activity
from temporalio.exceptions import ApplicationError

from brain_nexus.agents.draft_graph import run_draft_graph
from brain_nexus.connectors.provider_gateway import BudgetedHandle, ProviderGateway
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Decision, Scope
from brain_nexus.workflows.types import ApprovalRequestResult, ContentTaskInput, DraftResult, ReserveResult

PROVIDER = "mock"


def _principal(inp: ContentTaskInput) -> Principal:
    return Principal(actor_id=inp.actor_id, roles=frozenset({"agent"}),
                     scope=Scope(tenant_id=inp.tenant_id, brand_id=inp.brand_id, property_id=inp.property_id))


@dataclass
class ContentActivities:
    gateway: ProviderGateway

    @activity.defn(name="reserve_spend")
    def reserve_spend(self, inp: ContentTaskInput) -> ReserveResult:
        p = _principal(inp)
        # Idempotency key = workflow + logical step (ADR-0017 §3.2 step 5); retries reuse it.
        key = f"{activity.info().workflow_id}:reserve_spend"
        out = self.gateway.reserve(p, p.scope, PROVIDER, inp.max_units, key, {"task_id": inp.task_id})
        if out.decision is not Decision.ALLOW:
            raise ApplicationError(f"spend denied: {out.reason}", type="SpendDenied", non_retryable=True)
        return ReserveResult(out.decision.value, out.reason, str(out.reservation_id))

    @activity.defn(name="generate_draft")
    def generate_draft(self, inp: ContentTaskInput, reservation_id: str) -> DraftResult:
        attempt = activity.info().attempt
        if attempt <= inp.fail_draft_attempts:
            raise RuntimeError(f"injected transient failure (attempt {attempt})")
        p = _principal(inp)
        handle = BudgetedHandle(self.gateway, p, uuid.UUID(reservation_id), inp.max_units)
        state = run_draft_graph(handle, inp.brief)
        self.gateway.settle(p, uuid.UUID(reservation_id), handle.used_units)
        return DraftResult(
            draft_sha256=hashlib.sha256(state["draft"].encode()).hexdigest(), draft=state["draft"],
            synthetic=state["synthetic"], steps=state["steps"], attempt=attempt,
        )

    @activity.defn(name="request_approval")
    def request_approval(self, inp: ContentTaskInput, draft_sha256: str) -> ApprovalRequestResult:
        approval_id = uuid.uuid5(uuid.NAMESPACE_URL, f"bn-proto:approval:{inp.task_id}:{draft_sha256}")
        with self.gateway.db.scoped(inp.tenant_id, inp.brand_id) as conn:
            conn.execute(
                text(
                    "INSERT INTO approvals (approval_id, tenant_id, brand_id, property_id, subject_ref, asset_sha256,"
                    " author_id, risk_class, level, decision, source, synthetic)"
                    " VALUES (:a, :t, :b, :p, :s, :h, :au, 'unclassified', 'pending_review', 'PENDING',"
                    " 'SYNTHETIC', true) ON CONFLICT (approval_id) DO NOTHING"
                ),
                {"a": approval_id, "t": inp.tenant_id, "b": inp.brand_id, "p": inp.property_id,
                 "s": f"task:{inp.task_id}", "h": draft_sha256, "au": inp.actor_id},
            )
        return ApprovalRequestResult(str(approval_id), "APPROVAL_PENDING")
