"use client";

/**
 * Mission 47 (PROPOSED ADR-0082): the releases of this server. A person reads what a release changes and what is proven, and confirms once; the installed
 * program does the rest and goes back by itself when something fails. Releases that start without a person exist only while the amendment is accepted.
 * The backend decides every rule; this page installs nothing.
 */
import { Fragment, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import type { ReleaseCandidateOut, ReleaseCenterOut, ReleaseCondition, ReleaseRunOut } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { CONDITION, DAYS, GROUP, STATE, isMoving, minutesOf, releasesApi, timeOf } from "../../lib/releases-client";
import { useModal } from "../../lib/use-modal";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ConnectedOnly, TimeZones, useAction, type Action } from "../m37/common";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

const short = (commit: string) => commit.slice(0, 12);
const Badge = ({ of, testId }: { of: { label: string; tone: string }; testId?: string }) => <span className={`badge badge-${of.tone}`} data-testid={testId}>{of.label}</span>;

export function ReleasesView({ mode }: { mode: ApiMode }) {
  const header = <PageHeader eyebrow="Platform" title="Releases" subtitle="New versions of Brain Nexus for this server. You confirm one release once. The server makes a backup, installs it, checks it, and goes back by itself when something fails." />;
  const res = useSandbox<ReleaseCenterOut>(mode, releasesApi.get);
  const { poll } = res;
  const moving = !!res.state.data?.runs.some(isMoving);
  useEffect(() => {
    if (mode !== "connected-sandbox") return;
    const t = window.setInterval(poll, moving ? 10_000 : 60_000);
    return () => window.clearInterval(t);
  }, [mode, moving, poll]);
  if (mode === "offline-demo") return <>{header}<ConnectedOnly what="The list of releases" /></>;
  return (
    <ResourceGate resources={[res]} header={header} loadingLabel="Loading the releases…" rows={3}>
      {() => <>{header}<Center d={res.state.data as ReleaseCenterOut} onChange={res.refresh} /></>}
    </ResourceGate>
  );
}

function Center({ d, onChange }: { d: ReleaseCenterOut; onChange: () => void }) {
  const a = useAction();
  if (!d.server) return <Notice>This page works on a server. On this computer nothing is installed by itself.</Notice>;
  const [newest, ...older] = d.releases;
  const act = (fn: () => Promise<unknown>, said: string) => void a.run(async () => (await fn(), onChange(), said));
  return (
    <div className="stack">
      {d.stopped ? (
        <div className="notice warn" data-testid="releases-stopped">
          <div className="stack">
            <span><strong>Stopped.</strong> {d.stopped.by}, {formatUtc(d.stopped.at)}: {d.stopped.reason}</span>
            <span>Nothing starts by itself until a person opens it again. You can still install a newer release with your own confirmation.</span>
          </div>
        </div>
      ) : null}
      {d.runs.filter((r) => r.state === "running" || r.state === "needs_person").map((r) => <RunCard key={r.run_id} r={r} />)}
      {d.may_stop || d.may_reopen ? (
        <span className="btn-row">
          {d.may_stop ? <button type="button" className="btn btn-danger" disabled={a.busy} onClick={() => act(releasesApi.stop, "Stopped. Nothing new begins.")} data-testid="releases-stop">Stop all releases now</button> : null}
          {d.may_reopen ? <Reopen d={d} onDone={onChange} /> : null}
        </span>
      ) : null}
      <ActionStatus a={a} testId="releases-stopping" />
      {newest ? <Newest key={newest.candidate_id} c={newest} d={d} onChange={onChange} /> : (
        <section className="card card-pad"><EmptyState icon="shield" title="There is no newer release.">The server looks for one by itself. A finished release appears here with everything that was checked.</EmptyState></section>
      )}
      <Automatic d={d} onChange={onChange} />
      <History older={older} runs={d.runs} />
    </div>
  );
}

function Steps({ items, testId }: { items: { text: string; at: string; detail: string }[]; testId?: string }) {
  return (
    <ol className="stack" style={{ margin: 0, paddingLeft: "1.2rem" }} data-testid={testId}>
      {items.map((e, n) => <li key={n}>{e.text}{e.detail ? `: ${e.detail}` : ""} <span className="small muted">{formatUtc(e.at)}</span></li>)}
    </ol>
  );
}

