"use client";

/**
 * Mission 43 (operator OP-02, beyond RC4): what happens for a client right now, on the client's overview: items that wait
 * for a review (opened and decided in place by who may decide), automation runs, content requests, scheduled content and
 * published content. Every list is read in the person's own scope and names what is not reported. The start page places
 * the parts (Mission 45); each part keeps its own state.
 */
import Link from "next/link";
import { useCallback, useState, type ReactNode } from "react";
import type { ContentItemList, ContentItemSummary, Deciding } from "../../contracts/generated";
import { LifecycleBadge } from "../m44/LifecycleBadge";
import { contentApi, contentHref, type ContentStatus } from "../../lib/content-client";
import { MediaBadge } from "../m44/MediaBadge";
import { contentRequestsApi, REQUEST_STATE_LABEL, type ClientContentRequestList } from "../../lib/content-requests-client";
import { STARTED } from "../../lib/executions-client";
import { formatLocalTime, formatUtc, humanize, platformLabel, relativeTime } from "../../lib/format";
import type { CalendarWeek } from "../../lib/calendar-week";
import { automationsApi } from "../../lib/multiclient-client";
import { useLive } from "../../lib/use-live";
import { pollMs, usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { whoDecides } from "../../lib/who-decides";
import { SectionGate } from "../m41/common";
import { Thumb } from "./ContentItems";
import { QuickView } from "./QuickView";

const LIVE = "connected-sandbox" as const;
/** The last runs with the name of their automation; without the names the runs are still shown. */
const loadRuns = async () => {
  const [runs, all] = await Promise.all([automationsApi.runs(null, { limit: 5 }), automationsApi.list(null, { limit: 100 }).catch(() => null)]);
  return { ...runs, names: new Map((all?.items ?? []).map((a) => [a.automation_id, a.name])) };
};
const startedBy = (trigger: string | null | undefined): string => (trigger && STARTED[trigger]) || (trigger ? `${humanize(trigger)} run` : "Run");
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

/** What waits for a decision: a small picture, what it is, and the way to look at it, and to decide where the server says that
 * this account may, without leaving the page. */
function ReviewList({ items, readOnly, onOpen }: { items: ContentItemSummary[]; readOnly: boolean; onOpen: (it: ContentItemSummary) => void }) {
  return (
    <ul className="list">
      {items.map((it) => (
        <li key={it.content_id} className="list-row review-row" data-testid="content-row" data-content-id={it.content_id}>
          <button type="button" className="media-thumb thumb-button" onClick={() => onOpen(it)} aria-label={`Look at ${it.title}`} tabIndex={-1}>
            <Thumb it={it} tenant={null} />
          </button>
          <span className="grow">
            <Link href={contentHref(it.content_id, null)} className="cell-title">{it.title}</Link>
            <span className="cell-sub" title={it.updated_at ? formatUtc(it.updated_at) : undefined}>
              {[it.brand_name, it.format_label, `version ${it.version}`, it.updated_at ? relativeTime(it.updated_at) : null].filter(Boolean).join(" · ")}
            </span>
            <MediaBadge of={it} />
          </span>
          <button type="button" className={`btn btn-sm ${it.may_decide ? "btn-primary" : ""}`} onClick={() => onOpen(it)} data-testid="content-quick">{it.may_decide ? "Review and decide" : readOnly ? "Look" : "Look at it"}<span className="sr-only">: {it.title}</span></button>
        </li>
      ))}
    </ul>
  );
}

/** Who decides, for a person who may not: about these pieces at all, or about the ones they made themselves. */
function WhoDecides({ items, deciding }: { items: ContentItemSummary[]; deciding: Deciding | null }) {
  const text = !deciding ? null : !deciding.may_decide ? whoDecides(deciding, "your team") : items.some((it) => !it.may_decide) ? "Where it says \"Look at it\", another approver decides: nobody approves a piece of their own." : null;
  return text ? <p className="card-body small muted" style={{ margin: 0 }} data-testid="who-decides">{text}</p> : null;
}

/** The next five to go out, the nearest first; what has no time yet comes last. */
const nextFive = (items: ContentItemSummary[]) => [...items].sort((a, b) => (a.scheduled_at ?? "9999").localeCompare(b.scheduled_at ?? "9999")).slice(0, 5);

/** When a planned piece goes out, in the reader's own time; without a time, why there is none. */
function Planned({ it, readOnly }: { it: ContentItemSummary; readOnly: boolean }) {
  if (it.scheduled_at) return <span className="small" title={formatUtc(it.scheduled_at)} data-testid="planned-time">{formatLocalTime(it.scheduled_at)}</span>;
  return <span className="small muted" data-testid="planned-time">No time chosen yet{readOnly ? null : <> · <Link href="/calendar">Choose one</Link></>}</span>;
}

export type ActivityParts = Record<"review" | "runs" | "requests" | "scheduled" | "published", ReactNode>;

/** Nothing is set for publishing: what the calendar holds is said beside it, because it can be full all the same. */
function NothingTimed({ week }: { week: CalendarWeek | null }) {
  if (!week) return <Nothing>No piece is planned for publishing yet.</Nothing>;
  if (!week.entries) return <Nothing>No piece is planned for publishing yet, and the <Link href="/calendar">calendar</Link> is empty for the next 7 days.</Nothing>;
  return (
    <Nothing>
      <span data-testid="calendar-week"><Link href="/calendar">{week.entries} in the calendar</Link> for the next 7 days, {week.timed ? `${week.timed} with a publishing time` : week.entries === 1 ? "without a publishing time yet" : "none has a publishing time yet"}.</span>
    </Nothing>
  );
}

export function ClientActivity({ readOnly, week, deciding, children }: { readOnly: boolean; week: CalendarWeek | null; deciding: Deciding | null; children: (parts: ActivityParts) => ReactNode }) {
  const review = useItems("awaiting_approval", 6);
  const scheduled = useItems("scheduled", 25); // the list comes by its last change; the next ones to go out are shown
  const runs = useSandbox(LIVE, loadRuns);
  const requests = useSandbox<ClientContentRequestList>(LIVE, loadRequests);
  const published = useSandbox(LIVE, loadPublished);
  const [quick, setQuick] = useState<ContentItemSummary | null>(null);
  const reloads = [review, scheduled, runs, requests, published].map((x) => x.refresh);
  usePoll(review.poll, pollMs(false), !!review.state.data && !quick);
  usePoll(runs.poll, pollMs(false), !!runs.state.data && !quick);
  useLive(review.poll, ["approvals", "content", "runs"], !!review.state.data && !quick);
  useLive(runs.poll, ["runs"], !!runs.state.data && !quick);
  const parts: ActivityParts = {
    review: (
      <Section id="activity-review" title={readOnly ? "Waiting for your team's review" : deciding?.may_decide ? "Waiting for your review" : "Waiting for an approver"} href="/content?status=awaiting_approval" link="All">
        <SectionGate state={review.state} retry={review.retry} what="Items to review" testId="activity-review-state" rows={1}>
          {(d) => (d.items.length ? <><ReviewList items={d.items} readOnly={readOnly} onOpen={setQuick} />{readOnly ? null : <WhoDecides items={d.items} deciding={deciding} />}</> : <Nothing>Nothing waits for a review.</Nothing>)}
        </SectionGate>
      </Section>
    ),
    runs: (
      <Section id="activity-runs" title="Automation progress" href="/automations" link="Automations">
        <SectionGate state={runs.state} retry={runs.retry} what="Automation runs" testId="activity-runs-state" rows={1}>
          {(d) =>
            d.items.length ? (
              <ul className="list">
                {d.items.map((r) => (
                  <li key={r.run_id} className="list-row" data-testid="activity-run" data-status={r.status}>
                    <span className="grow cell-title">
                      <Link href={contentHref(`ar-${r.run_id}`, null)}>{d.names.get(r.automation_id) ?? startedBy(r.trigger)}</Link>
                      <span className="cell-sub" title={r.created_at ? formatUtc(r.created_at) : undefined}>
                        {d.names.has(r.automation_id) ? `${startedBy(r.trigger)} · ` : ""}{r.created_at ? relativeTime(r.created_at) : "time not reported"}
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
    ),
    requests: (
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
    ),
    scheduled: (
      <Section id="activity-scheduled" title="Planned" href="/content?status=scheduled" link="All">
        <SectionGate state={scheduled.state} retry={scheduled.retry} what="Scheduled content" testId="activity-scheduled-state" rows={1}>
          {(d) =>
            d.items.length ? (
              <ul className="list">
                {nextFive(d.items).map((it) => (
                  <li key={it.content_id} className="list-row">
                    <span className="grow cell-title">
                      <Link href={contentHref(it.content_id, null)}>{it.title}</Link>
                      <span className="cell-sub">{it.destination?.label ?? "destination not reported"}</span>
                    </span>
                    <Planned it={it} readOnly={readOnly} />
                  </li>
                ))}
              </ul>
            ) : (
              <NothingTimed week={week} />
            )
          }
        </SectionGate>
      </Section>
    ),
    published: (
      <Section id="activity-published" title="Published" href="/content/published" link="Library">
        <SectionGate state={published.state} retry={published.retry} what="Published content" testId="activity-published-state" rows={1}>
          {(d) =>
            d.items.length ? (
              <ul className="list">
                {d.items.map((x) => (
                  <li key={x.job_id} className="list-row">
                    <span className="grow cell-title">
                      {platformLabel(x.platform)}
                      <span className="cell-sub">{x.platform_ref}</span>
                    </span>
                    <span className="small" title={x.published_at ? formatUtc(x.published_at) : undefined}>{x.published_at ? formatLocalTime(x.published_at) : "time not reported"}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <Nothing>{d.live_publishing === "OFF" ? "Nothing has been published: publishing is switched off. Planned pieces wait until a person switches it on." : "Nothing has been published yet."}</Nothing>
            )
          }
        </SectionGate>
      </Section>
    ),
  };
  return (
    <div className="stack" data-testid="client-activity">
      {children(parts)}
      {quick ? <QuickView key={quick.content_id} contentId={quick.content_id} title={quick.title} tenant={null} onClose={() => (setQuick(null), reloads.forEach((r) => r()))} /> : null}
    </div>
  );
}
