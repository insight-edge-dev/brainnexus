"use client";

import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type { BrandList, ThinkTankCreate, ThinkTankList, ThinkTankPoolOut, ThinkTankResult } from "../../contracts/generated";
import { MOCK_THINK_TANK_POOL, MOCK_THINK_TANK_SESSIONS, MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { SandboxApiError, sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll } from "../../lib/use-sandbox";
import { pickBrand, useConsoleResource } from "../../lib/use-workflow";
import { humanize } from "../../lib/format";
import { ConnectionError } from "../ConnectionError";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, KpiCard, LoadingState, Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { ItemList, KindBadge, OfflineSampleNotice, RunCard } from "../ui/workflow";

type Lens = ThinkTankCreate["perspectives"][number];
const LENSES: Lens[] = ["growth", "compliance", "editorial", "audience", "brand", "evidence"];
const TRIGGERS: ThinkTankCreate["trigger"][] = ["complex_content", "original_research", "high_impact_decision", "low_evidence", "material_disagreement"];

function newKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `k-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function errText(e: unknown): string {
  if (e instanceof SandboxApiError) return `${e.message} (${e.errorCode})`;
  return e instanceof Error ? e.message : "Unknown error";
}

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Operations · W07"
      title="Creative Think Tank"
      subtitle="A03 plans a bounded session from the existing participant pool, A55 records one evidence-linked position per lens (the brand's approved knowledge only), A04 challenges every option (at most two rounds, a compliance veto, evidence leads, never a vote), A18 proposes one plan with alternatives and dissent, A44 reviews it independently and A48 keeps the record. The outcome is a recommendation: a named human other than the requester decides in Approvals. Nothing is produced or published."
      actions={
        onRefresh ? (
          <button type="button" className="btn btn-sm" onClick={onRefresh}>
            <Icon name="refresh" size={14} /> Refresh
          </button>
        ) : undefined
      }
    />
  );
}

function SessionForm({ brandId, offline, pool, onDone }: { brandId: string; offline: boolean; pool: ThinkTankPoolOut; onDone: () => void }) {
  const ids = { q: useId(), trig: useId(), o1: useId(), o1s: useId(), o2: useId(), o2s: useId(), crit: useId() };
  const [question, setQuestion] = useState("");
  const [trigger, setTrigger] = useState<ThinkTankCreate["trigger"]>("material_disagreement");
  const [lenses, setLenses] = useState<Lens[]>(["compliance", "editorial", "audience"]);
  const [opts, setOpts] = useState([{ title: "", summary: "" }, { title: "", summary: "" }]);
  const [criterion, setCriterion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ThinkTankResult | null>(null);
  const filled = opts.filter((o) => o.title.trim().length >= 3 && o.summary.trim().length >= 3);
  const ready = !offline && !!brandId && question.trim().length >= 3 && lenses.length > 0 && filled.length > 0 && criterion.trim().length > 0;
  const names = Object.fromEntries(pool.participants.map((p) => [p.lens, `${p.role_id} ${p.role_name}`]));

  async function submit() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const out = await sandboxApi.createThinkTankSession(
        {
          brand_id: brandId,
          question: question.trim(),
          trigger,
          perspectives: lenses,
          options: filled.map((o) => ({ title: o.title.trim(), summary: o.summary.trim(), knowledge_refs: [] })),
          outcome_criteria: [criterion.trim()],
        },
        newKey(),
      );
      setResult(out);
      onDone();
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" data-testid="think-tank-form">
      <div className="card-head">
        <div>
          <h2>Request a session</h2>
          <p>
            Runs W07 once in the sandbox (deterministic lenses, no model call). A &quot;do nothing&quot; baseline is added. The result is a recommendation pending a human; this form cannot approve it.
          </p>
        </div>
        <KindBadge kind="EXECUTABLE" label="Executable: submit a session" />
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">Offline Demo Mode: submitting is disabled (no backend).</Notice>}
        <div className="grid grid-2">
          <div className="field span-2">
            <label htmlFor={ids.q}>Decision question</label>
            <input id={ids.q} className="input" maxLength={500} value={question} disabled={busy || offline} onChange={(e) => setQuestion(e.target.value)} data-testid="tt-question" />
          </div>
          <div className="field">
            <label htmlFor={ids.trig}>Trigger</label>
            <select id={ids.trig} className="select" value={trigger} disabled={busy || offline} onChange={(e) => setTrigger(e.target.value as ThinkTankCreate["trigger"])}>
              {TRIGGERS.map((t) => <option key={t} value={t}>{humanize(t)}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor={ids.crit}>Outcome criterion</label>
            <input id={ids.crit} className="input" maxLength={200} value={criterion} disabled={busy || offline} onChange={(e) => setCriterion(e.target.value)} data-testid="tt-criterion" />
          </div>
          <fieldset className="field span-2" disabled={busy || offline}>
            <legend>Perspectives (registry roles from the pool; compliance joins if mandatory)</legend>
            <div className="chip-row">
              {LENSES.map((l) => (
                <label key={l} className="check-row">
                  <input type="checkbox" checked={lenses.includes(l)} onChange={(e) => setLenses((cur) => (e.target.checked ? [...cur, l] : cur.filter((x) => x !== l)))} />
                  {humanize(l)} <span className="muted">({names[l] ?? "not in pool"})</span>
                </label>
              ))}
            </div>
          </fieldset>
          {opts.map((o, i) => (
            <div key={i} className="field span-2">
              <label htmlFor={i === 0 ? ids.o1 : ids.o2}>Option {i + 1} title and summary</label>
              <input id={i === 0 ? ids.o1 : ids.o2} className="input" maxLength={120} value={o.title} disabled={busy || offline} placeholder="Title"
                onChange={(e) => setOpts((cur) => cur.map((x, j) => (j === i ? { ...x, title: e.target.value } : x)))} data-testid={`tt-option-${i + 1}-title`} />
              <input id={i === 0 ? ids.o1s : ids.o2s} aria-label={`Option ${i + 1} summary`} className="input mt-1" maxLength={400} value={o.summary} disabled={busy || offline} placeholder="Summary"
                onChange={(e) => setOpts((cur) => cur.map((x, j) => (j === i ? { ...x, summary: e.target.value } : x)))} data-testid={`tt-option-${i + 1}-summary`} />
            </div>
          ))}
        </div>
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !ready} data-testid="tt-submit">
            <Icon name="users" size={14} /> {busy ? "Running session…" : "Run think tank session (W07)"}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {result && (
          <div role="status" data-testid="tt-result" data-status={result.status}>
            <Notice tone={result.approval_id ? "ok" : "warn"}>
              {result.approval_id
                ? `Session recorded: ${humanize(result.outcome)}. A recommendation now waits for a named human in Approvals. Nothing was published.`
                : `${humanize(result.status)}: ${result.failure_message ?? humanize(result.outcome)}. No approval was created.`}
            </Notice>
          </div>
        )}
      </div>
    </section>
  );
}

function SessionDetail({ s }: { s: ThinkTankResult }) {
  const votes = s.votes ?? [];
  return (
    <RunCard
      run={s}
      testId="think-tank-session"
      title={<>{s.question ?? "Think tank session"} <SyntheticLabel /></>}
      approvalWhat="whether this direction goes ahead"
    >
      <dl className="kv">
        <dt>Mode</dt>
        <dd>{humanize(s.mode)} · rounds {s.rounds_used ?? "—"} of {s.max_rounds ?? "—"}</dd>
        <dt>Participants</dt>
        <dd>{(s.participants ?? []).map((p) => `${humanize(p.lens)} (${p.role_id})`).join(", ") || "none recorded"}</dd>
        <dt>Outcome</dt>
        <dd data-testid="tt-outcome">{humanize(s.outcome) || "not reached"}</dd>
        <dt>Review</dt>
        <dd>{s.review_disposition ? `${humanize(s.review_disposition)} · ${s.approval_level ?? ""} (${s.approver_role ?? "approver"})` : "not reached"}</dd>
      </dl>
      {s.decision_title && (
        <Notice tone="info" icon="studio">
          <strong>Proposed direction:</strong> {s.decision_title}. <KindBadge kind="PROPOSAL" /> Evidence decides, never the vote.
        </Notice>
      )}
      <div className="table-wrap">
        <table className="table" data-testid="tt-options">
          <thead>
            <tr>
              <th scope="col">Option</th>
              <th scope="col">Status</th>
              <th scope="col">Approved evidence</th>
              <th scope="col">Preferences (not decisive)</th>
              <th scope="col">Findings</th>
            </tr>
          </thead>
          <tbody>
            {(s.options ?? []).map((o) => (
              <tr key={o.option_id} data-testid="tt-option-row" data-option-id={o.option_id} data-status={o.status ?? ""}>
                <td>
                  <code>{o.option_id}</code> {o.title} {o.option_id === s.leading_option_id ? <span className="badge badge-accent">evidence leader</span> : null}
                </td>
                <td><StatusBadge value={(o.status ?? "unknown").toLowerCase() === "blocked" ? "denied" : (o.status ?? "unknown").toLowerCase()} label={humanize(o.status) || "—"} /></td>
                <td>{o.evidence_items ?? 0} item(s) · {o.evidence_sources ?? 0} source(s)</td>
                <td>{votes.find((v) => v.option_id === o.option_id)?.votes ?? 0}</td>
                <td className="muted">{(o.findings ?? []).map((f) => `${f.severity ?? ""} ${f.detail ?? f.rule ?? ""}`.trim()).join("; ") || "none"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="grid grid-2">
        <div className="stack">
          <h3>Dissent (kept, not dropped)</h3>
          <ItemList
            testId="tt-dissent"
            none="No dissent recorded."
            items={(s.dissent ?? []).map((d) => `${humanize(d.kind)} · ${humanize(d.lens)} ${d.role_id} → ${d.preferred_option_id ?? "none"}: ${d.reason}`)}
          />
        </div>
        <div className="stack">
          <h3>Alternatives</h3>
          <ItemList testId="tt-alternatives" none="No alternatives (no plan was proposed)." items={(s.alternatives ?? []).map((a) => `${a.option_id} ${a.title} [${a.status}]: ${a.reason}`)} />
        </div>
        <div className="stack">
          <h3>Trade-offs and uncertainty</h3>
          <ItemList none="None recorded." items={[...(s.tradeoffs ?? []), ...(s.uncertainty ?? [])]} />
        </div>
        <div className="stack">
          <h3>Required validation before production</h3>
          <ItemList none="None recorded." items={s.required_validation ?? []} />
        </div>
      </div>
      {(s.unavailable_metrics ?? []).length > 0 && (
        <p className="muted">Not measurable in the sandbox (shown as unavailable, never estimated): {(s.unavailable_metrics ?? []).join(", ")}.</p>
      )}
    </RunCard>
  );
}

export function ThinkTankView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  const pool = useConsoleResource<ThinkTankPoolOut>(mode, sandboxApi.thinkTankPool, MOCK_THINK_TANK_POOL);
  const [chosen, setChosen] = useState("");
  const brand = pickBrand(brands.state.data?.items, chosen);
  const loadSessions = useCallback(
    () => (brand ? sandboxApi.thinkTankSessions(brand) : Promise.resolve<ThinkTankList>({ items: [], next_cursor: null, synthetic: true })),
    [brand],
  );
  const sessions = useConsoleResource<ThinkTankList>(mode, loadSessions, MOCK_THINK_TANK_SESSIONS);
  const retryAll = useRetryAll(brands.retry, pool.retry, sessions.retry);
  const failed = [brands, pool, sessions].find((x) => x.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !pool.state.data || !sessions.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading think tank sessions…" rows={3} kpis={3} />
      </>
    );
  }
  const items = sessions.state.data.items;
  const p = pool.state.data;
  const pending = items.filter((i) => i.approval_id && (!i.approval_decision || i.approval_decision === "PENDING")).length;
  return (
    <>
      <Header onRefresh={offline ? undefined : sessions.refresh} />
      <div className="stack">
        {offline && <OfflineSampleNotice what="think tank sessions" />}
        {brands.state.data.items.length > 1 && (
          <div className="field">
            <label htmlFor="tt-brand">Brand</label>
            <select id="tt-brand" className="select" value={brand} onChange={(e) => setChosen(e.target.value)}>
              {brands.state.data.items.map((b) => <option key={b.brand_id} value={b.brand_id}>{b.name ?? b.brand_id}</option>)}
            </select>
          </div>
        )}
        <div className="grid grid-kpi">
          <KpiCard label="Sessions listed" value={items.length} note="W07 runs of this brand" icon="users" />
          <KpiCard label="Pending a human" value={pending} note="Decided only in Approvals" icon="clock" tone={pending ? "amber" : ""} testId="kpi-tt-pending" />
          <KpiCard label="Held" value={items.filter((i) => i.status === "HELD").length} note="Blocked, thin knowledge or irresolvable" icon="ban" />
        </div>
        <section className="card" data-testid="think-tank-pool">
          <div className="card-head">
            <div>
              <h2>Participant pool and gates <SyntheticLabel /></h2>
              <p>{p.note}</p>
            </div>
          </div>
          <div className="card-body stack">
            <div className="chip-row">
              {p.participants.map((x) => (
                <span key={x.lens} className="pill" data-testid="tt-pool-lens">
                  {humanize(x.lens)} · {x.role_id} {x.role_name}
                  {x.mandatory ? " (mandatory)" : ""}
                </span>
              ))}
            </div>
            <p className="muted">
              Up to {p.max_participants} perspectives, {p.max_options} options and {p.max_rounds} rounds; at least {p.min_grounding_items} approved knowledge items per option. Gates:{" "}
              {p.gates.join("; ")}.
            </p>
          </div>
        </section>
        <SessionForm brandId={brand} offline={offline} pool={p} onDone={sessions.refresh} />
        {items.length === 0 ? (
          <EmptyState icon="users" title="No think tank sessions yet" testId="tt-empty">
            Request one above. A session with thin knowledge or no compliant option is held before any approval is created.
          </EmptyState>
        ) : (
          items.map((s) => <SessionDetail key={s.execution_id} s={s} />)
        )}
      </div>
    </>
  );
}
