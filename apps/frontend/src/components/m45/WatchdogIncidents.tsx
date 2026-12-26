"use client";

/**
 * The open incidents of the independent watchdog, in plain words (Mission 45). A platform administrator can acknowledge one
 * with a reason: a record that a person saw it. The watchdog is a separate program that the app can only read, so its
 * incident stays open there until a named person closes it with its own command; this page says both.
 */
import { useCallback, useState } from "react";
import type { IncidentAckList, WatchdogFreezeOut, WatchdogIncidentOut } from "../../contracts/generated";
import { formatUtc, humanize } from "../../lib/format";
import { healthApi } from "../../lib/health-client";
import { partName } from "../../lib/part-names";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { Icon } from "../ui/Icon";
import { Notice } from "../ui/primitives";

const KIND: Record<string, string> = { STALE_HEARTBEAT: "did not answer the watchdog in time" };

export function WatchdogIncidents({ incidents, freezes, canAcknowledge }: { incidents: WatchdogIncidentOut[]; freezes: WatchdogFreezeOut[]; canAcknowledge: boolean }) {
  const load = useCallback((): Promise<IncidentAckList | null> => (canAcknowledge ? healthApi.acknowledgements() : Promise.resolve(null)), [canAcknowledge]);
  const acks = useSandbox<IncidentAckList | null>("connected-sandbox", load);
  const [target, setTarget] = useState<WatchdogIncidentOut | null>(null);
  const a = useAction();
  const seen = new Map((acks.state.data?.items ?? []).map((x) => [x.incident_id, x]));
  const recovered = incidents.filter((i) => i.service_recovered).length;
  return (
    <div data-testid="watchdog-incidents" data-count={incidents.length} className="stack">
      <h3 style={{ margin: "4px 0 0" }}>Open incidents ({incidents.length})</h3>
      {incidents.length === 0 ? (
        <p className="small muted" style={{ margin: 0 }}>No open incident reported.</p>
      ) : (
        <>
          <Notice tone={recovered === incidents.length ? "info" : "warn"}>
            <span data-testid="watchdog-meaning">
              {recovered === incidents.length
                ? "The service works again. The incident stays listed because a named person has to close it; it does not mean that something is broken now."
                : "At least one service has not answered since. Check that it is running before you acknowledge anything."}
            </span>
          </Notice>
          <ul className="list">
            {incidents.map((i) => {
              const ack = seen.get(i.incident_id);
              return (
                <li key={i.incident_id} className="list-row" data-testid="watchdog-incident" data-severity={i.severity} data-seen={ack ? "yes" : "no"} style={{ flexWrap: "wrap" }}>
                  <span className="svc-icon"><Icon name="alert" size={16} /></span>
                  <div className="grow" style={{ minWidth: 200 }}>
                    <div className="list-title" style={{ whiteSpace: "normal" }}>
                      {partName(i.service_id)}: {KIND[i.kind] ?? humanize(i.kind)} · {i.service_recovered ? "works again" : "not working again yet"}
                    </div>
                    <div className="list-sub" style={{ whiteSpace: "normal" }}>
                      since {formatUtc(i.opened_at)} · {i.severity} · {i.acknowledged ? "acknowledged at the watchdog" : "not acknowledged at the watchdog"}
                      {ack ? (
                        <span data-testid="incident-seen">
                          {" "}· seen by {ack.acknowledged_by} on {formatUtc(ack.acknowledged_at)}: “{ack.reason}”
                        </span>
                      ) : null}
                    </div>
                  </div>
                  {canAcknowledge && !ack && acks.state.status === "ok" ? (
                    <button type="button" className="btn btn-sm" data-testid="incident-acknowledge" disabled={a.busy} onClick={() => (a.reset(), setTarget(i))}>
                      I have seen this…
                    </button>
                  ) : null}
                </li>
              );
            })}
          </ul>
          {canAcknowledge ? (
            <details className="small" data-testid="incident-close-how">
              <summary>How an incident is closed</summary>
              <p style={{ margin: "6px 0" }}>
                The watchdog is a separate program, so that it still works when this app does not. The app can read it but not change it. Once the service works again, a person with access to the server closes the incident there:
              </p>
              <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", margin: 0 }}>python -m brain_nexus.analytics.watchdog reset INCIDENT --actor &quot;Full Name&quot; --reason &quot;…&quot; --state FILE{"\n"}./dev.sh watchdog reset INCIDENT --actor &quot;Full Name&quot; --reason &quot;…&quot;   (development computer)</pre>
              <p style={{ margin: "6px 0 0" }}>INCIDENT is {incidents.map((i) => i.incident_id).join(" or ")}.</p>
            </details>
          ) : (
            <p className="small muted" style={{ margin: 0 }}>A platform administrator can record here that an incident was seen.</p>
          )}
        </>
      )}
      <ActionStatus a={a} testId="incident" />
      {canAcknowledge && acks.state.status === "error" ? <p className="small muted">What was seen before could not be loaded: {acks.state.error?.message}</p> : null}
      {freezes.length > 0 ? (
        <Notice tone="warn" icon="lock">
          <span data-testid="watchdog-freezes">
            While an incident is open, the watchdog recommends to wait with publishing, planning and approvals ({freezes.map((f) => `${f.scope} since ${formatUtc(f.frozen_at)}`).join("; ")}), and the AI brain does not suggest to resume failed work. Nothing in the app is switched off by it.
          </span>
        </Notice>
      ) : null}
      {target ? (
        <ReasonDialog
          title="Record that you have seen this incident?"
          confirmLabel="Record it"
          minLength={5}
          reasonLabel="What happened, and why it needs nothing more now (recorded in the audit trail)"
          busy={a.busy}
          testId="incident-dialog"
          onCancel={() => setTarget(null)}
          onConfirm={(reason) =>
            void a
              .run(async () => {
                await healthApi.acknowledge({ incident_id: target.incident_id, reason });
                acks.refresh();
                return "Recorded. The incident stays open at the watchdog until a person closes it there.";
              })
              .then(() => setTarget(null))
          }
        >
          <p>
            {partName(target.service_id)}: {KIND[target.kind] ?? humanize(target.kind)}, since {formatUtc(target.opened_at)}. {target.service_recovered ? "It works again." : "It has not answered since."}
          </p>
          <p>This records your name and your reason. It repairs nothing and does not close the incident at the watchdog.</p>
        </ReasonDialog>
      ) : null}
    </div>
  );
}
