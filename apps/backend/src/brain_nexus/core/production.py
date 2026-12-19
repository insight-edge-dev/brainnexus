"""Production-action gate (PROTOTYPE). Production stays HOLD: every action is non-ALLOW.

AGENTS.md: T19 staging -> T47 independent gate -> T50 named human GO -> T51 single exact
canary. None is passed, and the prototype refuses BN_ENV outside dev/test, so this gate can
only return DENY or HOLD. It exists to prove the deny paths.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone

from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Decision, EvidenceReceipt
from brain_nexus.core.evidence import validate_gate_evidence
from brain_nexus.core.separation import is_self_decision

PRODUCTION_ACTIONS = frozenset({"live_publish", "provider_paid_call", "release_go", "canary", "stage_gate"})


@dataclass(frozen=True)
class HumanReleaseApproval:
    approval_ref: str
    approver_id: str
    approver_role: str
    human: bool
    asset_sha256: str
    decision: str
    synthetic: bool
    expires_at: datetime


def authorize_production_action(
    p: Principal,
    action: str,
    *,
    asset_sha256: str,
    approval: HumanReleaseApproval | None,
    evidence: list[EvidenceReceipt],
) -> tuple[Decision, str]:
    if action not in PRODUCTION_ACTIONS:
        return Decision.DENY, "UNKNOWN_ACTION"
    if approval is None:
        return Decision.DENY, "APPROVAL_REQUIRED"
    if approval.synthetic:
        return Decision.DENY, "SYNTHETIC_APPROVAL"
    if not approval.human or approval.approver_role != "release_human":
        return Decision.DENY, "APPROVER_NOT_NAMED_HUMAN"
    if is_self_decision(approval.approver_id, p.actor_id):  # R16-02
        return Decision.DENY, "SELF_APPROVAL"
    if approval.decision != "GO" or approval.asset_sha256 != asset_sha256:
        return Decision.DENY, "APPROVAL_NOT_BOUND_TO_ASSET"
    if approval.expires_at <= datetime.now(timezone.utc):
        return Decision.DENY, "APPROVAL_EXPIRED"
    ok, reason = validate_gate_evidence(evidence)
    if not ok:
        return Decision.DENY, reason
    # Even with everything above, production is HOLD (no T19/T47/T50/T51; sandbox env only).
    return Decision.HOLD, f"PRODUCTION_HOLD(env={os.environ.get('BN_ENV', 'dev')})"