function RunCard({ r }: { r: ReleaseRunOut }) {
  return (
    <section className="card card-pad stack" aria-label={`Installation of ${short(r.commit)}`} data-testid="release-run" data-state={r.state}>
      <h2 className="card-title">Release {short(r.commit)} <Badge of={STATE[r.state]} /></h2>
      <p style={{ margin: 0 }}>{r.ordered ? `Ordered by ${r.allowed_by}.` : `Started by the server within the authorization of ${r.allowed_by}.`}{r.real ? "" : " This is a rehearsal: its proof was made for practice."}</p>
      <Steps items={r.events} testId="release-run-steps" />
      {r.state === "needs_person"
        ? <Notice tone="bad">The server could not go back by itself. Whoever runs the server looks at it now. After that, confirm it here.</Notice>
        : <p className="small muted" style={{ margin: 0 }}>The pages can be away for some minutes. This page follows by itself.</p>}
    </section>
  );
}

function Conditions({ items }: { items: ReleaseCondition[] }) {
  const open = items.filter((c) => c.state !== "ok");
  const fits = items.filter((c) => c.state === "ok");
  const list = (rows: ReleaseCondition[], testId: string) => (
    <ul className="stack" style={{ margin: 0, paddingLeft: "1.2rem" }} data-testid={testId}>
      {rows.map((c) => <li key={c.id} data-condition={c.id}><strong>{c.title}</strong> <Badge of={CONDITION[c.state]} /> <span className="small">{c.text}</span></li>)}
    </ul>
  );
  return (
    <>
      {open.length ? <><h3 className="card-title">What is still open</h3>{list(open, "release-open")}</> : <p style={{ margin: 0 }}>Nothing is open.</p>}
      {fits.length ? (
        <details data-testid="release-fits">
          <summary>{fits.length} {fits.length === 1 ? "point fits" : "points fit"}</summary>
          {(Object.keys(GROUP) as (keyof typeof GROUP)[]).map((g) => {
            const rows = fits.filter((c) => c.group === g);
            return rows.length ? <div key={g} className="stack" style={{ marginTop: "0.6rem" }}><strong className="small">{GROUP[g]}</strong>{list(rows, `release-fits-${g}`)}</div> : null;
          })}
        </details>
      ) : null}
    </>
  );
}

type Asked = "go" | "checked" | "refused";

function Newest({ c, d, onChange }: { c: ReleaseCandidateOut; d: ReleaseCenterOut; onChange: () => void }) {
  const a = useAction();
  const [ask, setAsk] = useState<Asked | null>(null);
  const database = c.kinds.some((k) => k.id === "database");
  const say: Record<Asked, { title: string; text: string; button: string; done: string; danger?: true }> = {
    go: { title: `Install release ${short(c.commit)}?`, text: d.order_statement, button: "Install it now", done: "Ordered in your name. The server begins within a few minutes." },
    checked: { title: "Confirm the check on the test server?", text: d.checked_statement, button: "Yes, I checked it", done: "Recorded in your name." },
    refused: { title: `Refuse release ${short(c.commit)}?`, text: "This release is never installed on this server. A newer one can still be.", button: "Refuse it", done: "Refused. This release is never installed.", danger: true },
  };
  const send = async () => {
    if (!ask) return;
    const said = ask;
    if (await a.run(async () => (await releasesApi.decide(c.candidate_id, { decision: said, accept: true, reason: null }), onChange(), say[said].done))) setAsk(null);
  };
  return (
    <section className="card card-pad stack" aria-labelledby="newest-h" data-testid="release-newest" data-state={c.state}>
      <h2 id="newest-h" className="card-title">Newest release {short(c.commit)} <Badge of={STATE[c.state]} testId="release-state" /></h2>
      <p style={{ margin: 0 }}>Made on {formatUtc(c.at)}. It replaces {short(c.from_commit)}.</p>
      <div>
        <strong>What it changes</strong>
        <ul style={{ margin: 0, paddingLeft: "1.2rem" }} data-testid="release-kinds">
          {c.kinds.map((k) => (
            <li key={k.id}>{k.title}{k.files.length ? <details><summary className="small">{k.files.length} {k.files.length === 1 ? "reason" : "reasons"}</summary><ul className="small">{k.files.map((f) => <li key={f} style={{ overflowWrap: "anywhere" }}>{f}</li>)}</ul></details> : null}</li>
          ))}
        </ul>
      </div>
      {c.conditions.length ? <Conditions items={c.conditions} /> : null}
      {c.events.length ? <details><summary>What happened with this release</summary><Steps items={c.events} testId="release-events" /></details> : null}
      <details>
        <summary>For support</summary>
        <dl className="kv"><dt>Code</dt><dd>{c.commit}</dd><dt>Release record</dt><dd>{c.package_sha256}</dd>{Object.entries(c.images).map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{v}</dd></Fragment>)}<dt>Valid until</dt><dd>{formatUtc(c.valid_until)}</dd></dl>
      </details>
      <span className="btn-row">
        {c.may_install ? <button type="button" className="btn btn-primary" onClick={() => (a.reset(), setAsk("go"))} data-testid="release-install">Install this release</button> : null}
        {c.may_check ? <button type="button" className="btn" onClick={() => (a.reset(), setAsk("checked"))} data-testid="release-check">I checked it on the test server</button> : null}
        {c.may_refuse ? <button type="button" className="btn" onClick={() => (a.reset(), setAsk("refused"))} data-testid="release-refuse">Refuse it</button> : null}
      </span>
      {ask ? (
        <Confirm title={say[ask].title} button={say[ask].button} danger={say[ask].danger} a={a} onConfirm={() => void send()} onCancel={() => setAsk(null)}>
          <p>{say[ask].text}</p>
          {ask === "go" ? <p>The server makes a backup, installs the release and watches it. It goes back by itself when something fails. The pages are away for some minutes.{database ? " This release changes the database: what people enter during the trial is set aside when the server goes back." : ""}</p> : null}
        </Confirm>
      ) : <ActionStatus a={a} testId="release-decision" />}
    </section>
  );
}

