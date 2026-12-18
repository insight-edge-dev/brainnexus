/**
 * Deterministic UI-side guards for the PROTOTYPE. The real authority is the
 * backend (AGENTS.md: deterministic code decides approvals, publish
 * authorization, cost reservation); these only keep the UI from offering
 * actions the backend must deny anyway.
 */
import type { ApprovalItem } from "../mock/data";
import { SAFETY } from "../mock/data";

/**
 * Named human approver. Read from the server environment only; empty/unset → null.
 * No approver is configured in this prototype (H0 release_human is PENDING).
 */
export function configuredApprover(): string | null {
  const v = process.env.BN_PROTO_NAMED_APPROVER?.trim();
  return v ? v : null;
}

export type ApprovalDecision =
  | { approvable: true }
  | { approvable: false; reason: string };

export function approvalDecision(item: ApprovalItem, approver: string | null): ApprovalDecision {
  if (item.kind === "signal") {
    return { approvable: false, reason: "HOLD — buy/sell signal content is not approvable (ADR-0020, pending owner decision)" };
  }
  if (approver === null) {
    return { approvable: false, reason: "No named human approver configured" };
  }
  if (item.synthetic) {
    return { approvable: false, reason: "Synthetic item — cannot be approved as real evidence" };
  }
  return { approvable: true };
}

/** Zero-spend guard (ADR-0017 PROPOSED): cap 0 ⇒ every real provider call denied. */
export function realProviderCallAllowed(estimatedCost: number): boolean {
  if (SAFETY.paid_usage !== ("ON" as string)) return false;
  return estimatedCost <= SAFETY.spend_cap;
}
