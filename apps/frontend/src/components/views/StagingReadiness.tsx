"use client";

/**
 * Batch 9 lane 5: consolidated staging-evaluation readiness on /providers, read-only.
 * GET /sandbox/v1/staging-eval/readiness (missing items = remaining actions), /usage (non-billable staging usage),
 * /evaluations (report summaries). Shows model ids and route status only: supplier prices, credential values and
 * configuration values are never read or shown. There is no authorize/enable/run/shutdown control here: those are
 * named human operator actions recorded by the backend.
 */
import { useCallback } from "react";
import type { ApiMode } from "../../lib/mode";
import type { Optional } from "../../lib/optional";
import { STAGING_CODE_TEXT, stagingApi, type StagingEvalReadiness, type StagingEvalReportList, type StagingUsageSummary } from "../../lib/staging-client";
import { useConsoleResource } from "../../lib/use-workflow";
import { formatInt, formatUtc, humanize } from "../../lib/format";
import { MOCK_STAGING_READINESS, MOCK_STAGING_REPORTS, MOCK_STAGING_USAGE } from "../../mock/staging";
import { SyntheticLabel } from "../SyntheticLabel";
import { Notice } from "../ui/primitives";
import { SectionState } from "../ui/resource";

const R_SAMPLE: Optional<StagingEvalReadiness> = { available: true, data: MOCK_STAGING_READINESS };
const U_SAMPLE: Optional<StagingUsageSummary> = { available: true, data: MOCK_STAGING_USAGE };
const E_SAMPLE: Optional<StagingEvalReportList> = { available: true, data: MOCK_STAGING_REPORTS };

