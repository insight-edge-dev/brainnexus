"use client";

/** Mission 45, Learning Center: compare two versions with published pieces before one of them becomes a proposal. */
import { useCallback, useId, useState } from "react";
import type { Experiment, ExperimentList } from "../../contracts/generated";
import { ldKey } from "../../lib/category-intel";
import { EXPERIMENT_STATE, experimentsApi, formatText, planErrors, type PlanForm } from "../../lib/experiments";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { FormErrors } from "../forms/shared";
import { ReasonDialog, useAction } from "../m37/common";
import { LdStatus, SyntheticMark, ToneBadge } from "../m41ld/common";
import { EmptyState } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

type Ask = "approve" | "stop" | "promote";
const ASK: Record<Ask, { button: string; title: string; explain: string; done: string; tone: "primary" | "success" | "danger" }> = {
  approve: { button: "Approve the plan", title: "Approve this plan", explain: "From now on prepared pieces can join. The plan does not change any more.", done: "Approved. The next prepared piece can join.", tone: "success" },
  stop: { button: "Stop", title: "Stop this comparison", explain: "Its figures stay visible. Nothing can be put forward from a stopped comparison.", done: "Stopped.", tone: "danger" },
  promote: { button: "Make a proposal", title: "Put the better version forward", explain: "A learning proposal is made. It is checked and approved by another person before a piece uses it.", done: "The proposal is in the list above. Evaluate it, then another person approves it.", tone: "primary" },
};

export function Experiments({ mode, tenant, brand, proposeBlock, approveBlock, onChanged }: { mode: ApiMode; tenant: string; brand: string; proposeBlock: string | null; approveBlock: string | null; onChanged: () => void }) {
  const id = useId();
  const of = { tenant_id: tenant, brand_id: brand };
  const load = useCallback(() => experimentsApi.list({ tenant_id: tenant, brand_id: brand }), [tenant, brand]);
  const list = useSandbox<ExperimentList>(mode, load);
  const a = useAction();
  const [open, setOpen] = useState(false);
  const [ask, setAsk] = useState<{ x: Experiment; what: Ask } | null>(null);
  const changed = () => {
    list.refresh();
    onChanged();
  };
  return (
    <section className="card section" aria-labelledby={`${id}-h`} data-testid="experiments">
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>Compare two versions</h2>
          <p className="small muted">
            Decide first what you compare, then publish. The system draws which piece gets which version and reads the figures from the platform. Nobody types in a result.
          </p>
        </div>
        <button type="button" className="btn btn-sm" aria-expanded={open} disabled={!!proposeBlock} title={proposeBlock ?? undefined} onClick={() => setOpen((v) => !v)} data-testid="experiment-new">
          {open ? "Close" : "Plan a comparison"}
        </button>
      </div>
      <div className="card-body stack">
        <LdStatus a={a} testId="experiment" />
        <ResourceGate resources={[list]} header={null} loadingLabel="Loading the comparisons…" rows={1}>
          {() => {
            const d = list.state.data as ExperimentList;
            return (
              <>
                {open ? (
                  d.accounts.length === 0 ? (
                    <p className="small" data-testid="experiment-no-account">
                      A comparison needs a YouTube account of this brand, because only there the figures of each piece are read. None is set up yet.
                    </p>
                  ) : (
                    <Plan
                      d={d}
                      busy={a.busy}
                      onSubmit={(f) =>
                        a.run(async () => {
                          await experimentsApi.plan({ ...of, ...f, question: f.question.trim(), version_a: f.version_a.trim(), version_b: f.version_b.trim(), window_days: Number(f.window_days), pieces_per_version: Number(f.pieces_per_version) }, ldKey("experiment"));
                          setOpen(false);
                          changed();
                          return "The plan is stored. Another person approves it before the first piece joins.";
                        })
                      }
                    />
                  )
                ) : null}
                {d.items.length === 0 ? (
                  open ? null : <EmptyState icon="analytics" title="No comparison yet." testId="experiments-empty" />
                ) : (
                  d.items.map((x) => (
                    <Card
                      key={x.experiment_id}
                      x={x}
                      d={d}
                      busy={a.busy}
                      proposeBlock={proposeBlock}
                      approveBlock={approveBlock}
                      onAsk={(what) => setAsk({ x, what })}
                      onJoin={(job) =>
                        a.run(async () => {
                          const r = await experimentsApi.join(x.experiment_id, of, job, ldKey("experiment-piece"));
                          changed();
                          return `The piece joined with version ${r.pieces[r.pieces.length - 1]?.arm ?? ""}.`;
                        })
                      }
                    />
                  ))
                )}
              </>
            );
          }}
        </ResourceGate>
      </div>
      {ask ? (
        <ReasonDialog
          title={ASK[ask.what].title}
          confirmLabel={ASK[ask.what].button}
          tone={ASK[ask.what].tone}
          busy={a.busy}
          reasonLabel="Your note (kept with the comparison)"
          testId="experiment-dialog"
          onCancel={() => setAsk(null)}
          onConfirm={(note) => {
            const { x, what } = ask;
            setAsk(null);
            a.run(async () => {
              await experimentsApi[what](x.experiment_id, of, note, ldKey(`experiment-${what}`));
              changed();
              return ASK[what].done;
            });
          }}
        >
          <p>{ASK[ask.what].explain}</p>
        </ReasonDialog>
      ) : null}
    </section>
  );
}

