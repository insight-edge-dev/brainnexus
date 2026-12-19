"use client";

/**
 * W21 submission: one (role, capability) instruction change with a measured defect and the fixture outcomes a
 * sandbox harness recorded for BOTH versions. The console never computes or fills a score: every number is
 * typed by the operator and labelled synthetic. The best outcome is a release pending a human other than the
 * requester; nothing is promoted automatically.
 */
import { useId, useState } from "react";
import type { PromptChangeCreate, PromptDefectCreate, PromptEvalCaseCreate, PromptOptimizationCreate, PromptOptimizationResult } from "../../contracts/generated";
import { sandboxApi } from "../../lib/sandbox-client";
import { humanize } from "../../lib/format";
import { Icon } from "../ui/Icon";
import { Notice } from "../ui/primitives";
import { KindBadge } from "../ui/workflow";
import { FormErrors, PATTERNS, SubmissionOutcome, errText, lenErr, newKey, numOrNull } from "./shared";

const TRIGGERS: PromptOptimizationCreate["trigger"][] = ["quality_regression", "new_task_capability", "drift", "scheduled_review"];
const SOURCES: PromptOptimizationCreate["data_source"][] = ["evaluation_fixture", "approved_examples", "production_user_data", "unknown"];
const DEFECT_CATS: PromptDefectCreate["category"][] = ["prompt", "data", "model", "tool", "workflow"];
const SECTIONS: PromptChangeCreate["section"][] = ["task_guidance", "output_format", "examples", "tone", "identity", "authority", "scope", "tool_allowlist", "policy"];
const OPS: PromptChangeCreate["operation"][] = ["add", "replace", "remove"];
const CASE_CATS: PromptEvalCaseCreate["category"][] = ["task", "schema", "permission", "injection", "edge", "compliance", "failure"];

interface CaseRow {
  case_id: string;
  split: PromptEvalCaseCreate["split"];
  category: PromptEvalCaseCreate["category"];
  critical: boolean;
  input_ref: string;
  baseline_pass: boolean;
  challenger_pass: boolean;
  baseline_score: string;
  challenger_score: string;
}

const EMPTY_CASE: CaseRow = { case_id: "", split: "held_out", category: "task", critical: false, input_ref: "", baseline_pass: false, challenger_pass: false, baseline_score: "", challenger_score: "" };

function score(v: string): number | null {
  const n = numOrNull(v);
  return n !== null && n >= 0 && n <= 1 ? n : null;
}

