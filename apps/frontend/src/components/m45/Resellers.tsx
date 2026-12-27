"use client";

/**
 * /platform/clients, for an administrator of the platform (Mission 45, CA44-V4C24): who a reseller is, what the people of its clients see, and
 * which client belongs to it. Nothing is filled in. The sender is only recorded; nothing is sent from it.
 */
import { useCallback, useId, useState } from "react";
import type { Reseller, ResellerBoard, ResellerClient, ResellerLogos, ResellerLookIn } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { localText, workApi } from "../../lib/work-client";
import { ActionError, ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { useShellStatus } from "../shell/ShellStatus";
import { EmptyState, Notice } from "../ui/primitives";

const STATE: Record<ResellerClient["state"], [string, string]> = {
  in_force: ["badge-ok", "In force"],
  planned: ["badge-info", "Starts later"],
  over: ["badge-neutral", "Over"],
  ended: ["badge-neutral", "Ended"],
};
const HEX = /^#[0-9a-f]{6}$/i;
type Open = { what: "new" } | { what: "look" | "client"; r: Reseller } | { what: "end"; r: Reseller; c: ResellerClient };
type Send = (fn: () => Promise<ResellerBoard>, done: string) => void;

export function Resellers({ mode }: { mode: ApiMode }) {
  const admin = useShellStatus().portal.data?.platform_role === "platform_admin";
  return mode === "connected-sandbox" && admin ? <Board mode={mode} /> : null;
}

function Board({ mode }: { mode: ApiMode }) {
  const board = useSandbox<ResellerBoard>(mode, workApi.resellers);
  usePoll(board.poll, 60_000, !!board.state.data);
  const a = useAction();
  const [open, setOpen] = useState<Open | null>(null);
  const show = (o: Open) => () => (a.reset(), setOpen(o));
  const send: Send = (fn, done) => void a.run(async () => { await fn(); setOpen(null); board.refresh(); return done; });
  const common = { busy: a.busy, error: a.error, onCancel: () => setOpen(null), send };
  return (
    <section className="card" aria-labelledby="resellers-h" data-testid="resellers" style={{ marginTop: "1rem" }}>
      <div className="card-head">
        <div><h2 id="resellers-h">Resellers</h2><p>The people of a reseller&apos;s clients see its name, logo and colours. Everybody else sees the usual look. A reseller gets no access to the data of these clients.</p></div>
        <button type="button" className="btn btn-sm" disabled={a.busy || !board.state.data} onClick={show({ what: "new" })} data-testid="reseller-new">Record a reseller…</button>
      </div>
      <ActionStatus a={a} testId="resellers" />
      <SectionGate state={board.state} retry={board.retry} what="The resellers" testId="resellers-state">
        {(d) => (
          <>
            {board.lost ? <Notice tone="warn">No connection. This list is old.</Notice> : null}
            {d.resellers.length === 0 ? <EmptyState title="No reseller is recorded" testId="resellers-empty" /> : (
              <ul className="list">{d.resellers.map((r) => <Row key={r.reseller_id} r={r} busy={a.busy} show={show} />)}</ul>
            )}
            {open?.what === "new" ? <NewDialog {...common} clients={d.clients} /> : null}
            {open?.what === "look" ? <LookDialog {...common} mode={mode} r={open.r} /> : null}
            {open?.what === "client" ? <ClientDialog {...common} r={open.r} clients={d.clients} /> : null}
          </>
        )}
      </SectionGate>
      {open?.what === "end" ? (
        <ReasonDialog title="End this assignment?" confirmLabel="End it" minLength={10} busy={a.busy} testId="reseller-end-dialog" onCancel={() => setOpen(null)} onConfirm={(note) => send(() => workApi.endResellerClient(open.r.reseller_id, open.c.assignment_id, { note }), "Ended. The people of this client see the usual look.")}>
          <p><strong>{open.c.client}</strong> no longer belongs to {open.r.name}. Its people see the usual look at once.</p>
          {a.error ? <ActionError error={a.error} /> : null}
        </ReasonDialog>
      ) : null}
    </section>
  );
}

function Swatch({ colour, what }: { colour: string | null; what: string }) {
  return colour ? <span style={{ display: "inline-flex", alignItems: "center", gap: "0.35rem" }}><span aria-hidden="true" style={{ width: 14, height: 14, borderRadius: 4, background: colour, border: "1px solid var(--border-strong)" }} />{what} {colour}</span> : null;
}

function Row({ r, busy, show }: { r: Reseller; busy: boolean; show: (o: Open) => () => void }) {
  const l = r.look;
  return (
    <li className="list-row" data-testid="reseller" style={{ flexWrap: "wrap", alignItems: "flex-start" }}>
      <span className="grow stack" style={{ minWidth: 220, gap: "0.4rem" }}>
        <span className="list-title" style={{ whiteSpace: "normal" }}>{r.name}</span>
        <span className="list-sub" style={{ whiteSpace: "normal", overflowWrap: "anywhere" }}>
          Recorded by {r.recorded_by}, {localText(r.recorded_at)}: {r.note}{r.home ? ` · Own client account: ${r.home}` : ""}
        </span>
        {l ? (
          <span className="small" data-testid="reseller-look" style={{ display: "flex", flexWrap: "wrap", gap: "0.25rem 1rem", overflowWrap: "anywhere" }}>
            <span>Shown name: <strong>{l.shown_name}</strong></span>
            <Swatch colour={l.button_colour} what="Buttons" /><Swatch colour={l.accent_colour} what="Links" />
            <span>{l.logo ? (l.logo.held_because ? `Logo not shown: ${l.logo.held_because}` : "Logo shown") : "No logo"}</span>
            {l.sender_name || l.sender_address ? <span>Sender: {[l.sender_name, l.sender_address].filter(Boolean).join(", ")} (recorded, not in use)</span> : null}
          </span>
        ) : <span className="small muted">No look recorded. Its clients see the usual look.</span>}
        {r.clients.length ? (
          <ul className="small stack" style={{ listStyle: "none", margin: 0, padding: 0, gap: "0.35rem" }}>
            {r.clients.map((c) => (
              <li key={c.assignment_id} data-testid="reseller-client" data-state={c.state} style={{ display: "flex", flexWrap: "wrap", gap: "0.35rem 0.6rem", alignItems: "center" }}>
                <span className={`badge ${STATE[c.state][0]}`}>{STATE[c.state][1]}</span>
                <span className="grow" style={{ minWidth: 180, overflowWrap: "anywhere" }}>
                  <strong>{c.client}</strong>, from {c.starts_on}{c.ends_on ? ` until ${c.ends_on}` : ""}. {c.assigned_by}: {c.note}
                  {c.ended_by ? ` · Ended by ${c.ended_by}, ${localText(c.ended_at)}: ${c.ended_because}` : ""}
                </span>
                {c.state === "in_force" || c.state === "planned" ? <button type="button" className="btn btn-sm" disabled={busy} onClick={show({ what: "end", r, c })} data-testid="reseller-end">End…</button> : null}
              </li>
            ))}
          </ul>
        ) : <span className="small muted">No client belongs to it.</span>}
      </span>
      <span className="btn-row">
        <button type="button" className="btn btn-sm" disabled={busy} onClick={show({ what: "look", r })} data-testid="reseller-set-look">{l ? "Change the look…" : "Set the look…"}</button>
        <button type="button" className="btn btn-sm" disabled={busy} onClick={show({ what: "client", r })} data-testid="reseller-assign">Assign a client…</button>
      </span>
    </li>
  );
}

type Common = { busy: boolean; error: unknown; onCancel: () => void; send: Send };

function NewDialog({ busy, error, onCancel, send, clients }: Common & { clients: ResellerBoard["clients"] }) {
  const ids = { n: useId(), h: useId() };
  const [name, setName] = useState("");
  const [home, setHome] = useState("");
  return (
    <ReasonDialog title="Record a reseller" confirmLabel="Record it" minLength={10} busy={busy} confirmDisabled={name.trim().length < 2} testId="reseller-new-dialog" onCancel={onCancel} onConfirm={(note) => send(() => workApi.recordReseller({ name: name.trim(), home_tenant_id: home || null, note }), "Recorded. No client belongs to it yet.")}>
      <div className="field"><label htmlFor={ids.n}>Name of the reseller</label><input id={ids.n} className="input" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} data-testid="reseller-name" /></div>
      <div className="field"><label htmlFor={ids.h}>Its own client account (optional)</label>
        <select id={ids.h} className="select" value={home} onChange={(e) => setHome(e.target.value)} data-testid="reseller-home"><option value="">None</option>{clients.map((c) => <option key={c.tenant_id} value={c.tenant_id}>{c.name}</option>)}</select>
        <span className="field-hint">A logo is taken from the brand assets there. This cannot be changed later.</span>
      </div>
      {error ? <ActionError error={error} /> : null}
    </ReasonDialog>
  );
}

