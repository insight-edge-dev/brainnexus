"""ContentTaskWorkflow (PROTOTYPE). Temporal is the sole durable state authority.

reserve_spend -> generate_draft (bounded LangGraph inside the activity) -> request_approval.
Never publishes: the workflow ends at APPROVAL_PENDING.
"""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    from brain_nexus.workflows.types import (
        ApprovalRequestResult,
        ContentTaskInput,
        ContentTaskResult,
        DraftResult,
        ReserveResult,
    )

RETRY = RetryPolicy(
    initial_interval=timedelta(milliseconds=200),
    backoff_coefficient=1.5,
    maximum_attempts=5,
    non_retryable_error_types=["SpendDenied", "PermissionError"],
)


@workflow.defn(name="ContentTaskWorkflow")
class ContentTaskWorkflow:
    @workflow.run
    async def run(self, inp: ContentTaskInput) -> ContentTaskResult:
        res: ReserveResult = await workflow.execute_activity(
            "reserve_spend", inp, result_type=ReserveResult,
            start_to_close_timeout=timedelta(seconds=30), retry_policy=RETRY,
        )
        if res.decision != "ALLOW":
            return ContentTaskResult(status="DENIED", reason=res.reason)
        draft: DraftResult = await workflow.execute_activity(
            "generate_draft", args=[inp, res.reservation_id], result_type=DraftResult,
            start_to_close_timeout=timedelta(seconds=60), retry_policy=RETRY,
        )
        appr: ApprovalRequestResult = await workflow.execute_activity(
            "request_approval", args=[inp, draft.draft_sha256], result_type=ApprovalRequestResult,
            start_to_close_timeout=timedelta(seconds=30), retry_policy=RETRY,
        )
        return ContentTaskResult(
            status=appr.status, reason="AWAITING_HUMAN_APPROVAL", reservation_id=res.reservation_id,
            draft_sha256=draft.draft_sha256, approval_id=appr.approval_id, draft=draft.draft,
            synthetic=draft.synthetic, draft_attempt=draft.attempt,
        )
