"use client";

/**
 * Mission 41 lane H (RC4 QA501-Q03-03 owner toggles, T15; sandbox, pre-T00): the cockpit panel that shows, for every
 * governed scope of the client (the client, its brands, the real provider routes, the publishing platforms and the
 * automations), four DISTINCT states as the backend computed them: requested (the owner's ON/OFF record), approved
 * (the independent approval record), staged (staged limits / canary / staging authorization) and live (the
 * effective state from records, env flags and kill switches). Missing data reads "not reported".
 *
 * OFF and ON are explicit human actions with a scope and a reason (POST /owner-toggles, Idempotency-Key). OFF cancels
 * the scope's queued work and releases its unused reservations (the evidence is shown); ON records the request only
 * and never makes anything live. The backend refuses anyone but a human client administrator.
 */
import { useCallback, useId, useState } from "react";
import type { OwnerToggleEvent, OwnerToggleStatus, ToggleScopeState } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import {
  approvedText,
  effectsText,
  lhKey,
  liveText,
  liveTone,
  ownerTogglesApi,
  requestedText,
  requestedTone,
  scopeValue,
  stagedText,
  toggleBody,
  toggleFormErrors,
} from "../../lib/owner-toggles";
import { flagText } from "../../lib/reported";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { FormErrors, useActorRoles } from "../forms/shared";
import { RoleNote, useAction } from "../m37/common";
import { LdStatus, ToneBadge } from "../m41ld/common";
import { Notice } from "../ui/primitives";

