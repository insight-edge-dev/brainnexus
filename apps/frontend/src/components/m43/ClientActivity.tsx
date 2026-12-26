"use client";

/**
 * Mission 43 (operator OP-02, beyond RC4): what happens for a client right now, on the client's overview: items that wait
 * for a review (opened and decided in place by who may decide), automation runs, content requests, scheduled content and
 * published content. Every list is read in the person's own scope and names what is not reported.
 */
import Link from "next/link";
import { useCallback, useState, type ReactNode } from "react";
import type { ContentItemList, ContentItemSummary } from "../../contracts/generated";
import { LifecycleBadge } from "../m44/LifecycleBadge";
import { contentApi, contentHref, type ContentStatus } from "../../lib/content-client";
import { contentRequestsApi, REQUEST_STATE_LABEL, type ClientContentRequestList } from "../../lib/content-requests-client";
import { formatUtc, humanize, relativeTime } from "../../lib/format";
import { automationsApi } from "../../lib/multiclient-client";
import { pollMs, usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { SectionGate } from "../m41/common";
import { ContentItems } from "./ContentItems";
import { QuickView } from "./QuickView";

const LIVE = "connected-sandbox" as const;
const loadRuns = () => automationsApi.runs(null, { limit: 5 });
const loadRequests = () => contentRequestsApi.list({ tenant_id: null, limit: 5, offset: 0 });
const loadPublished = () => contentApi.published(null, 5, 0);
const RUN_BADGE: Record<string, string> = { succeeded: "badge-ok", awaiting_approval: "badge-warn", failed: "badge-bad", held: "badge-hold", running: "badge-accent" };

function Section({ id, title, href, link, children }: { id: string; title: string; href: string; link: string; children: ReactNode }) {
  return (
    <section className="card" aria-labelledby={`${id}-h`} data-testid={id}>
      <div className="card-head">
        <h2 id={`${id}-h`}>{title}</h2>
        <Link className="btn btn-sm" href={href}>
          {link}
        </Link>
      </div>
      {children}
    </section>
  );
}
const Nothing = ({ children }: { children: ReactNode }) => <p className="card-body small muted">{children}</p>;

function useItems(status: ContentStatus, limit: number) {
  const load = useCallback(() => contentApi.list({ status: [status], limit, offset: 0 }), [status, limit]);
  return useSandbox<ContentItemList>(LIVE, load);
}

export function ClientActivity() {
  const review = useItems("awaiting_approval", 6);
  const scheduled = useItems("scheduled", 5);
  const runs = useSandbox(LIVE, loadRuns);
  const requests = useSandbox<ClientContentRequestList>(LIVE, loadRequests);
  const published = useSandbox(LIVE, loadPublished);
  const [quick, setQuick] = useState<ContentItemSummary | null>(null);
  const reloads = [review, scheduled, runs, requests, published].map((x) => x.refresh);
  usePoll(review.poll, pollMs(false), !!review.state.data && !quick);
  usePoll(runs.poll, pollMs(false), !!runs.state.data && !quick);
  return (
    <div className="stack" data-testid="client-activity">
      <Section id="activity-review" title="Waiting for your review" href="/content?status=awaiting_approval" link="All">
        <SectionGate state={review.state} retry={review.retry} what="Items to review" testId="activity-review-state" rows={1}>
          {(d) => (d.items.length ? <ContentItems items={d.items} admin={false} view="grid" onQuick={setQuick} /> : <Nothing>Nothing waits for a review.</Nothing>)}
        </SectionGate>
      </Section>
      <div className="grid grid-2" style={{ alignItems: "start" }}>
        <Section id="activity-runs" title="Automation progress" href="/automations" link="Automations">
          <SectionGate state={runs.state} retry={runs.retry} what="Automation runs" testId="activity-runs-state" rows={1}>
            {(d) =>
              d.items.length ? (
                <ul className="list">
                  {d.items.map((r) => (
                    <li key={r.run_id} className="list-row" data-testid="activity-run" data-status={r.status}>
                      <span className="grow cell-title">
                        <Link href={contentHref(`ar-${r.run_id}`, null)}>{r.trigger ? `${humanize(r.trigger)} run` : "Run"}</Link>
                        <span className="cell-sub" title={r.created_at ? formatUtc(r.created_at) : undefined}>
                          {r.created_at ? relativeTime(r.created_at) : "time not reported"}
                        </span>
                      </span>
                      <span className={`badge ${RUN_BADGE[r.status] ?? "badge-neutral"}`}>{humanize(r.status)}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <Nothing>No automation has run yet.</Nothing>
              )
            }
          </SectionGate>
        </Section>
        <Section id="activity-requests" title="Content requests" href="/content/requests" link="Requests">
          <SectionGate state={requests.state} retry={requests.retry} what="Content requests" testId="activity-requests-state" rows={1}>
            {(d) =>
              d.items.length ? (
                <ul className="list">
                  {d.items.map((r) => (
                    <li key={r.request_id} className="list-row" data-testid="activity-request">
                      <span className="grow cell-title">
                        {r.content_id ? <Link href={contentHref(r.content_id, null)}>{r.topic}</Link> : <span className="cell-title">{r.topic}</span>}
                        <span className="cell-sub">asked by {r.requested_by}</span>
                      </span>
                      {r.content_status ? <LifecycleBadge status={r.content_status} label={r.content_status_label} /> : <span className="badge badge-neutral">{REQUEST_STATE_LABEL[r.state]}</span>}
                    </li>
                  ))}
                </ul>
              ) : (
                <Nothing>No content request yet.</Nothing>
              )
            }
          </SectionGate>
        </Section>
        <Section id="activity-scheduled" title="Scheduled" href="/content?status=scheduled" link="All">
          <SectionGate state={scheduled.state} retry={scheduled.retry} what="Scheduled content" testId="activity-scheduled-state" rows={1}>
            {(d) =>
              d.items.length ? (
                <ul className="list">
                  {d.items.map((it) => (
                    <li key={it.content_id} className="list-row">
                      <span className="grow cell-title">
                        <Link href={contentHref(it.content_id, null)}>{it.title}</Link>
                        <span className="cell-sub">{it.destination?.label ?? "destination not reported"}</span>
                      </span>
                      <span className="small">{it.scheduled_at ? formatUtc(it.scheduled_at) : "time not reported"}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <Nothing>Nothing is scheduled.</Nothing>
              )
            }
          </SectionGate>
        </Section>
        <Section id="activity-published" title="Published" href="/content/published" link="Library">
          <SectionGate state={published.state} retry={published.retry} what="Published content" testId="activity-published-state" rows={1}>
            {(d) =>
              d.items.length ? (
                <ul className="list">
                  {d.items.map((x) => (
                    <li key={x.job_id} className="list-row">
                      <span className="grow cell-title">
                        {humanize(x.platform)}
                        <span className="cell-sub">{x.platform_ref}</span>
                      </span>
                      <span className="small">{x.published_at ? formatUtc(x.published_at) : "time not reported"}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <Nothing>{d.live_publishing === "OFF" ? "Nothing has been published: publishing is switched off. Planned pieces wait until a person switches it on." : "Nothing has been published yet."}</Nothing>
              )
            }
          </SectionGate>
        </Section>
      </div>
      {quick ? <QuickView key={quick.content_id} contentId={quick.content_id} title={quick.title} tenant={null} onClose={() => (setQuick(null), reloads.forEach((r) => r()))} /> : null}
    </div>
  );
}
