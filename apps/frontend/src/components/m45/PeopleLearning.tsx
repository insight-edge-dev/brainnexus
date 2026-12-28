"use client";

/** Mission 45, Learning Center: what people said about finished pieces, and what of it could become guidance for the next ones. */
import { useCallback, useId, useState } from "react";
import type { LearningInsight, LearningInsightList } from "../../contracts/generated";
import { ldKey } from "../../lib/category-intel";
import { formatUtc } from "../../lib/format";
import { SAID_IN, insightState, intelApi } from "../../lib/intelligence-use";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { ReasonDialog, RoleNote, useAction } from "../m37/common";
import { LdStatus, SyntheticMark, ToneBadge } from "../m41ld/common";
import { EmptyState } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

export function PeopleLearning({ mode, tenant, brand, blocked, asideBlocked, onChanged }: { mode: ApiMode; tenant: string; brand: string; blocked: string | null; asideBlocked: string | null; onChanged: () => void }) {
  const id = useId();
  const load = useCallback(() => intelApi.insights(brand, tenant), [brand, tenant]);
  const list = useSandbox<LearningInsightList>(mode, load);
  const a = useAction();
  const [open, setOpen] = useState<{ i: LearningInsight; text: string; why: string } | null>(null);
  const [aside, setAside] = useState<LearningInsight | null>(null);
  const [all, setAll] = useState(false);
  const base = { tenant_id: tenant, brand_id: brand };
  const changed = () => {
    list.refresh();
    onChanged();
  };
  return (
    <section className="card section" aria-labelledby={`${id}-h`} data-testid="people-learning">
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>From people&apos;s feedback</h2>
          <p className="small muted">
            Change requests, rejections and notes of this brand. Nothing here changes a piece by itself: you make a proposal, it is checked, another person approves it, and it is put in use below.
          </p>
        </div>
      </div>
      <div className="card-body stack">
        <RoleNote reason={blocked ?? asideBlocked} testId="people-learning-role" />
        <LdStatus a={a} testId="people-learning" />
        <ResourceGate resources={[list]} header={null} loadingLabel="Loading the feedback…" rows={2}>
          {() => {
            const d = list.state.data as LearningInsightList;
            if (d.observations_total === 0)
              return (
                <EmptyState icon="info" title="Nobody has said anything about a piece yet." testId="people-learning-empty">
                  Ask for a change or reject a piece with a reason, and it appears here.
                </EmptyState>
              );
            return (
              <>
                {d.insights.length === 0 ? (
                  <p className="small" data-testid="people-learning-none">
                    {d.observations_total} {d.observations_total === 1 ? "remark" : "remarks"}, but none says how the next pieces should be made.
                  </p>
                ) : null}
                {d.insights.map((i) => {
                  const s = insightState(i);
                  const again = ["REJECTED", "ROLLED_BACK", "SUPERSEDED"].includes(i.proposal_status ?? "");
                  return (
                    <article key={i.key} className="card card-pad stack" data-testid="insight" data-state={i.state} data-proposal={i.proposal_status ?? ""}>
                      <div className="row" style={{ justifyContent: "space-between", gap: "0.75rem", flexWrap: "wrap" }}>
                        <strong>{i.text}</strong>
                        <ToneBadge tone={s.tone} testId="insight-state">
                          {s.text}
                        </ToneBadge>
                      </div>
                      <p className="small muted" style={{ margin: 0 }}>
                        About: {i.part_label}. {i.certainty_text} {i.practice ? <SyntheticMark synthetic /> : null}
                      </p>
                      {i.set_aside ? (
                        <p className="small" style={{ margin: 0 }}>
                          Set aside by {i.set_aside.by}, {formatUtc(i.set_aside.at)}: {i.set_aside.reason}
                        </p>
                      ) : null}
                      <details className="small">
                        <summary>Where this was said</summary>
                        <ul style={{ margin: "0.25rem 0 0", paddingLeft: "1.1rem" }}>
                          {i.evidence.map((e) => (
                            <li key={e.id}>
                              {SAID_IN[e.kind as keyof typeof SAID_IN] ?? "Remark"}, {formatUtc(e.at)}
                              {e.version ? `, version ${e.version} of the piece` : ""}
                            </li>
                          ))}
                        </ul>
                      </details>
                      {open?.i.key === i.key ? (
                        <form
                          className="stack"
                          data-testid="insight-form"
                          onSubmit={(e) => {
                            e.preventDefault();
                            const o = open;
                            a.run(async () => {
                              const p = await intelApi.propose({ ...base, insight_key: i.key, text: o.text.trim(), rationale: o.why.trim() || null }, ldKey("insight"));
                              setOpen(null);
                              changed();
                              return `Proposal version ${p.version} is stored. Next: evaluate it below, then another person approves it.`;
                            });
                          }}
                        >
                          <div className="field">
                            <label htmlFor={`${id}-t`}>Guidance for the next pieces</label>
                            <textarea id={`${id}-t`} className="textarea" maxLength={300} value={open.text} onChange={(e) => setOpen({ ...open, text: e.target.value })} data-testid="insight-text" />
                          </div>
                          <div className="field">
                            <label htmlFor={`${id}-w`}>What it should improve (optional)</label>
                            <input id={`${id}-w`} className="input" maxLength={1500} value={open.why} onChange={(e) => setOpen({ ...open, why: e.target.value })} data-testid="insight-why" />
                          </div>
                          <p className="small muted" style={{ margin: 0 }}>
                            It changes the wording and the brief of new pieces of this brand only. Whether it helps is not known until later pieces are compared.
                          </p>
                          <div className="btn-row">
                            <button type="submit" className="btn btn-primary btn-sm" disabled={a.busy || open.text.trim().length < 5} data-testid="insight-propose">
                              Store the proposal
                            </button>
                            <button type="button" className="btn btn-sm" onClick={() => setOpen(null)}>
                              Cancel
                            </button>
                          </div>
                        </form>
                      ) : (
                        <div className="btn-row">
                          {i.state === "open" || again ? (
                            <button type="button" className="btn btn-sm" disabled={!!blocked || a.busy} onClick={() => setOpen({ i, text: i.text, why: "" })} data-testid="insight-open">
                              Make a proposal
                            </button>
                          ) : null}
                          {i.state === "open" ? (
                            <button type="button" className="btn btn-sm" disabled={!!asideBlocked || a.busy} onClick={() => setAside(i)} data-testid="insight-aside">
                              Set aside
                            </button>
                          ) : null}
                          {i.state === "set_aside" ? (
                            <button
                              type="button"
                              className="btn btn-sm"
                              disabled={!!blocked || a.busy}
                              data-testid="insight-again"
                              onClick={() =>
                                a.run(async () => {
                                  await intelApi.decide({ ...base, insight_key: i.key, decision: "taken_up_again", reason: "taken up again" }, ldKey("insight-again"));
                                  changed();
                                  return "Taken up again.";
                                })
                              }
                            >
                              Take up again
                            </button>
                          ) : null}
                        </div>
                      )}
                    </article>
                  );
                })}
                {d.not_usable.length ? (
                  <details className="small" data-testid="people-learning-not-usable">
                    <summary>
                      {d.not_usable.length} {d.not_usable.length === 1 ? "sentence" : "sentences"} cannot be learned
                    </summary>
                    <ul style={{ margin: "0.25rem 0 0", paddingLeft: "1.1rem" }}>
                      {d.not_usable.map((x, n) => (
                        <li key={`${n}-${x.id}`}>
                          {x.text || "A line with a secret in it"}: {x.why}
                        </li>
                      ))}
                    </ul>
                  </details>
                ) : null}
                <button type="button" className="btn btn-sm" aria-expanded={all} onClick={() => setAll((v) => !v)} data-testid="observations-toggle">
                  {all ? "Hide" : "Show"} all {d.observations_total} {d.observations_total === 1 ? "remark" : "remarks"}
                </button>
                {all ? (
                  <div className="table-wrap">
                    <table data-testid="observations">
                      <thead>
                        <tr>
                          <th scope="col">Said in</th>
                          <th scope="col">Words</th>
                          <th scope="col">When</th>
                        </tr>
                      </thead>
                      <tbody>
                        {d.observations.map((o) => (
                          <tr key={o.id}>
                            <td className="small">
                              {SAID_IN[o.kind]} <SyntheticMark synthetic={o.practice} />
                            </td>
                            <td>{o.said}</td>
                            <td className="small">{formatUtc(o.at)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : null}
              </>
            );
          }}
        </ResourceGate>
      </div>
      {aside ? (
        <ReasonDialog
          title={`Set aside: "${aside.text.slice(0, 90)}"`}
          confirmLabel="Set aside"
          tone="primary"
          busy={a.busy}
          reasonLabel="Why it should not guide the next pieces"
          testId="insight-dialog"
          onCancel={() => setAside(null)}
          onConfirm={(reason) => {
            const i = aside;
            setAside(null);
            a.run(async () => {
              await intelApi.decide({ ...base, insight_key: i.key, decision: "set_aside", reason }, ldKey("insight-aside"));
              changed();
              return "Set aside with your reason. You can take it up again.";
            });
          }}
        >
          <p>The remark stays stored. No proposal is made from it.</p>
        </ReasonDialog>
      ) : null}
    </section>
  );
}
