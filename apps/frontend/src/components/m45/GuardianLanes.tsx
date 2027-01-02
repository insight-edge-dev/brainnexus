"use client";

/** Links, connections, ended approvals and rights, and the queue of work (Mission 45, T26, T27, RL08 and T09). The same pages serve the Super Admin and a client's team. */
import Link from "next/link";
import { useState } from "react";
import type { EndingList, EndItem, EndReportIn, GuardianConnectionList, GuardianLinkList, LinkContent, LinkSearch, PriorityIn, QueueItem, QueueView, RefusedRequestList } from "../../contracts/generated";
import { formatUtc, platformLabel, relativeTime } from "../../lib/format";
import { guardianApi, STATE_BADGE } from "../../lib/guardian-ops-client";
import type { ApiMode } from "../../lib/mode";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionError, ActionStatus, ReasonDialog, useAction } from "../m37/common";
import { SectionGate } from "../m41/common";
import { PageLook } from "../m46/PageLook";
import { EmptyState, Notice } from "../ui/primitives";
import { Card, GuardianFrame, StateBadge } from "./GuardianFrame";

type Props = { mode: ApiMode; client?: boolean };

/** What the page says to search engines, as it was read. It never stops a post. */
function searchText(s: LinkSearch): string {
  if (s.state === "unknown") return `Search engines: not known now, last read ${relativeTime(s.read_at)}`;
  const file = s.robots_read ? "" : " The file robots.txt could not be read.";
  return (s.points.length ? `Search engines: ${s.points.join("; ")}.` : "Search engines: nothing on this page keeps them away.") + file;
}

const CONTENT_STATE: Record<LinkContent["state"], { state: "ok" | "warning" | "critical" | "unknown"; label: string }> = {
  ok: { state: "ok", label: "Page read" }, open: { state: "warning", label: "Page read, parts unknown" }, hold: { state: "critical", label: "Real posts wait" },
  unknown: { state: "unknown", label: "Page not read" }, not_asked: { state: "ok", label: "Page of a platform" },
};
const NOTICE_FOUND = { visible: "stands visibly on the page", hidden: "is on the page, but visitors do not see it", missing: "is not on the page", unknown: "it is not known whether visitors see it" } as const;

/** What stands on the page: the registered notice, buttons and forms. Open points stop a real post, never a rehearsal. */
function PageContent({ c }: { c: LinkContent }) {
  const s = CONTENT_STATE[c.state];
  return (
    <div className="list-sub" style={{ whiteSpace: "normal", overflowWrap: "anywhere", marginTop: "0.4rem" }} data-testid="link-content" data-state={c.state}>
      <span className={`badge ${STATE_BADGE[s.state]}`} data-testid="link-content-state">{s.label}</span>
      {c.notice ? <div data-testid="link-notice">Notice “{c.notice.words}”: {NOTICE_FOUND[c.notice.found]}.</div> : null}
      {c.holds.map((h) => <div key={h.code} data-testid="link-hold">A real post waits: {h.text}.</div>)}
      {c.found.length || c.unknown.length ? (
        <details>
          <summary>What was found{c.read_at ? `, ${relativeTime(c.read_at)}` : ""}</summary>
          <ul>
            {c.found.map((x) => <li key={x}>{x}</li>)}
            {c.unknown.map((x) => <li key={x} data-testid="link-unknown">Not known: {x}</li>)}
          </ul>
          {c.sha256 ? <div>Digest of the page as it was read: {c.sha256}</div> : null}
        </details>
      ) : null}
    </div>
  );
}

