"use client";

/**
 * Incidents (Mission 45): what went wrong, what is concerned, the cause, what was done, the check by a second person, and the
 * work going on again. Each of these is its own step with its own entry: seen is not repaired, repaired is not checked,
 * closed starts nothing.
 */
import Link from "next/link";
import { useCallback, useId, useState, type ReactNode } from "react";
import type { GuardianIncident, GuardianIncidentDetail, GuardianIncidentList, IncidentIn, IncidentRepairIn } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { platformApi } from "../../lib/multiclient-client";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { localText, placeQuery, workApi } from "../../lib/work-client";
import { ActionError, ActionStatus, ReasonDialog, clientLabel, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { useShellStatus } from "../shell/ShellStatus";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyState, Notice } from "../ui/primitives";
import { AssignPerson } from "./AssignPerson";
import { GuardianFrame } from "./GuardianFrame";
import { WorkTimeline, entryText } from "./WorkTimeline";

const STATE = { open: ["badge-bad", "Open"], repaired: ["badge-warn", "Repaired, not checked"], closed: ["badge-ok", "Checked and closed"] } as const;
const CAUSE: Record<IncidentRepairIn["cause"], string> = { provider: "A provider", connection: "A connection or a right", content: "The content", software: "Our software", server: "The server", person: "A mistake of a person", other: "Something else" };
const PLATFORMS = ["youtube", "whatsapp", "facebook", "instagram", "linkedin", "x", "telegram"];
const scopeText = (i: Pick<GuardianIncident, "scope_level" | "scope_key" | "scope_name">): string =>
  i.scope_level === "global" ? "All clients" : `${{ tenant: "Client", brand: "Brand", platform: "Platform", provider: "Provider" }[i.scope_level] ?? i.scope_level} ${i.scope_name ?? i.scope_key}`;
export const incidentHref = (i: Pick<GuardianIncident, "incident_id" | "tenant_id">): string => `/platform/guardian/incidents/${encodeURIComponent(i.incident_id)}?client=${encodeURIComponent(i.tenant_id)}`;

export function IncidentsView({ mode, alert, client }: { mode: ApiMode; alert: string | null; client: string | null }) {
  const [state, setState] = useState<"unfinished" | "closed">("unfinished");
  const load = useCallback(() => workApi.incidents(state, null), [state]);
  const list = useSandbox<GuardianIncidentList>(mode, load);
  const a = useAction();
  const [open, setOpen] = useState(alert !== null);
  usePoll(list.poll, 30_000, !!list.state.data && !open);
  return (
    <GuardianFrame
      mode={mode}
      section="incidents"
      title="Incidents"
      subtitle="Something that went wrong and needs a person until it is repaired and checked by a second one."
      actions={<button type="button" className="btn btn-primary" onClick={() => (a.reset(), setOpen(true))} disabled={mode === "offline-demo"} data-testid="incident-open">Open an incident…</button>}
    >
      <div className="stack">
        {open ? null : <ActionStatus a={a} testId="incident" />}
        <section className="card" aria-label="Incidents" data-testid="incidents">
          <div className="toolbar">
            <div className="tabs" role="tablist" aria-label="State of the incidents">
              {(["unfinished", "closed"] as const).map((k) => (
                <button key={k} type="button" role="tab" className="tab" aria-selected={state === k} onClick={() => setState(k)}>{k === "closed" ? "Closed" : "Not finished"}</button>
              ))}
            </div>
          </div>
          <SectionGate state={list.state} retry={list.retry} what="The incidents" testId="incidents-state">
            {(d) =>
              d.items.length === 0 ? (
                <EmptyState icon="check" title={state === "closed" ? "No closed incident" : "No open incident"} testId="incidents-empty">{state === "closed" ? null : "An alert can be turned into an incident when it needs a person."}</EmptyState>
              ) : (
                <ul className="list">
                  {d.items.map((i) => (
                    <li key={i.incident_id} className="list-row" data-testid="incident-row" data-state={i.state} style={{ flexWrap: "wrap" }}>
                      <span className={`badge ${STATE[i.state][0]}`}>{STATE[i.state][1]}</span>
                      <span className="grow" style={{ minWidth: 220 }}>
                        <Link className="list-title" href={incidentHref(i)} style={{ whiteSpace: "normal" }}>{i.title}</Link>
                        <span className="list-sub" style={{ whiteSpace: "normal", display: "block" }}>{scopeText(i)} · since {localText(i.opened_at)} · opened by {i.opened_by}{i.severity === "critical" ? " · critical" : ""}</span>
                      </span>
                      {i.work_stopped ? <span className="badge badge-bad">Work is stopped</span> : null}
                    </li>
                  ))}
                </ul>
              )
            }
          </SectionGate>
        </section>
        <WorkTimeline mode={mode} tenant={null} admin />
      </div>
      {open ? (
        <OpenDialog mode={mode} alert={alert} client={client} busy={a.busy} error={a.error} onCancel={() => setOpen(false)} onOpen={(b) => void a.run(async () => { const i = await workApi.openIncident(b); setOpen(false); list.refresh(); return `Opened: ${i.title}. No work is stopped by it yet.`; })} />
      ) : null}
    </GuardianFrame>
  );
}

