"use client";

/**
 * Mission 45 (C053): the preparation of a live broadcast: order of the talk with cue cards, moderator, replacement recording and the
 * checks before the start. A person goes live. Nothing here starts a broadcast, and there is no state "live".
 */
import { useCallback, useId, useState } from "react";
import type { Broadcast, BroadcastIn, BroadcastsView as View } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { broadcastsApi } from "../../lib/passport-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ReasonDialog, RoleNote, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { EmptyState } from "../ui/primitives";

type Parts = Omit<BroadcastIn, "brand_id">;
type Act = (fn: () => Promise<View>, done: string, after?: () => void) => void;
type Part = { title: string; minutes: string; speaker: string; card: string; source: string };

const EMPTY: Part = { title: "", minutes: "5", speaker: "", card: "", source: "" };
const two = (n: number) => String(n).padStart(2, "0");
const local = (iso: string) => {
  const d = new Date(iso);
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}T${two(d.getHours())}:${two(d.getMinutes())}`;
};
const when = (iso: string) => new Date(iso).toLocaleString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZoneName: "short" });
const clock = (minute: number) => `${Math.floor(minute / 60)}:${two(minute % 60)}`;

export function Broadcasts({ mode, brandId, tenant }: { mode: ApiMode; brandId: string; tenant: string | null }) {
  const load = useCallback(() => broadcastsApi.view(brandId, tenant), [brandId, tenant]);
  const s = useSandbox<View>(mode, load);
  const a = useAction();
  const [open, setOpen] = useState(false);
  const act: Act = (fn, done, after) =>
    void a
      .run(async () => {
        await fn();
        s.refresh();
        return done;
      })
      .then((ok) => {
        if (ok) after?.();
      });
  return (
    <section className="stack" aria-labelledby="broadcasts-title" data-testid="broadcasts">
      <div className="card-head" style={{ padding: 0 }}>
        <h2 id="broadcasts-title">Live broadcasts</h2>
        {s.state.data?.can_change ? (
          <button type="button" className="btn" aria-expanded={open} onClick={() => setOpen(!open)} data-testid="broadcast-new">Prepare a broadcast</button>
        ) : null}
      </div>
      <p className="small muted" style={{ margin: 0 }}>Prepare it here. A person starts it in YouTube. This page cannot start a broadcast and does not see whether one runs.</p>
      {s.state.data && !s.state.data.can_change ? <RoleNote reason={s.state.data.why_not ?? null} testId="broadcasts-why-not" /> : null}
      <ActionStatus a={a} testId="broadcast-action" />
      <SectionGate state={s.state} retry={s.retry} what="Live broadcasts" testId="broadcast-state">
        {(d) => (
          <>
            {open && d.can_change ? (
              <div className="card">
                <div className="card-body">
                  <PlanForm d={d} busy={a.busy} onCancel={() => setOpen(false)} onSave={(b) => act(() => broadcastsApi.make({ brand_id: d.brand_id, ...b }), "Saved. Do the checks next.", () => setOpen(false))} />
                </div>
              </div>
            ) : null}
            {d.plans.length ? (
              d.plans.map((v) => <Plan key={`${v.plan_id}:${v.revision}`} v={v} d={d} busy={a.busy} error={a.error} reset={a.reset} act={act} />)
            ) : (
              <EmptyState icon="calendar" title="No broadcast is prepared" testId="broadcast-empty">
                Write down who says what, who reads the messages and what is shown when the broadcast fails.
              </EmptyState>
            )}
          </>
        )}
      </SectionGate>
    </section>
  );
}

function Plan({ v, d, busy, error, reset, act }: { v: Broadcast; d: View; busy: boolean; error: unknown; reset: () => void; act: Act }) {
  const [mode, setMode] = useState<"" | "edit" | "prepared" | "back" | "withdraw">("");
  const [looking, setLooking] = useState<string | null>(null);
  const at = { brand_id: d.brand_id, revision: v.revision };
  const gone = v.state === "withdrawn";
  const left = v.checks.filter((c) => !c.done).length;
  const status = gone ? "Withdrawn" : v.state === "prepared" ? (v.holds ? "Prepared" : "Prepared, but something is missing now") : v.last_step === "back" ? "Given back" : "In preparation";
  const start = (m: typeof mode) => {
    reset();
    setMode(m);
  };
  const close = () => setMode("");
  return (
    <article className="card" data-testid="broadcast" data-status={status} data-revision={v.revision}>
      <div className="card-head">
        <h3 style={{ margin: 0, overflowWrap: "anywhere" }}>{v.title}</h3>
        <span className={`badge ${v.holds ? "badge-ok" : gone ? "badge-neutral" : "badge-warn"}`}>{status}</span>
      </div>
      <div className="card-body stack">
        {mode === "edit" ? (
          <PlanForm d={d} have={v} busy={busy} onCancel={close} onSave={(b) => act(() => broadcastsApi.change(v.plan_id, { ...at, ...b }), "Saved. The checks of what changed are open again.", close)} />
        ) : (
          <>
            <p className="small" style={{ margin: 0, overflowWrap: "anywhere" }}>
              {when(v.starts_at)} · {v.minutes} minutes · {v.language === "hi" ? "Hindi" : "English"} · {v.place}
            </p>
            {v.note ? <p className="small" style={{ margin: 0, overflowWrap: "anywhere" }} data-testid="broadcast-note">{status}: {v.note}</p> : null}
            {v.problems.length ? (
              <div className="small" data-testid="broadcast-problems">
                <strong>Still missing</strong>
                <ul style={{ margin: "0.25rem 0 0" }}>{v.problems.map((x) => <li key={x}>{x}</li>)}</ul>
              </div>
            ) : null}
            <details>
              <summary className="small">Order of the talk and cue cards: {v.segments.length} part(s)</summary>
              {v.notice ? <p className="small" lang={v.language} style={{ margin: "0.5rem 0 0" }}><strong>Said at the beginning:</strong> {v.notice}</p> : null}
              <ol className="small stack" style={{ margin: "0.5rem 0 0", paddingLeft: "1.2rem", gap: "0.6rem" }} data-testid="broadcast-order">
                {v.segments.map((x, i) => (
                  <li key={i} style={{ overflowWrap: "anywhere" }}>
                    <strong>{x.title}</strong> <span className="muted">from {clock(x.from_minute)}, {x.minutes} min, {x.speaker}</span>
                    <p lang={v.language} style={{ whiteSpace: "pre-wrap", margin: "0.2rem 0 0" }}>{x.card}</p>
                    {x.source ? <span className="muted">Source: {x.source}</span> : null}
                  </li>
                ))}
              </ol>
            </details>
            <details>
              <summary className="small">Moderator and replacement</summary>
              <div className="small stack" style={{ marginTop: "0.5rem", gap: "0.35rem", overflowWrap: "anywhere" }}>
                <span><strong>{v.moderator}</strong> reads the messages.</span>
                <span style={{ whiteSpace: "pre-wrap" }}>{v.rules}</span>
                <span>When the broadcast fails: {v.replacement ? <a href={`/content/${encodeURIComponent(v.replacement.content_id)}`}>{v.replacement.title}</a> : "no recording chosen"}</span>
                <span className="muted">Purpose, not published: {v.purpose}</span>
              </div>
            </details>
            <div>
              <h4 className="small" style={{ margin: 0 }}>Before the start: {left ? `${left} of ${v.checks.length} open` : "all done"}</h4>
              <ul className="stack small" style={{ listStyle: "none", padding: 0, margin: "0.5rem 0 0", gap: "0.6rem" }}>
                {v.checks.map((c) => (
                  <li key={c.key} data-testid="broadcast-check" data-key={c.key} data-done={c.done}>
                    <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start", gap: "0.5rem" }}>
                      <span style={{ flex: "1 1 14rem", overflowWrap: "anywhere" }}>
                        <span className={`badge ${c.done ? "badge-ok" : "badge-warn"}`}>{c.done ? "Done" : "Open"}</span> {c.label}
                        {c.done && c.at ? <span className="muted" style={{ display: "block" }}>{c.note} ({c.by}, {when(c.at)})</span> : null}
                      </span>
                      {d.can_check && !gone && looking !== c.key ? (
                        <button type="button" className="btn btn-sm" disabled={busy} aria-label={`${c.done ? "Look again" : "Done"}: ${c.label}`} onClick={() => (c.done ? act(() => broadcastsApi.check(v.plan_id, { ...at, key: c.key, done: false, note: null }), "The check is open again.") : setLooking(c.key))}>
                          {c.done ? "Look again" : "Done"}
                        </button>
                      ) : null}
                    </div>
                    {looking === c.key ? <Seen busy={busy} onCancel={() => setLooking(null)} onSave={(note) => act(() => broadcastsApi.check(v.plan_id, { ...at, key: c.key, done: true, note }), "Noted.", () => setLooking(null))} /> : null}
                  </li>
                ))}
              </ul>
            </div>
            {!gone && (d.can_change || d.can_check) ? (
              <div>
                <span className="btn-row">
                  {d.can_change ? <button type="button" className="btn btn-sm" onClick={() => start("edit")} data-testid="broadcast-edit">Edit</button> : null}
                  {v.state === "draft" ? (
                    <button type="button" className="btn btn-sm btn-success" disabled={busy || !!v.why_not_prepared} onClick={() => start("prepared")} data-testid="broadcast-prepared">It is prepared</button>
                  ) : null}
                  {v.last_step !== "back" && v.can_decide ? <button type="button" className="btn btn-sm" onClick={() => start("back")} data-testid="broadcast-back">Give it back</button> : null}
                  {d.can_change ? <button type="button" className="btn btn-sm" onClick={() => start("withdraw")} data-testid="broadcast-withdraw">Withdraw</button> : null}
                </span>
                {v.why_not_prepared ? <p className="small muted" style={{ margin: "0.4rem 0 0" }} data-testid="broadcast-why-not">{v.why_not_prepared}</p> : null}
              </div>
            ) : null}
          </>
        )}
        {mode === "prepared" || mode === "back" || mode === "withdraw" ? (
          <ReasonDialog
            title={mode === "prepared" ? `Prepared: ${v.title}` : mode === "back" ? `Give back: ${v.title}` : `Withdraw: ${v.title}`}
            confirmLabel={mode === "prepared" ? "It is prepared" : mode === "back" ? "Give it back" : "Withdraw"}
            tone={mode === "prepared" ? "success" : "danger"}
            busy={busy}
            minLength={5}
            reasonLabel={mode === "prepared" ? "What you looked at" : "Reason"}
            onCancel={close}
            testId="broadcast-dialog"
            onConfirm={(note) =>
              mode === "withdraw"
                ? act(() => broadcastsApi.withdraw(v.plan_id, d.brand_id, v.revision, note), "Withdrawn.", close)
                : act(() => broadcastsApi.decide(v.plan_id, { ...at, sha256: v.sha256, prepared: mode === "prepared", note }), mode === "prepared" ? "Recorded as prepared. A person starts the broadcast in YouTube." : "Given back.", close)
            }
          >
            {mode === "prepared" ? <p className="small">You say that revision {v.revision} is prepared. This starts nothing. Any change of the content asks for a new look.</p> : null}
            {error ? <ActionStatus a={{ done: null, error }} testId="broadcast-dialog" /> : null}
          </ReasonDialog>
        ) : null}
      </div>
    </article>
  );
}

function Seen({ busy, onSave, onCancel }: { busy: boolean; onSave: (note: string) => void; onCancel: () => void }) {
  const id = useId();
  const [note, setNote] = useState("");
  return (
    <form
      className="stack"
      style={{ marginTop: "0.4rem", gap: "0.4rem" }}
      onSubmit={(e) => {
        e.preventDefault();
        if (note.trim().length >= 5) onSave(note.trim());
      }}
    >
      <div className="field">
        <label htmlFor={id}>What did you look at, and what did you see?</label>
        <input id={id} className="input" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} data-testid="broadcast-seen" />
      </div>
      <span className="btn-row">
        <button type="submit" className="btn btn-sm btn-primary" disabled={busy || note.trim().length < 5} data-testid="broadcast-seen-save">Save</button>
        <button type="button" className="btn btn-sm" disabled={busy} onClick={onCancel}>Cancel</button>
      </span>
    </form>
  );
}

function PlanForm({ d, have, busy, onSave, onCancel }: { d: View; have?: Broadcast; busy: boolean; onSave: (b: Parts) => void; onCancel: () => void }) {
  const id = useId();
  const [b, setB] = useState({
    title: have?.title ?? "", purpose: have?.purpose ?? "", starts: have ? local(have.starts_at) : "", place: have?.place ?? "", language: have?.language ?? "en",
    moderator: have?.moderator ?? "", rules: have?.rules ?? "", notice: have?.notice ?? "", replacement: have?.replacement?.content_id ?? "",
  });
  const [parts, setParts] = useState<Part[]>(() => have?.segments.map((x) => ({ title: x.title, minutes: String(x.minutes), speaker: x.speaker, card: x.card, source: x.source ?? "" })) ?? [EMPTY]);
  const put = (k: keyof typeof b) => (e: { target: { value: string } }) => setB({ ...b, [k]: e.target.value });
  const part = (i: number, k: keyof Part, v: string) => setParts(parts.map((x, j) => (j === i ? { ...x, [k]: v } : x)));
  const up = (i: number) => setParts(parts.map((x, j) => (j === i - 1 ? parts[i] : j === i ? parts[i - 1] : x)));
  const usable = d.recordings.filter((x) => !x.blocked);
  const lost = b.replacement && !d.recordings.some((x) => x.content_id === b.replacement);
  const minutes = parts.reduce((n, x) => n + (Number(x.minutes) || 0), 0);
  const missing =
    b.title.trim().length < 3 ? "Give the broadcast a title." : b.purpose.trim().length < 5 ? "Say what it is for." : !b.starts ? "Set the day and time." : b.place.trim().length < 2 ? "Say where it takes place."
      : parts.some((x) => x.title.trim().length < 2 || x.speaker.trim().length < 2 || !x.card.trim() || !(Number(x.minutes) >= 1)) ? "Every part needs a title, a speaker, its minutes and a cue card."
        : b.moderator.trim().length < 2 ? "Say who reads the messages." : b.rules.trim().length < 10 ? "Write what the moderator does with messages." : null;
  return (
    <form
      className="stack"
      data-testid="broadcast-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (missing) return;
        onSave({
          title: b.title.trim(), purpose: b.purpose.trim(), place: b.place.trim(), moderator: b.moderator.trim(), rules: b.rules.trim(), notice: b.notice.trim() || null, replacement: lost ? null : b.replacement || null,
          language: b.language as Parts["language"], starts_at: have && b.starts === local(have.starts_at) ? have.starts_at : new Date(b.starts).toISOString(),
          segments: parts.map((x) => ({ title: x.title.trim(), minutes: Number(x.minutes), speaker: x.speaker.trim(), card: x.card.trim(), source: x.source.trim() || null })),
        });
      }}
    >
      <div className="field">
        <label htmlFor={`${id}-t`}>Title</label>
        <input id={`${id}-t`} className="input" maxLength={120} value={b.title} onChange={put("title")} data-testid="broadcast-title" />
      </div>
      <div className="field">
        <label htmlFor={`${id}-p`}>What is it for? (not published)</label>
        <input id={`${id}-p`} className="input" maxLength={500} value={b.purpose} onChange={put("purpose")} data-testid="broadcast-purpose" />
      </div>
      <div className="toolbar">
        <div className="field" style={{ minWidth: "min(15rem, 100%)" }}>
          <label htmlFor={`${id}-s`}>Start, in your time zone</label>
          <input id={`${id}-s`} className="input" type="datetime-local" value={b.starts} onChange={put("starts")} data-testid="broadcast-start" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-w`}>Place</label>
          <input id={`${id}-w`} className="input" maxLength={200} value={b.place} onChange={put("place")} data-testid="broadcast-place" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-l`}>Language</label>
          <select id={`${id}-l`} className="select" value={b.language} onChange={put("language")}>
            <option value="en">English</option>
            <option value="hi">Hindi</option>
          </select>
        </div>
      </div>
      <div className="field">
        <label htmlFor={`${id}-n`}>Notice said at the beginning (needed for regulated subjects)</label>
        <textarea id={`${id}-n`} className="textarea" rows={2} maxLength={500} value={b.notice} onChange={put("notice")} data-testid="broadcast-notice" />
      </div>
      <fieldset className="stack" style={{ border: 0, margin: 0, padding: 0, minWidth: 0 }}>
        <legend className="small">Order of the talk, {minutes} minutes</legend>
        {parts.map((x, i) => (
          <div key={i} className="stack" role="group" aria-label={`Part ${i + 1}`} style={{ gap: "0.5rem", borderTop: i ? "1px solid var(--border)" : undefined, paddingTop: i ? "0.6rem" : undefined }} data-testid="broadcast-part">
            <div className="toolbar">
              <div className="field">
                <label htmlFor={`${id}-${i}-t`}>Part {i + 1}</label>
                <input id={`${id}-${i}-t`} className="input" maxLength={120} value={x.title} onChange={(e) => part(i, "title", e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor={`${id}-${i}-w`}>Speaker</label>
                <input id={`${id}-${i}-w`} className="input" maxLength={120} value={x.speaker} onChange={(e) => part(i, "speaker", e.target.value)} />
              </div>
              <div className="field">
                <label htmlFor={`${id}-${i}-m`}>Minutes</label>
                <input id={`${id}-${i}-m`} className="input" type="number" min={1} max={240} value={x.minutes} onChange={(e) => part(i, "minutes", e.target.value)} />
              </div>
            </div>
            <div className="field">
              <label htmlFor={`${id}-${i}-c`}>Cue card</label>
              <textarea id={`${id}-${i}-c`} className="textarea" rows={3} maxLength={800} value={x.card} onChange={(e) => part(i, "card", e.target.value)} />
            </div>
            <div className="field">
              <label htmlFor={`${id}-${i}-s`}>Source of its figures</label>
              <input id={`${id}-${i}-s`} className="input" maxLength={300} value={x.source} onChange={(e) => part(i, "source", e.target.value)} />
            </div>
            {parts.length > 1 ? (
              <span className="btn-row">
                {i ? <button type="button" className="btn btn-sm" onClick={() => up(i)} aria-label={`Move up: part ${i + 1}`}>Move up</button> : null}
                <button type="button" className="btn btn-sm" onClick={() => setParts(parts.filter((_, j) => j !== i))} aria-label={`Remove part ${i + 1}`}>Remove</button>
              </span>
            ) : null}
          </div>
        ))}
        {parts.length < 20 ? <span><button type="button" className="btn btn-sm" onClick={() => setParts([...parts, EMPTY])} data-testid="broadcast-add-part">Add a part</button></span> : null}
      </fieldset>
      <div className="field">
        <label htmlFor={`${id}-m`}>Who reads the messages</label>
        <input id={`${id}-m`} className="input" maxLength={120} value={b.moderator} onChange={put("moderator")} data-testid="broadcast-moderator" />
      </div>
      <div className="field">
        <label htmlFor={`${id}-r`}>What is answered, removed and passed on</label>
        <textarea id={`${id}-r`} className="textarea" rows={3} maxLength={1000} value={b.rules} onChange={put("rules")} data-testid="broadcast-rules" />
      </div>
      <div className="field">
        <label htmlFor={`${id}-v`}>Recording to show when the broadcast fails</label>
        <select id={`${id}-v`} className="select" value={lost ? "" : b.replacement} onChange={put("replacement")} data-testid="broadcast-replacement">
          <option value="">Not chosen yet</option>
          {d.recordings.map((x) => <option key={x.content_id} value={x.content_id} disabled={!!x.blocked}>{x.title}{x.blocked ? ` (${x.blocked})` : ""}</option>)}
        </select>
        <span className="field-hint">{lost ? "The video chosen before is no longer approved. Choose another one." : usable.length ? "Only approved videos of this brand." : "No approved video of this brand can be used yet. You can save without one."}</span>
      </div>
      <div>
        <span className="btn-row">
          <button type="submit" className="btn btn-primary" disabled={busy || !!missing} data-testid="broadcast-save">{have ? "Save the change" : "Save"}</button>
          <button type="button" className="btn" disabled={busy} onClick={onCancel}>Cancel</button>
        </span>
        {missing ? <p className="small muted" style={{ margin: "0.4rem 0 0" }}>{missing}</p> : null}
      </div>
    </form>
  );
}