export function LinksView({ mode, client = false }: Props) {
  const list = useSandbox<GuardianLinkList>(mode, guardianApi.links);
  const act = useAction();
  return (
    <GuardianFrame mode={mode} client={client} section="links" title="Links in posts" subtitle="Approved websites are opened and checked every six hours. A post with a link that does not work waits. A real post also waits until the page was read, shows its registered notice and a person looked at it on a phone.">
      <ActionStatus a={act} testId="link" />
      <SectionGate state={list.state} retry={list.retry} what="The links" testId="links-state">
        {(d) => (
          <div className="stack">
            {d.checks_enabled ? null : <Notice tone="warn"><span data-testid="links-off">Checks of outside addresses are switched off on this computer. No link counts as checked, so posts with a link wait.</span></Notice>}
            <Card id="links" title="Approved links">
              {d.items.length ? (
                <ul className="list">
                  {d.items.map((l) => (
                    <li key={`${l.brand_id}-${l.url}`} className="list-row" data-testid="link" data-state={l.state} style={{ flexWrap: "wrap" }}>
                      <StateBadge state={l.state === "healthy" ? "ok" : l.state === "unhealthy" ? "critical" : "unknown"} label={l.state === "healthy" ? "Works" : l.state === "unhealthy" ? "Does not work" : "Not checked"} />
                      <div className="grow" style={{ minWidth: 220 }}>
                        <div className="list-title" style={{ whiteSpace: "normal", overflowWrap: "anywhere" }}>{l.url}</div>
                        <div className="list-sub" style={{ whiteSpace: "normal" }}>
                          {l.brand_id}{l.reason ? ` · ${l.reason}` : ""}
                          {l.last_check ? ` · checked ${relativeTime(l.last_check.checked_at)}${l.last_check.http_status ? `, answer ${l.last_check.http_status}` : ""}${l.last_check.redirects ? `, ${l.last_check.redirects} redirect(s)` : ""}` : ""}
                          {l.last_check?.certificate_ends_at ? ` · certificate until ${formatUtc(l.last_check.certificate_ends_at)}` : ""}
                          {l.last_check?.mobile_ready === false ? " · not laid out for phones" : ""}
                          {l.last_check?.stand_in ? " · test network, not the real website" : ""}
                        </div>
                        {l.search ? <div className="list-sub" style={{ whiteSpace: "normal", overflowWrap: "anywhere" }} data-testid="link-search" data-state={l.search.state}>{searchText(l.search)}</div> : null}
                        <PageContent c={l.content} />
                        <PageLook link={l} client={client} onDone={list.refresh} />
                      </div>
                      <button type="button" className="btn btn-sm" disabled={act.busy || !d.checks_enabled} title={d.checks_enabled ? undefined : "Checks are switched off on this computer"} data-testid="link-check" onClick={() => void act.run(async () => { const r = await guardianApi.checkLink({ tenant_id: l.tenant_id, brand_id: l.brand_id, url: l.url }); list.refresh(); return r.state === "healthy" ? "The link works." : `The link does not work: ${r.reason ?? "no reason reported"}`; })}>Check now</button>
                    </li>
                  ))}
                </ul>
              ) : <EmptyState icon="globe" title="No approved link">Links are approved on the page Policy &amp; Rights. A post with a link that nobody approved waits.</EmptyState>}
            </Card>
          </div>
        )}
      </SectionGate>
    </GuardianFrame>
  );
}

export function ConnectionsView({ mode, client = false }: Props) {
  const list = useSandbox<GuardianConnectionList>(mode, guardianApi.connections);
  return (
    <GuardianFrame mode={mode} client={client} section="connections" title="Connections" subtitle="Connected accounts and whether their permission still works. Only the posts of a lost account wait.">
      <SectionGate state={list.state} retry={list.retry} what="The connections" testId="connections-state">
        {(d) => (
          <Card id="connections" title="Accounts" sub="Google and WhatsApp do not say how long a permission lasts. Was a key seen by somebody else? Disconnect the account: its stored permission is destroyed and its schedules stop.">
            {d.items.length ? (
              <ul className="list">
                {d.items.map((x) => (
                  <li key={x.account_id} className="list-row" data-testid="connection" data-state={x.state}>
                    <StateBadge state={x.state} label={x.state === "ok" ? "Connected" : x.state === "critical" ? "Needs a person" : undefined} />
                    <div className="grow">
                      <div className="list-title">{x.name} · {platformLabel(x.platform)}</div>
                      <div className="list-sub" style={{ whiteSpace: "normal" }}>{x.text}{x.posts_wait ? " Its posts wait." : ""}{x.renewed_at ? ` Renewed ${relativeTime(x.renewed_at)}.` : ""}{client ? "" : ` ${x.tenant_id}.`}{x.test_connection ? " Test connection." : ""}</div>
                    </div>
                    <Link className="btn btn-sm" data-testid="connection-open" href={client ? "/workspace?tab=connections" : `/platform/clients/${encodeURIComponent(x.tenant_id)}`}>{client ? "Connect or disconnect" : "Open the client"}</Link>
                  </li>
                ))}
              </ul>
            ) : <EmptyState icon="plug" title="No connected account" />}
          </Card>
        )}
      </SectionGate>
      {client ? null : <RefusedRequests mode={mode} />}
    </GuardianFrame>
  );
}