/** One confirmation: the sentence and one button. No text to copy, no code to type. */
function Confirm({ title, button, danger, a, onConfirm, onCancel, children }: { title: string; button: string; danger?: boolean; a: Action; onConfirm: () => void; onCancel: () => void; children: ReactNode }) {
  const id = useId();
  const ref = useRef<HTMLDialogElement>(null);
  useModal(ref);
  return (
    <dialog ref={ref} className="modal" aria-labelledby={id} data-testid="release-confirm" onCancel={(e) => (e.preventDefault(), a.busy ? undefined : onCancel())}>
      <div className="modal-head"><h2 id={id}>{title}</h2></div>
      <div className="modal-body stack">{children}<ActionStatus a={a} testId="release-decision" /></div>
      <div className="modal-foot">
        <button type="button" className="btn" disabled={a.busy} onClick={onCancel} data-testid="release-confirm-cancel">Cancel</button>
        <button type="button" className={`btn btn-${danger ? "danger" : "primary"}`} disabled={a.busy} onClick={onConfirm} data-testid="release-confirm-submit">{a.busy ? "Working…" : button}</button>
      </div>
    </dialog>
  );
}

function Reopen({ d, onDone }: { d: ReleaseCenterOut; onDone: () => void }) {
  const a = useAction();
  const [open, setOpen] = useState(false);
  const broken = d.runs.some((r) => r.state === "needs_person");
  const send = async () => {
    if (await a.run(async () => (await releasesApi.reopen(""), onDone(), "Opened again in your name."))) setOpen(false);
  };
  return (
    <>
      <button type="button" className="btn" onClick={() => (a.reset(), setOpen(true))} data-testid="releases-reopen">{broken ? "I looked at the server" : "Open again"}</button>
      {open ? (
        <Confirm title={broken ? "Is the server in order again?" : "Open releases again?"} button={broken ? "Yes, I looked at it" : "Open again"} a={a} onConfirm={() => void send()} onCancel={() => setOpen(false)}>
          <p>{broken ? "Confirm this only when somebody looked at the server and it runs. The installation is then closed in your name." : "You looked at why it was stopped, and releases may start again."}</p>
        </Confirm>
      ) : null}
    </>
  );
}

const MODE: Record<ReleaseCenterOut["state"], { label: string; tone: string }> = { people: { label: "A person orders each release", tone: "neutral" }, off: { label: "Off", tone: "warn" }, on: { label: "On", tone: "ok" } };

