"use client";

/**
 * Stop everything, one client or one brand, and let it go on again (Mission 45). `StopBanner` stands above every page while
 * something of the reader is stopped. `StopPanel` is for the platform administrator. A stop acts on the server at once:
 * nothing new starts, and what runs waits after the step it is in.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { StopIn, StopPreview, WorkStop, WorkStopList } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { formatUtc } from "../../lib/format";
import { platformApi } from "../../lib/multiclient-client";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { localText, workApi } from "../../lib/work-client";
import { ActionError, ActionStatus, ReasonDialog, clientLabel, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { useShellStatus } from "../shell/ShellStatus";
import { Icon } from "../ui/Icon";
import { Notice } from "../ui/primitives";

const nameOf = (s: Pick<WorkStop, "level" | "key" | "brand_name" | "client_name">): string =>
  s.level === "global" ? "All clients" : s.level === "tenant" ? (s.client_name ?? s.key) : s.level === "brand" ? `${s.brand_name ?? s.key}${s.client_name ? ` (${s.client_name})` : ""}` : `Everything that uses ${s.key}`;

const waiting = (n: { running: number; waiting: number; schedules: number; publications: number }): string =>
  `${n.running} run(s) in progress finish their step and wait. ${n.waiting} waiting run(s) stay where they are. ${n.schedules} schedule(s) skip their times. ${n.publications} planned post(s) do not go out.`;

export function StopBanner() {
  const { mode, portal } = useShellStatus();
  if (mode !== "connected-sandbox" || portal.status !== "ok") return null;
  return <Banner admin={portal.data?.platform_role === "platform_admin"} />;
}

function Banner({ admin }: { admin: boolean }) {
  const list = useSandbox<WorkStopList>("connected-sandbox", workApi.stops);
  usePoll(list.poll, 30_000, true);
  const d = list.state.data;
  if (!d || (d.active.length === 0 && d.on_the_server.length === 0)) return null;
  const all = d.active.some((s) => s.level === "global") || d.on_the_server.some((s) => s.level === "global");
  return (
    <div role="status" data-testid="stop-banner" data-all={all} style={{ marginBottom: "0.75rem" }}>
      <Notice tone="bad" icon="ban">
        <strong>{all ? "All work is stopped. " : "Some work is stopped. "}</strong>
        {d.active.slice(0, 3).map((s) => (
          <span key={s.pause_id}>
            {admin ? `${nameOf(s)} since ${localText(s.paused_at)}: ${s.reason ?? ""}` : (s.client_message ?? `${s.level === "brand" ? `${s.brand_name ?? "One brand"}: work` : "Work"} is paused at the moment. Nothing is lost.`)}{" "}
          </span>
        ))}
        {d.active.length > 3 ? `and ${d.active.length - 3} more. ` : null}
        {d.active.length === 0 ? "This was set on the server. " : null}
        {admin ? <Link href="/platform#stops">See what is stopped</Link> : null}
      </Notice>
    </div>
  );
}

export function StopPanel({ mode }: { mode: ApiMode }) {
  const list = useSandbox<WorkStopList>(mode, workApi.stops);
  const a = useAction();
  const [open, setOpen] = useState(false);
  const [end, setEnd] = useState<WorkStop | null>(null);
  return (
    <section className="card" aria-labelledby="stops" data-testid="stop-panel">
      <div className="card-head">
        <h2 id="stops">Stopped work</h2>
        {list.state.data?.may_stop ? (
          <button type="button" className="btn btn-sm btn-danger" onClick={() => (a.reset(), setOpen(true))} data-testid="stop-open">
            <Icon name="ban" size={14} /> Stop work…
          </button>
        ) : null}
      </div>
      <div className="card-body stack">
        <ActionStatus a={a} testId="stop" />
        <SectionGate state={list.state} retry={list.retry} what="The stops" testId="stops-state" rows={1}>
          {(d) => (
            <>
              {d.on_the_server.length ? (
                <Notice tone="bad" icon="lock">
                  Stopped on the server: {d.on_the_server.map((s) => (s.level === "global" ? "everything" : s.key)).join(", ")}. Only a person with access to the server starts this again.
                </Notice>
              ) : null}
              {d.active.length === 0 ? (
                <p className="muted" style={{ margin: 0 }} data-testid="stops-none">Nothing is stopped by a person.</p>
              ) : (
                <ul className="list">
                  {d.active.map((s) => (
                    <li key={s.pause_id} className="list-row" data-testid="stop-row" data-level={s.level} data-key={s.key} style={{ flexWrap: "wrap" }}>
                      <span className="grow" style={{ minWidth: 220 }}>
                        <span className="list-title">{nameOf(s)}</span>
                        <span className="list-sub" style={{ whiteSpace: "normal", display: "block" }}>
                          {s.reason} · stopped by {s.paused_by ?? "not reported"} on {formatUtc(s.paused_at)}
                          {s.client_message ? ` · the client reads: “${s.client_message}”` : ""}
                        </span>
                        {s.affected ? <span className="small muted">{waiting(s.affected)}</span> : null}
                      </span>
                      {s.may_end ? (
                        <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => (a.reset(), setEnd(s))} data-testid="stop-end">
                          Let it go on…
                        </button>
                      ) : s.ref?.startsWith("incident:") ? (
                        <Link className="btn btn-sm" href={`/platform/guardian/incidents/${encodeURIComponent(s.ref.slice(9))}?client=${encodeURIComponent(s.tenant_id)}`}>
                          Open its incident
                        </Link>
                      ) : null}
                    </li>
                  ))}
                </ul>
              )}
              {d.recent.length ? (
                <details className="small">
                  <summary>Ended stops ({d.recent.length})</summary>
                  <ul>
                    {d.recent.map((s) => (
                      <li key={s.pause_id}>
                        {nameOf(s)}: {formatUtc(s.paused_at)} to {formatUtc(s.resumed_at)}. {s.reason} Ended by {s.resumed_by ?? "not reported"}: {s.resume_reason}
                      </li>
                    ))}
                  </ul>
                </details>
              ) : null}
            </>
          )}
        </SectionGate>
      </div>
      {open ? (
        <StopDialog
          mode={mode}
          busy={a.busy}
          error={a.error}
          onCancel={() => setOpen(false)}
          onStop={(b) =>
            void a.run(async () => {
              const s = await workApi.stop(b);
              setOpen(false);
              list.refresh();
              return `Stopped: ${nameOf(s)}. It stays stopped until a person lets it go on.`;
            })
          }
        />
      ) : null}
      {end ? (
        <ReasonDialog
          title={`Let the work go on: ${nameOf(end)}?`}
          confirmLabel="Let it go on"
          minLength={5}
          busy={a.busy}
          testId="stop-end-dialog"
          reasonLabel="Why it can go on (recorded)"
          onCancel={() => setEnd(null)}
          onConfirm={(reason) =>
            void a.run(async () => {
              const r = await workApi.endStop(end.pause_id, reason);
              setEnd(null);
              list.refresh();
              return `The stop has ended. ${r.handed_back.runs + r.handed_back.productions + r.handed_back.decided} waiting piece(s) of work go on. Times that passed during the stop are not made up.`;
            })
          }
        >
          <p>Work that waited goes on from where it was. Approvals that are missing are still missing.</p>
          {a.error ? <ActionError error={a.error} /> : null}
        </ReasonDialog>
      ) : null}
    </section>
  );
}

function StopDialog({ mode, busy, error, onStop, onCancel }: { mode: ApiMode; busy: boolean; error: unknown; onStop: (b: StopIn) => void; onCancel: () => void }) {
  const ids = { level: useId(), client: useId(), brand: useId(), message: useId(), confirm: useId() };
  const [level, setLevel] = useState<StopIn["level"]>("tenant");
  const [client, setClient] = useState("");
  const [brand, setBrand] = useState("");
  const [message, setMessage] = useState("");
  const [confirm, setConfirm] = useState("");
  const loadClients = useCallback(() => platformApi.clients({ limit: 100 }), []);
  const clients = useSandbox(mode, loadClients);
  const loadBrands = useCallback(() => (client ? workApi.map({ client }) : Promise.resolve(null)), [client]);
  const brands = useSandbox(mode, loadBrands);
  const ready = level === "global" || (level === "tenant" ? !!client : !!client && !!brand);
  const loadPreview = useCallback((): Promise<StopPreview | null> => (ready ? workApi.stopPreview({ level, tenant_id: level === "global" ? null : client, brand_id: level === "brand" ? brand : null }) : Promise.resolve(null)), [ready, level, client, brand]);
  const preview = useSandbox<StopPreview | null>(mode, loadPreview);
  const word = level === "global" ? "ALL" : level === "tenant" ? client : brand;
  return (
    <ReasonDialog
      title="Stop work"
      confirmLabel="Stop it now"
      tone="danger"
      minLength={5}
      busy={busy}
      testId="stop-dialog"
      reasonLabel="Why (recorded; only platform administrators read it)"
      confirmDisabled={!ready || confirm.trim() !== word}
      onCancel={onCancel}
      onConfirm={(reason) => onStop({ level, tenant_id: level === "global" ? null : client, brand_id: level === "brand" ? brand : null, reason, client_message: message.trim() || null, confirm: word })}
    >
      <div className="field">
        <label htmlFor={ids.level}>What is stopped</label>
        <select id={ids.level} className="select" value={level} onChange={(e) => (setLevel(e.target.value as StopIn["level"]), setConfirm(""))} data-testid="stop-level">
          <option value="brand">One brand</option>
          <option value="tenant">One client</option>
          <option value="global">All clients</option>
        </select>
      </div>
      {level !== "global" ? (
        <div className="field">
          <label htmlFor={ids.client}>Client</label>
          <select id={ids.client} className="select" value={client} onChange={(e) => (setClient(e.target.value), setBrand(""), setConfirm(""))} data-testid="stop-client">
            <option value="">{clients.state.status === "loading" ? "Loading…" : clients.state.status === "error" ? "The clients could not be loaded" : "Choose a client"}</option>
            {(clients.state.data?.items ?? []).map((c) => (
              <option key={c.tenant_id} value={c.tenant_id}>{clientLabel(c)}</option>
            ))}
          </select>
        </div>
      ) : null}
      {level === "brand" && client ? (
        <div className="field">
          <label htmlFor={ids.brand}>Brand</label>
          <select id={ids.brand} className="select" value={brand} onChange={(e) => (setBrand(e.target.value), setConfirm(""))} data-testid="stop-brand">
            <option value="">{brands.state.status === "loading" ? "Loading…" : "Choose a brand"}</option>
            {(brands.state.data?.children ?? []).filter((b) => b.id !== "-").map((b) => (
              <option key={b.id} value={b.id}>{b.label}</option>
            ))}
          </select>
        </div>
      ) : null}
      {preview.state.data ? (
        <Notice tone="warn">
          <span data-testid="stop-preview">At this moment: {waiting(preview.state.data.affected)}</span>
        </Notice>
      ) : null}
      {preview.state.status === "error" ? <p className="small">What is concerned could not be counted: {preview.state.error?.message}</p> : null}
      <div className="field">
        <label htmlFor={ids.message}>What the client reads (optional)</label>
        <input id={ids.message} className="input" maxLength={300} value={message} onChange={(e) => setMessage(e.target.value)} placeholder="Work is paused at the moment. Nothing is lost." />
      </div>
      {ready ? (
        <div className="field">
          <label htmlFor={ids.confirm}>
            Type <strong>{word}</strong> to confirm
          </label>
          <input id={ids.confirm} className="input" autoComplete="off" value={confirm} onChange={(e) => setConfirm(e.target.value)} data-testid="stop-confirm" />
        </div>
      ) : null}
      {error ? <ActionError error={error} /> : null}
    </ReasonDialog>
  );
}