function OpenDialog({ mode, alert, client, busy, error, onOpen, onCancel }: { mode: ApiMode; alert: string | null; client: string | null; busy: boolean; error: unknown; onOpen: (b: IncidentIn) => void; onCancel: () => void }) {
  const ids = { title: useId(), what: useId(), severity: useId(), level: useId(), key: useId(), client: useId() };
  const [title, setTitle] = useState("");
  const [what, setWhat] = useState("");
  const [severity, setSeverity] = useState<IncidentIn["severity"]>("warning");
  const [level, setLevel] = useState<IncidentIn["scope_level"]>(client ? "tenant" : "global");
  const [tenant, setTenant] = useState(client ?? "");
  const [scope, setScope] = useState("");
  const loadClients = useCallback(() => platformApi.clients({ limit: 100 }), []);
  const clients = useSandbox(mode, loadClients);
  const loadBrands = useCallback(() => (level === "brand" && tenant ? workApi.map({ client: tenant }) : Promise.resolve(null)), [level, tenant]);
  const brands = useSandbox(mode, loadBrands);
  const ofClient = level === "tenant" || level === "brand";
  const ok = title.trim().length >= 5 && what.trim().length >= 10 && (level === "global" || (level === "tenant" ? !!tenant : level === "brand" ? !!tenant && !!scope : scope.trim() !== ""));
  return (
    <ConfirmDialog title="Open an incident" confirmLabel="Open it" busy={busy} confirmDisabled={!ok} testId="incident-open-dialog" onCancel={onCancel} onConfirm={() => ok && onOpen({ title: title.trim(), what_happened: what.trim(), severity, scope_level: level, scope_key: level === "global" || level === "tenant" ? null : scope.trim(), tenant_id: ofClient ? tenant : null, alert_id: alert })}>
      <div className="field"><label htmlFor={ids.title}>Title</label><input id={ids.title} className="input" maxLength={160} value={title} onChange={(e) => setTitle(e.target.value)} data-testid="incident-title" /></div>
      <div className="field"><label htmlFor={ids.what}>What happened, and how it was seen</label><textarea id={ids.what} className="textarea" maxLength={2000} value={what} onChange={(e) => setWhat(e.target.value)} data-testid="incident-what" /></div>
      <div className="field"><label htmlFor={ids.severity}>How serious</label>
        <select id={ids.severity} className="select" value={severity} onChange={(e) => setSeverity(e.target.value as IncidentIn["severity"])}><option value="warning">It can wait for some hours</option><option value="critical">It cannot wait</option></select>
      </div>
      <div className="field"><label htmlFor={ids.level}>What is concerned</label>
        <select id={ids.level} className="select" value={level} onChange={(e) => (setLevel(e.target.value as IncidentIn["scope_level"]), setScope(""))} data-testid="incident-level">
          <option value="global">All clients</option><option value="tenant">One client</option><option value="brand">One brand</option><option value="platform">One platform</option><option value="provider">One provider</option>
        </select>
      </div>
      {ofClient ? (
        <div className="field"><label htmlFor={ids.client}>Client</label>
          <select id={ids.client} className="select" value={tenant} onChange={(e) => (setTenant(e.target.value), setScope(""))} data-testid="incident-client"><option value="">Choose a client</option>{(clients.state.data?.items ?? []).map((c) => <option key={c.tenant_id} value={c.tenant_id}>{clientLabel(c)}</option>)}</select>
        </div>
      ) : null}
      {level === "brand" || level === "platform" ? (
        <div className="field"><label htmlFor={ids.key}>{level === "brand" ? "Brand" : "Platform"}</label>
          <select id={ids.key} className="select" value={scope} onChange={(e) => setScope(e.target.value)}><option value="">Choose</option>
            {level === "platform" ? PLATFORMS.map((x) => <option key={x} value={x}>{x}</option>) : (brands.state.data?.children ?? []).filter((b) => b.id !== "-").map((b) => <option key={b.id} value={b.id}>{b.label}</option>)}
          </select>
        </div>
      ) : null}
      {level === "provider" ? <div className="field"><label htmlFor={ids.key}>Provider</label><input id={ids.key} className="input" maxLength={64} value={scope} onChange={(e) => setScope(e.target.value)} /></div> : null}
      <p className="small muted">Opening an incident stops nothing. That is the next step on its page, with its own reason.</p>
      {error ? <ActionError error={error} /> : null}
    </ConfirmDialog>
  );
}

