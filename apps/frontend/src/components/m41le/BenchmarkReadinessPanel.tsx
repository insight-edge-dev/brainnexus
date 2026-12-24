"use client";

/**
 * Mission 41 Lane E (operator-approved beyond RC4): the provider readiness matrix on /providers.
 *
 * Five providers × fifteen checks (GET /sandbox/v1/benchmark/readiness). The matrix is generated offline from the
 * existing readiness tools (codes only, never a value), and this stack's activation records are overlaid as presence
 * only. Each cell is backed by a tool output or a code path, or reads PENDING_OWNER / HELD. Read only: this panel cannot
 * verify, approve, activate or call a provider.
 */
import { useCallback } from "react";
import type { ApiMode } from "../../lib/mode";
import { activationText, benchmarkApi, countOf, matrixChecks, matrixRows, type BenchmarkReadinessOut, type Tone } from "../../lib/benchmark-client";
import { NOT_REPORTED } from "../../lib/reported";
import { useSandbox } from "../../lib/use-sandbox";
import { Icon } from "../ui/Icon";

const badge = (t: Tone) => (t === "ok" ? "badge-ok" : t === "warn" ? "badge-warn" : t === "bad" ? "badge-bad" : t === "info" ? "badge-info" : "badge-neutral");
const STATUSES = ["READY", "IMPLEMENTED", "PENDING_OWNER", "HELD", "MISSING", "NOT_APPLICABLE"];

export function BenchmarkReadinessPanel({ mode }: { mode: ApiMode }) {
  const load = useCallback(() => benchmarkApi.readiness(), []);
  const res = useSandbox<BenchmarkReadinessOut>(mode, load);
  const head = (
    <div className="card-head">
      <div>
        <h2>Real-provider benchmark readiness</h2>
        <p>
          Mission 41 Lane E (operator-approved beyond RC4): five providers × fifteen checks. Credentials appear as variable names only; prices are AI-read and ESTIMATED; nothing
          here verifies, approves or calls a provider.
        </p>
      </div>
    </div>
  );
  if (mode !== "connected-sandbox")
    return (
      <section className="card" data-testid="benchmark-readiness" data-state="OFFLINE">
        {head}
        <div className="card-body">
          <p className="muted small">The readiness matrix is served by the sandbox backend; it is not shown in Offline Demo Mode.</p>
        </div>
      </section>
    );
  if (res.state.status === "error")
    return (
      <section className="card" data-testid="benchmark-readiness" data-state="ERROR">
        {head}
        <div className="card-body">
          <div className="notice bad">
            <Icon name="alert" size={16} />
            <div>
              The readiness matrix could not be loaded: {res.state.error?.message ?? NOT_REPORTED} ({res.state.error?.error_code ?? NOT_REPORTED}).{" "}
              <button type="button" className="btn btn-sm" onClick={res.retry}>
                Retry
              </button>
            </div>
          </div>
        </div>
      </section>
    );
  const d = res.state.data;
  if (!d)
    return (
      <section className="card" data-testid="benchmark-readiness" data-state="LOADING">
        {head}
        <div className="card-body">
          <p className="muted small">Loading the readiness matrix…</p>
        </div>
      </section>
    );
  const checks = matrixChecks(d);
  const rows = matrixRows(d);
  return (
    <section className="card" data-testid="benchmark-readiness" data-state={d.ready_for_live_first_stage ? "READY" : "NOT_READY"}>
      {head}
      <div className="card-body stack">
        <div className={`notice ${d.ready_for_live_first_stage ? "info" : "warn"}`} data-testid="benchmark-readiness-verdict">
          <Icon name="lock" size={16} />
          <div>
            Live first stage: <strong>{d.ready_for_live_first_stage ? "every first-stage check is ready" : "NOT READY"}</strong>.{" "}
            {d.available ? <>Matrix generated {d.generated_on ?? NOT_REPORTED} from the readiness tools (codes only).</> : <>The matrix has not been generated on this stack.</>}{" "}
            Network calls: {d.network_calls ?? NOT_REPORTED}.
          </div>
        </div>
        <p className="small" data-testid="benchmark-readiness-counts">
          {STATUSES.map((s) => `${s.replace(/_/g, " ").toLowerCase()} ${countOf(d.counts, s)}`).join(" · ")}
        </p>
        <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }} data-testid="benchmark-activation-records">
          {d.activation_records.map((r) => (
            <li key={r.provider_id}>
              <code>{r.provider_id}</code> activation records: {activationText(r)}
            </li>
          ))}
        </ul>
        <div className="table-wrap">
          <table data-testid="benchmark-readiness-matrix">
            <caption>Provider readiness matrix (hover a cell for its detail and source)</caption>
            <thead>
              <tr>
                <th scope="col">Check</th>
                {rows.map((r) => (
                  <th key={r.providerId} scope="col">
                    {r.providerId}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {checks.map((c, i) => (
                <tr key={c.check} data-check={c.check}>
                  <th scope="row" className="small">
                    {c.label}
                  </th>
                  {rows.map((r) => {
                    const cell = r.cells[i];
                    return (
                      <td key={r.providerId} data-provider={r.providerId} data-status={cell?.status ?? NOT_REPORTED}>
                        <span className={`badge ${badge(cell?.tone ?? "neutral")}`} title={`${cell?.detail ?? NOT_REPORTED}${cell?.source ? ` (source: ${cell.source})` : ""}`}>
                          {(cell?.status ?? NOT_REPORTED).replace(/_/g, " ")}
                        </span>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="small muted">
          Pending owner: {d.pending_owner.length ? d.pending_owner.join(", ") : "none"}. Held: {d.held.length ? d.held.join(", ") : "none"}. The approval checklist is{" "}
          <code>docs/sandbox/M41_REAL_BENCHMARK_APPROVAL_CHECKLIST.md</code> (a plan, not an authorization).
        </p>
      </div>
    </section>
  );
}
