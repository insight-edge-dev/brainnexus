"use client";

/**
 * W22 submission: a capacity review of one target role from measured queue windows typed by the operator
 * (caller-supplied telemetry: checked by the backend, never evidence). Nothing is prefilled or estimated.
 * Every outcome is a proposal pending a human other than the requester; nothing becomes executable.
 * A new role boundary (``proposal``) can be sent through the API; this form covers worker-pool reviews.
 */
import { useId, useState } from "react";
import type { AgentFactoryCreate, AgentFactoryResult, FactoryTargetCreate, WorkloadSampleCreate } from "../../contracts/generated";
import { sandboxApi } from "../../lib/sandbox-client";
import { humanize } from "../../lib/format";
import { Icon } from "../ui/Icon";
import { Notice } from "../ui/primitives";
import { KindBadge } from "../ui/workflow";
import { FormErrors, PATTERNS, SubmissionOutcome, errText, lenErr, newKey, numOrNull } from "./shared";

const TRIGGERS: AgentFactoryCreate["trigger"][] = ["persistent_backlog", "deadline_breach", "capability_gap", "worker_failure", "expansion_request"];
const METRICS: FactoryTargetCreate["metric"][] = ["queue_age_minutes", "sla_miss_rate", "throughput_per_hour", "capability_coverage"];
const SAMPLE_FIELDS = [
  ["window_start", "Window start (UTC, YYYY-MM-DDTHH:MMZ)"],
  ["minutes", "Minutes (5–1440)"],
  ["workers", "Workers (0–64)"],
  ["arrivals", "Arrivals"],
  ["completed", "Completed"],
  ["backlog_end", "Backlog at end"],
  ["failed", "Failed (optional)"],
  ["sla_misses", "SLA misses (optional)"],
] as const;
type SampleKey = (typeof SAMPLE_FIELDS)[number][0];
type SampleRow = Record<SampleKey, string>;
const EMPTY_SAMPLE: SampleRow = { window_start: "", minutes: "", workers: "", arrivals: "", completed: "", backlog_end: "", failed: "", sla_misses: "" };

function intIn(v: string, lo: number, hi: number): number | null {
  const n = numOrNull(v);
  return n !== null && Number.isInteger(n) && n >= lo && n <= hi ? n : null;
}

