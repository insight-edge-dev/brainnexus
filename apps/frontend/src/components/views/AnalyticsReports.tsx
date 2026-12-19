/**
 * Read-only renderers for the W16 / W17 / W18 report bodies (`AnalyticsRunResult.report`, typed loosely in the
 * contract as Record<string, unknown>). They render exactly what the backend returned:
 * - a MISSING value is shown as "Missing" with its reason, never as 0 and never interpolated;
 * - no totals, ranks, averages or new performance numbers are computed here;
 * - conflicts are shown as annotations with every reported value (never averaged or picked);
 * - every synthetic value carries the SYNTHETIC label; manual evidence and recorded exports are named as such;
 * - proposals show their hypothesis status and approval status as returned. Nothing here can approve or apply.
 */
import type { ReactNode } from "react";
import type { AnalyticsRunResult } from "../../contracts/generated";
import { humanize, platformLabel, shortId } from "../../lib/format";
import { SyntheticLabel } from "../SyntheticLabel";
import { ItemList } from "../ui/workflow";

type Rec = Record<string, unknown>;

export function asRec(v: unknown): Rec {
  return v && typeof v === "object" && !Array.isArray(v) ? (v as Rec) : {};
}
export function asArr(v: unknown): Rec[] {
  return Array.isArray(v) ? v.filter((x): x is Rec => !!x && typeof x === "object" && !Array.isArray(x)) : [];
}
function strs(v: unknown): string[] {
  return Array.isArray(v) ? v.map((x) => String(x)) : [];
}
function txt(v: unknown, none = "—"): string {
  return v === null || v === undefined || v === "" ? none : String(v);
}
function windowText(start: unknown, end: unknown): string {
  if (typeof start !== "string" || typeof end !== "string") return "window not recorded";
  return `${start.slice(0, 16).replace("T", " ")} → ${end.slice(0, 16).replace("T", " ")} UTC`;
}

/** A metric value exactly as returned. MISSING (or a null value) is "Missing" with its reason: never 0. */
export function MetricValue({ value, unit, status, reason }: { value: unknown; unit?: unknown; status?: unknown; reason?: unknown }) {
  if (status === "MISSING" || value === null || value === undefined) {
    return (
      <span className="cell-title" data-testid="metric-missing" data-state="MISSING">
        <span className="pill warn">Missing</span>
        <span className="cell-sub">{txt(reason, "no reason recorded")}</span>
      </span>
    );
  }
  return (
    <span data-testid="metric-value">
      {String(value)}
      {unit ? <span className="cell-sub"> {String(unit)}</span> : null}
    </span>
  );
}

/** Evidence class of one fact or event (recorded export, manual evidence or synthetic), plus the SYNTHETIC label
 * whenever the backend flags the value synthetic: a synthetic sample of manual evidence shows BOTH. */
export function EvidenceClass({ evidenceClass, synthetic }: { evidenceClass: unknown; synthetic?: unknown }) {
  if (evidenceClass === "synthetic") {
    return (
      <span data-testid="evidence-class" data-class="synthetic">
        <SyntheticLabel /> <span className="cell-sub">synthetic test data</span>
      </span>
    );
  }
  const label = synthetic === true ? (
    <>
      {" "}
      <SyntheticLabel />
    </>
  ) : null;
  if (evidenceClass === "manual") {
    return (
      <span className="chip-row">
        <span className="badge badge-warn" data-testid="evidence-class" data-class="manual" data-synthetic={String(synthetic === true)} title="Manually recorded evidence, not a live API value">
          Manual evidence
        </span>
        {label}
      </span>
    );
  }
  if (evidenceClass === "recorded") {
    return (
      <span className="chip-row">
        <span className="badge badge-ok" data-testid="evidence-class" data-class="recorded" data-synthetic={String(synthetic === true)} title="A recorded export with an evidence reference">
          Recorded export
        </span>
        {label}
      </span>
    );
  }
  if (synthetic === true) {
    return (
      <span data-testid="evidence-class" data-class="synthetic">
        <SyntheticLabel /> <span className="cell-sub">synthetic test data</span>
      </span>
    );
  }
  return (
    <span className="badge badge-neutral" data-testid="evidence-class" data-class="unknown">
      {txt(evidenceClass, "unknown")}
    </span>
  );
}

/** Approval status as returned (PENDING / GO / REJECTED), or HELD when the run stopped before any approval. */
export function approvalState(run: AnalyticsRunResult): string {
  if (run.status === "HELD" || run.status === "FAILED" || run.status === "DENIED") return "HELD";
  if (run.kind === "optimization_proposal" && run.proposal_status) return run.proposal_status;
  if (run.approval_id) return run.approval_decision || "PENDING";
  return "NONE";
}

