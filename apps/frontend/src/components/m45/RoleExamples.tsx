"use client";

/**
 * One good and one bad example of a role, and what a named person said about them (Mission 45, TR08-04; GET work-registry/examples and
 * POST …/{role}/judgement and …/{role}/evaluation). The examples are invented. The judgement stays empty until a person gives it, and it switches nothing on.
 * What the team says about the daily work is counted apart: it is feedback, no judgement.
 */
import { useId, useState } from "react";
import type { RoleEvaluation, RoleEvaluationIn, RoleExample, RoleExampleList, RoleExamples as Role, RoleJudgement, RoleJudgementIn } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { recordEvaluation, recordJudgement } from "../../lib/work-registry";
import { ActionError, useAction } from "../m37/common";

/** How many of the roles a person has judged. A judgement about an older wording does not count. */
export function RolesJudged({ d }: { d: RoleExampleList }) {
  return (
    <p className="small muted" style={{ margin: 0 }} data-testid="roles-judged">
      {d.judged} of {d.roles.length} roles were judged by a named person outside. Open an agent to read a good and a bad example of its work.
    </p>
  );
}

export function RoleExamples({ d, roleId, brand, onDone }: { d: RoleExampleList; roleId: string; brand: string; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const r = d.roles.find((x) => x.role_id === roleId);
  if (!r) return null;
  return (
    <section className="stack" data-testid="role-examples" aria-label="Examples of this role">
      <h3 style={{ margin: 0 }}>What good and bad work looks like</h3>
      <p className="small muted" style={{ margin: 0 }}>{d.note}</p>
      <Sample e={r.good} good />
      <Sample e={r.bad} />
      <h3 style={{ margin: 0 }}>What the team says about its work</h3>
      <p className="small" style={{ margin: 0 }} data-testid="role-team">
        {r.like_good + r.like_bad ? `Like the good example: ${r.like_good}. Like the bad one: ${r.like_bad}.` : "The team has said nothing about these examples yet."}
      </p>
      {r.evaluations.length ? (
        <details>
          <summary className="small">What was said ({r.evaluations.length})</summary>
          <div className="stack">{r.evaluations.map((e) => <Told key={`${e.given_at}-${e.scope}`} e={e} />)}</div>
        </details>
      ) : null}
      {d.may_evaluate.length ? <Evaluate roleId={roleId} sha={r.example_sha256} brand={brand} scopes={d.may_evaluate} onDone={onDone} /> : null}
      <h3 style={{ margin: 0 }}>What an independent person says about it</h3>
      {r.judgement ? <Said j={r.judgement} /> : <p className="small" style={{ margin: 0 }} data-testid="role-not-judged">Nobody has judged this role yet.</p>}
      {r.earlier.length ? (
        <details>
          <summary className="small">Earlier judgements ({r.earlier.length})</summary>
          <div className="stack">{r.earlier.map((j) => <Said key={j.recorded_at} j={j} />)}</div>
        </details>
      ) : null}
      {d.may_record && !open ? (
        <div className="btn-row">
          <button type="button" className="btn btn-sm" onClick={() => setOpen(true)} data-testid="role-judge">Record what a person said</button>
        </div>
      ) : null}
      {open ? <Form d={d} r={r} onClose={() => setOpen(false)} onDone={onDone} /> : null}
    </section>
  );
}

function Sample({ e, good = false }: { e: RoleExample; good?: boolean }) {
  return (
    <div className="stack" style={{ gap: 4, borderLeft: `3px solid var(${good ? "--success" : "--danger"})`, paddingLeft: 12 }} data-testid={good ? "role-good" : "role-bad"}>
      <strong className="small">{good ? "Good example" : "Bad example"}</strong>
      <span className="small"><strong>Asked:</strong> {e.asked}</span>
      <span className="small"><strong>Handed over:</strong> {e.handed}</span>
      <span className="small"><strong>{good ? "Why it is right:" : "What is wrong:"}</strong> {e.why}</span>
      <span className="small muted">{e.test ? "An automatic test shows this behaviour." : "No automatic test shows this, because nothing of this role is built."}</span>
    </div>
  );
}

const FOR: Record<RoleEvaluation["scope"], string> = { brand: "This brand", client: "The whole client", platform: "Every client" };

function Told({ e }: { e: RoleEvaluation }) {
  return (
    <div className="stack" style={{ gap: 4 }} data-testid="role-evaluation" data-scope={e.scope}>
      <span className="small"><strong>{e.outcome_text}.</strong> {e.note}</span>
      <span className="small muted">
        {FOR[e.scope]}{e.execution_id ? ", one piece" : ""}{e.practice ? ", practice" : ""}. {e.given_by ? `${e.given_by}, ` : ""}{formatUtc(e.given_at)}
        {e.same_wording ? "" : ". The examples were changed since, so it is not counted."}
      </span>
    </div>
  );
}

/** Feedback of the team. With a run it is about that piece, for its brand only. */
export function Evaluate({ roleId, sha, brand, scopes, run = null, onDone }: { roleId: string; sha: string; brand: string; scopes: RoleEvaluationIn["scope"][]; run?: string | null; onDone?: () => void }) {
  const id = useId();
  const act = useAction();
  const [open, setOpen] = useState(false);
  const [saved, setSaved] = useState(false);
  const [f, setF] = useState<{ scope: RoleEvaluationIn["scope"]; outcome: string; note: string }>({ scope: scopes[0], outcome: "", note: "" });
  const save = () =>
    act
      .run(async () => {
        await recordEvaluation(roleId, { brand_id: brand, scope: f.scope, example_sha256: sha, outcome: f.outcome as RoleEvaluationIn["outcome"], note: f.note, execution_id: run });
        return null;
      })
      .then((ok) => {
        if (!ok) return;
        setOpen(false);
        setSaved(true);
        setF({ scope: scopes[0], outcome: "", note: "" });
        onDone?.();
      });
  return (
    <>
      {saved ? (
        <p className="small" role="status" style={{ margin: 0 }} data-testid="role-evaluated">
          Saved. {run ? "If it was like the bad example, it now stands under what people said about your pieces. It changes nothing until two people approve it." : "It changes nothing by itself."}
        </p>
      ) : null}
      {open ? (
        <form
          className="stack"
          data-testid="role-evaluation-form"
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
        >
          {scopes.length > 1 ? (
            <label className="field" htmlFor={`${id}-s`}>
              <span>For whom?</span>
              <select id={`${id}-s`} className="select" value={f.scope} onChange={(e) => setF({ ...f, scope: e.target.value as RoleEvaluationIn["scope"] })}>
                {scopes.map((s) => <option key={s} value={s}>{FOR[s]}</option>)}
              </select>
            </label>
          ) : null}
          <label className="field" htmlFor={`${id}-o`}>
            <span>How was its work?</span>
            <select id={`${id}-o`} className="select" value={f.outcome} onChange={(e) => setF({ ...f, outcome: e.target.value })}>
              <option value="">Choose</option>
              <option value="like_good">Like the good example</option>
              <option value="like_bad">Like the bad example</option>
              <option value="unclear">Hard to say</option>
            </select>
          </label>
          <label className="field" htmlFor={`${id}-w`}>
            <span>{run ? "Why? If something should be different next time, say what." : "Why?"}</span>
            <textarea id={`${id}-w`} className="textarea" value={f.note} maxLength={1000} onChange={(e) => setF({ ...f, note: e.target.value })} />
          </label>
          <div className="btn-row">
            <button type="submit" className="btn btn-primary btn-sm" disabled={!f.outcome || f.note.trim().length < 5 || act.busy} data-testid="role-evaluation-save">{act.busy ? "Saving…" : "Save"}</button>
            <button type="button" className="btn btn-sm" disabled={act.busy} onClick={() => setOpen(false)}>Cancel</button>
          </div>
          {act.error ? <ActionError error={act.error} testId="role-evaluation-refused" /> : null}
        </form>
      ) : (
        <div className="btn-row">
          <button type="button" className="btn btn-sm" onClick={() => { setSaved(false); setOpen(true); }} data-testid="role-evaluate">Say how it worked</button>
        </div>
      )}
    </>
  );
}

function Said({ j }: { j: RoleJudgement }) {
  return (
    <div className="stack" style={{ gap: 4 }} data-testid="role-judgement">
      <span className="small"><strong>{j.verdict_text}.</strong> The good example is {j.good_is_right ? "right" : "not right"}, the bad one is {j.bad_is_wrong ? "wrong" : "not wrong"}.</span>
      {j.finding ? <span className="small">{j.finding}</span> : null}
      {j.evidence_ref ? <span className="small muted">Own words of the person: {j.evidence_ref}</span> : null}
      <span className="small muted">{j.person_name ? `${j.person_name}, ` : "A named person, "}{formatUtc(j.recorded_at)}</span>
      {j.same_wording ? null : <span className="small" data-testid="role-old-wording">The examples were changed after this judgement. It no longer counts.</span>}
    </div>
  );
}

function Form({ d, r, onClose, onDone }: { d: RoleExampleList; r: Role; onClose: () => void; onDone: () => void }) {
  const id = useId();
  const act = useAction();
  const [f, setF] = useState({ good: "", bad: "", verdict: "", finding: "", person_name: "", evidence_ref: "", independent: false });
  const set = (part: Partial<typeof f>) => setF((was) => ({ ...was, ...part }));
  const ready = f.good && f.bad && f.verdict && f.finding.trim().length >= 10 && f.person_name.trim().length >= 3 && f.evidence_ref.trim().length >= 5 && f.independent;
  const save = () =>
    act
      .run(async () => {
        await recordJudgement(r.role_id, {
          example_sha256: r.example_sha256, good_is_right: f.good === "yes", bad_is_wrong: f.bad === "yes", verdict: f.verdict as RoleJudgementIn["verdict"],
          finding: f.finding, person_name: f.person_name, evidence_ref: f.evidence_ref, independent: f.independent, replaces: r.judgement?.judgement_id ?? null,
        });
        return null;
      })
      .then((ok) => {
        if (!ok) return;
        onClose();
        onDone();
      });
  const yesNo = (key: "good" | "bad", label: string) => (
    <label className="field" htmlFor={`${id}-${key}`}>
      <span>{label}</span>
      <select id={`${id}-${key}`} className="select" value={f[key]} onChange={(e) => set({ [key]: e.target.value })}>
        <option value="">Choose</option>
        <option value="yes">Yes</option>
        <option value="no">No</option>
      </select>
    </label>
  );
  return (
    <form
      className="stack"
      data-testid="role-judgement-form"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      {yesNo("good", "Is the good example right?")}
      {yesNo("bad", "Is the bad example wrong?")}
      <label className="field" htmlFor={`${id}-v`}>
        <span>Does the role do what it should?</span>
        <select id={`${id}-v`} className="select" value={f.verdict} onChange={(e) => set({ verdict: e.target.value })}>
          <option value="">Choose</option>
          {d.verdicts.map((v) => <option key={v.key} value={v.key}>{v.label}</option>)}
        </select>
      </label>
      <label className="field" htmlFor={`${id}-f`}>
        <span>What the person found</span>
        <textarea id={`${id}-f`} className="textarea" value={f.finding} maxLength={2000} onChange={(e) => set({ finding: e.target.value })} />
      </label>
      <label className="field" htmlFor={`${id}-n`}>
        <span>Name of the person</span>
        <input id={`${id}-n`} className="input" value={f.person_name} maxLength={120} onChange={(e) => set({ person_name: e.target.value })} />
      </label>
      <label className="field" htmlFor={`${id}-e`}>
        <span>Where their own words are kept</span>
        <input id={`${id}-e`} className="input" value={f.evidence_ref} maxLength={300} onChange={(e) => set({ evidence_ref: e.target.value })} />
      </label>
      <label className="small" style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
        <input type="checkbox" checked={f.independent} onChange={(e) => set({ independent: e.target.checked })} />
        <span>This person made neither the role nor its examples.</span>
      </label>
      <p className="small muted" style={{ margin: 0 }}>It is kept for good and switches nothing on.</p>
      <div className="btn-row">
        <button type="submit" className="btn btn-primary btn-sm" disabled={!ready || act.busy} data-testid="role-judgement-save">{act.busy ? "Saving…" : "Save"}</button>
        <button type="button" className="btn btn-sm" disabled={act.busy} onClick={onClose}>Cancel</button>
      </div>
      {act.error ? <ActionError error={act.error} testId="role-judgement-refused" /> : null}
    </form>
  );
}
