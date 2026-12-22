"use client";

/**
 * One WhatsApp account in the experimental gateway console (Mission 39 lane G; EXPERIMENTAL, PROPOSED).
 * Routes (sandbox/whatsapp_router.py, under /sandbox/v1/whatsapp/accounts/{id}): PUT settings, POST connect, POST qr
 * (no-store: shown from memory until its expiry, never stored), GET status, GET capabilities, GET destinations,
 * POST lease/switch (reason ≥ 10; never offered while a send is ambiguous or the account is blocked),
 * POST lease/release, POST revoke, POST enforcement/clear, GET ledger, GET events, and POST /kill-switch (account).
 */
import { useCallback, useEffect, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import {
  WA_CONTRACT,
  WA_DEST_TYPES,
  WA_ENGINES,
  WA_LEDGER_TEXT,
  connectBlock,
  isConnected,
  qrSecondsLeft,
  safeQrImage,
  settingsErrors,
  switchBlock,
  whatsappApi,
  type WaAccount,
  type WaEngine,
  type WaGatewayView,
  type WaQr,
  type WaReadiness,
  type WhatsAppSettingsBody,
} from "../../lib/whatsapp-client";
import { formatUtc, humanize } from "../../lib/format";
import { NOT_REPORTED, flagText, reported } from "../../lib/reported";
import { useSandbox } from "../../lib/use-sandbox";
import { SectionState } from "../ui/resource";
import { Notice } from "../ui/primitives";
import { ActionStatus, ReasonDialog, useAction } from "../m37/common";

function avail<T>(p: Promise<T>) {
  return p.then((data) => ({ available: true as const, data }));
}

type Dialog = "revoke" | "clear" | "kill" | "unkill" | "switch" | null;

export function WhatsAppAccount({ mode, a, readiness, manage, onChanged }: { mode: ApiMode; a: WaAccount; readiness: WaReadiness; manage: string | null; onChanged: () => void }) {
  const act = useAction();
  const [dialog, setDialog] = useState<Dialog>(null);
  const [editing, setEditing] = useState(false);
  const [details, setDetails] = useState(false);
  const [gateway, setGateway] = useState<WaGatewayView | null>(null);
  const [qr, setQr] = useState<WaQr | null>(null);
  const [switchTo, setSwitchTo] = useState<WaEngine>(a.engine === "baileys" ? "wwebjs" : "baileys");
  const dropQr = useCallback(() => setQr(null), []);
  const connected = isConnected(a);
  const ambiguous = a.unresolved_ambiguous ?? [];
  const cBlock = connectBlock(a, readiness);
  const sBlock = switchBlock(a);
  const lease = a.lease ?? null;
  const done = (msg: string) => {
    onChanged();
    return msg;
  };
  return (
    <li className="list-row stack" data-testid="wa-account" data-account={a.account_id} data-state={a.connection_state ?? "none"} data-mode={a.mode ?? "none"} style={{ alignItems: "stretch" }}>
      <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
        <div>
          <div className="cell-title">
            <code>{a.account_id}</code>
          </div>
          <div className="cell-sub" data-testid="wa-mode">
            {a.mode === "experimental" ? "Experimental engine path" : a.mode === "manual" ? "Manual admin work order (default)" : `mode ${NOT_REPORTED}`} · engine {reported(a.engine)}
            {a.test_account ? " · test account" : ""}
          </div>
        </div>
        <div className="chip-row">
          <span className={`badge ${connected ? "badge-ok" : "badge-neutral"}`} data-testid="wa-state">
            {connected ? "Connected (as reported by the backend)" : a.connection_state ? `Not connected · ${humanize(a.connection_state)}` : "Not connected"}
          </span>
          {a.synthetic ? <span className="badge badge-warn">synthetic</span> : null}
        </div>
      </div>
      <dl className="kv small">
        <dt>Destination</dt>
        <dd data-testid="wa-destination">{a.destination_id ? `${humanize(a.destination_type ?? "")} · ${a.destination_id}` : "none configured (jobs use the manual work order)"}</dd>
        <dt>Publishing lease</dt>
        <dd data-testid="wa-lease" data-active={String(lease?.active === true)}>
          {lease
            ? `${reported(lease.engine)} · fence ${reported(lease.fence)} · ${lease.active ? `active until ${lease.expires_at ? formatUtc(lease.expires_at) : NOT_REPORTED}` : "not active"}`
            : "no lease"}
        </dd>
        <dt>Kill switch</dt>
        <dd data-testid="wa-kill-state">{a.kill_switch ? <span className="badge badge-bad">{a.kill_switch}</span> : "not engaged"}</dd>
      </dl>
      {ambiguous.length ? (
        <div role="note" data-testid="wa-ambiguous">
          <Notice tone="warn">
            HOLD: {ambiguous.length} send(s) have an unknown outcome (AMBIGUOUS). Nothing is resent and no engine switch is offered until each is reconciled or resolved by a
            human in Publishing history.
          </Notice>
        </div>
      ) : null}
      {a.blocked ? (
        <div role="alert" data-testid="wa-blocked" data-code={a.blocked}>
          <Notice tone="bad" icon="ban">
            Enforcement block <code>{a.blocked}</code>
            {a.enforcement_until ? ` until ${formatUtc(a.enforcement_until)}` : ""}: every engine is blocked for this account. Only a human review clears it; switching
            engines never evades it.
          </Notice>
        </div>
      ) : null}
      <div className="btn-row">
        <button type="button" className="btn btn-sm" data-testid="wa-settings-open" disabled={!!manage || act.busy} aria-expanded={editing} onClick={() => setEditing((v) => !v)}>
          Settings
        </button>
        <button
          type="button"
          className="btn btn-sm btn-primary"
          data-testid="wa-connect"
          disabled={!!manage || act.busy || !!cBlock}
          title={cBlock ?? undefined}
          onClick={() =>
            void act.run(async () => {
              const r = await whatsappApi.connect(a.account_id);
              setGateway(r.gateway ?? null);
              return done(`Connect requested: gateway state ${reported(r.gateway?.state ?? null)}. Request the pairing code to link the test phone.`);
            })
          }
        >
          Connect (test account)
        </button>
        <button
          type="button"
          className="btn btn-sm"
          data-testid="wa-qr-show"
          disabled={!!manage || act.busy || a.mode !== "experimental" || !!a.kill_switch}
          onClick={() =>
            void act.run(async () => {
              setQr(await whatsappApi.qr(a.account_id));
              return null;
            })
          }
        >
          Show pairing code
        </button>
        <button
          type="button"
          className="btn btn-sm"
          data-testid="wa-status"
          disabled={act.busy}
          onClick={() =>
            void act.run(async () => {
              const r = await whatsappApi.status(a.account_id);
              setGateway(r.gateway ?? null);
              return done("Status refreshed from the backend and gateway.");
            })
          }
        >
          Check status
        </button>
        <button type="button" className="btn btn-sm btn-ghost" data-testid="wa-details" aria-expanded={details} onClick={() => setDetails((v) => !v)}>
          {details ? "Hide details" : "Capabilities, ledger, events"}
        </button>
      </div>
      <div className="btn-row">
        {sBlock ? (
          <span className="small muted" data-testid="wa-switch-blocked">
            Engine switch not offered: {sBlock}
          </span>
        ) : (
          <button type="button" className="btn btn-sm" data-testid="wa-switch-open" disabled={!!manage || act.busy} onClick={() => setDialog("switch")}>
            Switch engine…
          </button>
        )}
        <button
          type="button"
          className="btn btn-sm"
          data-testid="wa-release"
          disabled={!!manage || act.busy || lease?.active !== true}
          onClick={() =>
            void act.run(async () => {
              await whatsappApi.release(a.account_id);
              return done("Lease released.");
            })
          }
        >
          Release lease
        </button>
        <button type="button" className="btn btn-sm" data-testid="wa-clear" disabled={!!manage || act.busy || !a.enforcement_code} onClick={() => setDialog("clear")}>
          Clear enforcement (human review)
        </button>
        <button type="button" className="btn btn-sm btn-danger" data-testid="wa-kill-account" disabled={!!manage || act.busy} onClick={() => setDialog(a.kill_switch === "KILL_SWITCH_ACCOUNT" ? "unkill" : "kill")}>
          {a.kill_switch === "KILL_SWITCH_ACCOUNT" ? "Release account kill switch" : "Kill switch (account)"}
        </button>
        <button type="button" className="btn btn-sm btn-danger" data-testid="wa-revoke" disabled={!!manage || act.busy || a.connection_state === "revoked"} onClick={() => setDialog("revoke")}>
          Revoke session
        </button>
      </div>
      <ActionStatus a={act} testId="wa-action" />
      {gateway ? <Gateway g={gateway} /> : null}
      {qr ? <QrBox qr={qr} onDrop={dropQr} /> : null}
      {editing ? (
        <SettingsForm
          a={a}
          readiness={readiness}
          busy={act.busy}
          onCancel={() => setEditing(false)}
          onSave={(body) =>
            void act
              .run(async () => {
                const r = await whatsappApi.settings(a.account_id, body);
                return done(`Settings saved: ${r.mode === "experimental" ? `experimental, engine ${reported(r.engine)}` : "manual work order"} (version ${reported(r.version)}).`);
              })
              .then((ok) => {
                if (ok) setEditing(false);
              })
          }
        />
      ) : null}
      {details ? <Details mode={mode} id={a.account_id} manage={manage} /> : null}
      {dialog === "switch" ? (
        <ReasonDialog
          title="Switch the publishing engine?"
          confirmLabel="Switch engine"
          busy={act.busy}
          minLength={10}
          reasonLabel="Reason (at least 10 characters; audited)"
          testId="wa-switch-dialog"
          onCancel={() => setDialog(null)}
          onConfirm={(reason) => {
            setDialog(null);
            void act.run(async () => {
              const r = await whatsappApi.switchEngine(a.account_id, { engine: switchTo, reason });
              return done(`Engine switched to ${reported(r.engine)}; the lease fence is now ${reported(r.lease?.fence ?? null)} and the old holder is fenced out. Pair again before sending.`);
            });
          }}
        >
          <label className="field">
            <span>New engine</span>
            <select className="select" data-testid="wa-switch-engine" value={switchTo} onChange={(e) => setSwitchTo(e.target.value as WaEngine)}>
              {WA_ENGINES.filter((e) => e !== a.engine).map((e) => (
                <option key={e} value={e}>
                  {e}
                </option>
              ))}
            </select>
          </label>
          <p>The switch raises the fence; any send from the previous engine is refused (FENCE_STALE). It is refused while a send is ambiguous or the account is blocked.</p>
        </ReasonDialog>
      ) : null}
      {dialog === "revoke" || dialog === "clear" || dialog === "kill" || dialog === "unkill" ? (
        <ReasonDialog
          title={
            dialog === "revoke" ? "Revoke this WhatsApp session?" : dialog === "clear" ? "Clear the enforcement block after human review?" : dialog === "kill" ? "Stop WhatsApp for this account?" : "Release the account kill switch?"
          }
          confirmLabel={dialog === "revoke" ? "Revoke session" : dialog === "clear" ? "Clear block" : dialog === "kill" ? "Engage kill switch" : "Release kill switch"}
          tone={dialog === "unkill" || dialog === "clear" ? "primary" : "danger"}
          busy={act.busy}
          testId="wa-close-dialog"
          onCancel={() => setDialog(null)}
          onConfirm={(reason) => {
            const d = dialog;
            setDialog(null);
            void act.run(async () => {
              if (d === "revoke") {
                const r = await whatsappApi.revoke(a.account_id, reason);
                return done(`Session ${humanize(r.connection_state ?? "revoked")}; the account is back on the ${r.mode === "manual" ? "manual work order" : reported(r.mode)} path.`);
              }
              if (d === "clear") {
                await whatsappApi.clearEnforcement(a.account_id, reason);
                return done("Enforcement block cleared after human review.");
              }
              const k = await whatsappApi.killSwitch({ scope: "account", account_id: a.account_id, engaged: d === "kill", reason });
              return done(`Account kill switch ${k.engaged ? "engaged" : "released"}.`);
            });
          }}
        >
          <p>
            {dialog === "revoke"
              ? "The gateway deletes the session files, the lease is released and the account returns to the manual work-order path. Unlink the device on the phone too."
              : dialog === "clear"
                ? "Only clear a block after a human checked the account; a new enforcement signal blocks it again."
                : "The database switch is checked before every send; jobs hit by it are HELD."}
          </p>
        </ReasonDialog>
      ) : null}
    </li>
  );
}

function Gateway({ g }: { g: WaGatewayView }) {
  if (g.error) {
    return (
      <p className="small" data-testid="wa-gateway-error" data-code={g.error}>
        Gateway did not answer: <code>{g.error}</code>. The account&apos;s state above is the backend&apos;s record.
      </p>
    );
  }
  return (
    <p className="small" data-testid="wa-gateway" data-state={g.state ?? "none"}>
      Gateway: {reported(g.engine)} · {g.state ? humanize(g.state) : NOT_REPORTED} · healthy {flagText(g.healthy)} · restarts {reported(g.restarts)} · last error {reported(g.last_error)} · fence{" "}
      {reported(g.fence)}
      {g.synthetic ? " · synthetic" : ""}
    </p>
  );
}

/** The pairing code from POST …/qr: kept in memory only, counted down and dropped at its expiry. */
function QrBox({ qr, onDrop }: { qr: WaQr; onDrop: () => void }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, []);
  const left = qrSecondsLeft(qr.expires_at, now);
  useEffect(() => {
    if (left > 0) return;
    const t = window.setTimeout(onDrop, 0);
    return () => window.clearTimeout(t);
  }, [left, onDrop]);
  if (left <= 0) return null;
  const img = safeQrImage(qr.qr);
  return (
    <div className="stack" data-testid="wa-qr-box" role="group" aria-label="WhatsApp pairing code">
      {img ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={img} alt="WhatsApp pairing code for a test account (scan from Linked devices)" width={192} height={192} data-testid="wa-qr" />
      ) : (
        <>
          <code className="mono" data-testid="wa-qr-text" style={{ wordBreak: "break-all" }}>
            {qr.qr}
          </code>
          <p className="small muted">This console has no QR renderer: the code is shown as text{qr.synthetic ? " (synthetic, from the mock gateway)" : ""}.</p>
        </>
      )}
      <div className="btn-row">
        <span className="small" data-testid="wa-qr-ttl" aria-live="polite">
          Expires in {left} s; it is never stored.
        </span>
        <button type="button" className="btn btn-sm" data-testid="wa-qr-hide" onClick={onDrop}>
          Hide code
        </button>
      </div>
    </div>
  );
}

