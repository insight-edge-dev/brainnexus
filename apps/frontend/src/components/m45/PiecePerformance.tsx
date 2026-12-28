"use client";

/**
 * Each published video over the same number of days after its own publication, beside videos of the same channel and format
 * (Mission 45; GET and POST /youtube/accounts/{id}/analytics/pieces). The backend measures, ranks and names differences; this page
 * shows them. A place needs enough videos, an absent figure stays absent, and a difference is a question for a planned comparison.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { FigureDefinition, PiecePerformanceItem, PiecePerformanceView } from "../../contracts/generated";
import { humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { PUBLISH_ROLES, YT_METRIC_LABEL, figureAge, youtubeApi } from "../../lib/publishing-client";
import { NOT_REPORTED } from "../../lib/reported";
import { roleBlock } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, RoleNote, useAction } from "../m37/common";
import { DataTable, FilterSelect, type Column } from "../ui/kit";
import { SectionState } from "../ui/resource";
import { VideoViewing } from "./VideoViewing";
import { WeakParts } from "./WeakPart";

const FETCH = { anyOf: PUBLISH_ROLES.ytAnalyst, what: "Fetching figures" };
const DAYS = [7, 28];
const METRICS = ["views", "average_view_duration_seconds", "estimated_minutes_watched", "likes", "comments", "shares", "subscribers_gained"];
const num = (v: number) => v.toLocaleString("en", { maximumFractionDigits: 1 });
const label = (m: string) => YT_METRIC_LABEL[m] ?? humanize(m);
const day = (s: string) => s.slice(0, 10);

/** The place of one video in plain words; too few videos and an absent figure say so. */
export function placeText(x: PiecePerformanceItem, metric: string): string {
  const c = x.context.find((y) => y.metric === metric);
  if (!c || c.value === null) return "–";
  if (c.place === null || c.median === null) return `No comparison yet: ${c.missing} more measured ${c.missing === 1 ? "video is" : "videos are"} needed`;
  return `${c.place} of ${c.of}, middle value ${num(c.median)}`;
}

export function PiecePerformance({ mode, accountId, roles }: { mode: ApiMode; accountId: string; roles: string[] | null }) {
  const [days, setDays] = useState(7);
  const [metric, setMetric] = useState("views");
  const load = useCallback(() => youtubeApi.pieces(accountId, days).then((data) => ({ available: true as const, data })), [accountId, days]);
  const r = useSandbox(mode, load);
  const act = useAction();
  const block = roleBlock(roles, FETCH);
  const fetchAll = () =>
    act
      .run(async () => {
        const v = await youtubeApi.fetchPieces(accountId, days);
        return `Figures of ${v.fetched ?? 0} ${v.fetched === 1 ? "video" : "videos"} fetched${v.synthetic ? " (test data)" : ""}.${v.waiting ? ` ${v.waiting} still to fetch.` : ""}`;
      })
      .then(r.refresh);
  return (
    <section className="stack" aria-labelledby="piece-perf-h" data-testid="piece-performance" data-days={days}>
      <h3 id="piece-perf-h">Each video beside comparable ones</h3>
      <p className="small">Every video over the same number of days after its own publication, compared only with videos of this channel and the same format.</p>
      <div className="toolbar">
        <FilterSelect label="Days after publication" value={String(days)} options={DAYS.map((d) => ({ value: String(d), label: `First ${d} days` }))} onChange={(v) => setDays(Number(v))} testId="piece-perf-days" />
        <FilterSelect label="Figure" value={metric} options={METRICS.map((m) => ({ value: m, label: label(m) }))} onChange={setMetric} testId="piece-perf-metric" />
        <button type="button" className="btn btn-sm" data-testid="piece-perf-fetch" disabled={act.busy || !!block || !r.state.data?.data?.waiting} onClick={() => void fetchAll()}>
          Fetch missing figures
        </button>
      </div>
      <RoleNote reason={block} testId="piece-perf-role-note" />
      <ActionStatus a={act} testId="piece-perf-action" />
      <SectionState state={r.state} retry={r.retry} what="Figures of the videos" contract="GET /sandbox/v1/youtube/accounts/{account_id}/analytics/pieces" testId="piece-perf-state">
        {(v) => <><Shown v={v} metric={metric} roles={roles} /><VideoViewing key={days} mode={mode} accountId={accountId} days={days} pieces={v.pieces} block={block} /></>}
      </SectionState>
    </section>
  );
}

/** The number, and its length beside the highest one shown here. Videos are separate things: no line joins them. */
function Bar({ n, top }: { n: number; top: number }) {
  return (
    <div>
      {num(n)}
      {top > 0 && n >= 0 ? (
        <div className="meter" aria-hidden="true" style={{ minWidth: "5rem", marginTop: 4 }}>
          <span style={{ width: `${(100 * n) / top}%` }} />
        </div>
      ) : null}
    </div>
  );
}