function Card({ x, d, busy, proposeBlock, approveBlock, onAsk, onJoin }: { x: Experiment; d: ExperimentList; busy: boolean; proposeBlock: string | null; approveBlock: string | null; onAsk: (w: Ask) => void; onJoin: (job: string) => void }) {
  const id = useId();
  const [job, setJob] = useState("");
  const s = EXPERIMENT_STATE[x.state];
  const free = d.can_join.filter((j) => j.account_id === x.account_id && j.format === x.format);
  const r = x.result;
  const ended = x.state === "stopped" || x.state === "put_forward";
  return (
    <article className="card card-pad stack" data-testid="experiment-card" data-state={x.state}>
      <div className="row" style={{ justifyContent: "space-between", gap: "0.75rem", flexWrap: "wrap" }}>
        <strong>{x.question}</strong>
        <ToneBadge tone={s.tone} testId="experiment-state">
          {s.text}
        </ToneBadge>
      </div>
      <dl className="kv">
        <dt>What differs</dt>
        <dd>{x.variable_label}</dd>
        <dt>Version A</dt>
        <dd>{x.version_a}</dd>
        <dt>Version B</dt>
        <dd>{x.version_b}</dd>
        <dt>Compared by</dt>
        <dd>
          {x.metric_label}, the first {x.window_days} {x.window_days === 1 ? "day" : "days"} of each piece, {x.pieces_per_version} pieces per version
        </dd>
        <dt>Where</dt>
        <dd>
          {d.accounts.find((y) => y.account_id === x.account_id)?.name ?? "Account"}, {formatText(x.format)}
        </dd>
        <dt>Planned by</dt>
        <dd>
          {x.created_by}, {formatUtc(x.created_at)}
        </dd>
      </dl>
      {x.state !== "waiting_for_approval" ? (
        <p className="small" style={{ margin: 0 }} data-testid="experiment-result">
          {r.text} {r.practice ? <SyntheticMark synthetic /> : null}
          {r.mean_a != null && r.mean_b != null ? (
            <>
              {" "}
              Average A: {r.mean_a}. Average B: {r.mean_b}.{r.low != null && r.high != null ? ` The true difference lies between ${r.low} and ${r.high} with 95 % certainty.` : ""}
            </>
          ) : null}
        </p>
      ) : null}
      {x.action_test && x.state !== "waiting_for_approval" ? (
        <p className="small" style={{ margin: 0 }} data-testid="experiment-action">
          <strong>Call to action:</strong> {x.action_test.text}
        </p>
      ) : null}
      {x.pieces.length ? (
        <details className="small">
          <summary>
            {x.pieces.length} of {2 * x.pieces_per_version} pieces joined
          </summary>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Piece</th>
                  <th scope="col">Version</th>
                  <th scope="col">Published</th>
                  <th scope="col">{x.metric_label}</th>
                </tr>
              </thead>
              <tbody>
                {x.pieces.map((p) => (
                  <tr key={p.job_id}>
                    <td>
                      {p.title ?? "Piece without a title"} {p.practice ? <SyntheticMark synthetic /> : null}
                    </td>
                    <td>{p.arm}</td>
                    <td>{p.published_on ?? "not yet"}</td>
                    <td>{p.value ?? (p.counts_through ? `not there; counts until ${p.counts_through}` : "not there yet")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      ) : null}
      {x.next_version ? (
        <div className="stack" data-testid="experiment-join">
          <p className="small" style={{ margin: 0 }}>
            Next piece: <strong>version {x.next_version}</strong>. {x.next_version === "A" ? x.version_a : x.version_b}
          </p>
          {free.length === 0 ? (
            <p className="small muted" style={{ margin: 0 }}>
              No prepared publication of this account and format waits. Prepare one made like this version; it has to join before it is published.
            </p>
          ) : (
            <div className="row" style={{ gap: "0.5rem", flexWrap: "wrap", alignItems: "end" }}>
              <div className="field">
                <label htmlFor={`${id}-j`}>Prepared publication</label>
                <select id={`${id}-j`} className="select" value={job} onChange={(e) => setJob(e.target.value)} data-testid="experiment-job">
                  <option value="">Choose</option>
                  {free.map((j) => (
                    <option key={j.job_id} value={j.job_id}>
                      {j.title ?? "Piece without a title"}
                      {j.practice ? " (practice)" : ""}
                    </option>
                  ))}
                </select>
              </div>
              <button type="button" className="btn btn-sm" disabled={!job || busy || !!proposeBlock} onClick={() => onJoin(job)} data-testid="experiment-join-button">
                Let it join
              </button>
            </div>
          )}
        </div>
      ) : null}
      {ended ? null : (
        <div className="btn-row">
          {x.state === "waiting_for_approval" ? (
            <button type="button" className="btn btn-sm btn-success" disabled={busy || !!approveBlock} title={approveBlock ?? undefined} onClick={() => onAsk("approve")} data-testid="experiment-approve">
              {ASK.approve.button}
            </button>
          ) : (
            <button
              type="button"
              className="btn btn-sm btn-primary"
              disabled={busy || !!proposeBlock || !r.may_be_put_forward}
              title={r.may_be_put_forward ? undefined : r.text}
              onClick={() => onAsk("promote")}
              data-testid="experiment-promote"
            >
              {ASK.promote.button}
            </button>
          )}
          <button type="button" className="btn btn-sm" disabled={busy || !!proposeBlock} onClick={() => onAsk("stop")} data-testid="experiment-stop">
            {ASK.stop.button}
          </button>
        </div>
      )}
    </article>
  );
}

function Plan({ d, busy, onSubmit }: { d: ExperimentList; busy: boolean; onSubmit: (f: PlanForm) => void }) {
  const id = useId();
  const formats = Array.from(new Set(["youtube_short", "youtube_longform", ...d.can_join.map((j) => j.format)]));
  const [f, setF] = useState<PlanForm>({
    account_id: d.accounts[0]?.account_id ?? "",
    format: d.can_join[0]?.format ?? "youtube_short",
    question: "",
    variable: d.variables[0]?.key ?? "",
    version_a: "",
    version_b: "",
    metric: d.metrics[0]?.key ?? "",
    window_days: "7",
    pieces_per_version: String(d.fewest_pieces),
  });
  const errors = planErrors(f, d.fewest_pieces);
  const set = (k: keyof PlanForm) => (e: { target: { value: string } }) => setF((cur) => ({ ...cur, [k]: e.target.value }));
  const choice = (k: "account_id" | "format" | "variable" | "metric", label: string, options: { value: string; text: string }[]) => (
    <div className="field">
      <label htmlFor={`${id}-${k}`}>{label}</label>
      <select id={`${id}-${k}`} className="select" value={f[k]} onChange={set(k)} data-testid={`experiment-${k}`}>
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.text}
          </option>
        ))}
      </select>
    </div>
  );
  return (
    <form
      className="stack"
      data-testid="experiment-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (errors.length === 0) onSubmit(f);
      }}
    >
      <div className="form-grid">
        <div className="field span-2">
          <label htmlFor={`${id}-q`}>What do you want to know?</label>
          <input id={`${id}-q`} className="input" maxLength={500} value={f.question} onChange={set("question")} data-testid="experiment-question" />
        </div>
        {choice("account_id", "Account", d.accounts.map((x) => ({ value: x.account_id, text: x.name })))}
        {choice("format", "Format", formats.map((x) => ({ value: x, text: formatText(x) })))}
        {choice("variable", "The one thing that differs", d.variables.map((x) => ({ value: x.key, text: x.label })))}
        {choice("metric", "Figure that decides", d.metrics.map((x) => ({ value: x.key, text: x.label })))}
        <div className="field">
          <label htmlFor={`${id}-a`}>Version A</label>
          <textarea id={`${id}-a`} className="textarea" maxLength={300} value={f.version_a} onChange={set("version_a")} data-testid="experiment-a" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-b`}>Version B</label>
          <textarea id={`${id}-b`} className="textarea" maxLength={300} value={f.version_b} onChange={set("version_b")} data-testid="experiment-b" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-w`}>Days counted after each publication</label>
          <input id={`${id}-w`} className="input" inputMode="numeric" value={f.window_days} onChange={set("window_days")} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-n`}>Pieces per version (at least {d.fewest_pieces})</label>
          <input id={`${id}-n`} className="input" inputMode="numeric" value={f.pieces_per_version} onChange={set("pieces_per_version")} data-testid="experiment-pieces" />
        </div>
      </div>
      <FormErrors errors={errors} testId="experiment-errors" />
      <div className="btn-row">
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy || errors.length > 0} data-testid="experiment-submit">
          Store the plan
        </button>
      </div>
    </form>
  );
}