type Ask = "freeze" | "release" | "notes" | "repair" | "refuse-repair" | "close";
const DIALOG: Record<Exclude<Ask, "repair">, { title: string; button: string; label: string; text: string; tone?: "danger" | "success"; done: string }> = {
  freeze: { title: "Stop the work that is concerned?", button: "Stop it now", label: "Why (recorded)", text: "Nothing new starts for what this incident concerns. Runs in progress wait after their step. Other work goes on.", tone: "danger", done: "The work is stopped until a person lets it go on." },
  release: { title: "Let the work go on?", button: "Let it go on", label: "Why it is safe now (recorded)", text: "Work that waited goes on from where it was. Missing approvals are still missing.", done: "The work may go on." },
  notes: { title: "Add a note", button: "Add it", label: "What was found or done", text: "A note is added to the history and cannot be changed later.", done: "Added." },
  "refuse-repair": { title: "The repair did not hold?", button: "Open it again", label: "What you saw (recorded)", text: "The incident is open again and needs another repair.", tone: "danger", done: "The incident is open again." },
  close: { title: "You checked the repair and it holds?", button: "Close the incident", label: "What you checked and saw (recorded)", text: "This closes the incident with your name.", tone: "success", done: "Closed." },
};

export function IncidentView({ mode, id, tenant }: { mode: ApiMode; id: string; tenant: string | null }) {
  const load = useCallback(() => workApi.incident(id, tenant), [id, tenant]);
  const inc = useSandbox<GuardianIncidentDetail>(mode, load);
  usePoll(inc.poll, 30_000, !!inc.state.data);
  return (
    <GuardianFrame mode={mode} section="incidents" title={inc.state.data?.title ?? "Incident"} subtitle={inc.state.data ? `${scopeText(inc.state.data)} · since ${localText(inc.state.data.opened_at)}` : "What went wrong and what is done about it."} actions={<Link className="btn" href="/platform/guardian/incidents">All incidents</Link>}>
      <SectionGate state={inc.state} retry={inc.retry} what="The incident" testId="incident-state" rows={3}>
        {(d) => <Detail i={d} old={inc.lost !== null} onChange={inc.refresh} />}
      </SectionGate>
    </GuardianFrame>
  );
}

function Part({ n, title, done, children }: { n: number; title: string; done: boolean | null; children: ReactNode }) {
  return (
    <li className="card card-pad stack" data-testid={`incident-part-${n}`} data-done={done === null ? "unknown" : done} style={{ gap: "0.45rem" }}>
      <span className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}><h2 style={{ margin: 0 }}>{n}. {title}</h2><span className={`badge ${done ? "badge-ok" : done === null ? "badge-warn" : "badge-neutral"}`}>{done ? "Recorded" : done === null ? "Not known" : "Still missing"}</span></span>
      {children}
    </li>
  );
}