/** What the chosen figure counts, as a person recorded it and another one approved it. */
function Meaning({ of, name }: { of: FigureDefinition | undefined; name: string }) {
  return (
    <p className="small" data-testid="piece-perf-meaning">
      {of ? (
        <>
          <strong>{of.label}</strong> ({humanize(of.unit).toLowerCase()}): {of.counts}{of.window ? `. Days: ${of.window}` : ""}{of.denominator ? `. ${of.numerator} divided by ${of.denominator}` : ""}{of.refresh ? `. Renewed: ${of.refresh}` : ""}{of.split_by ? `. Split by: ${of.split_by}` : ""}{of.permission ? `. Needs: ${of.permission}` : ""}. <a href={of.source_url} target="_blank" rel="noreferrer noopener">Description of the platform</a>
        </>
      ) : (
        <span className="muted">Nobody has recorded and approved yet what “{name}” counts. It is done under <Link href="/policy">Policy</Link>.</span>
      )}
    </p>
  );
}

function Shown({ v, metric, roles }: { v: PiecePerformanceView; metric: string; roles: string[] | null }) {
  const columns: Column<PiecePerformanceItem>[] = [
    { id: "title", head: "Video", cell: (x) => <span>{x.title ?? "Title not reported"} {x.synthetic ? <span className="badge badge-warn">test data</span> : null}</span> },
    { id: "format", head: "Format", cell: (x) => humanize(x.format), wide: true },
    { id: "days", head: "Days", cell: (x) => <span><span className="nowrap">{day(x.period_start)}</span> to <span className="nowrap">{day(x.period_end)}</span></span> },
    { id: "value", head: label(metric), num: true, cell: (x) => (x.state !== "measured" ? "–" : x.metrics[metric] == null ? NOT_REPORTED : <Bar n={x.metrics[metric] ?? 0} top={top} />) },
    { id: "place", head: "Place", cell: (x) => <span data-testid="piece-perf-place">{x.state === "measured" ? placeText(x, metric) : x.state_text}</span> },
    { id: "age", head: "Figures", cell: (x) => (x.age && x.fetched_at ? figureAge({ state: x.age, fetched_at: x.fetched_at }) : "–"), wide: true },
  ];
  const top = Math.max(0, ...v.pieces.map((x) => (x.state === "measured" ? (x.metrics[metric] ?? 0) : 0)));
  return (
    <div className="stack">
      <Meaning of={v.definitions?.[metric]} name={label(metric)} />
      {v.waiting ? <p className="small" data-testid="piece-perf-waiting">{v.waiting} {v.waiting === 1 ? "video has" : "videos have"} no figures yet although the days are over.</p> : null}
      <DataTable caption={`Videos and their ${label(metric)}`} columns={columns} rows={v.pieces} rowKey={(x) => x.job_id} none={<p>No published video of this channel yet.</p>} testId="piece-perf-table" />
      <WeakParts pieces={v.pieces} roles={roles} />
      <h4>Differences worth a question</h4>
      {v.differences.length ? (
        <ul className="list" data-testid="piece-perf-differences">
          {v.differences.map((d) => (
            <li key={d.key} className="list-row" data-testid="piece-perf-difference">
              <div>
                <strong>{label(d.metric)}, {humanize(d.format).toLowerCase()}</strong>
                <p className="small">
                  Middle value {num(d.median_group)} for {d.pieces_group} videos {d.group}; {num(d.median_others)} for {d.pieces_others} {d.others === "all others" ? "others" : `videos ${d.others}`}.
                </p>
                <p className="small">{d.question}</p>
                <p className="small muted" data-testid="piece-perf-confidence" data-confidence={d.confidence}><strong>{d.confidence === "firm" ? "Fairly sure" : "Not sure"}.</strong> {d.confidence_text}</p>
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="small muted" data-testid="piece-perf-no-difference">No group differs by more than chance usually makes it. Each side needs at least {v.enough} measured videos.</p>
      )}
      {v.differences.length && v.next_person ? (
        <p className="small" data-testid="piece-perf-next"><strong>Next:</strong> {v.next_person.name ? `${v.next_person.name} ` : ""}{v.next_person.text}</p>
      ) : null}
      <p className="small muted">
        A difference is seen, not explained: the videos may differ in more than one thing, and among many looks some differences are chance. Nothing is changed because of it. To find out, plan a comparison in the <Link href="/learning">Learning Center</Link>.{" "}
        {v.timezone_set ? `Times of day are on the clock of the channel (${v.timezone}).` : "The channel has no time zone yet, so times of day are in UTC."}
      </p>
    </div>
  );
}
