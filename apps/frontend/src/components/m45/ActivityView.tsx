"use client";

/**
 * Who did what and when (Mission 45), from the records nobody can change afterwards (GET /activity): for the owner and
 * the team over every client, for a client's people in their own organization. Opening a page is not listed. The platform
 * team can add what the machinery wrote about itself; a client's people never receive that.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { ActivityEntry, ActivityList } from "../../contracts/generated";
import { viewOf } from "../../lib/areas";
import { actionText, commandApi } from "../../lib/command";
import { contentHref, isContentId } from "../../lib/content-client";
import { formatUtc, relativeTime } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { pollMs, usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { useChosen, usePeriod } from "../../lib/view-choice";
import { SectionGate } from "../m41/common";
import { ConnectedOnly, Pager } from "../m37/common";
import { useShellStatus } from "../shell/ShellStatus";
import { DataTable, FilterRow, FilterSelect } from "../ui/kit";
import { PageHeader } from "../ui/primitives";
import { ScopeBar } from "./ScopeBar";

const LIMIT = 25, MOST = 2000; // the service pages through the newest 2000; older entries are found with a person or fewer days

export function ActivityView({ mode }: { mode: ApiMode }) {
  const { portal } = useShellStatus();
  const me = portal.data;
  const view = viewOf(me), admin = me?.platform_role === "platform_admin", team = view !== "client";
  const [days] = usePeriod();
  const [chosen] = useChosen();
  const tenant = admin ? chosen.tenant : null;
  const [actor, setActor] = useState("");
  const [technical, setTechnical] = useState(false);
  const [page, setPage] = useState({ key: "", offset: 0 });
  // another question starts at its first page again
  const key = `${tenant}|${days}|${actor}|${technical}`;
  const offset = page.key === key ? page.offset : 0;
  const r = useSandbox<ActivityList>(mode, useCallback(() => commandApi.activity({ days, tenant_id: tenant, actor: actor || null, limit: LIMIT, offset, technical: technical || undefined }), [days, tenant, actor, offset, technical]));
  usePoll(r.poll, pollMs(admin), !!r.state.data);
  const title = view === "client" ? "Updates" : "Activity";
  const people = r.state.data?.people ?? [];
  if (mode !== "connected-sandbox") return (<><PageHeader title="Activity" subtitle="Who did what and when." /><ConnectedOnly what="The activity history" /></>);
  return (
    <div className="stack" data-testid="activity-page">
      <PageHeader eyebrow={tenant ? (chosen.client ?? tenant) : admin ? "All clients" : "Your organization"} title={title} subtitle="Who did what and when. Entries are only ever added, never changed or removed." actions={<ScopeBar mode={mode} admin={admin} brand={false} />} />
      <section className="card" aria-label={title}>
          <FilterRow testId="activity-filters" count={r.state.data ? `${r.state.data.total} ${r.state.data.total === 1 ? "entry" : "entries"}` : undefined} onReset={actor || technical ? () => (setActor(""), setTechnical(false)) : undefined}>
            <FilterSelect label="Person" value={actor} testId="activity-person" onChange={setActor} options={[{ value: "", label: "Everybody" }, ...[...(actor && !people.some((p) => p.actor_id === actor) ? [{ actor_id: actor, name: null }] : []), ...people].map((p) => ({ value: p.actor_id, label: p.name ?? p.actor_id }))]} />
            {team ? <label className="check-row"><input type="checkbox" checked={technical} data-testid="activity-technical" onChange={(e) => setTechnical(e.target.checked)} /> With technical entries</label> : null}
          </FilterRow>
        <SectionGate state={r.state} retry={r.retry} what="Activity" testId="activity-state" rows={5}>
          {(d) => (
            <>
              <DataTable<ActivityEntry> testId="activity" caption="What was done, newest first" rows={d.items} rowKey={(e) => `${e.tenant_id}-${e.seq}`}
                none={<p className="muted" data-testid="activity-none">{actor ? "This person did nothing that is recorded in these days." : "Nothing was done in these days."}</p>}
                columns={[
                  { id: "what", head: "What", cell: (e) => (e.subject && isContentId(e.subject) ? <Link href={contentHref(e.subject, admin ? e.tenant_id : null)}>{actionText(e.action)}</Link> : actionText(e.action)) },
                  { id: "who", head: "Who", cell: (e) => (e.actor_name ? <span title={e.actor_id ?? undefined}>{e.actor_name}</span> : (e.actor_id ?? "the system")) },
                  ...(admin && !tenant ? [{ id: "client", head: "Client", cell: (e: ActivityEntry) => e.client_name }] : []),
                  { id: "when", head: "When", cell: (e) => <time dateTime={e.at} title={relativeTime(e.at)}>{formatUtc(e.at)}</time> },
                ]} />
              <div className="card-body"><Pager total={Math.min(d.total, MOST)} limit={LIMIT} offset={offset} onChange={(o) => setPage({ key, offset: o })} testId="activity-pager" /></div>
            </>
          )}
        </SectionGate>
      </section>
    </div>
  );
}
