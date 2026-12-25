import { statusBadgeClass } from "../../lib/content-client";
import { lifecycleText } from "../../lib/media-status";

/**
 * Where a piece stands, always beside its origin (MediaBadge) and never mixed with it: REVIEW REQUIRED, APPROVED, SCHEDULED,
 * PUBLISHED, FAILED, HELD, or the step it is in. The backend calls a piece published only with a verified platform receipt.
 */
export function LifecycleBadge({ status, label, testId }: { status: string; label: string | null | undefined; testId?: string }) {
  return (
    <span className={`badge ${statusBadgeClass(status)}`} data-testid={testId ?? "lifecycle-badge"} data-status={status} title={status === "approved" ? "Approved in the workflow. Whether it may be published is said beside its origin." : undefined}>
      {lifecycleText(status, label)}
    </span>
  );
}