function Detail({ i, old, onChange }: { i: GuardianIncidentDetail; old: boolean; onChange: () => void }) {
  const me = useShellStatus().portal.data?.actor_id ?? null;
  const a = useAction();
  const [ask, setAsk] = useState<Ask | null>(null);
  const start = (k: Ask) => (a.reset(), setAsk(k));
  const mineToo = me !== null && (me === i.opened_by || me === i.repaired_by);
  const second = "Another person has to do this: not the one who opened the incident or repaired it.";
  const send = (k: Exclude<Ask, "repair">, reason: string) => void a.run(async () => { await workApi.incidentStep(i, k, reason); setAsk(null); onChange(); return DIALOG[k].done; });
  const where = i.scope_level === "tenant" ? placeQuery({ client: i.scope_key }) : i.scope_level === "brand" ? placeQuery({ client: i.tenant_id, brand: i.scope_key }) : i.scope_level === "platform" ? placeQuery({ platform: i.scope_key }) : "";
  return (
    <div className="stack" data-testid="incident" data-state={i.state} data-stopped={i.work_stopped}>
      {old ? <Notice tone="warn">No connection. This is an old view; read it again before you act.</Notice> : null}
      <span className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
        <span className={`badge ${STATE[i.state][0]}`} data-testid="incident-badge">{STATE[i.state][1]}</span>
        {i.severity === "critical" ? <span className="badge badge-bad">Critical</span> : null}
        <span className={`badge ${i.work_stopped ? "badge-bad" : "badge-neutral"}`} data-testid="incident-work">{i.work_stopped ? "Work is stopped" : "No work is stopped by this"}</span>
      </span>
      {ask ? null : <ActionStatus a={a} testId="incident" />}
      <div className="grid grid-main">
        <ol className="stack" style={{ listStyle: "none", margin: 0, padding: 0 }}>
          <Part n={1} title="What happened" done>
            <p style={{ margin: 0 }}>{i.what_happened}</p>
            <p className="small muted" style={{ margin: 0 }}>Opened by {i.opened_by} on {localText(i.opened_at)}{i.alert_id ? ", from an alert" : ""}.</p>
          </Part>
          <Part n={2} title="What is concerned" done>
            <p style={{ margin: 0 }}>{scopeText(i)}. <Link href={`/platform${where}`}>See the work there</Link></p>
            {i.state !== "closed" && !i.work_stopped ? <button type="button" className="btn btn-sm btn-danger" onClick={() => start("freeze")} disabled={a.busy} data-testid="incident-freeze">Stop this work…</button> : null}
          </Part>
          <Part n={3} title="The cause, and what was done about it" done={i.repair !== null}>
            {i.repair ? (
              <>
                {i.cause ? <p style={{ margin: 0 }} data-testid="incident-cause"><strong>Cause:</strong> {CAUSE[i.cause as IncidentRepairIn["cause"]] ?? i.cause}</p> : null}
                <p style={{ margin: 0 }}>{i.repair}</p>
                <p className="small" style={{ margin: 0 }}><strong>How one sees that it works:</strong> {i.repair_proof}</p>
                <p className="small muted" style={{ margin: 0 }}>Reported by {i.repaired_by} on {localText(i.repaired_at)}.</p>
              </>
            ) : (
              <>
                <p className="small muted" style={{ margin: 0 }}>Nobody has reported a repair. A single piece can also be taken over by a person on its own page.</p>
                <button type="button" className="btn btn-sm" onClick={() => start("repair")} disabled={a.busy} data-testid="incident-repair">Report the repair…</button>
              </>
            )}
          </Part>
          <Part n={4} title="Checked by a second person" done={i.state === "closed"}>
            {i.state === "closed" ? (
              <p style={{ margin: 0 }}>{i.close_note} <span className="small muted">{i.closed_by}, {localText(i.closed_at)}</span></p>
            ) : i.state === "repaired" ? (
              <>
                <span className="btn-row">
                  <button type="button" className="btn btn-sm btn-success" disabled={a.busy || mineToo} onClick={() => start("close")} data-testid="incident-close">It holds, close the incident…</button>
                  <button type="button" className="btn btn-sm" disabled={a.busy || mineToo} onClick={() => start("refuse-repair")} data-testid="incident-refuse">It does not hold…</button>
                </span>
                {mineToo ? <span className="reason" data-testid="incident-second">{second}</span> : null}
              </>
            ) : (
              <p className="small muted" style={{ margin: 0 }}>Comes after the repair.</p>
            )}
          </Part>
          <Part n={5} title="Work goes on" done={!i.work_stopped && i.events.some((e) => e.event === "work_released") ? true : i.work_stopped ? false : i.state === "closed"}>
            {i.work_stopped ? (
              <>
                <p style={{ margin: 0 }}>The work is still stopped{i.state === "closed" ? ", although the incident is closed. Closing starts nothing" : ""}.</p>
                <button type="button" className="btn btn-sm" style={{ justifySelf: "start" }} onClick={() => start("release")} disabled={a.busy} data-testid="incident-release">Let the work go on…</button>
              </>
            ) : (
              <p className="small muted" style={{ margin: 0 }}>{i.events.some((e) => e.event === "work_stopped") ? "The work that was stopped may go on." : "This incident has not stopped any work."}</p>
            )}
          </Part>
        </ol>
        <div className="stack">
          <section className="card" aria-labelledby="inc-who"><div className="card-head"><h2 id="inc-who">Who takes care of it</h2></div><div className="card-body"><AssignPerson kind="incident" refId={i.incident_id} tenant={i.tenant_id} mayGive={i.state !== "closed"} onChange={onChange} /></div></section>
          <section className="card" aria-labelledby="inc-hist">
            <div className="card-head"><h2 id="inc-hist">History</h2>{i.state !== "closed" ? <button type="button" className="btn btn-sm" onClick={() => start("notes")} disabled={a.busy} data-testid="incident-note">Add a note…</button> : null}</div>
            <ol className="list" style={{ listStyle: "none", margin: 0, padding: 0 }} data-testid="incident-history">
              {i.events.map((e, n) => {
                const d = e.detail as Record<string, unknown>;
                const said = [d.reason, d.note, d.repair].find((x) => typeof x === "string") as string | undefined;
                return (
                  <li key={`${e.at}-${n}`} className="list-row" data-event={e.event} style={{ flexWrap: "wrap" }}>
                    <span className="grow"><span className="list-title" style={{ whiteSpace: "normal" }}>{entryText({ part: "incident", event: e.event })}</span><span className="list-sub" style={{ whiteSpace: "normal", display: "block" }}>{localText(e.at)} · {e.actor}{said ? ` · ${said}` : ""}</span></span>
                  </li>
                );
              })}
            </ol>
          </section>
        </div>
      </div>
      {ask === "repair" ? <RepairDialog busy={a.busy} error={a.error} onCancel={() => setAsk(null)} onSend={(b) => void a.run(async () => { await workApi.repairIncident(i, b); setAsk(null); onChange(); return "Reported. A second person checks it now."; })} /> : null}
      {ask && ask !== "repair" ? (
        <ReasonDialog title={DIALOG[ask].title} confirmLabel={DIALOG[ask].button} tone={DIALOG[ask].tone} reasonLabel={DIALOG[ask].label} minLength={5} busy={a.busy} testId="incident-dialog" onCancel={() => setAsk(null)} onConfirm={(r) => send(ask, r)}>
          <p>{DIALOG[ask].text}{ask === "close" && i.work_stopped ? " The work stays stopped until somebody lets it go on." : ""}{ask === "release" && i.state !== "closed" ? " The repair has not been checked by a second person yet." : ""}</p>
          {a.error ? <ActionError error={a.error} testId="incident-refused" /> : null}
        </ReasonDialog>
      ) : null}
    </div>
  );
}