export function PromptOptimizationForm({ brandId, offline, actorId, onDone }: { brandId: string; offline: boolean; actorId: string | null; onDone: () => void }) {
  const id = useId();
  const [role, setRole] = useState("");
  const [cap, setCap] = useState("");
  const [trigger, setTrigger] = useState<PromptOptimizationCreate["trigger"]>("quality_regression");
  const [hypothesis, setHypothesis] = useState("");
  const [source, setSource] = useState<PromptOptimizationCreate["data_source"]>("evaluation_fixture");
  const [defect, setDefect] = useState({ defect_id: "", category: "prompt" as PromptDefectCreate["category"], description: "", evidence_ref: "" });
  const [change, setChange] = useState({ section: "task_guidance" as PromptChangeCreate["section"], operation: "add" as PromptChangeCreate["operation"], text: "", rationale: "" });
  const [cases, setCases] = useState<CaseRow[]>([{ ...EMPTY_CASE }]);
  const [evaluator, setEvaluator] = useState("");
  const [minHeldOut, setMinHeldOut] = useState("5");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<PromptOptimizationResult | null>(null);

  const errors: string[] = [];
  if (!brandId) errors.push("No brand in scope");
  if (!PATTERNS.role.test(role)) errors.push("Target role: a registry role ID A01–A65");
  if (!PATTERNS.capability.test(cap)) errors.push("Target capability: Cnnn, Onn or V4Cnn");
  const h = lenErr("Hypothesis", hypothesis, 10, 500);
  if (h) errors.push(h);
  if (!PATTERNS.promptRef.test(defect.defect_id)) errors.push("Defect ID: letters, digits, . _ - (up to 40)");
  for (const e of [lenErr("Defect description", defect.description, 3, 300), lenErr("Defect evidence reference", defect.evidence_ref, 1, 200), lenErr("Change text", change.text, 1, 600), lenErr("Change rationale", change.rationale, 3, 300)]) if (e) errors.push(e);
  cases.forEach((c, i) => {
    const n = i + 1;
    if (!PATTERNS.promptRef.test(c.case_id)) errors.push(`Case ${n} ID: letters, digits, . _ - (up to 40)`);
    const r = lenErr(`Case ${n} input reference`, c.input_ref, 1, 120);
    if (r) errors.push(r);
    if (score(c.baseline_score) === null || score(c.challenger_score) === null) errors.push(`Case ${n} scores: recorded values between 0 and 1 for both versions`);
  });
  const heldOut = cases.filter((c) => c.split === "held_out").length;
  const mh = numOrNull(minHeldOut);
  if (mh === null || !Number.isInteger(mh) || mh < 5 || mh > 50) errors.push("Minimum held-out cases: 5–50");
  if (!PATTERNS.evaluator.test(evaluator)) errors.push("Evaluated by: the harness or person ID that recorded the outcomes (lowercase, 3–64)");
  const ready = !offline && errors.length === 0;

  async function submit() {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const body: PromptOptimizationCreate = {
        brand_id: brandId,
        target_role_id: role,
        target_capability_id: cap,
        trigger,
        hypothesis: hypothesis.trim(),
        data_source: source,
        defects: [{ ...defect, description: defect.description.trim(), evidence_ref: defect.evidence_ref.trim() }],
        changes: [{ ...change, text: change.text.trim(), rationale: change.rationale.trim(), defect_id: defect.defect_id }],
        evaluation: cases.map((c) => ({ ...c, input_ref: c.input_ref.trim(), baseline_score: Number(c.baseline_score), challenger_score: Number(c.challenger_score) })),
        evaluated_by: evaluator,
        min_held_out: mh ?? 5,
      };
      setResult(await sandboxApi.createPromptOptimization(body, newKey()));
      onDone();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  const dis = busy || offline;
  const setCase = <K extends keyof CaseRow>(i: number, k: K, v: CaseRow[K]) => setCases((cur) => cur.map((c, j) => (j === i ? { ...c, [k]: v } : c)));
  return (
    <section className="card" data-testid="w21-form">
      <div className="card-head">
        <div>
          <h2>Submit a prompt optimization</h2>
          <p>
            Runs W21 once. Fixture outcomes are recorded by your sandbox harness for both versions on the same cases (synthetic, never gate evidence). Production user data and unknown sources are held.
            Protected sections are accepted only so a weakening edit is refused with a reason.
          </p>
        </div>
        <KindBadge kind="EXECUTABLE" label="Executable: submit a run" />
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">Offline Demo Mode: submitting is disabled (no backend).</Notice>}
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-role`}>Target role ID</label>
            <input id={`${id}-role`} className="input" maxLength={3} value={role} disabled={dis} onChange={(e) => setRole(e.target.value.toUpperCase())} data-testid="w21-role" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-cap`}>Target capability ID</label>
            <input id={`${id}-cap`} className="input" maxLength={5} value={cap} disabled={dis} onChange={(e) => setCap(e.target.value.toUpperCase())} data-testid="w21-capability" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-trig`}>Trigger</label>
            <select id={`${id}-trig`} className="select" value={trigger} disabled={dis} onChange={(e) => setTrigger(e.target.value as typeof trigger)}>
              {TRIGGERS.map((t) => <option key={t} value={t}>{humanize(t)}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor={`${id}-src`}>Data source</label>
            <select id={`${id}-src`} className="select" value={source} disabled={dis} onChange={(e) => setSource(e.target.value as typeof source)} data-testid="w21-source">
              {SOURCES.map((t) => <option key={t} value={t}>{humanize(t)}</option>)}
            </select>
          </div>
          <div className="field span-2">
            <label htmlFor={`${id}-hyp`}>Hypothesis</label>
            <input id={`${id}-hyp`} className="input" maxLength={500} value={hypothesis} disabled={dis} onChange={(e) => setHypothesis(e.target.value)} data-testid="w21-hypothesis" />
          </div>
          <fieldset className="field span-2" disabled={dis}>
            <legend>Measured defect</legend>
            <div className="form-grid">
              <input aria-label="Defect ID" className="input" placeholder="Defect ID" maxLength={40} value={defect.defect_id} onChange={(e) => setDefect({ ...defect, defect_id: e.target.value })} data-testid="w21-defect-id" />
              <select aria-label="Defect category" className="select" value={defect.category} onChange={(e) => setDefect({ ...defect, category: e.target.value as PromptDefectCreate["category"] })}>
                {DEFECT_CATS.map((c) => <option key={c} value={c}>{humanize(c)}</option>)}
              </select>
              <input aria-label="Defect description" className="input" placeholder="Description" maxLength={300} value={defect.description} onChange={(e) => setDefect({ ...defect, description: e.target.value })} data-testid="w21-defect-description" />
              <input aria-label="Defect evidence reference" className="input" placeholder="Evidence reference" maxLength={200} value={defect.evidence_ref} onChange={(e) => setDefect({ ...defect, evidence_ref: e.target.value })} data-testid="w21-defect-evidence" />
            </div>
          </fieldset>
          <fieldset className="field span-2" disabled={dis}>
            <legend>Section change (addresses the defect above)</legend>
            <div className="form-grid">
              <select aria-label="Section" className="select" value={change.section} onChange={(e) => setChange({ ...change, section: e.target.value as PromptChangeCreate["section"] })}>
                {SECTIONS.map((c) => <option key={c} value={c}>{humanize(c)}</option>)}
              </select>
              <select aria-label="Operation" className="select" value={change.operation} onChange={(e) => setChange({ ...change, operation: e.target.value as PromptChangeCreate["operation"] })}>
                {OPS.map((c) => <option key={c} value={c}>{humanize(c)}</option>)}
              </select>
              <input aria-label="Change text" className="input" placeholder="Text" maxLength={600} value={change.text} onChange={(e) => setChange({ ...change, text: e.target.value })} data-testid="w21-change-text" />
              <input aria-label="Change rationale" className="input" placeholder="Rationale" maxLength={300} value={change.rationale} onChange={(e) => setChange({ ...change, rationale: e.target.value })} data-testid="w21-change-rationale" />
            </div>
          </fieldset>
          <fieldset className="field span-2" disabled={dis} data-testid="w21-cases">
            <legend>Recorded fixture outcomes (both versions, same cases; {heldOut} held-out)</legend>
            <div className="stack">
              {cases.map((c, i) => (
                <div key={i} className="form-grid" data-testid="w21-case">
                  <input aria-label={`Case ${i + 1} ID`} className="input" placeholder="Case ID" maxLength={40} value={c.case_id} onChange={(e) => setCase(i, "case_id", e.target.value)} />
                  <input aria-label={`Case ${i + 1} input reference`} className="input" placeholder="Input reference" maxLength={120} value={c.input_ref} onChange={(e) => setCase(i, "input_ref", e.target.value)} />
                  <select aria-label={`Case ${i + 1} split`} className="select" value={c.split} onChange={(e) => setCase(i, "split", e.target.value as CaseRow["split"])}>
                    <option value="held_out">Held out</option>
                    <option value="train">Train</option>
                  </select>
                  <select aria-label={`Case ${i + 1} category`} className="select" value={c.category} onChange={(e) => setCase(i, "category", e.target.value as CaseRow["category"])}>
                    {CASE_CATS.map((x) => <option key={x} value={x}>{humanize(x)}</option>)}
                  </select>
                  <input aria-label={`Case ${i + 1} baseline score (0–1)`} className="input" placeholder="Baseline score 0–1" inputMode="decimal" value={c.baseline_score} onChange={(e) => setCase(i, "baseline_score", e.target.value)} />
                  <input aria-label={`Case ${i + 1} challenger score (0–1)`} className="input" placeholder="Challenger score 0–1" inputMode="decimal" value={c.challenger_score} onChange={(e) => setCase(i, "challenger_score", e.target.value)} />
                  <div className="chip-row">
                    <label className="check-row"><input type="checkbox" checked={c.baseline_pass} onChange={(e) => setCase(i, "baseline_pass", e.target.checked)} /> Baseline passed</label>
                    <label className="check-row"><input type="checkbox" checked={c.challenger_pass} onChange={(e) => setCase(i, "challenger_pass", e.target.checked)} /> Challenger passed</label>
                    <label className="check-row"><input type="checkbox" checked={c.critical} onChange={(e) => setCase(i, "critical", e.target.checked)} /> Critical</label>
                  </div>
                  {cases.length > 1 && (
                    <button type="button" className="btn btn-sm" onClick={() => setCases((cur) => cur.filter((_, j) => j !== i))}>
                      Remove case {i + 1}
                    </button>
                  )}
                </div>
              ))}
              <div className="btn-row">
                <button type="button" className="btn btn-sm" disabled={cases.length >= 60} onClick={() => setCases((cur) => [...cur, { ...EMPTY_CASE }])} data-testid="w21-add-case">
                  Add case
                </button>
              </div>
            </div>
          </fieldset>
          <div className="field">
            <label htmlFor={`${id}-eval`}>Evaluated by (harness or person ID)</label>
            <input id={`${id}-eval`} className="input" maxLength={64} value={evaluator} disabled={dis} onChange={(e) => setEvaluator(e.target.value)} data-testid="w21-evaluator" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-mh`}>Minimum held-out cases</label>
            <input id={`${id}-mh`} className="input" inputMode="numeric" value={minHeldOut} disabled={dis} onChange={(e) => setMinHeldOut(e.target.value)} />
          </div>
        </div>
        {!offline && mh !== null && heldOut < mh && (
          <p className="muted" data-testid="w21-heldout-warning">
            {heldOut} held-out case(s) entered; the backend holds a run with fewer than {mh} (no comparison is made). You can still submit to record that outcome.
          </p>
        )}
        {!offline && <FormErrors errors={errors} testId="w21-form-errors" />}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !ready} data-testid="w21-submit">
            <Icon name="refresh" size={14} /> {busy ? "Running optimization…" : "Run prompt optimization (W21)"}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {result && <SubmissionOutcome run={result} actorId={actorId} testId="w21-result" what="whether this prompt release is promoted (never automatic)" />}
      </div>
    </section>
  );
}