/** approver_id / approver_kind are new optional summary fields (Batch 5 lane D); read without relying on the
 * committed generated.ts so the console compiles before and after contract regeneration. */
export function approverOf(run: AnalyticsRunResult): { approver_id?: string | null; approver_kind?: string | null } {
  return run as { approver_id?: string | null; approver_kind?: string | null };
}

export function ApprovalStatus({ run }: { run: AnalyticsRunResult }) {
  const s = approvalState(run);
  const tone = s === "GO" ? "ok" : s === "REJECTED" || s === "HELD" ? "bad" : s === "PENDING" ? "warn" : "";
  const decided = s === "GO" || s === "REJECTED";
  return (
    <span className="chip-row" data-testid="approval-status" data-state={s}>
      <span className={`pill ${tone}`}>{s === "NONE" ? "No approval" : s}</span>
      {decided ? (
        <span className="cell-sub" data-testid="approver" data-approver-id={approverOf(run).approver_id ?? ""}>
          {approverOf(run).approver_id ? (
            <>
              Decided by <code>{approverOf(run).approver_id}</code>
              {approverOf(run).approver_kind ? ` (${humanize(approverOf(run).approver_kind)})` : ""}, a named human in Approvals other than the requester.
            </>
          ) : (
            "Decided by a named human in Approvals (the approver is not part of this summary; see Approvals)."
          )}
        </span>
      ) : null}
    </span>
  );
}

