"use client";

/**
 * Mission 43 (RC4 T18 machinery; sandbox, pre-T00): shadow comparison, canary and drift alerts of one brand, on
 * /learning. Records and alerts only: a passed canary does not activate a version and an alert changes nothing.
 */
import { useCallback, useId, useState } from "react";
import type { CanaryList, DriftAlertList, LearningProposalOut, ShadowList } from "../../contracts/generated";
import { formatUtc, humanize, shortId } from "../../lib/format";
import { learningMonitorApi, scoreText } from "../../lib/m43-ops";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { LdStatus, SyntheticMark, ToneBadge } from "../m41ld/common";
import { ReasonDialog, RoleNote, useAction } from "../m37/common";
import { ResourceGate } from "../ui/resource";

const COMPARABLE = ["PROPOSED", "EVALUATED", "APPROVED"];

export function LearningMonitor({ mode, tenant, brand, proposals, proposeBlock, approveBlock }: { mode: ApiMode; tenant: string; brand: string; proposals: LearningProposalOut[]; proposeBlock: string | null; approveBlock: string | null }) {
  const id = useId();
  const loadShadows = useCallback(() => learningMonitorApi.shadows({ tenant_id: tenant, brand_id: brand }), [tenant, brand]);
  const loadCanaries = useCallback(() => learningMonitorApi.canaries({ tenant_id: tenant, brand_id: brand }), [tenant, brand]);
  const loadAlerts = useCallback(() => learningMonitorApi.alerts({ tenant_id: tenant, brand_id: brand }), [tenant, brand]);
  const shadows = useSandbox<ShadowList>(mode, loadShadows);
  const canaries = useSandbox<CanaryList>(mode, loadCanaries);
  const alerts = useSandbox<DriftAlertList>(mode, loadAlerts);
  const scope = { tenant_id: tenant, brand_id: brand };
  const a = useAction();
  const candidates = proposals.filter((p) => COMPARABLE.includes(p.status));
  const [pick, setPick] = useState("");
  const [dialog, setDialog] = useState<{ kind: "stop" | "ack"; id: string } | null>(null);
  const chosen = candidates.find((p) => p.proposal_id === pick) ?? null;
  const canaryReason = !chosen
    ? "Choose a version first."
    : chosen.status !== "APPROVED"
      ? "A canary needs an approved version."
      : chosen.kind !== "retrieval_weighting"
        ? "Only a retrieval weighting can run as a canary."
        : null;
  return (
    <section className="card section" aria-labelledby={`${id}-h`} data-testid="learning-monitor">
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>Monitoring: shadow, canary, drift</h2>
          <p className="small muted">Compare a version with the live one offline, serve it to a small share of retrievals, and watch for drift. Nothing is promoted automatically.</p>
        </div>
      </div>
      <div className="card-body stack">
        <RoleNote reason={proposeBlock} />
        <div className="row" style={{ gap: "0.5rem", flexWrap: "wrap", alignItems: "end" }}>
          <div className="field">
            <label htmlFor={`${id}-p`}>Version</label>
            <select id={`${id}-p`} className="select" value={pick} onChange={(e) => setPick(e.target.value)} data-testid="monitor-proposal">
              <option value="">Choose…</option>
              {candidates.map((p) => (
                <option key={p.proposal_id} value={p.proposal_id}>
                  {p.target_key} v{p.version} ({humanize(p.status)})
                </option>
              ))}
            </select>
          </div>
          <button
            type="button"
            className="btn btn-sm"
            disabled={!!proposeBlock || a.busy || !chosen}
            onClick={() =>
              a.run(async () => {
                const r = await learningMonitorApi.shadow({ ...scope, scope_level: "brand", proposal_id: pick, corpus: "benchmark" });
                shadows.refresh();
                return `Shadow comparison against ${r.baseline_ref}: ${humanize(r.verdict)} (test data, not evidence).`;
              })
            }
            data-testid="monitor-shadow"
          >
            Compare in shadow
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={!!approveBlock || a.busy || !!canaryReason}
            title={approveBlock ?? canaryReason ?? undefined}
            onClick={() =>
              a.run(async () => {
                const r = await learningMonitorApi.startCanary({ ...scope, scope_level: "brand", proposal_id: pick, percent: 10, min_samples: 20, max_regression: 0.02 });
                canaries.refresh();
                return `Canary started for ${r.percent}% of retrievals.`;
              })
            }
            data-testid="monitor-canary"
          >
            Start 10% canary
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={!!proposeBlock || a.busy}
            onClick={() =>
              a.run(async () => {
                const r = await learningMonitorApi.scan(scope, 7);
                alerts.refresh();
                return `Drift scan: ${r.checks.length} checks, ${r.alerts.length} alert(s). No automatic action.`;
              })
            }
            data-testid="monitor-scan"
          >
            Scan for drift (7 days)
          </button>
        </div>
        <LdStatus a={a} testId="monitor" />
        <ResourceGate resources={[shadows, canaries, alerts]} header={null} loadingLabel="Loading monitoring records…" rows={1}>
          {() => {
            const sh = (shadows.state.data as ShadowList).shadow_runs;
            const ca = (canaries.state.data as CanaryList).canaries;
            const al = (alerts.state.data as DriftAlertList).alerts;
            return (
              <div className="stack">
                <h3>Drift alerts</h3>
                {al.length === 0 ? (
                  <p className="small muted">No alert recorded. An alert needs a scan with enough data.</p>
                ) : (
                  <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0 }}>
                    {al.map((x) => (
                      <li key={x.alert_id} data-testid="drift-alert">
                        <ToneBadge tone={x.severity === "critical" ? "bad" : "warn"}>{humanize(x.severity)}</ToneBadge> {humanize(x.metric_key)}: {scoreText(x.statistic)} (threshold {scoreText(x.threshold)}) · {formatUtc(x.created_at)} ·{" "}
                        {x.status === "OPEN" ? (
                          <button type="button" className="btn btn-sm" disabled={!!proposeBlock || a.busy} onClick={() => setDialog({ kind: "ack", id: x.alert_id })} data-testid="drift-ack">
                            Acknowledge
                          </button>
                        ) : (
                          <span className="small muted">acknowledged by {x.acknowledged_by ?? "not reported"}</span>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
                <h3>Canaries</h3>
                {ca.length === 0 ? (
                  <p className="small muted">No canary yet.</p>
                ) : (
                  <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0 }}>
                    {ca.map((c) => (
                      <li key={c.canary_id} data-testid="canary-row">
                        <ToneBadge tone={c.status === "FAILED" ? "bad" : c.status === "PASSED" ? "ok" : "idle"}>{humanize(c.status)}</ToneBadge> version <code>{shortId(c.proposal_id, 8)}</code> against {c.baseline_ref}, {c.percent}% · started{" "}
                        {formatUtc(c.started_at)}
                        {c.end_reason ? ` · ${c.end_reason}` : ""}{" "}
                        {c.status === "RUNNING" ? (
                          <button type="button" className="btn btn-sm btn-danger" disabled={!!proposeBlock || a.busy} onClick={() => setDialog({ kind: "stop", id: c.canary_id })} data-testid="canary-stop">
                            Stop
                          </button>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                )}
                <h3>Shadow comparisons</h3>
                {sh.length === 0 ? (
                  <p className="small muted">No comparison yet.</p>
                ) : (
                  <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0 }}>
                    {sh.map((s) => (
                      <li key={s.shadow_id} data-testid="shadow-row">
                        <ToneBadge tone={s.verdict === "regression" ? "bad" : s.verdict === "no_regression" ? "ok" : "idle"}>{humanize(s.verdict)}</ToneBadge> version <code>{shortId(s.proposal_id, 8)}</code> against {s.baseline_ref}, {s.case_count} cases ·{" "}
                        {formatUtc(s.created_at)} <SyntheticMark synthetic={s.synthetic} />
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            );
          }}
        </ResourceGate>
      </div>
      {dialog ? (
        <ReasonDialog
          title={dialog.kind === "stop" ? "Stop this canary" : "Acknowledge this alert"}
          confirmLabel={dialog.kind === "stop" ? "Stop canary" : "Acknowledge"}
          tone={dialog.kind === "stop" ? "danger" : "primary"}
          busy={a.busy}
          testId="monitor-dialog"
          onCancel={() => setDialog(null)}
          onConfirm={async (reason) => {
            const d = dialog;
            await a.run(async () => {
              if (d.kind === "stop") {
                await learningMonitorApi.stopCanary(d.id, scope, reason);
                canaries.refresh();
                return "Canary stopped: every retrieval uses the live version again.";
              }
              await learningMonitorApi.acknowledge(d.id, scope, reason);
              alerts.refresh();
              return "Alert acknowledged.";
            });
            setDialog(null);
          }}
        >
          <p className="small">{dialog.kind === "stop" ? "The live version keeps serving every retrieval. The record stays." : "Acknowledging records who looked at it. It changes no setting."}</p>
        </ReasonDialog>
      ) : null}
    </section>
  );
}