/** People whose requests went past what they may reach (O46). Super Admin only: a client never sees who asked. */
/** What the person wanted, in words: the address itself is for the programme, not for the page. */
function wanted(route: string): string {
  const [verb, path = ""] = route.split(" ");
  const area = path.split("/").filter((s) => s && !s.startsWith("{") && s !== "sandbox" && !/^v\d+$/.test(s)).map((s) => s.replace(/[-_]/g, " ")).join(", ");
  return `wanted to ${verb === "GET" ? "see" : "change"}: ${area || "not known"}`;
}

function RefusedRequests({ mode }: { mode: ApiMode }) {
  const list = useSandbox<RefusedRequestList>(mode, guardianApi.refused);
  return (
    <SectionGate state={list.state} retry={list.retry} what="The refused requests" testId="refused-state">
      {(d) => (
        <Card id="refused" title="Refused requests" sub={`The last ${d.hours} hours. Nothing was shown to these people. ${d.warn_from} or more requests for data of others within 15 minutes raise an alert.`}>
          {d.items.length ? (
            <ul className="list">
              {d.items.map((x) => (
                <li key={`${x.person_tenant}-${x.actor_id}-${x.aimed_client}-${x.sort}`} className="list-row" data-testid="refused" data-sort={x.sort}>
                  <StateBadge state={x.sort === "outside" && x.most_in_a_quarter >= d.warn_from ? "warning" : "unknown"} label={x.sort === "outside" ? "Data of others" : "Missing right"} />
                  <div className="grow">
                    <div className="list-title" style={{ overflowWrap: "anywhere" }}>{x.actor_id} · {x.person_tenant}</div>
                    <div className="list-sub" style={{ whiteSpace: "normal", overflowWrap: "anywhere" }}>{x.refused === 1 ? "1 request" : `${x.refused} requests`}, the last {relativeTime(x.last_at)}{x.aimed_client && x.aimed_client !== x.person_tenant ? ` · aimed at ${x.aimed_client}` : ""} · {wanted(x.route)}</div>
                  </div>
                </li>
              ))}
            </ul>
          ) : <EmptyState icon="shield" title="No refused request" />}
        </Card>
      )}
    </SectionGate>
  );
}

const TODO = { take_down_or_renew: "It is public with a file whose right ended. Take it down, or renew the right.", find_out: "It is not known whether it arrived. Look on the platform." };
const OUTCOME: Record<EndReportIn["outcome"], string> = { taken_down: "I took it down", renewed: "The right was renewed", never_public: "It was never public" };

