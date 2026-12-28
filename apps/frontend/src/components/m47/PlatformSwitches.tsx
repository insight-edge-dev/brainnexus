"use client";

/**
 * Which platform is open (Mission 47): for everybody and for one client. GET /platforms/switches · POST /platforms/switches/{platform}.
 * Only the Super Admin sees it. The running application obeys at once; one that has no connection yet is shown with what it needs and cannot be opened.
 */
import { useCallback, useId, useState } from "react";
import type { ClientList, PlatformSwitchItem, PlatformSwitchesView } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import { platformApi } from "../../lib/multiclient-client";
import { platformsApi } from "../../lib/platforms-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ReasonDialog, clientLabel, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { StateTag } from "../ui/kit";

const LIVE = "connected-sandbox" as const;

export function PlatformSwitches() {
  const id = useId();
  const [client, setClient] = useState("");
  const clients = useSandbox<ClientList>(LIVE, useCallback(() => platformApi.clients({ limit: 100 }), []));
  const r = useSandbox<PlatformSwitchesView>(LIVE, useCallback(() => platformsApi.switches(client || null), [client]));
  const act = useAction();
  const [ask, setAsk] = useState<{ x: PlatformSwitchItem; open: boolean } | null>(null);
  const picked = clients.state.data?.items.find((c) => c.tenant_id === client);
  const name = picked ? clientLabel(picked) : client;
  const where = client ? `for ${name}` : "for everybody";
  const of = (x: PlatformSwitchItem) => (client ? x.client! : x.installation);
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid="platform-switches">
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>Open and close a platform</h2>
          <p>Closing stops everything that goes out there at once. What waits stays and goes on when it is open again.</p>
        </div>
        <div className="field">
          <label htmlFor={`${id}-c`}>For</label>
          <select id={`${id}-c`} className="select" data-testid="switch-client" value={client} onChange={(e) => (act.reset(), setClient(e.target.value))}>
            <option value="">Everybody</option>
            {(clients.state.data?.items ?? []).map((c) => (
              <option key={c.tenant_id} value={c.tenant_id}>{clientLabel(c)}</option>
            ))}
          </select>
        </div>
      </div>
      <div className="card-body stack">
        <ActionStatus a={act} testId="switch" />
        <SectionGate state={r.state} retry={r.retry} what="The platforms" testId="switches-state">
          {(d) => (
            <>
              <ul className="list">
                {d.items.map((x) => {
                  const s = of(x);
                  const above = !!client && !x.installation.open && x.can_open;
                  return (
                    <li key={x.platform} className="list-row" style={{ flexWrap: "wrap" }} data-testid="switch-row" data-platform={x.platform} data-open={String(x.open)}>
                      <StateTag state={x.open ? "observed" : x.can_open ? "paused" : "unavailable"}>{x.open ? "Open" : x.can_open ? "Closed" : "Not available yet"}</StateTag>
                      <div className="grow" style={{ minWidth: 220 }}>
                        <div className="list-title">{x.label}</div>
                        <div className="list-sub" style={{ whiteSpace: "normal" }}>
                          {x.can_open ? (above ? "Closed for everybody. " : "") : `It stays closed. Missing: ${x.needs}`}
                          {x.can_open && s.set_by && s.created_at ? `${s.open ? "Opened" : "Closed"} ${where} by ${s.set_by} on ${formatUtc(s.created_at)}: ${s.reason}` : x.can_open ? "Part of the agreed scope." : null}
                        </div>
                      </div>
                      {x.can_open ? (
                        <button type="button" className={`btn btn-sm ${s.open ? "btn-danger" : "btn-primary"}`} data-testid="switch-set" disabled={act.busy} onClick={() => (act.reset(), setAsk({ x, open: !s.open }))}>
                          {s.open ? "Close" : "Open"} {where}…
                        </button>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
              {d.history.length ? (
                <details className="small" data-testid="switch-history">
                  <summary>What was changed ({d.history.length})</summary>
                  <ol>
                    {d.history.map((h) => (
                      <li key={`${h.level}-${h.platform}-${h.version}`}>
                        {formatUtc(h.created_at)}: {d.items.find((x) => x.platform === h.platform)?.label} {h.open ? "opened" : "closed"} {h.level === "client" ? `for ${name}` : "for everybody"} by {h.set_by}. {h.reason}
                      </li>
                    ))}
                  </ol>
                </details>
              ) : null}
            </>
          )}
        </SectionGate>
      </div>
      {ask ? (
        <ReasonDialog
          title={`${ask.open ? "Open" : "Close"} ${ask.x.label} ${where}?`}
          confirmLabel={ask.open ? "Open it" : "Close it"}
          tone={ask.open ? "primary" : "danger"}
          busy={act.busy}
          minLength={5}
          testId="switch-dialog"
          onCancel={() => setAsk(null)}
          onConfirm={(reason) =>
            void act
              .run(async () => {
                await platformsApi.setSwitch(ask.x.platform, { tenant_id: client || null, open: ask.open, reason, expected_version: of(ask.x).version });
                return `${ask.x.label} is ${ask.open ? "open" : "closed"} ${where} now.`;
              })
              .then(() => {
                setAsk(null);
                r.refresh();
              })
          }
        >
          <p>
            {ask.open
              ? "Posts that waited can go out again. Every approval and limit counts as before."
              : "Nothing more goes out there, also an upload that is running now stops. No channel is disconnected and nothing is deleted."}
          </p>
        </ReasonDialog>
      ) : null}
    </section>
  );
}
