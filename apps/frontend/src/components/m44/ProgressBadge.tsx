import type { JobProgress } from "../../contracts/generated";

const TONE: Record<string, string> = {
  PUBLISHED: "badge-ok", PUBLISHED_BY_HAND: "badge-ok", MADE_PUBLIC: "badge-ok", UPLOADED_PRIVATE: "badge-warn", UPLOADED_BY_APP: "badge-warn", KEPT_PRIVATE: "badge-warn", RELEASED: "badge-warn", WILL_BE_SENT: "badge-warn", WAITING_FOR_RELEASE: "badge-warn",
  CORRECTING: "badge-bad", CORRECTED: "badge-ok", APPROVE_AGAIN: "badge-warn", PLAN_AGAIN: "badge-warn",
  UNKNOWN: "badge-warn", FAILED: "badge-bad", NOT_POSTED: "badge-bad",
};

/** Where a publication stands, in the backend's plain words. A plan or a test run never looks like a publication. */
export function ProgressBadge({ p }: { p: JobProgress | null | undefined }) {
  if (!p) return null;
  return (
    <span className={`badge ${TONE[p.key] ?? "badge-neutral"}`} data-testid="publication-progress" data-key={p.key} title={p.text}>
      {p.label}
    </span>
  );
}
