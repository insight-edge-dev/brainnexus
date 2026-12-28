"use client";

/**
 * The look back 7 and 30 days after a confirmed publication (Mission 45, TR13-06; GET and POST /analytics/look-back). The figures,
 * the starting figures and the limits come from the backend; a person adds what was found, what comes next, who does it and when.
 * Nothing changes by itself.
 */
import { useCallback, useId, useState } from "react";
import type { LookBackCapacity, LookBackItem, LookBackReview, LookBackView } from "../../contracts/generated";
import { HOW } from "../../lib/conversions-client";
import { formatUtc, humanize, platformLabel } from "../../lib/format";
import { lookBackApi } from "../../lib/look-back";
import { YT_METRIC_LABEL, youtubeApi } from "../../lib/publishing-client";
import { useSandbox } from "../../lib/use-sandbox";
import { metricText } from "../m39/YouTubeAnalyticsPanel";
import { useActorRoles } from "../forms/shared";
import { ActionError, ActionStatus, RoleNote, useAction } from "../m37/common";

const STEP: Record<LookBackItem["step"], { text: string; tone: string }> = {
  not_yet: { text: "Not yet", tone: "badge" },
  figures_missing: { text: "Figures missing", tone: "badge badge-warn" },
  to_write: { text: "To be written", tone: "badge badge-warn" },
  written: { text: "Written", tone: "badge badge-ok" },
  not_counted: { text: "Not counted", tone: "badge" },
};

/** The people who work on the brand read it, and a Super Admin who reads a client; an account that only reads does not ask for it. */
export function LookBacks({ brandId }: { brandId: string }) {
  const roles = useActorRoles("connected-sandbox");
  return !roles || roles.some((r) => r.startsWith("client_")) ? null : <Team brandId={brandId} />;
}

function Team({ brandId }: { brandId: string }) {
  const load = useCallback(() => lookBackApi.view(brandId), [brandId]);
  const { state, refresh } = useSandbox<LookBackView>("connected-sandbox", load);
  const v = state.data;
  return (
    <section className="card" data-testid="look-back" aria-labelledby="look-back-h">
      <div className="card-head">
        <div>
          <h2 id="look-back-h">After 7 and after 30 days</h2>
          <p>What each published piece did, beside the pieces before it, and what follows from it. The days count from the publication.</p>
        </div>
      </div>
      <div className="card-body stack">
        {state.error ? <ActionError error={state.error} testId="look-back-error" /> : null}
        {!v && !state.error ? <p className="small muted" role="status">Loading the published pieces…</p> : null}
        {v && !v.items.length ? (
          <p className="small muted" style={{ margin: 0 }} data-testid="look-back-empty">
            No publication of this brand is confirmed yet. The first look back comes 7 days after the first one.
          </p>
        ) : null}
        {v?.waiting ? <p className="small" style={{ margin: 0 }} data-testid="look-back-waiting">{v.waiting} {v.waiting === 1 ? "look back is" : "look backs are"} due.</p> : null}
        {v && v.items.length && v.why_not ? <p className="small muted" style={{ margin: 0 }} data-testid="look-back-role">{v.why_not}</p> : null}
        {v?.items.length ? <Capacity c={v.capacity} /> : null}
        {v?.items.map((x) => <Item key={`${x.job_id}-${x.days}`} x={x} v={v} onDone={refresh} />)}
      </div>
    </section>
  );
}

/** Whether more pieces could be made at all, from the work of the last days. */
function capacityText(c: LookBackCapacity): string {
  if (c.state === "not_measured") return `Room for more pieces: not known. Nothing was finished in the last ${c.hours} hours.`;
  const did = `In the last ${c.hours} hours ${c.came_in} came in and ${c.finished} were made, ${c.hours_per_piece} hours each; ${c.waiting} wait, ${c.late} were begun late.`;
  return `${c.state === "room" ? "Room for more pieces: yes." : "Room for more pieces: no."} ${did}`;
}

function Capacity({ c }: { c: LookBackCapacity }) {
  return <p className="small" style={{ margin: 0 }} data-testid="look-back-capacity" data-state={c.state}>{capacityText(c)}</p>;
}

