"use client";

/** Mission 45, Prompt Studio on /prompts: write a draft of an instruction, test it without a model, send it to approval, compare what versions made. */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { PromptComparison, PromptDraft, PromptDraftList, PromptSpecialists, PromptTargetOut, PromptTest } from "../../contracts/generated";
import { ldKey } from "../../lib/category-intel";
import { formatUtc } from "../../lib/format";
import { DRAFT_STATE, SECTION_TEXT, draftErrors, intelApi, linesOf, type SectionKey } from "../../lib/intelligence-use";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { FormErrors } from "../forms/shared";
import { ReasonDialog, useAction } from "../m37/common";
import { LdStatus, SyntheticMark, ToneBadge } from "../m41ld/common";
import { EmptyState } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { AiWaits } from "./AiUse";
import { SpecialistLoad, SpecialistOf } from "./PromptSpecialists";

const KEYS = Object.keys(SECTION_TEXT) as SectionKey[];
const EMPTY = Object.fromEntries(KEYS.map((k) => [k, ""])) as Record<SectionKey, string>;
const keyOf = (t: { role_id: string; capability_id: string }) => `${t.role_id}/${t.capability_id}`;

interface Form {
  draft: PromptDraft | null;
  target: string;
  sections: Record<SectionKey, string>;
  reason: string;
}

