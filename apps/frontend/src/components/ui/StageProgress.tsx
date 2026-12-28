/**
 * Segmented stage-status bar for a production run (home lane E). It draws only the counts the backend reported:
 * a summary's status_counts / counts or a run's stages. No count reported → an explicit "not reported" line, never an
 * empty-but-plausible bar. Pure and server-safe.
 */
export const STAGE_ORDER = ["PASS", "HELD", "WAITING", "BLOCKED", "FAILED", "PENDING", "NOT_APPLICABLE"] as const;

export function countsFrom(src: { status_counts?: { status: string; count: number }[] | null; counts?: Record<string, number> | null; stages?: { status: string }[] | null }): Record<string, number> | null {
  if (src.stages && src.stages.length > 0) {
    const out: Record<string, number> = {};
    for (const s of src.stages) out[s.status] = (out[s.status] ?? 0) + 1;
    return out;
  }
  if (src.status_counts && src.status_counts.length > 0) {
    const out: Record<string, number> = {};
    for (const s of src.status_counts) out[s.status] = (out[s.status] ?? 0) + s.count;
    return out;
  }
  if (src.counts && Object.keys(src.counts).length > 0) return { ...src.counts };
  return null;
}

export function StageProgress({ counts, testId = "stage-progress" }: { counts: Record<string, number> | null; testId?: string }) {
  if (!counts) {
    return (
      <p className="small muted" style={{ margin: 0 }} data-testid={testId} data-state="NOT_REPORTED">
        Stage counts not reported.
      </p>
    );
  }
  const keys = [...STAGE_ORDER.filter((k) => k in counts), ...Object.keys(counts).filter((k) => !(STAGE_ORDER as readonly string[]).includes(k))];
  const total = keys.reduce((n, k) => n + (counts[k] ?? 0), 0);
  const done = (counts.PASS ?? 0) + (counts.NOT_APPLICABLE ?? 0);
  const label = `${done} of ${total} stages passed or not applicable; ${keys.map((k) => `${k.toLowerCase().replace(/_/g, " ")} ${counts[k]}`).join(", ")}`;
  return (
    <div data-testid={testId} data-state="REPORTED" data-total={total} data-done={done}>
      <div className="stage-bar" role="img" aria-label={label}>
        {keys.map((k) =>
          counts[k] > 0 ? <span key={k} className={`seg-${k.toLowerCase()}`} style={{ width: `${(counts[k] / Math.max(total, 1)) * 100}%` }} title={`${k} ${counts[k]}`} /> : null,
        )}
      </div>
      <ul className="stage-legend">
        {keys.map((k) => (
          <li key={k} data-status={k}>
            <i className={`seg-${k.toLowerCase()}`} aria-hidden="true" />
            {k.replace(/_/g, " ").toLowerCase()} {counts[k]}
          </li>
        ))}
      </ul>
    </div>
  );
}
