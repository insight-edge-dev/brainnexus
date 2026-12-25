"use client";

/**
 * The provider lists this installation holds (Super Admin): how old they are, taking over lists already read, and reading them
 * anew. Reading needs a switch that a person turns on; it asks only the providers' free lists. Reading, importing and
 * switching never order anything.
 */
import { useCallback, useEffect, useState } from "react";
import type { StudioCatalogueState, StudioReading } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { providerName, studioApi } from "../../lib/studio-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { Kv, SectionGate } from "../m41/common";
import { EmptyState, Notice } from "../ui/primitives";
import type { Desk } from "./parts";

const STATUS: Record<StudioReading["status"], { t: string; tone: string }> = { RUNNING: { t: "Reading now", tone: "info" }, DONE: { t: "Complete", tone: "ok" }, PARTIAL: { t: "Stopped half way", tone: "warn" }, FAILED: { t: "Failed", tone: "warn" } };
const n = (v: number) => v.toLocaleString("en-US");
const ERROR: Record<string, string> = { KEY_NOT_CONFIGURED: "no access to the provider is set up here", READING_IS_OFF: "reading is switched off", RATE_LIMITED: "the provider asked to slow down" };

export function ListsSection({ desk }: { desk: Desk }) {
  const load = useCallback(() => studioApi.catalogue(), []);
  const c = useSandbox<StudioCatalogueState>(desk.mode, load);
  const [ask, setAsk] = useState<boolean | null>(null);
  const a = useAction();
  const running = !!c.state.data?.readings.some((r) => r.status === "RUNNING");
  const { refresh } = c;
  useEffect(() => {
    if (!running) return;
    const t = setInterval(refresh, 4000);
    return () => clearInterval(t);
  }, [running, refresh]);
  const run = (fn: () => Promise<string>) =>
    void a.run(async () => {
      const m = await fn();
      refresh();
      return m;
    });
  return (
    <section className="card" aria-label="Provider lists">
      <div className="card-head">
        <h2>Provider lists</h2>
      </div>
      <SectionGate state={c.state} retry={c.retry} what="Provider lists" testId="lists">
        {(d) => (
          <div className="card-body stack" data-testid="lists" data-switch={d.switch.on ? "on" : "off"}>
            <ActionStatus a={a} testId="lists-action" />
            <div className="as-row">
              <div className="as-grow">
                <strong>Reading from the providers is {d.switch.on ? "on" : "off"}</strong>
                <p className="small muted" data-testid="switch-text">
                  {d.switch.on ? "This installation may read the providers' free lists and previews." : "Only what was stored earlier is shown. No request leaves this installation from the studio."}
                  {d.switch.changed_at ? ` Changed by ${d.switch.changed_by ?? "not reported"}, ${formatUtc(d.switch.changed_at)}${d.switch.reason ? `: ${d.switch.reason}` : ""}.` : ""}
                </p>
                {d.switch.not_possible_here ? <p className="small muted">{d.switch.not_possible_here}</p> : null}
              </div>
              <button type="button" className="btn btn-sm" disabled={a.busy || (!d.switch.on && !!d.switch.not_possible_here)} onClick={() => setAsk(!d.switch.on)} data-testid="switch-reading">
                {d.switch.on ? "Switch off" : "Switch on"}
              </button>
            </div>
            <div className="as-row">
              <div className="as-grow">
                <strong>Take over lists already read</strong>
                <p className="small muted">Reads the list files of this installation into the studio. No request to a provider.</p>
              </div>
              <button type="button" className="btn btn-sm" disabled={a.busy} onClick={() => run(async () => (await studioApi.importLists(), "The stored lists were taken over."))} data-testid="lists-import">
                {a.busy ? "Working…" : "Import"}
              </button>
            </div>
            {d.lists.length === 0 ? (
              <EmptyState icon="database" title="No list has been read yet" testId="lists-empty">Import a list, or switch reading on and read one.</EmptyState>
            ) : (
              <ul className="as-plain">
                {d.lists.map((l) => (
                  <li key={`${l.provider_id}-${l.kind}`} className="as-row" data-testid="list" data-list={`${l.provider_id}-${l.kind}`} data-stale={l.stale}>
                    <div className="as-grow">
                      <strong>
                        {providerName(l.provider_id)} {l.kind === "avatar" ? "presenters" : "voices"}
                      </strong>{" "}
                      {l.stale ? <span className="badge badge-warn">Out of date</span> : <span className="badge badge-ok">Current</span>}
                      <p className="small muted">
                        {n(l.total)} stored, {n(l.available)} offered now. Read {l.read_at ? `${formatUtc(l.read_at)} (${l.age_days < 1 ? "less than a day" : `${Math.floor(l.age_days)} days`} ago)` : "never"}.
                        {l.complete_read_at && l.complete_read_at !== l.read_at ? ` Last complete reading ${formatUtc(l.complete_read_at)}.` : ""}
                        {l.last_try && l.last_try.status !== "DONE" ? ` Last try ${formatUtc(l.last_try.started_at)}: ${STATUS[l.last_try.status].t.toLowerCase()}${l.last_try.error_code ? `, ${ERROR[l.last_try.error_code] ?? l.last_try.error_code}` : ""}.` : ""}
                      </p>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            <div className="btn-row">
              {(["heygen", "elevenlabs"] as const).map((p) => {
                const go = d.lists.some((l) => l.provider_id === p && l.last_try?.can_go_on);
                return (
                  <button key={p} type="button" className="btn btn-sm" disabled={a.busy || running || !d.switch.on} onClick={() => run(async () => (await studioApi.sync({ provider_id: p }), `Reading the ${providerName(p)} list. This page follows it.`))} data-testid={`sync-${p}`}>
                    {go ? "Continue reading" : "Read"} the {providerName(p)} list
                  </button>
                );
              })}
            </div>
            {!d.switch.on ? <p className="small muted">Reading needs the switch above.</p> : null}
            {d.credits ? (
              <dl className="kv" data-testid="lists-credits">
                <Kv label="ElevenLabs credits left" value={`${n(d.credits.left)} of ${n(d.credits.allowed)}`} />
                <Kv label="Read" value={formatUtc(d.credits.read_at)} />
              </dl>
            ) : (
              <p className="small muted">ElevenLabs credits: not known, the account has not been read.</p>
            )}
            {d.readings.length ? (
              <details className="as-filters">
                <summary>Earlier readings ({d.readings.length})</summary>
                <div className="table-wrap" tabIndex={0} role="region" aria-label="Earlier readings">
                  <table>
                    <thead>
                      <tr><th scope="col">Started</th><th scope="col">List</th><th scope="col">From</th><th scope="col">Result</th><th scope="col">New</th><th scope="col">Changed</th><th scope="col">Gone</th><th scope="col">By</th></tr>
                    </thead>
                    <tbody>
                      {d.readings.map((r) => (
                        <tr key={r.sync_id}>
                          <td>{formatUtc(r.started_at)}</td>
                          <td>{providerName(r.provider_id)} {r.kind === "avatar" ? "presenters" : r.kind === "voice" ? "voices" : r.kind}</td>
                          <td>{r.source === "file" ? "stored file" : "provider"}</td>
                          <td><span className={`badge badge-${STATUS[r.status].tone}`}>{STATUS[r.status].t}</span>{r.error_code ? ` ${ERROR[r.error_code] ?? r.error_code}` : ""}</td>
                          <td>{n(r.added)}</td><td>{n(r.updated)}</td><td>{n(r.gone)}</td>
                          <td>{r.started_by}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </details>
            ) : null}
          </div>
        )}
      </SectionGate>
      {ask !== null ? (
        <ReasonDialog title={ask ? "Switch reading on" : "Switch reading off"} confirmLabel={ask ? "Switch on" : "Switch off"} busy={a.busy} onCancel={() => setAsk(null)} testId="switch-reason"
          onConfirm={(r) => void a.run(async () => (await studioApi.setSwitch(ask, r), refresh(), ask ? "Reading is on." : "Reading is off.")).then(() => setAsk(null))}>
          <Notice tone="info">{ask ? "This installation will then ask HeyGen and ElevenLabs for their free lists and previews. No paid request is made, and nothing is generated." : "Stored lists and previews stay. New ones are not read."}</Notice>
        </ReasonDialog>
      ) : null}
    </section>
  );
}