export function PromptStudio({ mode, brand, tenant, targets, onSent }: { mode: ApiMode; brand: string; tenant: string | null; targets: PromptTargetOut[]; onSent: () => void }) {
  const id = useId();
  const load = useCallback(() => intelApi.drafts(brand, tenant), [brand, tenant]);
  const of = { brand_id: brand, tenant_id: tenant };
  const list = useSandbox<PromptDraftList>(mode, load);
  const loadSpecialists = useCallback(() => intelApi.specialists(brand, tenant), [brand, tenant]);
  const specialists = useSandbox<PromptSpecialists>(mode, loadSpecialists);
  const who = specialists.state.data;
  const a = useAction();
  const [form, setForm] = useState<Form | null>(null);
  const [aside, setAside] = useState<PromptDraft | null>(null);
  const [subject, setSubject] = useState("");
  const errors = form ? draftErrors(form.sections, form.reason) : [];
  const nameOf = (d: PromptDraft) => targets.find((t) => keyOf(t) === keyOf(d))?.role_name ?? "Agent";
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="prompt-studio">
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>Drafts</h2>
          <p>Write what an agent should do differently, look at the exact request before and after, and send it to another person for approval. A draft is never used by a piece. Testing costs nothing: no model is asked.</p>
        </div>
        {form ? null : (
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={targets.length === 0}
            onClick={() => setForm({ draft: null, target: targets[0] ? keyOf(targets[0]) : "", sections: { ...EMPTY }, reason: "" })}
            data-testid="draft-new"
          >
            New draft
          </button>
        )}
      </div>
      <div className="card-body stack">
        <LdStatus a={a} testId="draft" />
        {form ? (
          <form
            className="stack"
            data-testid="draft-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (errors.length) return;
              const f = form;
              const [role_id = "", capability_id = ""] = f.target.split("/");
              const sections = Object.fromEntries(KEYS.map((k) => [k, linesOf(f.sections[k])] as const).filter(([, v]) => v.length));
              a.run(async () => {
                const d = await intelApi.saveDraft({ ...of, role_id, capability_id, sections, reason: f.reason.trim(), draft_id: f.draft?.draft_id ?? null, revision: f.draft?.revision ?? null }, ldKey("draft"));
                setForm(null);
                list.refresh();
                return `Draft saved, version ${d.revision}. Test it next.`;
              });
            }}
          >
            <div className="form-grid">
              <div className="field span-2">
                <label htmlFor={`${id}-t`}>Agent and task</label>
                <select id={`${id}-t`} className="select" value={form.target} disabled={!!form.draft} onChange={(e) => setForm({ ...form, target: e.target.value })} data-testid="draft-target">
                  {targets.map((t) => (
                    <option key={keyOf(t)} value={keyOf(t)}>
                      {t.role_name}: {t.used_for.join(", ")}
                    </option>
                  ))}
                </select>
              </div>
              {KEYS.map((k) => (
                <div key={k} className="field">
                  <label htmlFor={`${id}-${k}`}>{SECTION_TEXT[k]} (one line each)</label>
                  <textarea id={`${id}-${k}`} className="textarea" value={form.sections[k]} onChange={(e) => setForm({ ...form, sections: { ...form.sections, [k]: e.target.value } })} data-testid={`draft-${k}`} />
                </div>
              ))}
              <div className="field span-2">
                <label htmlFor={`${id}-r`}>Why it should change</label>
                <input id={`${id}-r`} className="input" maxLength={1000} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} data-testid="draft-reason" />
              </div>
            </div>
            <p className="small muted" style={{ margin: 0 }}>
              Your lines are added after the fixed rules. The rules on facts, safety and approval cannot be changed here.
            </p>
            <FormErrors errors={errors} testId="draft-errors" />
            <div className="btn-row">
              <button type="submit" className="btn btn-primary btn-sm" disabled={a.busy || errors.length > 0} data-testid="draft-save">
                Save the draft
              </button>
              <button type="button" className="btn btn-sm" onClick={() => setForm(null)}>
                Cancel
              </button>
            </div>
          </form>
        ) : null}
        <ResourceGate resources={[list]} header={null} loadingLabel="Loading the drafts…" rows={1}>
          {() => {
            const items = list.state.data?.items ?? [];
            if (items.length === 0)
              return form ? null : (
                <EmptyState icon="file" title="No draft yet." testId="draft-empty">
                  Start with the agent whose work should change.
                </EmptyState>
              );
            return (
              <>
                {items.some((d) => d.state === "draft" || d.state === "tested") ? (
                  <div className="field">
                    <label htmlFor={`${id}-s`}>Subject to test with</label>
                    <input id={`${id}-s`} className="input" maxLength={200} placeholder="A subject of the brand" value={subject} onChange={(e) => setSubject(e.target.value)} data-testid="draft-topic" />
                  </div>
                ) : null}
                {items.map((d) => {
                  const live = d.state === "draft" || d.state === "tested";
                  const ready = d.state === "tested" && !!d.test?.passed && d.test.changes_something;
                  return (
                    <article key={d.draft_id} className="card card-pad stack" data-testid="draft-row" data-state={d.state}>
                      <div className="row" style={{ justifyContent: "space-between", gap: "0.75rem", flexWrap: "wrap" }}>
                        <strong>
                          {nameOf(d)}: {d.used_for.join(", ")}
                        </strong>
                        <ToneBadge tone={DRAFT_STATE[d.state].tone} testId="draft-state">
                          {DRAFT_STATE[d.state].text}
                        </ToneBadge>
                      </div>
                      <p className="small muted" style={{ margin: 0 }}>
                        Version {d.revision} by {d.saved_by}, {formatUtc(d.saved_at)}. Reason: {d.reason}
                      </p>
                      <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
                        {KEYS.flatMap((k) =>
                          (d.sections[k] ?? []).map((x) => (
                            <li key={`${k}-${x}`}>
                              <span className="muted">{SECTION_TEXT[k]}:</span> {x}
                            </li>
                          )),
                        )}
                      </ul>
                      {d.test ? <TestResult t={d.test} /> : null}
                      {live ? (
                        <div className="btn-row">
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={a.busy || subject.trim().length < 3}
                            title={subject.trim().length < 3 ? "Enter a subject to test with" : undefined}
                            data-testid="draft-test"
                            onClick={() =>
                              a.run(async () => {
                                const r = await intelApi.testDraft(d.draft_id, of, subject.trim(), ldKey("draft-test"));
                                list.refresh();
                                return r.test?.passed ? "Tested: every check passed. Compare the two requests, then send it for approval." : "Tested: a check failed. It cannot be sent like this.";
                              })
                            }
                          >
                            Test
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm btn-success"
                            disabled={a.busy || !ready}
                            title={ready ? undefined : "Test this version first; every check has to pass"}
                            data-testid="draft-send"
                            onClick={() =>
                              a.run(async () => {
                                await intelApi.sendDraft(d.draft_id, of, ldKey("draft-send"));
                                list.refresh();
                                onSent();
                                return "Sent. Another person decides in Approvals; until then nothing changes.";
                              })
                            }
                          >
                            Send for approval
                          </button>
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={a.busy}
                            data-testid="draft-edit"
                            onClick={() => setForm({ draft: d, target: keyOf(d), sections: Object.fromEntries(KEYS.map((k) => [k, (d.sections[k] ?? []).join("\n")])) as Record<SectionKey, string>, reason: d.reason })}
                          >
                            Change
                          </button>
                          <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => setAside(d)} data-testid="draft-aside">
                            Set aside
                          </button>
                        </div>
                      ) : d.approval_id ? (
                        <p className="small" style={{ margin: 0 }}>
                          <Link href="/approvals">Open Approvals</Link>
                        </p>
                      ) : null}
                      {who && d.execution_id && d.state === "sent" ? (
                        <SpecialistOf
                          view={who}
                          executionId={d.execution_id}
                          busy={a.busy}
                          onAsk={() =>
                            a.run(async () => {
                              await intelApi.askSpecialist(d.execution_id ?? "", of, ldKey("specialist"));
                              specialists.refresh();
                              return "Asked. The answer is below.";
                            })
                          }
                        />
                      ) : null}
                    </article>
                  );
                })}
              </>
            );
          }}
        </ResourceGate>
        {who ? <SpecialistLoad view={who} /> : null}
      </div>
      {aside ? (
        <ReasonDialog
          title="Set this draft aside"
          confirmLabel="Set aside"
          busy={a.busy}
          reasonLabel="Reason"
          testId="draft-dialog"
          onCancel={() => setAside(null)}
          onConfirm={(reason) => {
            const d = aside;
            setAside(null);
            a.run(async () => {
              await intelApi.dropDraft(d.draft_id, of, reason, ldKey("draft-aside"));
              list.refresh();
              return "Set aside. It stays in the list with your reason stored.";
            });
          }}
        />
      ) : null}
    </section>
  );
}

