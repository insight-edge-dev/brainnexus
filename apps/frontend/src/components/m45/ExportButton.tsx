"use client";

/** A CSV download with the person's own rights (Mission 45, T17). A refusal is shown as text, never as a broken file. */
import { downloadCsv, type ExportWhat } from "../../lib/launch-client";
import { ActionError, useAction } from "../m37/common";

export function ExportButton({ tid, what, brandId, month, label }: { tid: string; what: ExportWhat; brandId: string | null; month: string | null; label: string }) {
  const a = useAction();
  return (
    <span className="stack" style={{ gap: "0.35rem" }}>
      <button type="button" className="btn btn-sm" data-testid={`export-${what}`} disabled={a.busy} onClick={() => void a.run(async () => `Saved as ${await downloadCsv(tid, what, brandId, month)}.`)}>
        {a.busy ? "Preparing…" : label}
      </button>
      {a.done ? <span className="small muted" role="status">{a.done}</span> : null}
      {a.error ? <ActionError error={a.error} testId={`export-${what}-error`} /> : null}
    </span>
  );
}
