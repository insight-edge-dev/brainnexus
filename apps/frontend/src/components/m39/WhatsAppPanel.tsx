"use client";

/**
 * Experimental WhatsApp connection interface (Mission 39 lane G; EXPERIMENTAL, PROPOSED beyond RC4; sandbox).
 * Built against the explicit, INFERRED routes in src/lib/whatsapp-client.ts. While the backend does not serve them
 * (route-level 404), the panel says "Experimental, disabled" and names the needed contract. A connection is shown as
 * connected only when the backend reports `state: "connected"` for it; there is never a fake connected state.
 * WhatsApp does not allow unofficial clients; the RC4 path for WhatsApp Channels stays the manual admin work order.
 */
import { useCallback, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import { accountsApi, type AccountRow } from "../../lib/multiclient-client";
import { WA_CONTRACT, WA_ENGINES, isConnected, safeQrImage, whatsappApi, type WaConnection, type WaEngine, type WaStatus } from "../../lib/whatsapp-client";
import { formatUtc, humanize } from "../../lib/format";
import { reported } from "../../lib/reported";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { ApiUnavailable, SectionState } from "../ui/resource";
import { EmptyState, Notice } from "../ui/primitives";
import { ActionStatus, ReasonDialog, RoleNote, useAction, type WorkspaceScope } from "../m37/common";

export function WhatsAppPanel({ mode, scope, brandId }: { mode: ApiMode; scope: WorkspaceScope; brandId: string }) {
  const loadStatus = useCallback(() => whatsappApi.status(), []);
  const status = useSandbox(mode, loadStatus);
  return (
    <section className="card" aria-labelledby="wa-h" data-testid="wa-panel">
      <div className="card-head">
        <div>
          <h2 id="wa-h">WhatsApp (experimental)</h2>
          <p>Unofficial-client gateway for test accounts only. WhatsApp does not allow unofficial clients; the supported path for Channels is the manual admin work order.</p>
        </div>
        <span className="badge badge-warn" data-testid="wa-experimental">EXPERIMENTAL · PROPOSED</span>
      </div>
      <div className="card-body stack">
        {status.state.status === "ok" && status.state.data && !status.state.data.available ? (
          <div data-testid="wa-disabled" data-state="EXPERIMENTAL_DISABLED">
            <ApiUnavailable what="The experimental WhatsApp connection" reason={`Experimental, disabled: ${status.state.data.reason}`} contract={WA_CONTRACT.status} testId="wa-unavailable">
              <span className="small">
                {" "}The UI also needs <code>{WA_CONTRACT.connections}</code>, <code>{WA_CONTRACT.connect}</code>, <code>{WA_CONTRACT.disconnect}</code>, <code>{WA_CONTRACT.revoke}</code> and{" "}
                <code>{WA_CONTRACT.capabilities}</code>.
              </span>
            </ApiUnavailable>
          </div>
        ) : (
          <SectionState state={status.state} retry={status.retry} what="WhatsApp gateway status" contract={WA_CONTRACT.status} testId="wa-status-state">
            {(s: WaStatus) => <Served mode={mode} scope={scope} brandId={brandId} s={s} />}
          </SectionState>
        )}
      </div>
    </section>
  );
}

function Served({ mode, scope, brandId, s }: { mode: ApiMode; scope: WorkspaceScope; brandId: string; s: WaStatus }) {
  const loadConns = useCallback(() => whatsappApi.connections(brandId), [brandId]);
  const conns = useSandbox(mode, loadConns);
  const loadAccounts = useCallback(() => accountsApi.list(scope.tenantParam, { brand_id: brandId, platform: "whatsapp", limit: 100 }).then((data) => ({ available: true as const, data })), [scope.tenantParam, brandId]);
  const accounts = useSandbox(mode, loadAccounts);
  const block = roleBlock(scope.roles, ROLE_REQUIREMENTS.accountWriter);
  const enabled = s.enabled === true;
  return (
    <div className="stack" data-testid="wa-served" data-enabled={String(enabled)}>
      <dl className="kv">
        <dt>Gateway</dt>
        <dd data-testid="wa-enabled">{enabled ? <span className="badge badge-warn">enabled (experimental, test accounts only)</span> : <span className="badge badge-hold">Experimental, disabled</span>}</dd>
        <dt>Engines</dt>
        <dd>{Array.isArray(s.engines) ? s.engines.join(", ") || "none" : "not reported"}</dd>
        <dt>Gateway reachable</dt>
        <dd>{s.gateway_reachable === true ? "yes" : s.gateway_reachable === false ? "no" : "not reported"}</dd>
        <dt>Live delivery</dt>
        <dd>
          <span className="badge badge-hold">OFF</span>
        </dd>
      </dl>
      {s.reasons?.length ? (
        <ul className="small" data-testid="wa-reasons">
          {s.reasons.map((r) => (
            <li key={r.code}>
              <code>{r.code}</code>
              {r.detail ? ` — ${r.detail}` : ""}
            </li>
          ))}
        </ul>
      ) : null}
      <SectionState state={accounts.state} retry={accounts.retry} what="WhatsApp accounts" contract="GET /sandbox/v1/accounts?platform=whatsapp" testId="wa-accounts-state">
        {(a) => (
          <SectionState state={conns.state} retry={conns.retry} what="WhatsApp connections" contract={WA_CONTRACT.connections} testId="wa-conns-state">
            {(c) => {
              const rows = (a.items as AccountRow[]).filter((x) => x.platform === "whatsapp");
              if (!rows.length) return <EmptyState title="No WhatsApp account for this brand" testId="wa-empty" />;
              return (
                <ul className="list" data-testid="wa-account-list">
                  {rows.map((acc) => (
                    <WaRow key={acc.account_id} acc={acc} conn={c.items.find((x) => x.account_id === acc.account_id) ?? null} enabled={enabled} block={block} onChanged={conns.refresh} />
                  ))}
                </ul>
              );
            }}
          </SectionState>
        )}
      </SectionState>
      <RoleNote reason={block} testId="wa-role-note" />
    </div>
  );
}

function WaRow({ acc, conn, enabled, block, onChanged }: { acc: AccountRow; conn: WaConnection | null; enabled: boolean; block: string | null; onChanged: () => void }) {
  const act = useAction();
  const [engine, setEngine] = useState<WaEngine>("baileys");
  const [closing, setClosing] = useState<"disconnect" | "revoke" | null>(null);
  const qr = conn?.state === "qr_pending" ? safeQrImage(conn.qr_image) : null;
  const connected = isConnected(conn);
  return (
    <li className="list-row stack" data-testid="wa-account" data-account={acc.account_id} data-state={conn?.state ?? "none"} style={{ alignItems: "stretch" }}>
      <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
        <div>
          <div className="cell-title">{acc.display_name || acc.handle || acc.account_id}</div>
          <div className="cell-sub">
            <code>{acc.account_id}</code>
          </div>
        </div>
        <span className={`badge ${connected ? "badge-ok" : "badge-neutral"}`} data-testid="wa-state">
          {conn ? humanize(conn.state) : "no connection"}
          {connected && conn?.synthetic ? " (synthetic)" : ""}
        </span>
      </div>
      {conn ? (
        <p className="small muted">
          engine {reported(conn.engine)} · healthy {conn.healthy === true ? "yes" : conn.healthy === false ? "no" : "not reported"} · last error {reported(conn.last_error)}
          {conn.signal ? ` · signal ${conn.signal}` : ""} · updated {conn.updated_at ? formatUtc(conn.updated_at) : "not reported"}
        </p>
      ) : null}
      {qr ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={qr} alt="WhatsApp pairing code for a test account (scan with the linked-devices screen)" width={192} height={192} data-testid="wa-qr" />
      ) : conn?.state === "qr_pending" ? (
        <p className="small" data-testid="wa-qr-missing">Pairing is pending, but the backend did not provide a pairing image.</p>
      ) : null}
      <div className="btn-row">
        <label className="sr-only" htmlFor={`wa-engine-${acc.account_id}`}>
          Engine
        </label>
        <select id={`wa-engine-${acc.account_id}`} className="select" style={{ width: "auto" }} data-testid="wa-engine" value={engine} disabled={!enabled} onChange={(e) => setEngine(e.target.value as WaEngine)}>
          {WA_ENGINES.map((e) => (
            <option key={e} value={e}>
              {e}
            </option>
          ))}
        </select>
        <button
          type="button"
          className="btn btn-sm btn-primary"
          data-testid="wa-connect"
          disabled={!enabled || !!block || act.busy || connected || conn?.state === "revoked"}
          title={enabled ? undefined : "The experimental gateway is disabled"}
          onClick={() =>
            void act.run(async () => {
              const r = await whatsappApi.connect(acc.account_id, engine);
              onChanged();
              return `Pairing started (${humanize(r.state)}).`;
            })
          }
        >
          Start pairing
        </button>
        <button type="button" className="btn btn-sm" data-testid="wa-disconnect" disabled={!enabled || !!block || act.busy || !conn || conn.state === "revoked" || conn.state === "disconnected"} onClick={() => setClosing("disconnect")}>
          Disconnect
        </button>
        <button type="button" className="btn btn-sm btn-danger" data-testid="wa-revoke" disabled={!!block || act.busy || !conn || conn.state === "revoked"} onClick={() => setClosing("revoke")}>
          Revoke
        </button>
      </div>
      {!enabled ? (
        <Notice tone="warn" icon="ban">
          Experimental, disabled: pairing is not offered. Nothing here is connected unless the backend reports it.
        </Notice>
      ) : null}
      <ActionStatus a={act} testId="wa-action" />
      {closing && conn ? (
        <ReasonDialog
          title={closing === "revoke" ? "Revoke this WhatsApp session?" : "Disconnect this WhatsApp session?"}
          confirmLabel={closing === "revoke" ? "Revoke session" : "Disconnect"}
          tone="danger"
          busy={act.busy}
          testId="wa-close-dialog"
          onCancel={() => setClosing(null)}
          onConfirm={(reason) =>
            void act
              .run(async () => {
                const r = closing === "revoke" ? await whatsappApi.revoke(conn.connection_id, reason) : await whatsappApi.disconnect(conn.connection_id, reason);
                return `Session ${humanize(r.state)}.`;
              })
              .then(() => {
                setClosing(null);
                onChanged();
              })
          }
        >
          <p>{closing === "revoke" ? "Revoking is final: the gateway destroys the session material and the account must pair again." : "The session stops; it can pair again later."}</p>
        </ReasonDialog>
      ) : null}
    </li>
  );
}
