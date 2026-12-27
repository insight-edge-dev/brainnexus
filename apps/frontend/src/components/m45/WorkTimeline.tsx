"use client";

/** What happened, in order: alerts, incidents, stops, takeovers and who was given what (Mission 45). Only stored entries. */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { WorkEvent, WorkTimelineOut } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { humanize } from "../../lib/format";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { localText, workApi } from "../../lib/work-client";
import { SectionGate } from "../m41/common";
import { EmptyState, Notice } from "../ui/primitives";

const PART: Record<WorkEvent["part"], string> = { alert: "Alert", incident: "Incident", stop: "Stop", piece: "Takeover", given: "Person" };
const EVENT: Record<string, string> = {
  "alert.opened": "New alert", "alert.notified": "Notice sent", "alert.raised": "Alert is more serious now", "alert.lowered": "Alert is less serious now", "alert.seen": "A person has seen the alert", "alert.resolved": "The trouble is gone",
  "incident.opened": "Incident opened", "incident.work_stopped": "Work stopped because of the incident", "incident.note": "Note", "incident.repaired": "Repair reported; it is not checked yet", "incident.repair_refused": "The repair did not hold", "incident.work_released": "Work may go on", "incident.closed": "Repair checked, incident closed",
  "stop.stopped": "Work stopped", "stop.resumed": "Work may go on", "piece.taken": "A person took over the piece", "piece.edited": "The words were changed", "piece.reassigned": "Passed on to another person", "piece.evidence_added": "Evidence added", "piece.handed_back": "Handed back",
  "given.given": "Given to a person", "given.done": "Done", "given.returned": "Given back",
};
const LEVEL: Record<string, string> = { global: "All clients", tenant: "The whole client", brand: "One brand", platform: "One platform", provider: "One provider" };
export const entryText = (e: Pick<WorkEvent, "part" | "event">): string => EVENT[`${e.part}.${e.event}`] ?? humanize(e.event);

function hrefOf(e: WorkEvent, admin: boolean): string | null {
  if (e.part === "incident") return admin ? `/platform/guardian/incidents/${encodeURIComponent(e.ref)}?client=${encodeURIComponent(e.tenant_id)}` : null;
  return e.link;
}

export function WorkTimeline({ mode, tenant, admin }: { mode: ApiMode; tenant: string | null; admin: boolean }) {
  const [days, setDays] = useState(7);
  const [part, setPart] = useState<WorkEvent["part"] | "">("");
  const load = useCallback(() => workApi.timeline(days, tenant), [days, tenant]);
  const t = useSandbox<WorkTimelineOut>(mode, load);
  usePoll(t.poll, 30_000, !!t.state.data);
  return (
    <section className="card" aria-labelledby="timeline-h" data-testid="timeline">
      <div className="card-head">
        <h2 id="timeline-h">What happened</h2>
        <span className="btn-row" role="group" aria-label="Period">
          {[1, 7, 30].map((n) => (
            <button key={n} type="button" className="btn btn-sm" aria-pressed={days === n} onClick={() => setDays(n)} data-testid={`timeline-${n}`}>{n === 1 ? "1 day" : `${n} days`}</button>
          ))}
        </span>
      </div>
      <div className="toolbar" style={{ flexWrap: "wrap" }} role="group" aria-label="Kind">
        {(["", "alert", "incident", "stop", "piece", "given"] as const).map((k) => (
          <button key={k} type="button" className="btn btn-sm btn-ghost" aria-pressed={part === k} onClick={() => setPart(k)} data-testid={`timeline-part-${k || "all"}`}>{k ? PART[k] : "Everything"}</button>
        ))}
      </div>
      <SectionGate state={t.state} retry={t.retry} what="What happened" testId="timeline-state">
        {(d) => {
          const items = part ? d.items.filter((e) => e.part === part) : d.items;
          return (
            <>
              {t.lost ? <div className="card-body"><Notice tone="warn">No connection. Newer entries are missing here.</Notice></div> : null}
              {items.length === 0 ? (
                <EmptyState title={`Nothing recorded in ${d.days === 1 ? "the last day" : `the last ${d.days} days`}`} testId="timeline-empty" />
              ) : (
                <ol className="list" style={{ listStyle: "none", margin: 0, padding: 0 }}>
                  {items.map((e, i) => {
                    const href = hrefOf(e, admin);
                    const title = e.part === "stop" ? (LEVEL[e.title] ?? e.title) : e.title;
                    return (
                      <li key={`${e.at}-${e.ref}-${i}`} className="list-row" data-testid="timeline-entry" data-part={e.part} data-event={e.event} style={{ flexWrap: "wrap", alignItems: "flex-start" }}>
                        <time className="small muted nowrap" dateTime={e.at} style={{ minWidth: 130 }}>{localText(e.at)}</time>
                        <span className={`badge ${e.severity === "critical" ? "badge-bad" : e.severity === "warning" ? "badge-warn" : "badge-neutral"}`}>{PART[e.part]}</span>
                        <span className="grow" style={{ minWidth: 220 }}>
                          <span className="list-title" style={{ whiteSpace: "normal" }}>{entryText(e)}{title ? <>: {href ? <Link href={href}>{title}</Link> : title}</> : null}</span>
                          <span className="list-sub" style={{ whiteSpace: "normal", display: "block" }}>
                            {[admin ? (e.client_name ?? e.tenant_id) : null, e.brand_id, e.by_program ? "by the system" : `by ${e.actor}`].filter(Boolean).join(" · ")}{e.note ? ` · ${e.note}` : ""}
                          </span>
                        </span>
                      </li>
                    );
                  })}
                </ol>
              )}
              {d.more ? <p className="card-body small muted">There is more in this period. Choose a shorter one to see everything.</p> : null}
            </>
          );
        }}
      </SectionGate>
    </section>
  );
}
