"use client";

/**
 * /platform/guardian and /platform/guardian/capacity (Mission 45, T22 and T28): when the checks last ran, what they measured
 * and what warns. A value nobody could read says "not known"; when the checks do not run, the page says that first.
 */
import Link from "next/link";
import { Fragment, useCallback } from "react";
import type { GuardianAlertList, GuardianMeasurement, GuardianOverview as Overview, GuardianPass } from "../../contracts/generated";
import { formatUtc, relativeTime } from "../../lib/format";
import { guardianApi, valueText, type State } from "../../lib/guardian-ops-client";
import type { ApiMode } from "../../lib/mode";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { AssignPerson } from "./AssignPerson";
import { EventKeeping } from "./EventKeeping";
import { ActionStatus, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { EmptyState, Notice } from "../ui/primitives";
import { Card, GuardianFrame, StateBadge } from "./GuardianFrame";

const NAME: Record<string, string> = {
  memory_used: "Memory in use", disk_used: "Disk in use", waiting: "Runs that wait", running: "Runs at work", waiting_oldest: "Longest wait", workers: "Workers", queue_age: "An order waits for a worker",
  stuck_work: "Runs without progress", failed_work: "Runs that failed in the last day", collection: "Sources that are not read in time",
  watchdog_alive: "Watchdog", watchdog_challenge: "Watchdog: last weekly challenge", unusual_look: "Unusual figures of the day", event_keeping: "Old events removed",
  handoffs_complete: "Steps handed over completely", effects_twice: "Posts made twice",
  backup_age: "Age of the newest backup", restore_check: "Last restore check", restore_time: "Time a restore takes", backup_away: "Copy away from the server", runway_days: "Balance lasts",
};
const SERVER = ["memory_used", "disk_used", "workers", "queue_age", "running", "waiting", "waiting_oldest"];

function said(m: GuardianMeasurement): string | null {
  const t = m.detail.text ?? m.detail.reason;
  if (m.measure === "disk_used" && typeof m.detail.full_in_days === "number") return `At this speed it is full in about ${m.detail.full_in_days} days.`;
  return typeof t === "string" ? t : null;
}

export function Checks({ pass }: { pass: GuardianPass }) {
  if (!pass.at) return <Notice tone="warn"><span data-testid="checks-state" data-running="false">The checks have never run here. Nothing on these pages is measured yet. They run by themselves while the core worker runs.</span></Notice>;
  if (!pass.running) return <Notice tone="bad"><span data-testid="checks-state" data-running="false">The checks have not run since {formatUtc(pass.at)}. What you see is old and counts as not known. Start the core worker.</span></Notice>;
  return (
    <Notice tone={pass.failed ? "warn" : "ok"}>
      <span data-testid="checks-state" data-running="true">
        Checked {relativeTime(pass.at)}, every {pass.every_minutes} minutes.{pass.failed ? ` ${pass.failed} check(s) could not run; see the alerts.` : ""}
      </span>
    </Notice>
  );
}

export function Measured({ items }: { items: GuardianMeasurement[] }) {
  if (!items.length) return <EmptyState icon="clock" title="Nothing measured yet">The first check fills this list.</EmptyState>;
  return (
    <div className="table-wrap" tabIndex={0} role="region" aria-label="Measured values">
      <table className="data-table">
        <thead><tr><th scope="col">What</th><th scope="col">Value</th><th scope="col">State</th><th scope="col">Measured</th></tr></thead>
        <tbody>
          {items.map((m) => (
            <tr key={`${m.measure}-${m.subject}`} data-testid="measurement" data-measure={m.measure} data-state={m.state}>
              <th scope="row">{NAME[m.measure] ?? m.measure}<div className="small muted">{m.measure === "runway_days" || m.measure === "queue_age" || m.measure.endsWith("_used") ? m.subject : null}</div></th>
              <td data-label="Value"><div>{m.measure === "runway_days" && m.value === null && m.state === "ok" ? "nothing used" : valueText(m.value, m.unit)}{said(m) ? <div className="small muted">{said(m)}</div> : null}</div></td>
              <td data-label="State"><div><StateBadge state={m.state} /></div></td>
              <td data-label="Measured" className="small"><div>{relativeTime(m.measured_at)}{m.old ? " · too old" : ""}<div className="muted">{m.source}</div></div></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Workers that answered, from the text of the measurement ("core=1 scheduler=1 media=0"). null: nobody could ask. */
function workersOf(m: GuardianMeasurement | undefined, role: string): number | null {
  const n = m && m.value !== null && !m.old && typeof m.detail.text === "string" ? new RegExp(`\\b${role}=(\\d+)`).exec(m.detail.text) : null;
  return n ? Number(n[1]) : null;
}

/** The three servers of the plan. A server that sends no values is not known, never good. */
function Servers({ items }: { items: GuardianMeasurement[] }) {
  const get = (k: string) => items.find((m) => m.measure === k);
  const [memory, disk, workers] = [get("memory_used"), get("disk_used"), get("workers")];
  const count = (role: string) => workersOf(workers, role);
  const say = (n: number | null) => (n === null ? "not known" : n === 0 ? "none runs" : String(n));
  const rank: State[] = ["ok", "unknown", "warning", "critical"];
  const worst = (s: State[]) => s.reduce((a, b) => (rank.indexOf(b) > rank.indexOf(a) ? b : a), "ok" as State);
  const ofWorkers = (n: number | null): State => (n === null ? "unknown" : n === 0 ? "critical" : "ok");
  const now = (m: GuardianMeasurement | undefined) => (m && !m.old ? valueText(m.value, m.unit) : "not known");
  const list: { key: string; name: string; state: State; rows: [string, string][]; note: string }[] = [
    { key: "core", name: "Core server", state: worst([memory?.state ?? "unknown", disk?.state ?? "unknown", ofWorkers(count("core")), ofWorkers(count("scheduler"))]), rows: [["Memory in use", now(memory)], ["Disk in use", now(disk)], ["Core workers", say(count("core"))], ["Workers for schedules", say(count("scheduler"))]], note: "The application, its database and the order of the work." },
    { key: "data", name: "Data server", state: "unknown", rows: [["Memory in use", "not reported"], ["Disk in use", "not reported"]], note: "No data server reports here yet." },
    { key: "media", name: "Media server", state: count("media") === 0 ? "critical" : "unknown", rows: [["Media workers", say(count("media"))], ["Memory in use", "not reported"], ["Disk in use", "not reported"]], note: "Pictures and videos. A media worker has no way to the database, so only its sign of life is known here." },
  ];
  return (
    <Card id="servers" title="The three servers" sub="When they share one machine, the values of the core server are the values of all three.">
      <div className="grid grid-3">
        {list.map((s) => (
          <div key={s.key} className="card card-pad stack" data-testid="server" data-server={s.key} data-state={s.state}>
            <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap" }}><h3 style={{ margin: 0 }}>{s.name}</h3><StateBadge state={s.state} /></div>
            <dl className="kv small">{s.rows.map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{v}</dd></Fragment>)}</dl>
            <p className="small muted" style={{ margin: 0 }}>{s.note}</p>
          </div>
        ))}
      </div>
    </Card>
  );
}

function Alerts({ mode }: { mode: ApiMode }) {
  const list = useSandbox<GuardianAlertList>(mode, guardianApi.alerts);
  const act = useAction();
  usePoll(list.poll, 30_000, true);
  return (
    <Card id="alerts" title="Open alerts" sub="Each trouble once. It goes away by itself when a check finds that it is gone.">
      <ActionStatus a={act} testId="alert" />
      <SectionGate state={list.state} retry={list.retry} what="The alerts" testId="alerts-state">
        {(d) =>
          d.items.length ? (
            <ul className="list">
              {d.items.map((a) => (
                <li key={a.alert_id} className="list-row" data-testid="alert" data-kind={a.kind} style={{ flexWrap: "wrap" }}>
                  <StateBadge state={a.severity === "info" ? "ok" : a.severity} label={a.severity === "info" ? "Note" : undefined} />
                  <div className="grow" style={{ minWidth: 220 }}>
                    <div className="list-title" style={{ whiteSpace: "normal" }}>{a.link ? <Link href={a.link}>{a.title}</Link> : a.title}</div>
                    <div className="list-sub" style={{ whiteSpace: "normal" }}>{a.detail} {a.action}</div>
                    <div className="small muted">
                      {a.tenant_id === "platform-operator" ? "Platform" : a.tenant_id}{a.brand_id ? ` · ${a.brand_id}` : ""} · since {formatUtc(a.first_seen_at)} · {a.seen_by ? `seen by ${a.seen_by}` : `${a.notify_count} notice(s), nobody has seen it`}
                    </div>
                  </div>
                  {a.seen_by ? null : (
                    <button type="button" className="btn btn-sm" disabled={act.busy} data-testid="alert-seen" onClick={() => void act.run(async () => { await guardianApi.seen(a.alert_id); list.refresh(); return "Recorded that you have seen it. It stays open until the trouble is gone."; })}>
                      I have seen it
                    </button>
                  )}
                  <Link className="btn btn-sm" href={`/platform/guardian/incidents?alert=${encodeURIComponent(a.alert_id)}${a.tenant_id === "platform-operator" ? "" : `&client=${encodeURIComponent(a.tenant_id)}`}`} data-testid="alert-incident">Make it an incident…</Link>
                  <details className="small" style={{ flexBasis: "100%" }} data-testid="alert-person">
                    <summary>Who takes care of it</summary>
                    <AssignPerson kind="alert" refId={a.alert_id} tenant={a.tenant_id} />
                  </details>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState icon="check" title="No open alert" />
          )
        }
      </SectionGate>
    </Card>
  );
}

export function GuardianOverviewView({ mode, server = false }: { mode: ApiMode; server?: boolean }) {
  const load = useCallback(() => guardianApi.overview(), []);
  const o = useSandbox<Overview>(mode, load);
  const act = useAction();
  usePoll(o.poll, 30_000, mode === "connected-sandbox");
  return (
    <GuardianFrame
      mode={mode}
      section={server ? "capacity" : ""}
      title={server ? "Server and workers" : "What needs attention"}
      subtitle={server ? "Memory, disk, workers and waiting work, as the system itself reports them." : "What ends soon, what does not work and what waits. Everything here is measured or entered with a proof."}
      actions={
        <button type="button" className="btn" disabled={act.busy || mode === "offline-demo"} data-testid="checks-run" onClick={() => void act.run(async () => { const p = await guardianApi.runChecks(); o.refresh(); return p.failed ? `Checked. ${p.failed} check(s) could not run.` : "Checked."; })}>
          {act.busy ? "Checking…" : "Check now"}
        </button>
      }
    >
      <ActionStatus a={act} testId="checks" />
      <SectionGate state={o.state} retry={o.retry} what="The measured values" testId="overview-state" rows={3}>
        {(d) => (
          <div className="stack">
            <Checks pass={d.checks} />
            {server ? <Servers items={d.measurements} /> : <Alerts mode={mode} />}
            <Card id="measured" title="Measured values" sub={server ? "Warning from 80 % of the memory and 75 % of the disk, when three measurements in a row agree." : undefined}>
              <Measured items={d.measurements.filter((m) => !server || SERVER.includes(m.measure))} />
            </Card>
            {server ? <EventKeeping mode={mode} /> : null}
          </div>
        )}
      </SectionGate>
    </GuardianFrame>
  );
}
