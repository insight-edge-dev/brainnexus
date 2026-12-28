"use client";

/**
 * W21 submission: one (role, capability) instruction change with a measured defect and the fixture outcomes a
 * sandbox harness recorded for BOTH versions. The console never computes or fills a score: every number is
 * typed by the operator and labelled synthetic. The best outcome is a release pending a human other than the
 * requester; nothing is promoted automatically.
 */
import { useId, useState } from "react";
import type { PromptChangeCreate, PromptDefectCreate, PromptEvalCaseCreate, PromptOptimizationCreate, PromptOptimizationResult, PromptTargetOut } from "../../contracts/generated";
import { sandboxApi } from "../../lib/sandbox-client";
import { humanize } from "../../lib/format";
import { Icon } from "../ui/Icon";
import { Notice } from "../ui/primitives";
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

export function PromptOptimizationForm({ brandId, offline, actorId, targets, onDone }: { brandId: string; offline: boolean; actorId: string | null; targets: PromptTargetOut[]; onDone: () => void }) {
  const id = useId();
  const [target, setTarget] = useState("");
  const [role, cap] = target ? target.split("/") : ["", ""];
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
  if (!brandId) errors.push("Choose a brand first");
  if (!target) errors.push("Instruction: choose which one to improve");
  const h = lenErr("What should get better", hypothesis, 10, 500);
  if (h) errors.push(h);
  if (!PATTERNS.promptRef.test(defect.defect_id)) errors.push("Name of the fault: letters, digits, . _ - (up to 40)");
  for (const e of [lenErr("What goes wrong", defect.description, 3, 300), lenErr("Where it was seen", defect.evidence_ref, 1, 200), lenErr("New text", change.text, 1, 600), lenErr("Why this helps", change.rationale, 3, 300)]) if (e) errors.push(e);
  cases.forEach((c, i) => {
    const n = i + 1;
    if (!PATTERNS.promptRef.test(c.case_id)) errors.push(`Case ${n} name: letters, digits, . _ - (up to 40)`);
    const r = lenErr(`Case ${n}, what was asked`, c.input_ref, 1, 120);
    if (r) errors.push(r);
    if (score(c.baseline_score) === null || score(c.challenger_score) === null) errors.push(`Case ${n}: a result between 0 and 1 for both versions`);
  });
  const heldOut = cases.filter((c) => c.split === "held_out").length;
  const mh = numOrNull(minHeldOut);
  if (mh === null || !Number.isInteger(mh) || mh < 5 || mh > 50) errors.push("Cases to keep aside: 5 to 50");
  if (!PATTERNS.evaluator.test(evaluator)) errors.push("Tested by: who recorded the results (small letters, 3 to 64 characters)");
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
          <h2>Propose a better instruction</h2>
          <p>
            Name the fault, the change and the results of both versions on the same test cases. The proposal is checked at once: real customer data, a change of a fixed rule or a worse result stops it. Nothing is
            used before another person approves it.
          </p>
        </div>
      </div>
      <div className="card-body stack">
        {offline && <Notice tone="warn">This is not possible in the offline demonstration.</Notice>}
        <div className="form-grid">
          <div className="field span-2">
            <label htmlFor={`${id}-target`}>Instruction to improve</label>
            <select id={`${id}-target`} className="select" value={target} disabled={dis} onChange={(e) => setTarget(e.target.value)} data-testid="w21-target">
              <option value="">Choose…</option>
              {targets.map((t) => <option key={`${t.role_id}/${t.capability_id}`} value={`${t.role_id}/${t.capability_id}`}>{t.used_for.join(", ")}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor={`${id}-trig`}>Why now</label>
            <select id={`${id}-trig`} className="select" value={trigger} disabled={dis} onChange={(e) => setTrigger(e.target.value as typeof trigger)}>
              {TRIGGERS.map((t) => <option key={t} value={t}>{humanize(t)}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor={`${id}-src`}>Where the test cases come from</label>
            <select id={`${id}-src`} className="select" value={source} disabled={dis} onChange={(e) => setSource(e.target.value as typeof source)} data-testid="w21-source">
              {SOURCES.map((t) => <option key={t} value={t}>{humanize(t)}</option>)}
            </select>
          </div>
          <div className="field span-2">
            <label htmlFor={`${id}-hyp`}>What should get better, and why</label>
            <input id={`${id}-hyp`} className="input" maxLength={500} value={hypothesis} disabled={dis} onChange={(e) => setHypothesis(e.target.value)} data-testid="w21-hypothesis" />
          </div>
          <fieldset className="field span-2" disabled={dis}>
            <legend>The fault that was seen</legend>
            <div className="form-grid">
              <input aria-label="Defect ID" className="input" placeholder="Short name, for example long-openings" maxLength={40} value={defect.defect_id} onChange={(e) => setDefect({ ...defect, defect_id: e.target.value })} data-testid="w21-defect-id" />
              <select aria-label="Defect category" className="select" value={defect.category} onChange={(e) => setDefect({ ...defect, category: e.target.value as PromptDefectCreate["category"] })}>
                {DEFECT_CATS.map((c) => <option key={c} value={c}>{humanize(c)}</option>)}
              </select>
              <input aria-label="What goes wrong" className="input" placeholder="What goes wrong" maxLength={300} value={defect.description} onChange={(e) => setDefect({ ...defect, description: e.target.value })} data-testid="w21-defect-description" />
              <input aria-label="Where it was seen" className="input" placeholder="Where it was seen" maxLength={200} value={defect.evidence_ref} onChange={(e) => setDefect({ ...defect, evidence_ref: e.target.value })} data-testid="w21-defect-evidence" />
            </div>
          </fieldset>
          <fieldset className="field span-2" disabled={dis}>
            <legend>The change of the instruction</legend>
            <div className="form-grid">
              <select aria-label="Section" className="select" value={change.section} onChange={(e) => setChange({ ...change, section: e.target.value as PromptChangeCreate["section"] })}>
                {SECTIONS.map((c) => <option key={c} value={c}>{humanize(c)}</option>)}
              </select>
              <select aria-label="Operation" className="select" value={change.operation} onChange={(e) => setChange({ ...change, operation: e.target.value as PromptChangeCreate["operation"] })}>
                {OPS.map((c) => <option key={c} value={c}>{humanize(c)}</option>)}
              </select>
              <input aria-label="Change text" className="input" placeholder="New text" maxLength={600} value={change.text} onChange={(e) => setChange({ ...change, text: e.target.value })} data-testid="w21-change-text" />
              <input aria-label="Change rationale" className="input" placeholder="Why this helps" maxLength={300} value={change.rationale} onChange={(e) => setChange({ ...change, rationale: e.target.value })} data-testid="w21-change-rationale" />
            </div>
          </fieldset>
          <fieldset className="field span-2" disabled={dis} data-testid="w21-cases">
            <legend>Results of both versions on the same test cases ({heldOut} kept aside)</legend>
            <div className="stack">
              {cases.map((c, i) => (
                <div key={i} className="form-grid" data-testid="w21-case">
                  <input aria-label={`Case ${i + 1} ID`} className="input" placeholder="Name of the case" maxLength={40} value={c.case_id} onChange={(e) => setCase(i, "case_id", e.target.value)} />
                  <input aria-label={`Case ${i + 1} input reference`} className="input" placeholder="What was asked" maxLength={120} value={c.input_ref} onChange={(e) => setCase(i, "input_ref", e.target.value)} />
                  <select aria-label={`Case ${i + 1} split`} className="select" value={c.split} onChange={(e) => setCase(i, "split", e.target.value as CaseRow["split"])}>
                    <option value="held_out">Kept aside</option>
                    <option value="train">Used while writing</option>
                  </select>
                  <select aria-label={`Case ${i + 1} category`} className="select" value={c.category} onChange={(e) => setCase(i, "category", e.target.value as CaseRow["category"])}>
                    {CASE_CATS.map((x) => <option key={x} value={x}>{humanize(x)}</option>)}
                  </select>
                  <input aria-label={`Case ${i + 1} baseline score (0–1)`} className="input" placeholder="Present version, 0 to 1" inputMode="decimal" value={c.baseline_score} onChange={(e) => setCase(i, "baseline_score", e.target.value)} />
                  <input aria-label={`Case ${i + 1} challenger score (0–1)`} className="input" placeholder="New version, 0 to 1" inputMode="decimal" value={c.challenger_score} onChange={(e) => setCase(i, "challenger_score", e.target.value)} />
                  <div className="chip-row">
                    <label className="check-row"><input type="checkbox" checked={c.baseline_pass} onChange={(e) => setCase(i, "baseline_pass", e.target.checked)} /> Present version passed</label>
                    <label className="check-row"><input type="checkbox" checked={c.challenger_pass} onChange={(e) => setCase(i, "challenger_pass", e.target.checked)} /> New version passed</label>
                    <label className="check-row"><input type="checkbox" checked={c.critical} onChange={(e) => setCase(i, "critical", e.target.checked)} /> Must never fail</label>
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
            <label htmlFor={`${id}-eval`}>Tested by</label>
            <input id={`${id}-eval`} className="input" maxLength={64} value={evaluator} disabled={dis} onChange={(e) => setEvaluator(e.target.value)} data-testid="w21-evaluator" />
          </div>
          <div className="field">
            <label htmlFor={`${id}-mh`}>Cases to keep aside, at least</label>
            <input id={`${id}-mh`} className="input" inputMode="numeric" value={minHeldOut} disabled={dis} onChange={(e) => setMinHeldOut(e.target.value)} />
          </div>
        </div>
        {!offline && mh !== null && heldOut < mh && (
          <p className="muted" data-testid="w21-heldout-warning">
            {heldOut} cases kept aside. With fewer than {mh} no comparison is made and the proposal is stopped. You can still submit it to record that.
          </p>
        )}
        {!offline && <FormErrors errors={errors} testId="w21-form-errors" />}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !ready} data-testid="w21-submit">
            <Icon name="refresh" size={14} /> {busy ? "Checking the proposal…" : "Check and submit for approval"}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {result && <SubmissionOutcome run={result} actorId={actorId} testId="w21-result" what="whether this prompt release is promoted (never automatic)" />}
      </div>
    </section>
  );
}