function RepairDialog({ busy, error, onSend, onCancel }: { busy: boolean; error: unknown; onSend: (b: { cause: IncidentRepairIn["cause"]; repair: string; proof: string }) => void; onCancel: () => void }) {
  const ids = { cause: useId(), repair: useId(), proof: useId() };
  const [cause, setCause] = useState<IncidentRepairIn["cause"] | "">("");
  const [repair, setRepair] = useState("");
  const [proof, setProof] = useState("");
  const ok = cause !== "" && repair.trim().length >= 10 && proof.trim().length >= 5;
  return (
    <ConfirmDialog title="Report the repair" confirmLabel="Report it" busy={busy} confirmDisabled={!ok} testId="incident-repair-dialog" onCancel={onCancel} onConfirm={() => cause !== "" && ok && onSend({ cause, repair: repair.trim(), proof: proof.trim() })}>
      <div className="field"><label htmlFor={ids.cause}>Where the trouble came from</label>
        <select id={ids.cause} className="select" value={cause} onChange={(e) => setCause(e.target.value as IncidentRepairIn["cause"] | "")} data-testid="incident-repair-cause"><option value="">Choose</option>{(Object.keys(CAUSE) as IncidentRepairIn["cause"][]).map((k) => <option key={k} value={k}>{CAUSE[k]}</option>)}</select>
      </div>
      <div className="field"><label htmlFor={ids.repair}>The cause in your words, and what was repaired</label><textarea id={ids.repair} className="textarea" maxLength={2000} value={repair} onChange={(e) => setRepair(e.target.value)} data-testid="incident-repair-text" /></div>
      <div className="field"><label htmlFor={ids.proof}>How one sees that it works again</label><textarea id={ids.proof} className="textarea" style={{ minHeight: 60 }} maxLength={500} value={proof} onChange={(e) => setProof(e.target.value)} data-testid="incident-repair-proof" /></div>
      <p className="small muted">This does not close the incident. A second person checks it first.</p>
      {error ? <ActionError error={error} /> : null}
    </ConfirmDialog>
  );
}