function Automatic({ d, onChange }: { d: ReleaseCenterOut; onChange: () => void }) {
  const a = useAction();
  const [open, setOpen] = useState(false);
  const p = d.policy;
  const names = (ids: string[]) => ids.map((k) => d.kinds.find((x) => x.id === k)?.title ?? k).join(", ");
  return (
    <section className="card card-pad stack" aria-labelledby="automatic-h" data-testid="releases-automatic" data-state={d.state}>
      <h2 id="automatic-h" className="card-title">Releases that start by themselves <Badge of={MODE[d.state]} testId="releases-mode" /></h2>
      {d.state === "people" ? <p style={{ margin: 0 }} data-testid="releases-people">{d.needs_people}</p> : null}
      {p ? (
        <dl className="kv" data-testid="releases-policy">
          <dt>Allowed by</dt><dd>{p.human_name}, {formatUtc(p.at)}</dd>
          <dt>Kinds of change</dt><dd>{names(p.kinds)}</dd>
          <dt>First installation on the main server</dt><dd>{p.first_production ? "included" : "not included, a person orders it"}</dd>
          <dt>Days and hours</dt><dd>{p.weekdays.map((x) => DAYS[x - 1]).join(", ")}, {p.from_minute === p.to_minute ? "the whole day" : `${timeOf(p.from_minute)} to ${timeOf(p.to_minute)}`} ({p.timezone})</dd>
          <dt>At most</dt><dd>{p.per_week} in seven days</dd>
          <dt>Trial after each one</dt><dd>{p.trial_minutes} minutes</dd>
          <dt>Ends</dt><dd>{p.expires_at ? formatUtc(p.expires_at) : "when a person ends it"}</dd>
        </dl>
      ) : null}
      {d.state !== "people" && d.why.length ? <ul style={{ margin: 0, paddingLeft: "1.2rem" }} data-testid="releases-why">{d.why.map((w) => <li key={w}>{w}</li>)}</ul> : null}
      <p className="small muted" style={{ margin: 0 }}>A person always decides: {d.always_person.join(", ").toLowerCase()}. Nobody can change that here.</p>
      <span className="btn-row">
        {d.may_grant && !open ? <button type="button" className="btn btn-primary" onClick={() => (a.reset(), setOpen(true))} data-testid="releases-allow-open">{p ? "Change the limits" : "Allow releases by themselves"}</button> : null}
        {d.may_end ? <button type="button" className="btn" disabled={a.busy} onClick={() => void a.run(async () => (await releasesApi.end(), onChange(), "Ended. A person orders each release from now on."))} data-testid="releases-end">End the authorization</button> : null}
      </span>
      {open ? <AllowForm d={d} a={a} onDone={() => (onChange(), setOpen(false))} onClose={() => setOpen(false)} /> : null}
      <ActionStatus a={a} testId="releases-allow" />
    </section>
  );
}