function Readiness({ d }: { d: StagingEvalReadiness }) {
  return (
    <div className="stack" data-testid="staging-readiness" data-ready={d.ready_for_real_run ? "true" : "false"} data-real={d.real_execution}>
      <Notice tone={d.ready_for_real_run ? "warn" : "info"}>
        Real execution <strong>{d.real_execution}</strong> · technically ready for an authorized run: <strong>{d.ready_for_real_run ? "yes" : "no"}</strong> · approved cap{" "}
        <strong data-testid="staging-cap">{formatInt(d.approved_cap_microcredits)} µcr</strong>
        {d.approved_cap_microcredits === 0 ? " (no approved spend)" : ""} · proposed initial evaluation budget {d.proposed_initial_cap_usd} USD (proposal only, not authorized) · real calls so far{" "}
        {formatInt(d.real_calls_total)}. Checked {formatUtc(d.checked_at)}.
      </Notice>
      <div>
        <h3 className="small" style={{ margin: "0 0 4px" }}>
          Remaining items before any real run ({d.missing.length})
        </h3>
        {d.missing.length === 0 ? (
          <p className="small muted" data-testid="staging-missing-none">
            No technical item is missing. A real run still needs the named human authorization, the independent billing approval and the human operator recorded by the backend.
          </p>
        ) : (
          <ul className="small" style={{ margin: 0 }} data-testid="staging-missing">
            {d.missing.map((m) => (
              <li key={`${m.code}-${m.detail}`} data-code={m.code}>
                <code>{m.code}</code>: {STAGING_CODE_TEXT[m.code] ?? humanize(m.code)} <span className="muted">({m.detail})</span>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="table-wrap">
        <table data-testid="staging-purposes">
          <caption>Model routing by purpose (route status only; prices are never shown)</caption>
          <thead>
            <tr>
              {["Purpose", "Operation", "Complexity", "Model", "Route status", "Verified", "Warnings"].map((h) => (
                <th key={h} scope="col">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {d.purposes.map((p) => (
              <tr key={`${p.purpose}-${p.operation}-${p.complexity}`} data-status={p.status}>
                <td>{humanize(p.purpose)}</td>
                <td>{p.operation}</td>
                <td>{p.complexity}</td>
                <td>{p.model_id ? <code>{p.model_id}</code> : "Not configured"}</td>
                <td>
                  <span className={`badge ${p.status === "OWNER_VERIFIED" ? "badge-ok" : "badge-warn"}`}>{humanize(p.status)}</span>
                </td>
                <td>{p.verified_at ? formatUtc(p.verified_at) : "No"}</td>
                <td className="small">{p.warnings.join("; ") || "None"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="table-wrap">
        <table data-testid="staging-tasks">
          <caption>Central Brain model tasks and their route</caption>
          <thead>
            <tr>
              {["Task", "Purpose", "Operation", "Model", "Model ready", "Refused"].map((h) => (
                <th key={h} scope="col">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {d.tasks.map((t) => (
              <tr key={t.task_kind}>
                <td>{humanize(t.task_kind)}</td>
                <td>{humanize(t.purpose)}</td>
                <td>
                  {t.operation} / {t.complexity}
                </td>
                <td>{t.model_id ? <code>{t.model_id}</code> : "None"}</td>
                <td>{t.model_ready ? "Yes" : "No"}</td>
                <td className="small">{t.refused ?? "No"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {d.warnings.length > 0 && <p className="small muted">Warnings: {d.warnings.join("; ")}</p>}
    </div>
  );
}

function Usage({ u }: { u: StagingUsageSummary }) {
  return (
    <p className="small" data-testid="staging-usage" data-requests={u.requests}>
      Last 30 days ({formatUtc(u.window_start)} – {formatUtc(u.window_end)}), {humanize(u.billing_scope)}, commercial billing {u.commercial_billing}: {formatInt(u.requests)} request(s),{" "}
      {formatInt(u.records)} record(s), settled {formatInt(u.settled_cost_microcredits)} µcr, open reservations {formatInt(u.reserved_open_microcredits)} µcr, variance{" "}
      {formatInt(u.variance_microcredits)} µcr, uncertain {u.uncertain_request_keys.length}.
    </p>
  );
}

function Reports({ r }: { r: StagingEvalReportList }) {
  if (r.items.length === 0)
    return (
      <p className="small muted" data-testid="staging-reports-empty">
        No staging evaluation report yet. The first real evaluation runs only after genuine human authorization records exist.
      </p>
    );
  return (
    <ul className="small" style={{ margin: 0 }} data-testid="staging-reports">
      {r.items.map((e) => (
        <li key={e.report_id} data-mode={e.mode} data-synthetic={e.synthetic ? "true" : "false"}>
          {formatUtc(e.created_at)} · {humanize(e.kind)} · mode {e.mode} · {humanize(e.status)} · {formatInt(e.items)} item(s), {formatInt(e.model_output_valid)} valid · real provider calls{" "}
          {formatInt(e.real_provider_calls)} · cost {e.cost_status}
          {e.synthetic ? " · SYNTHETIC (not AI output, not evidence)" : ""}
        </li>
      ))}
    </ul>
  );
}

export function StagingReadiness({ mode }: { mode: ApiMode }) {
  const lr = useCallback(() => stagingApi.readiness(), []);
  const lu = useCallback(() => stagingApi.usage(), []);
  const le = useCallback(() => stagingApi.reports(), []);
  const r = useConsoleResource<Optional<StagingEvalReadiness>>(mode, lr, R_SAMPLE);
  const u = useConsoleResource<Optional<StagingUsageSummary>>(mode, lu, U_SAMPLE);
  const e = useConsoleResource<Optional<StagingEvalReportList>>(mode, le, E_SAMPLE);
  return (
    <section className="card" data-testid="staging">
      <div className="card-head">
        <div>
          <h2>
            Staging evaluation readiness <SyntheticLabel />
          </h2>
          <p>
            Read-only (GET /sandbox/v1/staging-eval/readiness, /usage, /evaluations). Authorization, billing approval, enabling and running are named human actions recorded by the
            backend; this console has no control for them.
          </p>
        </div>
      </div>
      <div className="card-body stack">
        <SectionState state={r.state} retry={r.retry} what="Staging readiness" contract="GET /sandbox/v1/staging-eval/readiness" testId="staging-readiness-state">
          {(d) => <Readiness d={d} />}
        </SectionState>
        <SectionState state={u.state} retry={u.retry} what="Staging usage" contract="GET /sandbox/v1/staging-eval/usage" testId="staging-usage-state">
          {(d) => <Usage u={d} />}
        </SectionState>
        <SectionState state={e.state} retry={e.retry} what="Staging evaluation reports" contract="GET /sandbox/v1/staging-eval/evaluations" testId="staging-reports-state">
          {(d) => <Reports r={d} />}
        </SectionState>
      </div>
    </section>
  );
}