function LookDialog({ busy, error, onCancel, send, mode, r }: Common & { mode: ApiMode; r: Reseller }) {
  const id = useId();
  const l = r.look;
  const [d, setD] = useState({ name: l?.shown_name ?? "", button: l?.button_colour ?? "", accent: l?.accent_colour ?? "", logo: l?.logo ? `${l.logo.brand_id} ${l.logo.reference_id}` : "", sender: l?.sender_name ?? "", address: l?.sender_address ?? "" });
  const load = useCallback(() => workApi.resellerLogos(r.reseller_id), [r.reseller_id]);
  const logos = useSandbox<ResellerLogos>(mode, load);
  const bad = [d.button, d.accent].some((c) => c.trim() && !HEX.test(c.trim()));
  const body = (note: string): ResellerLookIn => {
    const at = d.logo.lastIndexOf(" ");
    return { shown_name: d.name.trim(), button_colour: d.button.trim() || null, accent_colour: d.accent.trim() || null, logo: d.logo ? { brand_id: d.logo.slice(0, at), reference_id: d.logo.slice(at + 1) } : null,
      sender_name: d.sender.trim() || null, sender_address: d.address.trim() || null, expected_version: l?.version ?? 0, note };
  };
  const field = (key: "name" | "button" | "accent" | "sender" | "address", label: string, max: number, hint?: string) => (
    <div className="field"><label htmlFor={id + key}>{label}</label>
      <input id={id + key} className="input" value={d[key]} maxLength={max} onChange={(e) => setD({ ...d, [key]: e.target.value })} data-testid={`look-${key}`} aria-describedby={hint ? `${id}${key}-h` : undefined} />
      {hint ? <span id={`${id}${key}-h`} className="field-hint">{hint}</span> : null}
    </div>
  );
  return (
    <ReasonDialog title={`Look of ${r.name}`} confirmLabel="Save the look" minLength={10} busy={busy} confirmDisabled={d.name.trim().length < 2 || bad} testId="reseller-look-dialog" onCancel={onCancel} onConfirm={(note) => send(() => workApi.setResellerLook(r.reseller_id, body(note)), "Saved. The people of its clients see it from their next page on.")}>
      {field("name", "Name its clients see", 40)}
      {field("button", "Colour of buttons (optional)", 7, "As #RRGGBB. The dark text on it must stay readable. Empty: the usual colour.")}
      {field("accent", "Colour of links and marks (optional)", 7, "As #RRGGBB. It stands on dark pages. Empty: the usual colour.")}
      {bad ? <Notice tone="warn">A colour is written as #RRGGBB.</Notice> : null}
      {r.home_tenant_id ? (
        <SectionGate state={logos.state} retry={logos.retry} what="The logos" testId="reseller-logos">
          {(x) => (
            <div className="field"><label htmlFor={`${id}logo`}>Logo (optional)</label>
              <select id={`${id}logo`} className="select" value={d.logo} onChange={(e) => setD({ ...d, logo: e.target.value })} data-testid="look-logo-pick">
                <option value="">No logo</option>
                {x.logos.map((g) => <option key={g.reference_id} value={`${g.brand_id} ${g.reference_id}`} disabled={!!g.held_because}>{g.brand}: {g.title}{g.held_because ? ` (${g.held_because})` : ""}</option>)}
              </select>
              <span className="field-hint">{x.logos.length ? `Approved logos of ${r.home} with a cleared right of use.` : `${r.home} has no logo in its brand assets yet.`}</span>
            </div>
          )}
        </SectionGate>
      ) : <p className="small muted">A logo needs the reseller&apos;s own client account. None is recorded.</p>}
      {field("sender", "Name of the sender (optional)", 80)}
      {field("address", "Address of the sender (optional)", 254, "Only recorded. Nothing is sent from it.")}
      {error ? <ActionError error={error} /> : null}
    </ReasonDialog>
  );
}

function ClientDialog({ busy, error, onCancel, send, r, clients }: Common & { r: Reseller; clients: ResellerBoard["clients"] }) {
  const id = useId();
  const [d, setD] = useState({ tenant: "", from: "", until: "" });
  const field = (key: "from" | "until", label: string) => (
    <div className="field"><label htmlFor={id + key}>{label}</label><input id={id + key} type="date" className="input" value={d[key]} min={key === "until" ? d.from || undefined : undefined} onChange={(e) => setD({ ...d, [key]: e.target.value })} data-testid={`assign-${key}`} /></div>
  );
  return (
    <ReasonDialog title={`Assign a client to ${r.name}`} confirmLabel="Assign it" minLength={10} busy={busy} confirmDisabled={!d.tenant || !d.from} testId="reseller-assign-dialog" onCancel={onCancel} onConfirm={(note) => send(() => workApi.assignResellerClient(r.reseller_id, { tenant_id: d.tenant, starts_on: d.from, ends_on: d.until || null, note }), "Assigned.")}>
      <div className="field"><label htmlFor={`${id}t`}>Client</label>
        <select id={`${id}t`} className="select" value={d.tenant} onChange={(e) => setD({ ...d, tenant: e.target.value })} data-testid="assign-client"><option value="">Choose a client</option>{clients.map((c) => <option key={c.tenant_id} value={c.tenant_id}>{c.name}</option>)}</select>
      </div>
      {field("from", "First day (UTC)")}
      {field("until", "Last day (optional)")}
      <p className="small muted">This changes the look for the people of this client. {r.name} gets no access to its data.</p>
      {error ? <ActionError error={error} /> : null}
    </ReasonDialog>
  );
}