export function EndingsView({ mode, client = false }: Props) {
  const list = useSandbox<EndingList>(mode, guardianApi.endings);
  const act = useAction();
  const [telling, setTelling] = useState<EndItem | null>(null);
  const [outcome, setOutcome] = useState<EndReportIn["outcome"]>("taken_down");
  const place = (x: { tenant_id: string; brand_id: string }) => (client ? x.brand_id : `${x.tenant_id} · ${x.brand_id}`);
  return (
    <GuardianFrame mode={mode} client={client} section="endings" title="Ended approvals and rights" subtitle="Posts wait when their approval or the right to a file in them ended. This system takes nothing down from a platform.">
      <ActionStatus a={act} testId="ending" />
      <SectionGate state={list.state} retry={list.retry} what="The ended approvals and rights" testId="endings-state">
        {(d) => (
          <div className="stack">
            {d.sweep.running ? null : <Notice tone="warn"><span data-testid="sweep-off">{d.sweep.at ? `The search for ended approvals and rights has not run since ${formatUtc(d.sweep.at)}.` : "The search for ended approvals and rights has never run here."} This list can be incomplete. Each post is still checked right before it is sent.</span></Notice>}
            <Card id="endings" title="Public posts to settle" sub="One person reports what was done, another person confirms it.">
              {d.items.length ? (
                <ul className="list">
                  {d.items.map((i) => (
                    <li key={i.item_id} className="list-row" data-testid="ending" data-state={i.state} style={{ flexWrap: "wrap" }}>
                      <StateBadge state={i.state === "settled" ? "ok" : i.state === "reported" ? "warning" : "critical"} label={i.state === "settled" ? "Settled" : i.state === "reported" ? "Reported, not confirmed" : "To do"} />
                      <div className="grow" style={{ minWidth: 220 }}>
                        <div className="list-title">{platformLabel(i.platform)} · {place(i)}</div>
                        <div className="list-sub" style={{ whiteSpace: "normal" }}>
                          {i.state === "open" ? TODO[i.todo] : i.outcome ? `${OUTCOME[i.outcome]}: ${i.report_note} (${i.reported_by}, seen ${formatUtc(i.observed_at)})` : ""}
                          {i.ended_at ? ` The right ${i.why === "revoked" ? "was taken back" : "ended"} on ${formatUtc(i.ended_at)}.` : ""}
                          {i.settled_by ? ` Confirmed by ${i.settled_by}.` : ""}
                        </div>
                      </div>
                      {i.state === "settled" ? null : <button type="button" className="btn btn-sm" data-testid="ending-report" onClick={() => (act.reset(), setOutcome(i.todo === "find_out" ? "never_public" : "taken_down"), setTelling(i))}>{i.state === "open" ? "Report…" : "Report again…"}</button>}
                      {i.state === "reported" ? <button type="button" className="btn btn-sm btn-primary" disabled={act.busy} data-testid="ending-confirm" onClick={() => void act.run(async () => { await guardianApi.confirmEnding(i); list.refresh(); return "Confirmed and settled."; })}>I looked and confirm it</button> : null}
                    </li>
                  ))}
                </ul>
              ) : <EmptyState icon="check" title="Nothing to settle" />}
            </Card>
            <Card id="ended-waiting" title="Posts that wait">
              {d.waiting.length ? (
                <ul className="list">
                  {d.waiting.map((w) => (
                    <li key={w.job_id} className="list-row" data-testid="ending-waiting">
                      <div className="grow"><div className="list-title">{platformLabel(w.platform)} · {place(w)}</div><div className="list-sub" style={{ whiteSpace: "normal" }}>{w.why === "APPROVAL_EXPIRED" ? "The approval ended. Ask for a new one." : "The right to a file in it ended. Renew it in the media library, or make the piece without this file."} Waits since {formatUtc(w.since)}.</div></div>
                    </li>
                  ))}
                </ul>
              ) : <EmptyState icon="check" title="No post waits for this reason" />}
            </Card>
          </div>
        )}
      </SectionGate>
      {telling ? (
        <ReasonDialog title={`What happened with the post on ${platformLabel(telling.platform)}?`} confirmLabel="Report it" minLength={5} reasonLabel="What did you do or see?" busy={act.busy} testId="ending-dialog" onCancel={() => setTelling(null)} onConfirm={(note) => void act.run(async () => { await guardianApi.reportEnding(telling.item_id, { tenant_id: telling.tenant_id, outcome, note, observed_at: new Date().toISOString() }); setTelling(null); list.refresh(); return "Reported. Another person has to confirm it."; })}>
          <fieldset className="fieldset">
            <legend>Now, on the platform:</legend>
            {(Object.keys(OUTCOME) as EndReportIn["outcome"][]).map((o) => <label key={o} className="check-row"><input type="radio" name="outcome" checked={outcome === o} onChange={() => setOutcome(o)} data-testid={`outcome-${o}`} /> {OUTCOME[o]}</label>)}
          </fieldset>
          {act.error ? <ActionError error={act.error} /> : null}
        </ReasonDialog>
      ) : null}
    </GuardianFrame>
  );
}

