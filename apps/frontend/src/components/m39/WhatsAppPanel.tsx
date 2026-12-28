"use client";

/**
 * Experimental WhatsApp gateway console (Mission 39 lane G; EXPERIMENTAL, PROPOSED beyond RC4; sandbox, pre-T00).
 * Backed by sandbox/whatsapp_router.py: GET readiness, GET accounts?brand_id, POST kill-switch, and per account
 * (WhatsAppAccount.tsx) settings, connect, QR, status, capabilities, destinations, lease switch/release, revoke,
 * enforcement clear, ledger and events. The RC4 manual admin work order stays the default path; nothing reads as
 * connected unless the backend reports it; WhatsApp does not allow unofficial clients.
 */
import { useCallback, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import { WA_CONTRACT, WA_ROLES, whatsappApi, type WaReadiness } from "../../lib/whatsapp-client";
import { humanize } from "../../lib/format";
import { NOT_REPORTED, flagText } from "../../lib/reported";
import { roleBlock } from "../../lib/roles";
import { transportText } from "../../lib/plain-text";
import { useSandbox } from "../../lib/use-sandbox";
import { ApiUnavailable, SectionState } from "../ui/resource";
import { EmptyState, Notice } from "../ui/primitives";
import { ActionStatus, ReasonDialog, RoleNote, useAction, type WorkspaceScope } from "../m37/common";
import { WhatsAppAccount } from "./WhatsAppAccount";

function avail<T>(p: Promise<T>) {
  return p.then((data) => ({ available: true as const, data }));
}

export function WhatsAppPanel({ mode, scope, brandId }: { mode: ApiMode; scope: WorkspaceScope; brandId: string }) {
  const loadReady = useCallback(() => whatsappApi.readiness(), []);
  const ready = useSandbox(mode, loadReady);
  return (
    <section className="card" aria-labelledby="wa-h" data-testid="wa-panel">
      <div className="card-head">
        <div>
          <h2 id="wa-h">WhatsApp (experimental)</h2>
          <p>
            Unofficial-client gateway for declared test accounts only. WhatsApp does not allow unofficial clients; the default path for Channels is the manual admin work order
            (a human posts and records the receipt).
          </p>
        </div>
        <div className="chip-row">
          <span className="badge badge-warn" data-testid="wa-experimental">
            EXPERIMENTAL · PROPOSED
          </span>
          <span className="badge badge-hold" data-testid="wa-live-off">
            Live publishing OFF
          </span>
        </div>
      </div>
      <div className="card-body stack">
        {ready.state.status === "ok" && ready.state.data && !ready.state.data.available ? (
          <div data-testid="wa-disabled" data-state="EXPERIMENTAL_DISABLED">
            <ApiUnavailable what="The experimental WhatsApp gateway" reason={`Experimental, disabled: ${ready.state.data.reason}`} contract={WA_CONTRACT.readiness} testId="wa-unavailable" />
          </div>
        ) : (
          <SectionState state={ready.state} retry={ready.retry} what="WhatsApp gateway readiness" contract={WA_CONTRACT.readiness} testId="wa-readiness-state">
            {(r: WaReadiness) => <Served mode={mode} scope={scope} brandId={brandId} r={r} />}
          </SectionState>
        )}
      </div>
    </section>
  );
}

function Readiness({ r }: { r: WaReadiness }) {
  const creds = r.credentials ? Object.entries(r.credentials) : null;
  return (
    <dl className="kv" data-testid="wa-readiness" data-status={r.status}>
      <dt>Status</dt>
      <dd>
        <span className="badge badge-hold" data-testid="wa-status">
          {humanize(r.status)}
        </span>
      </dd>
      <dt>Default path</dt>
      <dd data-testid="wa-default-path">{r.default_path === "MANUAL_ADMIN_WORK_ORDER" ? "Order for a person" : (r.default_path ?? NOT_REPORTED)}</dd>
      <dt>Experimental engines</dt>
      <dd data-testid="wa-exp-allowed" data-allowed={String(r.experimental_allowed === true)}>
        {r.experimental_allowed === true ? "allowed here (test accounts only)" : r.experimental_allowed === false ? "hard-disabled" : NOT_REPORTED}
        {r.experimental_reason ? <> · <code>{r.experimental_reason}</code></> : null}
      </dd>
      {/* the parts of the installation: the server gives them to a platform administrator only (Mission 45) */}
      {creds ? <>
      <dt>Gateway flag · transport</dt>
      <dd data-testid="wa-transport">
        {flagText(r.gateway_flag)} · {r.transport ? transportText(r.transport) : NOT_REPORTED}
        {r.transport === "mock" ? <span className="badge badge-warn"> SIMULATED</span> : null}
      </dd>
      <dt>Gateway secret</dt>
      <dd data-testid="wa-credentials">{creds.map(([k, v]) => `${k}: ${v}`).join(" · ") || "none"}</dd>
      <dt>Engine sends</dt>
      <dd data-testid="wa-real-sends">{r.engine_real_sends ?? NOT_REPORTED}</dd>
      </> : null}
      <dt>Live publishing</dt>
      <dd>{r.live_publishing_enabled === true ? <span className="badge badge-bad">ON (unexpected)</span> : <span className="badge badge-hold">OFF</span>}</dd>
      {r.platform_terms ? <>
      <dt>Platform terms</dt>
      <dd className="small" data-testid="wa-terms">
        {r.platform_terms}
      </dd>
      </> : null}
    </dl>
  );
}

function Served({ mode, scope, brandId, r }: { mode: ApiMode; scope: WorkspaceScope; brandId: string; r: WaReadiness }) {
  const load = useCallback(() => avail(whatsappApi.accounts(brandId)), [brandId]);
  const accounts = useSandbox(mode, load);
  const manage = roleBlock(scope.roles, WA_ROLES.manage);
  return (
    <div className="stack" data-testid="wa-served">
      <Readiness r={r} />
      <TenantKill block={manage} />
      <SectionState state={accounts.state} retry={accounts.retry} what="WhatsApp accounts" contract={WA_CONTRACT.accounts} testId="wa-accounts-state">
        {(d) =>
          d.items.length === 0 ? (
            <EmptyState title="No WhatsApp account for this brand" testId="wa-empty">
              Add a WhatsApp social account under Accounts; it starts on the manual work-order path.
            </EmptyState>
          ) : (
            <ul className="list" data-testid="wa-account-list">
              {d.items.map((a) => (
                <WhatsAppAccount key={a.account_id} mode={mode} a={a} readiness={r} manage={manage} onChanged={accounts.refresh} />
              ))}
            </ul>
          )
        }
      </SectionState>
      <RoleNote reason={manage} testId="wa-role-note" />
      <p className="small muted" data-testid="wa-receipt-hint">
        Manual placement receipts are recorded by a human publisher on the WhatsApp job in Publishing history (test data only while live publishing is OFF).
      </p>
    </div>
  );
}

/** Tenant-wide kill switch (human tenant_admin with a tenant-wide scope; the backend decides). */
function TenantKill({ block }: { block: string | null }) {
  const act = useAction();
  const [dialog, setDialog] = useState<boolean | null>(null);
  return (
    <div className="stack" data-testid="wa-kill-tenant">
      <div className="btn-row">
        <button type="button" className="btn btn-sm btn-danger" data-testid="wa-kill-engage" disabled={!!block || act.busy} onClick={() => setDialog(true)}>
          Engage client kill switch
        </button>
        <button type="button" className="btn btn-sm" data-testid="wa-kill-release" disabled={!!block || act.busy} onClick={() => setDialog(false)}>
          Release client kill switch
        </button>
      </div>
      <ActionStatus a={act} testId="wa-kill" />
      {dialog !== null ? (
        <ReasonDialog
          title={dialog ? "Stop WhatsApp for this whole client?" : "Release the client-wide WhatsApp kill switch?"}
          confirmLabel={dialog ? "Engage kill switch" : "Release kill switch"}
          tone={dialog ? "danger" : "primary"}
          busy={act.busy}
          testId="wa-kill-dialog"
          onCancel={() => setDialog(null)}
          onConfirm={(reason) => {
            const engaged = dialog;
            setDialog(null);
            void act.run(async () => {
              const k = await whatsappApi.killSwitch({ scope: "tenant", engaged, reason });
              return `Client kill switch ${k.engaged ? "engaged" : "released"}${k.pushed_to_gateway ? ` (pushed to the gateway for ${k.pushed_to_gateway.length} account(s))` : ""}.`;
            });
          }}
        >
          <p>The database switch is authoritative and checked before every send; jobs hit by it are HELD. Releasing it does not resend anything.</p>
        </ReasonDialog>
      ) : null}
      {block ? null : (
        <Notice tone="info" icon="info">
          Only an administrator of the whole client may switch this for all brands. An account that is limited to one brand is refused.
        </Notice>
      )}
    </div>
  );
}