function AllowForm({ d, a, onDone, onClose }: { d: ReleaseCenterOut; a: Action; onDone: () => void; onClose: () => void }) {
  const id = useId();
  const p = d.policy;
  const [f, setF] = useState({
    kinds: p?.kinds ?? ["routine"], first: p?.first_production ?? false, zone: p?.timezone ?? Intl.DateTimeFormat().resolvedOptions().timeZone, days: p?.weekdays ?? [1, 2, 3, 4, 5],
    from: timeOf(p?.from_minute ?? 0), to: timeOf(p?.to_minute ?? 0), week: String(p?.per_week ?? 5), trial: String(p?.trial_minutes ?? 30), end: "", accept: false,
  });
  const set = (x: Partial<typeof f>) => setF((o) => ({ ...o, ...x }));
  const flip = <T,>(all: T[], one: T, on: boolean) => (on ? [...all, one] : all.filter((x) => x !== one));
  const within = (v: string, least: number, most: number) => /^\d{1,4}$/.test(v) && Number(v) >= least && Number(v) <= most;
  const ready = f.kinds.length > 0 && f.days.length > 0 && !!f.zone.trim() && /^\d\d:\d\d$/.test(f.from) && /^\d\d:\d\d$/.test(f.to) && within(f.week, 1, 50) && within(f.trial, 5, 240) && (f.end === "" || within(f.end, 1, 3650)) && f.accept;
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready) return;
    const ok = await a.run(async () => {
      await releasesApi.allow({ kinds: f.kinds, first_production: f.first, timezone: f.zone.trim(), weekdays: [...f.days].sort(), from_minute: minutesOf(f.from), to_minute: minutesOf(f.to), per_week: Number(f.week), trial_minutes: Number(f.trial), days: f.end === "" ? null : Number(f.end), accept: true });
      return "Recorded in your name.";
    });
    if (ok) onDone();
  };
  return (
    <form className="stack" onSubmit={(e) => void submit(e)} aria-label="Allow releases by themselves" data-testid="releases-form">
      <fieldset className="stack"><legend>Kinds of change</legend>
        {d.kinds.map((k) => (
          <label key={k.id} className="check-row"><input type="checkbox" checked={f.kinds.includes(k.id)} disabled={k.id === "routine"} onChange={(e) => set({ kinds: flip(f.kinds, k.id, e.target.checked) })} data-testid={`allow-${k.id}`} /> <span>{k.title}{k.sensitive ? " (announced four hours before)" : ""}</span></label>
        ))}
      </fieldset>
      <label className="check-row"><input type="checkbox" checked={f.first} onChange={(e) => set({ first: e.target.checked })} data-testid="allow-first" /> <span>Also the first installation on the main server (announced four hours before)</span></label>
      <fieldset><legend>Days</legend><span className="btn-row">
        {DAYS.map((n, i) => <label key={n} className="check-row"><input type="checkbox" checked={f.days.includes(i + 1)} onChange={(e) => set({ days: flip(f.days, i + 1, e.target.checked) })} /> <span>{n}</span></label>)}
      </span></fieldset>
      <div className="form-grid">
        <div className="field"><label htmlFor={`${id}-f`}>From</label><input id={`${id}-f`} className="input" type="time" required value={f.from} onChange={(e) => set({ from: e.target.value })} data-testid="allow-from" /></div>
        <div className="field"><label htmlFor={`${id}-t`}>To (the same time: the whole day)</label><input id={`${id}-t`} className="input" type="time" required value={f.to} onChange={(e) => set({ to: e.target.value })} data-testid="allow-to" /></div>
        <div className="field"><label htmlFor={`${id}-z`}>Time zone</label><input id={`${id}-z`} className="input" list={`${id}-zones`} required maxLength={64} value={f.zone} onChange={(e) => set({ zone: e.target.value })} data-testid="allow-zone" /><TimeZones id={`${id}-zones`} /></div>
        <div className="field"><label htmlFor={`${id}-w`}>At most in seven days</label><input id={`${id}-w`} className="input" type="number" min={1} max={50} required value={f.week} onChange={(e) => set({ week: e.target.value })} data-testid="allow-week" /></div>
        <div className="field"><label htmlFor={`${id}-r`}>Trial after each one (minutes)</label><input id={`${id}-r`} className="input" type="number" min={5} max={240} required value={f.trial} onChange={(e) => set({ trial: e.target.value })} data-testid="allow-trial" /></div>
        <div className="field"><label htmlFor={`${id}-e`}>Ends after (days)</label><input id={`${id}-e`} className="input" type="number" min={1} max={3650} value={f.end} placeholder="no end" onChange={(e) => set({ end: e.target.value })} data-testid="allow-days" /><span className="field-hint">Leave it empty: it counts until you end it.</span></div>
      </div>
      <label className="check-row"><input type="checkbox" checked={f.accept} onChange={(e) => set({ accept: e.target.checked })} data-testid="allow-accept" /> <span>{d.statement}</span></label>
      <span className="btn-row">
        <button type="submit" className="btn btn-primary" disabled={!ready || a.busy} data-testid="allow-submit">{a.busy ? "Recording…" : "Allow it in my name"}</button>
        <button type="button" className="btn" disabled={a.busy} onClick={onClose}>Close</button>
      </span>
    </form>
  );
}

function History({ older, runs }: { older: ReleaseCandidateOut[]; runs: ReleaseRunOut[] }) {
  const ended = runs.filter((r) => r.state !== "running" && r.state !== "needs_person");
  const never = older.filter((c) => !runs.some((r) => r.commit === c.commit));
  if (!ended.length && !never.length) return null;
  return (
    <section className="card card-pad stack" aria-labelledby="history-h" data-testid="releases-history">
      <h2 id="history-h" className="card-title">Earlier releases</h2>
      {ended.map((r) => (
        <details key={r.run_id} data-testid="release-ended" data-state={r.state}>
          <summary>{short(r.commit)} <Badge of={STATE[r.state]} /> <span className="small muted">{formatUtc(r.at)}, {r.ordered ? `ordered by ${r.allowed_by}` : `started by itself, allowed by ${r.allowed_by}`}{r.real ? "" : ", rehearsal"}</span></summary>
          <Steps items={r.events} />
        </details>
      ))}
      {never.map((c) => <p key={c.candidate_id} style={{ margin: 0 }} data-testid="release-older">{short(c.commit)} <Badge of={STATE[c.state]} /> <span className="small muted">{formatUtc(c.at)}</span></p>)}
    </section>
  );
}