function Item({ x, v, onDone }: { x: LookBackItem; v: LookBackView; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const act = useAction();
  const fetchNow = () =>
    act
      .run(async () => {
        await youtubeApi.ingest(x.account_id, { start: x.period_start, end: x.period_end, video_id: x.video_id });
        return "The figures are stored.";
      })
      .then((ok) => {
        if (ok) onDone();
      });
  return (
    <article className="stack" style={{ gap: 8, borderTop: "1px solid var(--border)", paddingTop: 12, overflowWrap: "anywhere" }} data-testid="look-back-item" data-days={x.days} data-step={x.step}>
      <div className="btn-row">
        <strong>{x.title}</strong>
        <span className="badge">{x.days} days</span>
        <span className={STEP[x.step].tone}>{STEP[x.step].text}</span>
        {x.synthetic ? <span className="badge badge-warn">practice, not real</span> : null}
      </div>
      <span className="small muted">
        {platformLabel(x.platform)} · published {formatUtc(x.published_at)} · {x.step === "not_yet" ? `due on ${x.due_on}` : `${x.period_start} to ${x.period_end}`}
      </span>
      {x.step === "not_counted" || x.step === "figures_missing" ? <span className="small">{x.state_text}</span> : null}
      {x.step === "to_write" ? (
        <>
          <Figures f={x} />
          <Limits limits={x.limits} />
        </>
      ) : null}
      {x.review ? <Review r={x.review} /> : null}
      {x.earlier.length ? (
        <details>
          <summary className="small">Earlier versions ({x.earlier.length})</summary>
          <div className="stack">{x.earlier.map((r) => <Review key={r.version} r={r} />)}</div>
        </details>
      ) : null}
      {v.may_write && x.not_yours && (x.step === "to_write" || x.step === "written") ? <RoleNote reason={x.not_yours} testId="look-back-not-yours" /> : null}
      {v.may_write && !x.not_yours && (x.step === "to_write" || x.step === "written") && !open ? (
        <div className="btn-row">
          <button type="button" className="btn btn-sm" onClick={() => setOpen(true)} data-testid="look-back-open">{x.review ? "Correct it" : "Write the look back"}</button>
        </div>
      ) : null}
      {v.may_write && x.step === "figures_missing" && x.video_id ? (
        <div className="btn-row">
          <button type="button" className="btn btn-sm" disabled={act.busy} onClick={() => void fetchNow()} data-testid="look-back-fetch">{act.busy ? "Fetching…" : "Fetch the figures"}</button>
        </div>
      ) : null}
      <ActionStatus a={act} testId="look-back-fetched" />
      {open ? <Form x={x} v={v} onClose={() => setOpen(false)} onDone={onDone} /> : null}
    </article>
  );
}

function Figures({ f }: { f: Pick<LookBackItem, "metrics" | "baseline" | "results"> }) {
  const known = Object.keys(f.metrics).filter((k) => f.metrics[k] != null || f.baseline.metrics[k] != null);
  return (
    <>
      {known.length ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Figure</th>
                <th scope="col" className="num">This piece</th>
                <th scope="col" className="num">Before it (middle of {f.baseline.pieces})</th>
              </tr>
            </thead>
            <tbody>
              {known.map((k) => (
                <tr key={k}>
                  <th scope="row">{YT_METRIC_LABEL[k] ?? humanize(k)}</th>
                  <td className="num">{f.metrics[k] == null ? "not reported" : metricText(k, f.metrics[k])}</td>
                  <td className="num">{f.baseline.metrics[k] == null ? "none" : metricText(k, f.baseline.metrics[k])}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {f.results.map((r) => (
        <span key={r.how} className="small">{HOW[r.how].title}: {r.visits} {r.visits === 1 ? "visit" : "visits"}, {r.results} {r.results === 1 ? "result" : "results"}</span>
      ))}
    </>
  );
}

function Limits({ limits }: { limits: string[] }) {
  return (
    <div data-testid="look-back-limits">
      <strong className="small">What these figures cannot say</strong>
      <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>{limits.map((l) => <li key={l}>{l}</li>)}</ul>
    </div>
  );
}

function Review({ r }: { r: LookBackReview }) {
  return (
    <div className="stack" style={{ gap: 6 }} data-testid="look-back-review">
      <Figures f={r.figures} />
      <span className="small"><strong>Found:</strong> {r.finding}</span>
      <span className="small"><strong>Next:</strong> {r.next_label}. {r.next_text} ({r.person_name}, until {r.do_by})</span>
      {r.figures.capacity ? <span className="small muted">{capacityText(r.figures.capacity)}</span> : null}
      <Limits limits={r.limits} />
      <span className="small muted">Written by {r.written_by_name}, {formatUtc(r.written_at)}{r.version > 1 ? `, version ${r.version}` : ""}</span>
    </div>
  );
}

function Form({ x, v, onClose, onDone }: { x: LookBackItem; v: LookBackView; onClose: () => void; onDone: () => void }) {
  const id = useId();
  const [f, setF] = useState({ finding: x.review?.finding ?? "", next_step: x.review?.next_step ?? v.next_steps[0].key, next_text: x.review?.next_text ?? "", person: x.review?.person ?? "", do_by: "" });
  const act = useAction();
  const ready = f.finding.trim().length >= 10 && f.next_text.trim().length >= 5 && !!f.person && !!f.do_by;
  const set = (part: Partial<typeof f>) => setF((was) => ({ ...was, ...part }));
  const save = () =>
    act
      .run(async () => {
        await lookBackApi.write({ brand_id: v.brand_id, job_id: x.job_id, days: x.days, expected_version: x.version, ...f });
        return null;
      })
      .then((ok) => {
        if (!ok) return;
        onClose();
        onDone();
      });
  return (
    <form
      className="stack"
      data-testid="look-back-form"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <label className="field" htmlFor={`${id}-f`}>
        <span>What was found</span>
        <textarea id={`${id}-f`} className="textarea" value={f.finding} maxLength={1000} onChange={(e) => set({ finding: e.target.value })} />
      </label>
      <label className="field" htmlFor={`${id}-n`}>
        <span>What comes next</span>
        <select id={`${id}-n`} className="select" value={f.next_step} onChange={(e) => set({ next_step: e.target.value as typeof f.next_step })}>
          {v.next_steps.map((n) => <option key={n.key} value={n.key} disabled={n.key === "more" && v.capacity.state !== "room"}>{n.label}</option>)}
        </select>
        {v.capacity.state !== "room" ? <span className="small muted">More pieces like this can be chosen when the measured work leaves room for them.</span> : null}
      </label>
      <label className="field" htmlFor={`${id}-t`}>
        <span>In your own words</span>
        <input id={`${id}-t`} className="input" value={f.next_text} maxLength={500} onChange={(e) => set({ next_text: e.target.value })} />
      </label>
      <label className="field" htmlFor={`${id}-p`}>
        <span>Who does it</span>
        <select id={`${id}-p`} className="select" value={f.person} onChange={(e) => set({ person: e.target.value })}>
          <option value="">Choose a person</option>
          {v.people.map((q) => <option key={q.actor_id} value={q.actor_id}>{q.name}</option>)}
        </select>
      </label>
      <label className="field" htmlFor={`${id}-d`}>
        <span>Until when</span>
        <input id={`${id}-d`} type="date" className="input" value={f.do_by} onChange={(e) => set({ do_by: e.target.value })} />
      </label>
      <p className="small muted" style={{ margin: 0 }}>The figures and their limits are kept with it. Nothing changes by itself.</p>
      <div className="btn-row">
        <button type="submit" className="btn btn-primary btn-sm" disabled={!ready || act.busy} data-testid="look-back-save">{act.busy ? "Saving…" : "Save"}</button>
        <button type="button" className="btn btn-sm" disabled={act.busy} onClick={onClose}>Cancel</button>
      </div>
      {act.error ? <ActionError error={act.error} testId="look-back-refused" /> : null}
    </form>
  );
}