export function FactoryProposalForm({ brandId, offline, actorId, onDone }: { brandId: string; offline: boolean; actorId: string | null; onDone: () => void }) {
  const id = useId();
  const [trigger, setTrigger] = useState<AgentFactoryCreate["trigger"]>("persistent_backlog");
  const [summary, setSummary] = useState("");
  const [role, setRole] = useState("");
  const [current, setCurrent] = useState("");
  const [max, setMax] = useState("");
  const [memPer, setMemPer] = useState("");
  const [metric, setMetric] = useState<FactoryTargetCreate["metric"]>("queue_age_minutes");
  const [target, setTarget] = useState("");
  const [samples, setSamples] = useState<SampleRow[]>([{ ...EMPTY_SAMPLE }]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<AgentFactoryResult | null>(null);

  const errors: string[] = [];
  if (!brandId) errors.push("No brand in scope");
  const s = lenErr("Summary", summary, 3, 300);
  if (s) errors.push(s);
  if (!PATTERNS.role.test(role)) errors.push("Target role: a registry role ID A01–A65");
  const cw = intIn(current, 1, 64);
  const mw = intIn(max, 1, 64);
  if (cw === null) errors.push("Current workers: 1–64");
  if (mw === null) errors.push("Approved maximum workers: 1–64");
  const mp = numOrNull(memPer);
  if (mp === null || mp <= 0 || mp > 100) errors.push("Memory per worker: a percentage above 0 and at most 100");
  const tv = numOrNull(target);
  if (tv === null || tv < 0) errors.push("Target value: a number ≥ 0");
  const parsed: (WorkloadSampleCreate | null)[] = samples.map((r, i) => {
    const n = i + 1;
    const bad = (m: string) => {
      errors.push(`Window ${n}: ${m}`);
      return null;
    };
    if (!PATTERNS.utcMinute.test(r.window_start)) return bad("start must be UTC like 2026-12-18T09:00Z");
    const minutes = intIn(r.minutes, 5, 1440);
    const workers = intIn(r.workers, 0, 64);
    const arrivals = intIn(r.arrivals, 0, 1_000_000);
    const completed = intIn(r.completed, 0, 1_000_000);
    const backlog = intIn(r.backlog_end, 0, 1_000_000);
    if (minutes === null || workers === null || arrivals === null || completed === null || backlog === null) return bad("minutes, workers, arrivals, completed and backlog are required whole numbers in range");
    const failed = r.failed.trim() === "" ? 0 : intIn(r.failed, 0, 1_000_000);
    const sla = r.sla_misses.trim() === "" ? 0 : intIn(r.sla_misses, 0, 1_000_000);
    if (failed === null || sla === null) return bad("failed and SLA misses must be whole numbers ≥ 0 when given");
    return { window_start: r.window_start, minutes, workers, arrivals, completed, backlog_end: backlog, failed, sla_misses: sla };
  });
  const ready = !offline && errors.length === 0;

  async function submit() {
    if (cw === null || mw === null || mp === null || tv === null) return;
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const body: AgentFactoryCreate = {
        brand_id: brandId,
        trigger,
        summary: summary.trim(),
        target_role_id: role,
        samples: parsed.filter((x): x is WorkloadSampleCreate => x !== null),
        limits: { current_workers: cw, max_workers: mw, memory_per_worker_pct: mp },
        target: { metric, value: tv },
        proposal: null,
      };
      setResult(await sandboxApi.createFactoryProposal(body, newKey()));
      onDone();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  const dis = busy || offline;
  const setCell = (i: number, k: SampleKey, v: string) => setSamples((cur) => cur.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  return (
    <section className="card" data-testid="w22-form">
      <div className="card-head">
        <div>
          <h2>Submit a capacity review</h2>
          <p>Runs W22 once for one role. Enter measured queue windows from your sandbox telemetry; a short spike or too few windows is held. The result is a proposal: nothing becomes executable.</p>
        </div>
        <KindBadge kind="EXECUTABLE" label="Executable: submit a run" />
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">Offline Demo Mode: submitting is disabled (no backend).</Notice>}
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-role`}>Target role ID</label>
            <input id={`${id}-role`} className="input" maxLength={3} value={role} disabled={dis} onChange={(e) => setRole(e.target.value.toUpperCase())} data-testid="w22-role" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-trig`}>Trigger</label>
            <select id={`${id}-trig`} className="select" value={trigger} disabled={dis} onChange={(e) => setTrigger(e.target.value as typeof trigger)}>
              {TRIGGERS.map((t) => <option key={t} value={t}>{humanize(t)}</option>)}
            </select>
          </div>
          <div className="field span-2">
            <label htmlFor={`${id}-sum`}>Summary</label>
            <input id={`${id}-sum`} className="input" maxLength={300} value={summary} disabled={dis} onChange={(e) => setSummary(e.target.value)} data-testid="w22-summary" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-cw`}>Current workers</label>
            <input id={`${id}-cw`} className="input" inputMode="numeric" value={current} disabled={dis} onChange={(e) => setCurrent(e.target.value)} data-testid="w22-current" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-mw`}>Approved maximum workers (never raised by a run)</label>
            <input id={`${id}-mw`} className="input" inputMode="numeric" value={max} disabled={dis} onChange={(e) => setMax(e.target.value)} data-testid="w22-max" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-mem`}>Memory per worker (%)</label>
            <input id={`${id}-mem`} className="input" inputMode="decimal" value={memPer} disabled={dis} onChange={(e) => setMemPer(e.target.value)} data-testid="w22-memory" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-metric`}>Target metric and value</label>
            <div className="btn-row">
              <select id={`${id}-metric`} className="select" value={metric} disabled={dis} onChange={(e) => setMetric(e.target.value as typeof metric)}>
                {METRICS.map((m) => <option key={m} value={m}>{humanize(m)}</option>)}
              </select>
              <input aria-label="Target value" className="input" inputMode="decimal" value={target} disabled={dis} onChange={(e) => setTarget(e.target.value)} data-testid="w22-target" />
            </div>
          </div>
          <fieldset className="field span-2" disabled={dis} data-testid="w22-samples">
            <legend>Measured queue windows (caller-supplied; checked, never evidence)</legend>
            <div className="stack">
              {samples.map((r, i) => (
                <div key={i} className="form-grid" data-testid="w22-sample">
                  {SAMPLE_FIELDS.map(([k, label]) => (
                    <input key={k} aria-label={`Window ${i + 1} ${label}`} placeholder={label} className="input" value={r[k]} onChange={(e) => setCell(i, k, e.target.value)} />
                  ))}
                  {samples.length > 1 && (
                    <button type="button" className="btn btn-sm" onClick={() => setSamples((cur) => cur.filter((_, j) => j !== i))}>
                      Remove window {i + 1}
                    </button>
                  )}
                </div>
              ))}
              <div className="btn-row">
                <button type="button" className="btn btn-sm" disabled={samples.length >= 96} onClick={() => setSamples((cur) => [...cur, { ...EMPTY_SAMPLE }])} data-testid="w22-add-sample">
                  Add window
                </button>
              </div>
            </div>
          </fieldset>
        </div>
        {!offline && <FormErrors errors={errors} testId="w22-form-errors" />}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !ready} data-testid="w22-submit">
            <Icon name="cpu" size={14} /> {busy ? "Running capacity review…" : "Run capacity review (W22)"}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {result && <SubmissionOutcome run={result} actorId={actorId} testId="w22-result" what="whether this capacity proposal goes ahead (approval activates nothing in the sandbox)" />}
      </div>
    </section>
  );
}
