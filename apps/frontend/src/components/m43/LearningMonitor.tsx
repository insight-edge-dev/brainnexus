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
const KIND: Record<string, string> = { retrieval_weighting: "How knowledge is weighed", prompt_template: "Wording of an instruction", strategy: "Content strategy" };
export const kindText = (k: string) => KIND[k] ?? humanize(k);
const WATCHED: Record<string, string> = {
  "retrieval.relevance": "How well the found knowledge fits",
  "retrieval.level_mix": "Where the knowledge comes from (brand, client or shared)",
  "retrieval.freshness_mix": "How new the knowledge is",
  "brain.outcome_mix": "How the runs of the Central Brain end",
};
const watched = (k: string) => WATCHED[k] ?? humanize(k.replace(/\./g, " "));
const VERDICT: Record<string, string> = { no_regression: "Not worse", regression: "Worse", insufficient_data: "Too few cases to say" };
const verdictText = (v: string) => VERDICT[v] ?? humanize(v);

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
  /** A version is stored as its ID, or as "learning:<scope>:<ID>:v<number>" when it was the one in use. */
  const named = (ref: string) => {
    const [, used, no] = /^learning:(?:brand:|shared:)?([^:]+):v(\d+)$/.exec(ref) ?? [];
    const p = proposals.find((x) => x.proposal_id === (used ?? ref));
    if (p) return `${kindText(p.kind)}, version ${p.version}`;
    if (no) return `${ref.startsWith("learning:shared:") ? "the shared " : ""}version ${no}`;
    if (ref.startsWith("default (")) return "the standard setting, because the stored version could not be used";
    return ({ default: "the standard setting", shared: "the shared setting", none: "nothing (no version was in use)" } as Record<string, string>)[ref] ?? `version ${shortId(ref, 8)}`;
  };
  const canaryReason = !chosen
    ? "Choose a version first."
    : chosen.status !== "APPROVED"
      ? "A trial needs an approved version."
      : chosen.kind !== "retrieval_weighting"
        ? "Only a version of how knowledge is weighed can run as a trial."
        : null;
  return (
    <section className="card section" aria-labelledby={`${id}-h`} data-testid="learning-monitor">
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>Comparisons, trials and changes over time</h2>
          <p className="small muted">Compare a new version with the one in use, try it on a small share of the searches, and see when results change over time. No version is put into use automatically.</p>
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
                  {kindText(p.kind)}, version {p.version} ({humanize(p.status)})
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
                return `Compared with ${named(r.baseline_ref)}: ${verdictText(r.verdict).toLowerCase()} (test data, not evidence).`;
              })
            }
            data-testid="monitor-shadow"
          >
            Compare with the one in use
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={!!approveBlock || a.busy || !!canaryReason}
            aria-describedby={approveBlock || canaryReason ? `${id}-why` : undefined}
            onClick={() =>
              a.run(async () => {
                const r = await learningMonitorApi.startCanary({ ...scope, scope_level: "brand", proposal_id: pick, percent: 10, min_samples: 20, max_regression: 0.02 });
                canaries.refresh();
                return `Trial started with ${r.percent}% of the searches.`;
              })
            }
            data-testid="monitor-canary"
          >
            Try with 10% of the searches
          </button>
          <button
            type="button"
            className="btn btn-sm"
            disabled={!!proposeBlock || a.busy}
            onClick={() =>
              a.run(async () => {
                const r = await learningMonitorApi.scan(scope, 7);
                alerts.refresh();
                return `${r.checks.length} figures checked, ${r.alerts.length} ${r.alerts.length === 1 ? "alert" : "alerts"}. No automatic action.`;
              })
            }
            data-testid="monitor-scan"
          >
            Look for changes (7 days)
          </button>
        </div>
        {approveBlock || canaryReason ? <p className="small muted" id={`${id}-why`} data-testid="monitor-why">Trial: {approveBlock ?? canaryReason}</p> : null}
        <LdStatus a={a} testId="monitor" />
        <ResourceGate resources={[shadows, canaries, alerts]} header={null} loadingLabel="Loading monitoring records…" rows={1}>
          {() => {
            const sh = (shadows.state.data as ShadowList).shadow_runs;
            const ca = (canaries.state.data as CanaryList).canaries;
            const al = (alerts.state.data as DriftAlertList).alerts;
            return (
              <div className="stack">
                <h3>Alerts about changes</h3>
                {al.length === 0 ? (
                  <p className="small muted">No alert recorded. An alert needs a check with enough data.</p>
                ) : (
                  <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0 }}>
                    {al.map((x) => (
                      <li key={x.alert_id} data-testid="drift-alert">
                        <ToneBadge tone={x.severity === "critical" ? "bad" : "warn"}>{humanize(x.severity)}</ToneBadge> {watched(x.metric_key)}: changed by {scoreText(x.statistic)} (limit {scoreText(x.threshold)}) · {formatUtc(x.created_at)} ·{" "}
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
                <h3>Trials</h3>
                {ca.length === 0 ? (
                  <p className="small muted">No trial yet.</p>
                ) : (
                  <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0 }}>
                    {ca.map((c) => (
                      <li key={c.canary_id} data-testid="canary-row">
                        <ToneBadge tone={c.status === "FAILED" ? "bad" : c.status === "PASSED" ? "ok" : "idle"}>{humanize(c.status)}</ToneBadge> {named(c.proposal_id)}, compared with {named(c.baseline_ref)}, {c.percent}% of the searches · started{" "}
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
                <h3>Comparisons</h3>
                {sh.length === 0 ? (
                  <p className="small muted">No comparison yet.</p>
                ) : (
                  <ul className="stack" style={{ listStyle: "none", margin: 0, padding: 0 }}>
                    {sh.map((s) => (
                      <li key={s.shadow_id} data-testid="shadow-row">
                        <ToneBadge tone={s.verdict === "regression" ? "bad" : s.verdict === "no_regression" ? "ok" : "idle"}>{verdictText(s.verdict)}</ToneBadge> {named(s.proposal_id)}, compared with {named(s.baseline_ref)}, {s.case_count} cases ·{" "}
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
          title={dialog.kind === "stop" ? "Stop this trial" : "Acknowledge this alert"}
          confirmLabel={dialog.kind === "stop" ? "Stop trial" : "Acknowledge"}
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
                return "Trial stopped: every search uses the version in use again.";
              }
              await learningMonitorApi.acknowledge(d.id, scope, reason);
              alerts.refresh();
              return "Alert acknowledged.";
            });
            setDialog(null);
          }}
        >
          <p className="small">{dialog.kind === "stop" ? "Every search uses the version in use again. The record stays." : "Acknowledging records who looked at it. It changes no setting."}</p>
        </ReasonDialog>
      ) : null}
    </section>
  );
}