const PRIORITY: Record<number, string> = { 0: "Urgent: uses the places kept for it", 1: "Next: a person waits for it", 2: "On schedule", 3: "Can wait" };

export function QueueListView({ mode, client = false }: Props) {
  const q = useSandbox<QueueView>(mode, guardianApi.queue);
  const act = useAction();
  const [moving, setMoving] = useState<QueueItem | null>(null);
  const [to, setTo] = useState(1);
  usePoll(q.poll, 10_000, mode === "connected-sandbox");
  return (
    <GuardianFrame mode={mode} client={client} section="queue" title="Queue of work" subtitle="What runs now, what waits, and why it waits. Work that follows an approval has its own place and never waits here.">
      <ActionStatus a={act} testId="queue" />
      <SectionGate state={q.state} retry={q.retry} what="The queue" testId="queue-state">
        {(d) => (
          <Card id="queue" title={`${d.running} at work · ${d.waiting} waiting`} sub={d.limits ? `${d.limits.places} places for everybody, ${d.limits.kept_for_urgent} of them kept for urgent work.` : undefined}>
            {d.items.length ? (
              <div className="table-wrap" tabIndex={0} role="region" aria-label="Queue">
                <table className="data-table">
                  <thead><tr><th scope="col">Work</th><th scope="col">State</th><th scope="col">Priority</th><th scope="col">Since</th><th scope="col"><span className="sr-only">Actions</span></th></tr></thead>
                  <tbody>
                    {d.items.map((r) => (
                      <tr key={r.run_id} data-testid="queue-item" data-status={r.status} data-why={r.why ?? ""}>
                        <th scope="row">{r.name}<div className="small muted">{client ? r.brand_id : `${r.tenant_id} · ${r.brand_id}`}{r.attempt > 1 ? ` · attempt ${r.attempt}` : ""}</div></th>
                        <td data-label="State"><div>{r.no_progress_since ? <span className="badge badge-warn" data-testid="queue-still">No progress since {relativeTime(r.no_progress_since)}</span> : r.status === "running" ? "At work" : "Waits"}{r.why_text ? <div className="small muted">{r.why_text}</div> : null}</div></td>
                        <td data-label="Priority"><div>{r.priority_name}</div></td>
                        <td data-label="Since" className="small"><div>{relativeTime(r.started_at ?? r.created_at)}</div></td>
                        <td>{r.status === "queued" ? <button type="button" className="btn btn-sm" data-testid="queue-move" onClick={() => (act.reset(), setTo(r.priority === 1 ? 2 : 1), setMoving(r))}>Priority…</button> : null}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : <EmptyState icon="check" title="Nothing runs and nothing waits" />}
          </Card>
        )}
      </SectionGate>
      {moving ? (
        <ReasonDialog title={`Priority of ${moving.name}`} confirmLabel="Change it" minLength={5} busy={act.busy} confirmDisabled={to === moving.priority} testId="priority-dialog" onCancel={() => setMoving(null)} onConfirm={(reason) => void act.run(async () => { const r = await guardianApi.priority(moving.run_id, { tenant_id: moving.tenant_id, priority: to as PriorityIn["priority"], reason }); setMoving(null); q.refresh(); return `${moving.name}: ${r.priority_name}.`; })}>
          <fieldset className="fieldset">
            <legend>How soon?</legend>
            {[0, 1, 2, 3].filter((n) => !client || n > 0).map((n) => <label key={n} className="check-row"><input type="radio" name="priority" checked={to === n} onChange={() => setTo(n)} data-testid={`priority-${n}`} /> {PRIORITY[n]}</label>)}
          </fieldset>
          {act.error ? <ActionError error={act.error} /> : null}
        </ReasonDialog>
      ) : null}
    </GuardianFrame>
  );
}