export function OwnerTogglesPanel({ brandId }: { brandId: string }) {
  const load = useCallback(() => ownerTogglesApi.status({ brand_id: brandId }), [brandId]);
  const { state, refresh } = useSandbox<OwnerToggleStatus>("connected-sandbox", load);
  const s = state.data;
  const env = s?.env ?? {};
  return (
    <section className="card" data-testid="owner-toggles" aria-labelledby="owner-toggles-h">
      <div className="card-head">
        <div>
          <h2 id="owner-toggles-h">Owner toggles</h2>
          <p>
            Requested, approved, staged and live are separate records and are never merged: an owner request approves nothing, and ON never makes anything live by itself.
          </p>
        </div>
      </div>
      <div className="card-body stack">
        {state.status === "error" && state.error ? (
          <Notice tone={state.error.status === 403 ? "warn" : "bad"}>
            Owner toggles: {state.error.message} (<code>{state.error.error_code}</code>)
          </Notice>
        ) : !s ? (
          <p className="small muted">Reading the owner toggles…</p>
        ) : (
          <>
            <p className="small" data-testid="owner-toggles-env">
              Real execution {flagText(typeof env.real_execution_enabled === "boolean" ? env.real_execution_enabled : null)} · staging shutdown{" "}
              {flagText(typeof env.staging_shutdown === "boolean" ? env.staging_shutdown : null)} · as of <time dateTime={s.generated_at}>{formatUtc(s.generated_at)}</time>
            </p>
            <ToggleTable rows={s.scopes} />
            <ToggleForm rows={s.scopes} tenantId={s.tenant_id} onDone={refresh} />
            <EventList events={s.events} />
            <ul className="small muted" style={{ margin: 0, paddingLeft: "1.1rem" }} data-testid="owner-toggles-rules">
              {s.rules.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
          </>
        )}
      </div>
    </section>
  );
}

function ToggleTable({ rows }: { rows: ToggleScopeState[] }) {
  if (rows.length === 0) return <p className="small muted">No governed scope reported.</p>;
  return (
    <div className="table-wrap">
      <table data-testid="owner-toggles-table">
        <thead>
          <tr>
            <th scope="col">Scope</th>
            <th scope="col">Requested (owner)</th>
            <th scope="col">Approved (record)</th>
            <th scope="col">Staged</th>
            <th scope="col">Live (effective)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={scopeValue(r.scope)} data-testid="toggle-row" data-kind={r.scope.kind} data-scope={scopeValue(r.scope)} data-live={r.live.state}>
              <td className="cell-title">
                {r.scope.label}
                <div className="cell-sub">
                  {r.scope.kind}
                  {r.scope.brand_id ? ` · ${r.scope.brand_id}` : ""}
                </div>
              </td>
              <td className="small" data-testid="toggle-requested">
                <ToneBadge tone={requestedTone(r.requested)}>{r.requested.effective === "NOT_RECORDED" ? "not recorded" : r.requested.effective}</ToneBadge>
                <div className="cell-sub">{requestedText(r.requested)}</div>
              </td>
              <td className="small" data-testid="toggle-approved">
                {approvedText(r.approved)}
              </td>
              <td className="small" data-testid="toggle-staged">
                {stagedText(r.staged)}
              </td>
              <td className="small" data-testid="toggle-live">
                <ToneBadge tone={liveTone(r.live)}>{r.live.state.replace(/_/g, " ")}</ToneBadge>
                <div className="cell-sub">{liveText(r.live)}</div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ToggleForm({ rows, tenantId, onDone }: { rows: ToggleScopeState[]; tenantId: string; onDone: () => void }) {
  const id = useId();
  const [scope, setScope] = useState<string>("");
  const [reason, setReason] = useState("");
  const a = useAction();
  const block = roleBlock(useActorRoles("connected-sandbox"), ROLE_REQUIREMENTS.ownerToggle);
  const row = rows.find((r) => scopeValue(r.scope) === scope) ?? null;
  const errors = toggleFormErrors(reason, row ? scope : null);
  const send = (requested: "ON" | "OFF") =>
    a.run(async () => {
      if (!row) return null;
      const ev = await ownerTogglesApi.set(toggleBody(row.scope, requested, reason, tenantId), lhKey(`toggle-${requested.toLowerCase()}`));
      onDone();
      setReason("");
      return `${requested} recorded for ${ev.scope}: ${effectsText(ev.effects, ev.requested)}.`;
    });
  return (
    <form
      className="stack"
      data-testid="owner-toggles-form"
      onSubmit={(e) => {
        e.preventDefault();
      }}
    >
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-s`}>Scope</label>
          <select id={`${id}-s`} className="select" value={scope} onChange={(e) => setScope(e.target.value)} data-testid="owner-toggles-scope">
            <option value="">Choose a scope…</option>
            {rows.map((r) => (
              <option key={scopeValue(r.scope)} value={scopeValue(r.scope)}>
                {r.scope.label}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-r`}>Reason (recorded with your name)</label>
          <input id={`${id}-r`} className="input" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} data-testid="owner-toggles-reason" />
        </div>
      </div>
      <FormErrors errors={scope || reason ? errors : []} testId="owner-toggles-errors" />
      <LdStatus a={a} testId="owner-toggles" />
      <div className="btn-row">
        <button type="button" className="btn btn-sm btn-danger" disabled={!!block || a.busy || errors.length > 0} onClick={() => send("OFF")} data-testid="owner-toggles-off">
          Turn OFF
        </button>
        <button type="button" className="btn btn-sm" disabled={!!block || a.busy || errors.length > 0} onClick={() => send("ON")} data-testid="owner-toggles-on">
          Record ON request
        </button>
        <RoleNote reason={block} testId="owner-toggles-role" />
      </div>
      <p className="small muted" style={{ margin: 0 }}>
        OFF cancels queued runs, pauses schedules, cancels unstarted publication jobs and releases unused spend reservations of the scope; work already in flight is refused at its next gate. History is never deleted. Only a human client administrator may record a toggle.
      </p>
    </form>
  );
}

function EventList({ events }: { events: OwnerToggleEvent[] }) {
  if (events.length === 0)
    return (
      <p className="small muted" data-testid="owner-toggles-events-empty">
        No owner toggle recorded for this scope.
      </p>
    );
  return (
    <ul className="list" data-testid="owner-toggles-events">
      {events.slice(0, 10).map((e) => (
        <li key={e.event_id} className="list-row" style={{ padding: "0.35rem 0" }}>
          <div className="grow">
            <div className="list-title">
              <ToneBadge tone={e.requested === "OFF" ? "bad" : "ok"}>{e.requested}</ToneBadge> {e.scope}
            </div>
            <div className="list-sub">
              {e.actor_id} · {formatUtc(e.created_at)} · {e.reason} · {effectsText(e.effects, e.requested)}
            </div>
          </div>
        </li>
      ))}
    </ul>
  );
}
