"use client";

/**
 * Mission 45 (owner's addendum, part 16): what people say about exactly this version. It changes neither the piece nor its approval;
 * it is the evidence for proposals, which have an approval of their own.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { FeedbackAverage, FeedbackIn, FeedbackSummary, FeedbackView } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { passportApi, qualityApi } from "../../lib/passport-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, RoleNote, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { EmptyState } from "../ui/primitives";

const SCORES = [1, 2, 3, 4, 5];
const DECISION: Record<string, string> = { approve: "Approved", reject: "Rejected", change: "Change asked for" };
type Draft = { scores: Record<string, number>; verdict: "" | "use" | "do_not_use"; part: string; wrong: string; right: string; wish: string; example: "" | "good" | "bad"; why: string };
const EMPTY: Draft = { scores: {}, verdict: "", part: "", wrong: "", right: "", wish: "", example: "", why: "" };

export function FeedbackPanel({ mode, contentId, tenant }: { mode: ApiMode; contentId: string; tenant: string | null }) {
  const load = useCallback(() => passportApi.feedback(contentId, tenant), [contentId, tenant]);
  const s = useSandbox<FeedbackView>(mode, load);
  const a = useAction();
  return (
    <div className="card" data-testid="feedback">
      <div className="card-head">
        <h2>Feedback</h2>
        <span className="small muted">What is good, what is wrong, what should be better next time.</span>
      </div>
      <SectionGate state={s.state} retry={s.retry} what="Feedback" testId="feedback-state">
        {(d) => (
          <div className="card-body stack">
            <ActionStatus a={a} testId="feedback-action" />
            <RoleNote reason={d.why_not} testId="feedback-why" />
            {d.can_give ? (
              <Form
                key={`${d.version}-${d.entries.length}`}
                d={d}
                busy={a.busy}
                onSave={(body) =>
                  void a.run(async () => {
                    await passportApi.giveFeedback(contentId, body);
                    s.refresh();
                    return "Stored. The piece and its approval stay as they are.";
                  })
                }
              />
            ) : null}
            <Averages rows={d.averages} title={`Scores of version ${d.version}`} />
            <Entries d={d} />
            <HowMade d={d} />
          </div>
        )}
      </SectionGate>
    </div>
  );
}

function Form({ d, busy, onSave }: { d: FeedbackView; busy: boolean; onSave: (b: FeedbackIn) => void }) {
  const id = useId();
  const [f, setF] = useState<Draft>(EMPTY);
  const said = Object.keys(f.scores).length || f.verdict || f.right.trim() || f.wish.trim() || f.example;
  const correction = !!f.part === !!f.right.trim();
  const example = !f.example || f.why.trim().length >= 5;
  const wish = !f.wish.trim() || f.wish.trim().length >= 3;
  const hint = !correction ? "Name the part and write what is right." : !example ? "Say why this is a good or a bad example." : null;
  return (
    <form
      className="stack"
      data-testid="feedback-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (said && correction && example && wish && d.piece_sha256)
          onSave({
            version: d.version,
            piece_sha256: d.piece_sha256,
            scores: f.scores,
            verdict: f.verdict || null,
            correct_part: (f.part || null) as FeedbackIn["correct_part"],
            correct_wrong: f.wrong.trim() || null,
            correct_right: f.right.trim() || null,
            wish: f.wish.trim() || null,
            example: f.example || null,
            example_why: f.example ? f.why.trim() : null,
          });
      }}
    >
      <p className="small muted" style={{ margin: 0 }}>Fill in only what you can judge. 1 is poor, 5 is very good.</p>
      <div className="grid" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: "0.5rem 1.25rem" }}>
        {d.dimensions.map((x) => (
          <fieldset key={x.key} className="row small" style={{ border: 0, padding: 0, margin: 0, gap: "0.6rem", flexWrap: "wrap" }} data-testid="feedback-point" data-key={x.key}>
            <legend style={{ fontWeight: 600 }}>{x.label}</legend>
            {SCORES.map((n) => (
              <label key={n} className="row" style={{ gap: "0.25rem" }}>
                <input type="radio" name={`${id}-${x.key}`} checked={f.scores[x.key] === n} onChange={() => setF({ ...f, scores: { ...f.scores, [x.key]: n } })} data-testid={`feedback-${x.key}-${n}`} /> {n}
              </label>
            ))}
            {f.scores[x.key] ? (
              <button type="button" className="btn btn-sm" aria-label={`Clear ${x.label}`} onClick={() => setF({ ...f, scores: Object.fromEntries(Object.entries(f.scores).filter(([k]) => k !== x.key)) })}>
                Clear
              </button>
            ) : null}
          </fieldset>
        ))}
      </div>
      <div className="toolbar" style={{ alignItems: "end" }}>
        <div className="field">
          <label htmlFor={`${id}-v`}>Would you use it?</label>
          <select id={`${id}-v`} className="select" value={f.verdict} onChange={(e) => setF({ ...f, verdict: e.target.value as Draft["verdict"] })} data-testid="feedback-verdict">
            <option value="">No answer</option>
            <option value="use">Yes</option>
            <option value="do_not_use">No</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-e`}>Example for the brand</label>
          <select id={`${id}-e`} className="select" value={f.example} onChange={(e) => setF({ ...f, example: e.target.value as Draft["example"] })} data-testid="feedback-example">
            <option value="">No</option>
            <option value="good">Good example</option>
            <option value="bad">Bad example</option>
          </select>
        </div>
        {f.example ? (
          <div className="field" style={{ flex: "2 1 260px" }}>
            <label htmlFor={`${id}-y`}>Why?</label>
            <input id={`${id}-y`} className="input" maxLength={500} value={f.why} onChange={(e) => setF({ ...f, why: e.target.value })} data-testid="feedback-example-why" />
          </div>
        ) : null}
      </div>
      <div className="toolbar" style={{ alignItems: "end" }}>
        <div className="field">
          <label htmlFor={`${id}-p`}>Correct something in</label>
          <select id={`${id}-p`} className="select" value={f.part} onChange={(e) => setF({ ...f, part: e.target.value })} data-testid="feedback-part">
            <option value="">Nothing</option>
            {d.parts.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
          </select>
        </div>
        {f.part ? (
          <>
            <div className="field" style={{ flex: "1 1 220px" }}>
              <label htmlFor={`${id}-w`}>What stands there (optional)</label>
              <textarea id={`${id}-w`} className="textarea" maxLength={2000} value={f.wrong} onChange={(e) => setF({ ...f, wrong: e.target.value })} data-testid="feedback-wrong" />
            </div>
            <div className="field" style={{ flex: "1 1 220px" }}>
              <label htmlFor={`${id}-r`}>What it should be</label>
              <textarea id={`${id}-r`} className="textarea" maxLength={2000} value={f.right} onChange={(e) => setF({ ...f, right: e.target.value })} data-testid="feedback-right" />
            </div>
          </>
        ) : null}
      </div>
      <div className="field">
        <label htmlFor={`${id}-i`}>What should be better next time? (optional)</label>
        <textarea id={`${id}-i`} className="textarea" maxLength={2000} value={f.wish} onChange={(e) => setF({ ...f, wish: e.target.value })} data-testid="feedback-wish" />
      </div>
      {hint ? <p className="small muted" style={{ margin: 0 }}>{hint}</p> : null}
      <div>
        <button type="submit" className="btn btn-primary" disabled={!said || !correction || !example || !wish || busy} data-testid="feedback-save">
          {busy ? "Working…" : "Store my feedback"}
        </button>
      </div>
    </form>
  );
}

function Averages({ rows, title }: { rows: FeedbackAverage[]; title: string }) {
  if (!rows.some((r) => r.ratings)) return <p className="small muted" style={{ margin: 0 }} data-testid="feedback-none">Nobody has scored this yet.</p>;
  return (
    <div>
      <h3 className="small" style={{ margin: "0 0 0.25rem" }}>{title}</h3>
      <ul className="small" style={{ margin: 0 }} data-testid="feedback-averages">
        {rows.filter((r) => r.ratings).map((r) => (
          <li key={r.key} data-key={r.key} data-mean={r.mean ?? ""}>
            {r.label}: <strong>{r.mean}</strong> of 5, from {r.ratings} {r.ratings === 1 ? "rating" : "ratings"}
            {r.enough ? "" : ". Too few to conclude anything"}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Entries({ d }: { d: FeedbackView }) {
  const label = (list: FeedbackView["parts"], k: string | null) => list.find((x) => x.key === k)?.label ?? k;
  if (!d.entries.length && !d.decisions.length) return null;
  return (
    <div>
      <h3 className="small" style={{ margin: "0 0 0.25rem" }}>What people said</h3>
      <ul className="stack small" style={{ listStyle: "none", margin: 0, padding: 0, gap: "0.6rem" }} data-testid="feedback-entries">
        {d.entries.map((e) => (
          <li key={e.feedback_id} data-testid="feedback-entry" data-version={e.content_version}>
            <span className="muted">Version {e.content_version}, {formatUtc(e.created_at)}</span>{" "}
            {e.verdict ? <span className={`badge ${e.verdict === "use" ? "badge-ok" : "badge-bad"}`}>{e.verdict === "use" ? "Would use it" : "Would not use it"}</span> : null}{" "}
            {e.example ? <span className={`badge ${e.example === "good" ? "badge-ok" : "badge-warn"}`}>{e.example === "good" ? "Good example" : "Bad example"}</span> : null}{" "}
            {e.practice ? <span className="badge badge-warn">Practice run</span> : null}
            {Object.keys(e.scores).length ? <p style={{ margin: 0 }}>{Object.entries(e.scores).map(([k, v]) => `${label(d.dimensions, k)} ${v}`).join(" · ")}</p> : null}
            {e.correct_right ? <p style={{ margin: 0 }}><strong>{label(d.parts, e.correct_part)}:</strong> {e.correct_wrong ? <del>{e.correct_wrong}</del> : null} {e.correct_right}</p> : null}
            {e.wish ? <p style={{ margin: 0 }}>“{e.wish}”</p> : null}
            {e.example_why ? <p style={{ margin: 0 }}>Because {e.example_why}</p> : null}
          </li>
        ))}
        {d.decisions.map((x, i) => (
          <li key={`${x.at}-${i}`} data-testid="feedback-decision">
            <span className="muted">{formatUtc(x.at)}</span> <strong>{DECISION[x.decision] ?? x.decision}</strong>{x.note ? `: ${x.note}` : ""}
          </li>
        ))}
      </ul>
    </div>
  );
}

function HowMade({ d }: { d: FeedbackView }) {
  if (!d.made_by.length) return null;
  return (
    <details>
      <summary className="small">How this version was made</summary>
      <ul className="small" data-testid="feedback-made">
        {d.made_by.map((m, i) => (
          <li key={i}>
            {m.name ?? m.step ?? "A step"}: {m.kind === "real" ? `${m.provider ?? "provider not reported"}, ${m.model ?? "model not reported"}` : m.kind === "mock" ? "practice answer" : "fixed rules"}, instruction {m.prompt_version ?? m.instruction ?? "not reported"}
          </li>
        ))}
      </ul>
      <p className="small muted">Your feedback is stored together with these facts and with the knowledge the piece used.</p>
    </details>
  );
}

/** The feedback of the whole brand, on the Quality page. */
export function FeedbackOverview({ mode, brandId, tenant }: { mode: ApiMode; brandId: string; tenant: string | null }) {
  const load = useCallback(() => qualityApi.feedback(brandId, tenant), [brandId, tenant]);
  const s = useSandbox<FeedbackSummary>(mode, load);
  const piece = (id: string) => <Link href={contentHref(id, tenant)}>this piece</Link>;
  return (
    <section className="card" data-testid="feedback-overview" aria-labelledby="feedback-overview-h">
      <div className="card-head">
        <h2 id="feedback-overview-h">Feedback of the brand</h2>
        <span className="small muted">Given on the pieces, in their Feedback tab.</span>
      </div>
      <SectionGate state={s.state} retry={s.retry} what="Feedback" testId="feedback-overview-state">
        {(d) => (
          <div className="card-body stack">
            {!d.entries ? (
              <EmptyState title="No feedback yet" testId="feedback-overview-empty">{d.practice ? `${d.practice} on practice runs, which say nothing about real pieces.` : "Open a finished piece and use its Feedback tab."}</EmptyState>
            ) : (
              <>
                <Averages rows={d.averages} title={`All pieces, ${d.entries} ${d.entries === 1 ? "entry" : "entries"}`} />
                {d.by_instruction.length ? (
                  <div className="table-wrap" tabIndex={0} role="region" aria-label="Scores by instruction">
                    <table>
                      <thead><tr><th scope="col">Step</th><th scope="col">Instruction</th><th scope="col">Overall</th><th scope="col">Scores</th></tr></thead>
                      <tbody>
                        {d.by_instruction.map((x) => (
                          <tr key={`${x.step}-${x.instruction}`}>
                            <td>{x.step}</td><td style={{ overflowWrap: "anywhere" }}>{x.instruction}</td><td>{x.overall ?? "not reported"}</td><td>{x.ratings}{x.enough ? "" : " (too few)"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : null}
                <ul className="small" style={{ margin: 0 }}>
                  {d.corrections.map((x, i) => <li key={`c${i}`}><strong>{x.part}</strong> in {piece(x.content_id)}: {x.wrong ? <del>{x.wrong}</del> : null} {x.right}</li>)}
                  {d.wishes.map((x, i) => <li key={`w${i}`}>“{x.wish}” ({piece(x.content_id)})</li>)}
                  {d.examples.map((x, i) => <li key={`e${i}`}>{x.label === "good" ? "Good" : "Bad"} example, {x.content_type}: {x.why} ({piece(x.content_id)})</li>)}
                </ul>
                <p className="small muted" style={{ margin: 0 }}>Nothing here is a rule of the brand by itself. A change of an instruction or of the brand&apos;s knowledge is proposed and approved on its own.</p>
              </>
            )}
          </div>
        )}
      </SectionGate>
    </section>
  );
}
