"use client";

// Home session integration: the content-pipeline view of a production run (lane C fields). Only what the backend
// reports is shown; any absent field reads "not reported" (ADR-0068), never a default.
import type { ProductionRunOut } from "../../contracts/generated";
import { usdText } from "../../lib/executions-client";
import { humanize } from "../../lib/format";

const NOT_REPORTED = "not reported";

function badge(status: string): string {
  if (status === "PASS") return "ok";
  if (status === "HELD" || status === "WAITING") return "warn";
  if (status === "BLOCKED" || status === "FAILED") return "bad";
  return "";
}

function str(v: unknown): string | null {
  return typeof v === "string" && v ? v : typeof v === "number" ? String(v) : null;
}

function list(v: unknown): string[] {
  return Array.isArray(v) ? v.map((x) => (typeof x === "string" ? x : str((x as Record<string, unknown>)?.key) ?? JSON.stringify(x))) : [];
}

export function ProductionPipelinePanel({ run }: { run: ProductionRunOut }) {
  const stages = run.pipeline_stages;
  const cost = run.cost_estimate;
  const pkg = run.package ?? null;
  const errors = run.errors ?? [];
  const assets = run.assets ?? [];
  const missing = list(pkg?.missing);
  const failing = list(pkg?.failing);
  return (
    <section className="stack" data-testid="production-pipeline" aria-label="Content pipeline">
      <h3 style={{ margin: 0 }}>Content pipeline</h3>
      {!stages || stages.length === 0 ? (
        <p className="small muted" data-testid="production-pipeline-empty">
          Pipeline stages {NOT_REPORTED} by the system for this run.
        </p>
      ) : (
        <ol className="small" data-testid="production-pipeline-stages" style={{ margin: 0, paddingLeft: "1.2rem" }}>
          {stages.map((s) => (
            <li key={s.key} data-testid="production-pipeline-stage" data-status={s.status}>
              <strong>{s.name}</strong> <span className={`badge ${badge(s.status)}`}>{humanize(s.status)}</span>
              {s.reason ? ` — ${s.reason}` : ""}
              {s.duration_ms != null ? ` · ${s.duration_ms} ms` : ""}
              {s.provider_requests > 0 ? ` · ${s.provider_requests} provider request(s)` : ""}
              {s.errors.length > 0 && (
                <div className="cell-sub" data-testid="production-pipeline-stage-error">
                  {s.errors.map((e, i) => (
                    <span key={i}>
                      {str(e.code) ?? "error"}: {str(e.message) ?? NOT_REPORTED}
                      {str(e.recovery) ? ` (recovery: ${str(e.recovery)})` : ""}
                    </span>
                  ))}
                </div>
              )}
            </li>
          ))}
        </ol>
      )}
      <p className="small" style={{ margin: 0 }} data-testid="production-cost">
        Estimated provider cost:{" "}
        {cost ? (
          <>
            {cost.provider_requests} request(s) ({cost.mock_requests} simulated, {cost.real_requests} real) · upper bound{" "}
            {cost.estimated_upper_bound_units} unit(s) ·{" "}
            {cost.real_spent_microcredits == null ? <span data-testid="production-cost-microcredits">amounts are kept by the platform team</span> : <>
            <span data-testid="production-cost-microcredits">
              {cost.estimated_upper_bound_microcredits == null ? `highest cost not known (${humanize(cost.real_rate_status)})` : `at most ${usdText(cost.estimated_upper_bound_microcredits)}`}
            </span>{" "}
            · real spent {usdText(cost.real_spent_microcredits)}</>}
            {cost.synthetic ? " · test data" : ""}
          </>
        ) : (
          NOT_REPORTED
        )}
      </p>
      <p className="small" style={{ margin: 0 }} data-testid="production-package" data-complete={pkg ? String(pkg.complete === true) : "unknown"}>
        Output package:{" "}
        {pkg ? (
          <>
            {str(pkg.content_type) ?? NOT_REPORTED} · {pkg.complete === true ? "complete" : "incomplete"}
            {missing.length > 0 ? ` · missing ${missing.join(", ")}` : ""}
            {failing.length > 0 ? ` · failing ${failing.join(", ")}` : ""}
          </>
        ) : (
          NOT_REPORTED
        )}
      </p>
      <p className="small" style={{ margin: 0 }} data-testid="production-approval">
        Approval:{" "}
        {run.approval ? (
          <>
            {humanize(run.approval.status)}
            {run.approval.decision ? ` · ${run.approval.decision}` : ""}
            {run.approval.approver_kind ? ` · approver ${run.approval.approver_kind}` : ""}
          </>
        ) : (
          NOT_REPORTED
        )}
      </p>
      <p className="small" style={{ margin: 0 }} data-testid="production-assets">
        Assets: {run.assets === undefined ? NOT_REPORTED : assets.length === 0 ? "none stored" : `${assets.length} (${assets.filter((a) => a.synthetic).length} test)`}
      </p>
      {errors.length > 0 && (
        <p className="small" style={{ margin: 0 }} data-testid="production-errors">
          Errors: {errors.map((e) => `${str(e.code) ?? "error"} at ${str(e.stage_key) ?? NOT_REPORTED}`).join("; ")}
        </p>
      )}
    </section>
  );
}