function Table({ caption, head, rows, testId, none }: { caption: ReactNode; head: string[]; rows: ReactNode[][]; testId: string; none: string }) {
  if (rows.length === 0) return <p className="muted" data-testid={testId}>{none}</p>;
  return (
    <div className="table-wrap">
      <table data-testid={testId}>
        <caption>{caption}</caption>
        <thead>
          <tr>
            {head.map((h) => (
              <th key={h} scope="col">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((c, j) => (
                <td key={j}>{c}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Statements({ items, testId }: { items: unknown; testId: string }) {
  return <ItemList testId={testId} none="No statements recorded." items={strs(items)} />;
}

// ---- W16 ----------------------------------------------------------------------------------------------
export function MetricReport({ report }: { report: Rec }) {
  const facts = asArr(report.facts);
  const ref = new Map(facts.map((f) => [String(f.fact_id), f]));
  const view = asRec(report.view);
  const platforms = asArr(view.platforms);
  const entitlements = asArr(report.entitlements);
  const conflicts = asArr(report.conflicts);
  const quarantined = asArr(report.quarantined);
  return (
    <div className="stack" data-testid="w16-report">
      <Statements items={view.statements} testId="w16-statements" />
      <h3>Metric entitlements</h3>
      <Table
        testId="w16-entitlements"
        caption="Which channels may report which evidence (as decided by A42)"
        none="No entitlement rows recorded."
        head={["Platform", "Channel", "Status", "Allowed sources", "AI memory", "Reason"]}
        rows={entitlements.map((e) => [
          platformLabel(String(e.platform)),
          <code key="c">{txt(e.channel_id)}</code>,
          <span key="s" className={`badge ${e.status === "AUTHORIZED" ? "badge-ok" : e.status === "REPORTING_ONLY" ? "badge-info" : "badge-warn"}`} data-testid="entitlement-status" data-state={String(e.status)}>
            {e.status === "REPORTING_ONLY" ? "Reporting only" : humanize(String(e.status))}
          </span>,
          strs(e.allowed_sources).map(humanize).join(", ") || "none",
          e.memory_eligible ? "eligible" : "not eligible",
          txt(e.reason),
        ])}
      />
      <h3>Metrics per platform and channel (no totals, no cross-platform rank)</h3>
      {platforms.length === 0 ? (
        <p className="muted" data-testid="w16-no-facts">
          No metric facts in this report. Nothing was estimated or filled in.
        </p>
      ) : (
        platforms.map((p) =>
          asArr(p.channels).map((c) => (
            <Table
              key={`${String(p.platform)}-${String(c.channel_id)}`}
              testId="w16-metrics"
              caption={
                <>
                  {platformLabel(String(p.platform))} · <code>{txt(c.channel_id)}</code>
                </>
              }
              none="No metrics."
              head={["Metric", "Value", "Measure", "Evidence", "Provenance", "Period", "Annotations"]}
              rows={asArr(c.metrics).map((m) => {
                const f = ref.get(String(m.fact_id)) ?? {};
                return [
                  <span key="m" className="cell-title">
                    {txt(m.metric)}
                    <span className="cell-sub">v{txt(m.version)}</span>
                  </span>,
                  <MetricValue key="v" value={m.value} unit={m.unit} status={m.status} reason={m.missing_reason} />,
                  humanize(String(m.measure_class ?? "")),
                  <EvidenceClass key="e" evidenceClass={m.evidence_class} synthetic={m.synthetic} />,
                  <span key="p" className="cell-title" data-testid="provenance">
                    <code>{txt(m.fact_id)}</code>
                    <span className="cell-sub">{txt(f.evidence_ref, "no evidence reference in this summary")}</span>
                  </span>,
                  windowText(m.window_start_at, m.window_end_at),
                  <ItemList key="a" none="None." items={strs(m.flags)} testId="fact-flags" />,
                ];
              })}
            />
          )),
        )
      )}
      <div className="grid grid-2">
        <div className="stack">
          <h3>Conflicts (annotated, never averaged or picked)</h3>
          <ItemList
            testId="w16-conflicts"
            none="No conflicting sources."
            items={conflicts.map((c) => `${platformLabel(String(c.platform))} ${txt(c.channel_id)} · ${txt(c.metric)}: values reported ${strs(c.values).join(" and ")} (facts ${strs(c.fact_ids).join(", ")}) — ${txt(c.resolution)}`)}
          />
        </div>
        <div className="stack">
          <h3>Quarantined observations</h3>
          <ItemList
            testId="w16-quarantined"
            none="Nothing quarantined."
            items={quarantined.map((q) => `${txt(q.observation_id)} (${txt(q.record_id)}): ${strs(q.reasons).join("; ")}`)}
          />
        </div>
      </div>
    </div>
  );
}

// ---- W17 ----------------------------------------------------------------------------------------------
function ratio(v: unknown): ReactNode {
  return v === null || v === undefined ? <span className="cell-sub">not defined (zero denominator)</span> : String(v);
}

export function AttributionReport({ report }: { report: Rec }) {
  const funnels = asArr(report.funnels);
  const claims = asArr(report.attribution);
  const comparison = asRec(report.comparison);
  const log = asArr(report.rejection_log);
  const vo = asRec(comparison.verified_outcomes);
  return (
    <div className="stack" data-testid="w17-report">
      <p className="muted">
        First-party scope is PENDING: every event is manual evidence or synthetic. {txt(report.causality, "")}
      </p>
      <Table
        testId="w17-funnels"
        caption="First-party funnels per period, origin, link tag and evidence class (counts as returned)"
        none="No accepted first-party events."
        head={["Period", "Origin", "Link tag", "Evidence", "Clicks", "Qualified visits", "Verified outcomes", "Calculated ratios"]}
        rows={funnels.map((f) => {
          const c = asRec(f.counts);
          const r = asRec(f.calculated_ratios);
          return [
            humanize(String(f.period)),
            txt(f.origin_platform),
            <code key="t">{txt(f.link_tag)}</code>,
            <EvidenceClass key="e" evidenceClass={f.evidence_class} synthetic={f.synthetic} />,
            txt(c.click),
            txt(c.qualified_visit),
            txt(c.verified_outcome),
            <span key="r" className="cell-title">
              <span>visit/click: {ratio(r.qualified_visit_per_click)}</span>
              <span>outcome/visit: {ratio(r.verified_outcome_per_qualified_visit)}</span>
            </span>,
          ];
        })}
      />
      <h3>Attribution claims (correlation, not causation)</h3>
      <Table
        testId="w17-claims"
        caption="Each claim with its confidence and evidence"
        none="No outcome to attribute."
        head={["Outcome event", "Status", "Link tag", "Confidence", "Evidence", "Reason"]}
        rows={claims.map((c) => [
          <code key="o">{txt(c.outcome_event_id)}</code>,
          humanize(String(c.status)),
          txt(c.link_tag, "unlinked"),
          <span key="c" className="pill" data-testid="attribution-confidence" data-state={String(c.confidence)}>
            {humanize(String(c.confidence ?? "none"))}
            {c.synthetic === true ? <SyntheticLabel /> : null}
          </span>,
          <ItemList key="e" none="No evidence." testId="claim-evidence" items={asArr(c.evidence).map((e) => `${txt(e.event_id)} · ${txt(e.evidence_ref)}`)} />,
          txt(c.reason),
        ])}
      />
      <div className="grid grid-2">
        <div className="stack" data-testid="w17-comparison" data-state={txt(comparison.status, "NOT_REQUESTED")}>
          <h3>Reporting-period comparison (like-for-like only)</h3>
          <p>
            Comparison: <strong>{humanize(txt(comparison.status, "NOT_REQUESTED"))}</strong>
          </p>
          {comparison.status === "COMPARABLE" ? (
            <p className="muted">
              Verified outcomes as returned: current {txt(vo.current, "missing")} · comparison {txt(vo.comparison, "missing")}.
            </p>
          ) : (
            <ItemList none="No comparison window was requested." items={strs(comparison.reasons)} />
          )}
        </div>
        <div className="stack">
          <h3>Rejected and replayed events</h3>
          <ItemList testId="w17-rejections" none="None." items={log.map((l) => `${txt(l.event_id)} · ${humanize(String(l.kind))}: ${strs(l.reasons).join("; ")}`)} />
        </div>
      </div>
    </div>
  );
}

// ---- W18 ----------------------------------------------------------------------------------------------
export function OptimizationProposal({ report }: { report: Rec }) {
  const signals = asArr(report.signals);
  const hyps = asArr(report.hypotheses);
  const rec = asRec(report.recommendation);
  const alts = asArr(report.alternatives);
  const exp = asRec(report.experiment);
  const variants = asArr(report.variants);
  const record = asRec(report.experiment_record);
  const mem = asRec(report.memory_proposal);
  return (
    <div className="stack" data-testid="w18-report">
      <Table
        testId="w18-signals"
        caption="Diagnosed signals from approved W16/W17 facts (values and changes as returned)"
        none="No signal."
        head={["Platform · channel", "Metric", "Current", "Previous", "Change", "Evidence", "Note"]}
        rows={signals.map((s) => [
          <span key="p" className="cell-title">
            {platformLabel(String(s.platform))}
            <span className="cell-sub">{txt(s.channel_id)}</span>
          </span>,
          txt(s.metric),
          <MetricValue key="c" value={s.current_value} reason="no current value recorded" />,
          s.kind === "LEVEL_ONLY" ? <span className="cell-sub">one window only</span> : <MetricValue key="pv" value={s.previous_value} reason="no previous value recorded" />,
          s.change_pct === null || s.change_pct === undefined ? <span className="cell-sub">not claimed</span> : `${String(s.change_pct)}%`,
          <EvidenceClass key="e" evidenceClass={s.evidence_class} />,
          txt(s.note),
        ])}
      />
      <h3>Hypotheses</h3>
      <Table
        testId="w18-hypotheses"
        caption="Several hypotheses per signal; none is a proven cause"
        none="No hypotheses."
        head={["Priority", "Statement", "Hypothesis status", "Confidence", "Supporting facts"]}
        rows={hyps.map((h) => [
          txt(h.priority),
          txt(h.statement),
          <span key="s" className="pill warn" data-testid="hypothesis-status" data-state={String(h.status)}>
            {txt(h.status)}
          </span>,
          humanize(String(h.confidence ?? "")),
          strs(h.supporting_fact_ids).join(", ") || "none",
        ])}
      />
      <div className="grid grid-2">
        <div className="stack" data-testid="w18-recommendation">
          <h3>Recommendation (a proposal, never applied)</h3>
          <p>
            {humanize(String(rec.action ?? ""))}: {txt(rec.summary)}
          </p>
          <p className="muted">
            Threshold {txt(report.threshold_level)} · compliance hold: {report.compliance_hold ? "yes" : "no"}
          </p>
          <h3>Alternatives</h3>
          <ItemList none="None." items={alts.map((a) => `${humanize(String(a.action ?? ""))}: ${txt(a.summary)}`)} />
        </div>
        <div className="stack" data-testid="w18-experiment">
          <h3>Experiment (specification only)</h3>
          <p>
            {exp.experiment_id ? <code>{String(exp.experiment_id)}</code> : "No experiment"} · {humanize(String(exp.status ?? "not planned"))}
            {exp.variable ? ` · one variable: ${humanize(String(exp.variable))}` : ""}
          </p>
          <p className="muted">
            Window {txt(exp.window_days)} days · minimum {txt(exp.min_observations_per_arm)} observations per arm · prohibited: {strs(exp.prohibited).join(", ") || "—"}
          </p>
          <ItemList testId="w18-variants" none="No variant specifications." items={variants.map((v) => `${txt(v.arm)} (v${txt(v.version)}, ${humanize(String(v.status ?? ""))}, applied: ${v.applied ? "yes" : "no"}): ${txt(v.spec)}`)} />
          <p className="muted" data-testid="w18-experiment-record">
            Record: {humanize(String(record.outcome ?? "not recorded"))}. {strs(record.reasons).join(" ")}
          </p>
          <p className="muted">
            Memory: {humanize(String(mem.status ?? "none"))} in <code>{txt(mem.namespace)}</code> · write {txt(mem.memory_write)} · cross-brand {mem.cross_brand ? "yes" : "no"}
          </p>
        </div>
      </div>
    </div>
  );
}

export function sourceList(ids: string[] | undefined): string {
  return (ids ?? []).map((x) => shortId(x)).join(", ") || "none";
}