function SettingsForm({ a, readiness, busy, onSave, onCancel }: { a: WaAccount; readiness: WaReadiness; busy: boolean; onSave: (b: WhatsAppSettingsBody) => void; onCancel: () => void }) {
  const [m, setMode] = useState<string>(a.mode === "experimental" ? "experimental" : "manual");
  const [engine, setEngine] = useState<string>(a.engine ?? "");
  const [test, setTest] = useState<boolean>(a.test_account === true);
  const [destType, setDestType] = useState<string>(a.destination_type ?? "");
  const [destId, setDestId] = useState<string>(a.destination_id ?? "");
  const [reason, setReason] = useState("");
  const errors = settingsErrors({ mode: m, engine, destType, destId, reason });
  const expOff = readiness.experimental_allowed === false;
  const p = `wa-set-${a.account_id}`;
  return (
    <form
      className="stack"
      data-testid="wa-settings"
      onSubmit={(e) => {
        e.preventDefault();
        if (errors.length) return;
        onSave({
          mode: m as WhatsAppSettingsBody["mode"],
          engine: m === "experimental" ? (engine as WaEngine) : null,
          test_account: test,
          destination_id: destId.trim() || null,
          destination_type: (destType || null) as WhatsAppSettingsBody["destination_type"],
          reason: reason.trim(),
        });
      }}
    >
      <div className="row" style={{ gap: "0.75rem", flexWrap: "wrap" }}>
        <label className="field" htmlFor={`${p}-mode`}>
          <span>Publishing path</span>
          <select id={`${p}-mode`} className="select" data-testid="wa-set-mode" value={m} onChange={(e) => setMode(e.target.value)}>
            <option value="manual">Manual admin work order (default)</option>
            <option value="experimental" disabled={expOff}>
              Experimental engine{expOff ? " (hard-disabled here)" : ""}
            </option>
          </select>
        </label>
        <label className="field" htmlFor={`${p}-engine`}>
          <span>Engine</span>
          <select id={`${p}-engine`} className="select" data-testid="wa-set-engine" value={engine} disabled={m !== "experimental"} onChange={(e) => setEngine(e.target.value)}>
            <option value="">none</option>
            {WA_ENGINES.map((e) => (
              <option key={e} value={e}>
                {e}
              </option>
            ))}
          </select>
        </label>
        <label className="field" htmlFor={`${p}-dtype`}>
          <span>Destination type</span>
          <select id={`${p}-dtype`} className="select" data-testid="wa-set-dest-type" value={destType} onChange={(e) => setDestType(e.target.value)}>
            <option value="">none</option>
            {WA_DEST_TYPES.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </label>
        <label className="field" htmlFor={`${p}-did`}>
          <span>Destination id</span>
          <input id={`${p}-did`} className="input" data-testid="wa-set-dest-id" value={destId} placeholder="120363…@newsletter" onChange={(e) => setDestId(e.target.value)} />
        </label>
      </div>
      <label className="row small" style={{ gap: "0.4rem" }}>
        <input type="checkbox" data-testid="wa-set-test" checked={test} onChange={(e) => setTest(e.target.checked)} /> This is a declared test account (UNVERIFIED operations run only on test accounts)
      </label>
      <label className="field" htmlFor={`${p}-reason`}>
        <span>Reason (audited)</span>
        <input id={`${p}-reason`} className="input" data-testid="wa-set-reason" value={reason} onChange={(e) => setReason(e.target.value)} />
      </label>
      {errors.length ? (
        <ul className="small" data-testid="wa-set-errors" aria-live="polite">
          {errors.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      ) : null}
      <p className="small muted">Direct messages are refused by policy. Changing the engine while one holds the lease needs the audited engine switch (USE_ENGINE_SWITCH).</p>
      <div className="btn-row">
        <button type="submit" className="btn btn-sm btn-primary" data-testid="wa-set-save" disabled={busy || errors.length > 0}>
          Save settings
        </button>
        <button type="button" className="btn btn-sm" data-testid="wa-set-cancel" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function capBadge(s: string) {
  // Shown exactly as returned; a SUPPORTED cell would still read as text, never as a green "works" indicator.
  const cls = s === "UNSUPPORTED" ? "badge-bad" : "badge-neutral";
  return (
    <span className={`badge ${cls}`} data-testid="wa-cap-status">
      {s}
    </span>
  );
}

function Details({ mode, id, manage }: { mode: ApiMode; id: string; manage: string | null }) {
  const loadCaps = useCallback(() => avail(whatsappApi.capabilities(id)), [id]);
  const caps = useSandbox(mode, loadCaps);
  const loadLedger = useCallback(() => avail(whatsappApi.ledger(id)), [id]);
  const ledger = useSandbox(mode, loadLedger);
  const loadEvents = useCallback(() => avail(whatsappApi.events(id)), [id]);
  const events = useSandbox(mode, loadEvents);
  const [dest, setDest] = useState(false);
  return (
    <div className="stack" data-testid="wa-details-panel">
      <h3>Capability matrix</h3>
      <SectionState state={caps.state} retry={caps.retry} what="WhatsApp capabilities" contract={WA_CONTRACT.capabilities} testId="wa-caps-state">
        {(c) =>
          c.items.length === 0 ? (
            <p className="small muted" data-testid="wa-caps-empty">
              No engine selected: no capabilities reported.
            </p>
          ) : (
            <div className="table-wrap">
              <table className="table small" data-testid="wa-caps">
                <caption className="sr-only">Capability statuses reported for engine {reported(c.engine)}</caption>
                <thead>
                  <tr>
                    <th scope="col">Engine</th>
                    <th scope="col">Destination</th>
                    <th scope="col">Operation</th>
                    <th scope="col">Status</th>
                    <th scope="col">Policy</th>
                    <th scope="col">Evidence</th>
                  </tr>
                </thead>
                <tbody>
                  {c.items.map((x) => (
                    <tr key={`${x.engine}-${x.destination_type}-${x.operation}`} data-testid="wa-cap-row" data-status={x.status} data-op={`${x.destination_type}:${x.operation}`}>
                      <td>{x.engine}</td>
                      <td>{x.destination_type}</td>
                      <td>{x.operation}</td>
                      <td>{capBadge(x.status)}</td>
                      <td>
                        <code>{reported(x.policy)}</code>
                      </td>
                      <td>{Array.isArray(x.evidence) ? `${x.evidence.length} source(s)` : NOT_REPORTED}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        }
      </SectionState>
      <h3>Destinations</h3>
      {dest ? (
        <Destinations mode={mode} id={id} />
      ) : (
        <button type="button" className="btn btn-sm" data-testid="wa-dest-load" disabled={!!manage} onClick={() => setDest(true)}>
          List destinations (connected engine)
        </button>
      )}
      <h3>Send ledger</h3>
      <SectionState state={ledger.state} retry={ledger.retry} what="WhatsApp send ledger" contract={WA_CONTRACT.ledger} testId="wa-ledger-state">
        {(l) =>
          l.items.length === 0 ? (
            <p className="small muted" data-testid="wa-ledger-empty">
              No sends recorded.
            </p>
          ) : (
            <ol className="list small" data-testid="wa-ledger">
              {l.items.map((r) => (
                <li key={r.seq} className="list-row" data-testid="wa-ledger-row" data-state={r.state} data-code={r.code ?? ""}>
                  <span>
                    <strong>{humanize(r.state)}</strong>
                    {r.code ? (
                      <>
                        {" "}
                        · <code>{r.code}</code>
                      </>
                    ) : null}{" "}
                    · {r.path ?? NOT_REPORTED} · {reported(r.engine)} fence {reported(r.fence)} — {WA_LEDGER_TEXT[r.state] ?? r.state}
                    {r.code === "FENCE_STALE" ? " A newer lease fenced this holder out; the send was refused, never retried blindly." : ""}
                  </span>
                  <span className="muted">
                    {r.created_at ? formatUtc(r.created_at) : NOT_REPORTED} · {r.synthetic ? "synthetic" : "synthetic flag not set"}
                  </span>
                </li>
              ))}
            </ol>
          )
        }
      </SectionState>
      <h3>Events</h3>
      <SectionState state={events.state} retry={events.retry} what="WhatsApp gateway events" contract={WA_CONTRACT.events} testId="wa-events-state">
        {(e) =>
          e.items.length === 0 ? (
            <p className="small muted" data-testid="wa-events-empty">
              No events reported.
            </p>
          ) : (
            <ol className="list small" data-testid="wa-events">
              {e.items.map((x) => (
                <li key={x.seq} className="list-row" data-testid="wa-event" data-event={x.event}>
                  <span>
                    <strong>{x.event}</strong>
                    {x.code ? (
                      <>
                        {" "}
                        · <code>{x.code}</code>
                      </>
                    ) : null}{" "}
                    · {reported(x.source)}
                  </span>
                  <span className="muted">
                    {x.created_at ? formatUtc(x.created_at) : NOT_REPORTED} · <code>{reported(x.actor_id)}</code>
                  </span>
                </li>
              ))}
            </ol>
          )
        }
      </SectionState>
    </div>
  );
}

function Destinations({ mode, id }: { mode: ApiMode; id: string }) {
  const load = useCallback(() => avail(whatsappApi.destinations(id)), [id]);
  const d = useSandbox(mode, load);
  return (
    <SectionState state={d.state} retry={d.retry} what="WhatsApp destinations" contract={WA_CONTRACT.destinations} testId="wa-dest-state">
      {(x) =>
        x.items.length === 0 ? (
          <p className="small muted" data-testid="wa-dest-empty">
            The engine reported no channels, groups or communities.
          </p>
        ) : (
          <ul className="list small" data-testid="wa-dest">
            {x.items.map((t) => (
              <li key={t.id} className="list-row" data-testid="wa-dest-row" data-type={t.type}>
                <span>
                  {humanize(t.type)} · {t.name ?? NOT_REPORTED}
                </span>
                <span className="mono">
                  {t.id} · can post {flagText(t.can_post)}
                </span>
              </li>
            ))}
          </ul>
        )
      }
    </SectionState>
  );
}