function TestResult({ t }: { t: PromptTest }) {
  return (
    <div className="stack" data-testid="draft-result" data-passed={t.passed}>
      <p className="small" style={{ margin: 0 }}>
        Tested as &quot;{t.task}&quot; on &quot;{t.topic}&quot;, with {t.knowledge.length} approved {t.knowledge.length === 1 ? "entry" : "entries"} of knowledge.
        {t.missing.length ? ` Nothing stored: ${t.missing.join(", ")}.` : ""} {t.limits}
      </p>
      <AiWaits n={t.market_waiting ?? 0} testId="draft-waiting" />
      <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }} aria-label="Checks">
        {t.checks.map((c) => (
          <li key={c.case_id} data-testid="draft-check" data-after={c.after}>
            <ToneBadge tone={c.after ? "ok" : "bad"}>{c.after ? "yes" : "no"}</ToneBadge> {c.what} <span className="muted">(before: {c.before ? "yes" : "no"})</span>
          </li>
        ))}
      </ul>
      <details className="small">
        <summary>The request before and after</summary>
        <div className="grid grid-2" style={{ alignItems: "start" }}>
          <div>
            <h4>Now</h4>
            <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }} data-testid="draft-before">
              {t.before || "Only the fixed rules."}
            </pre>
          </div>
          <div>
            <h4>With the draft</h4>
            <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }} data-testid="draft-after">
              {t.after}
            </pre>
          </div>
        </div>
        <h4>Fixed rules, in both</h4>
        <p style={{ whiteSpace: "pre-wrap" }}>{t.rules}</p>
      </details>
    </div>
  );
}

/** The finished pieces each version of one instruction was used for. Counted from the records of the runs, no score is invented. */
export function VersionPieces({ mode, brand, tenant, roleId, capabilityId }: { mode: ApiMode; brand: string; tenant: string | null; roleId: string; capabilityId: string }) {
  const load = useCallback(() => intelApi.compare(brand, roleId, capabilityId, tenant), [brand, roleId, capabilityId, tenant]);
  const cmp = useSandbox<PromptComparison>(mode, load);
  return (
    <section className="card" data-testid="version-pieces">
      <div className="card-head">
        <div>
          <h2>What the versions made</h2>
          <p>Pieces side by side, so that you can judge them. No quality figure is worked out here.</p>
        </div>
      </div>
      <div className="card-body">
        <ResourceGate resources={[cmp]} header={null} loadingLabel="Loading the pieces…" rows={1}>
          {() => {
            const items = cmp.state.data?.items ?? [];
            if (items.length === 0) return <p className="small muted">No piece was made with this instruction since the agents keep a record.</p>;
            return (
              <div className="grid grid-2" style={{ alignItems: "start" }}>
                {items.map((v) => (
                  <div key={v.version_id ?? "rules"} className="stack" data-testid="version-column">
                    <h3 style={{ margin: 0 }}>{v.version_id ? <>Approved version <code>{v.version_id.split("@").pop()}</code></> : "Fixed rules only"}</h3>
                    <p className="small muted" style={{ margin: 0 }}>
                      {v.runs} {v.runs === 1 ? "run" : "runs"}, {v.written_by_model} written by a model
                    </p>
                    <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
                      {v.pieces.map((p) => (
                        <li key={p.execution_id}>
                          <Link href={`/intelligence/why?execution_id=${p.execution_id}`}>{p.topic ?? "Piece without a recorded subject"}</Link>, {formatUtc(p.at)} {p.practice ? <SyntheticMark synthetic /> : null}
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            );
          }}
        </ResourceGate>
      </div>
    </section>
  );
}
