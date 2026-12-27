"use client";

/**
 * Where the viewers of one video came from and how far they watched (Mission 45; GET and POST /youtube/accounts/{id}/analytics/viewing).
 * The platform's own answers; what it did not say is "not reported", never 0. A comparison only with videos of the same format.
 */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { PiecePerformanceItem, TrafficSource, VideoViewing as View } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { youtubeApi } from "../../lib/publishing-client";
import { NOT_REPORTED } from "../../lib/reported";
import { useSandbox } from "../../lib/use-sandbox";
import { ActionStatus, RoleNote, useAction } from "../m37/common";
import { DataTable, FilterSelect, type Column } from "../ui/kit";
import { SectionState } from "../ui/resource";
import { TrendChart } from "../ui/surface";

const num = (v: number | null) => (v === null ? NOT_REPORTED : v.toLocaleString("en", { maximumFractionDigits: 1 }));
const part = (v: number | null) => (v === null ? "–" : `${Math.round(v * 100)} %`);
const NOT_THERE = { not_fetched: "Nobody has fetched this yet.", not_reported: "YouTube gave no answer for these days. That is unknown, not 0.", reported: "" } as const;

export function VideoViewing({ mode, accountId, days, pieces, block }: { mode: ApiMode; accountId: string; days: number; pieces: PiecePerformanceItem[]; block: string | null }) {
  const can = pieces.filter((x) => x.state === "measured" || x.state === "not_fetched");
  const [open, setOpen] = useState(false);
  const [job, setJob] = useState("");
  const chosen = can.find((x) => x.job_id === job) ?? can[0];
  return (
    <details className="fold" data-testid="video-viewing" onToggle={(e) => e.currentTarget.open && setOpen(true)}>
      <summary>Where viewers came from, and how far they watched</summary>
      {!open ? null : !chosen ? <p className="small muted" data-testid="viewing-none">No video of this channel has its {days} days behind it yet.</p> : (
        <div className="stack">
          <FilterSelect label="Video" value={chosen.job_id} onChange={setJob} options={can.map((x) => ({ value: x.job_id, label: x.title ?? x.video_id }))} testId="viewing-video" />
          <One key={chosen.job_id} mode={mode} accountId={accountId} jobId={chosen.job_id} days={days} block={block} />
        </div>
      )}
    </details>
  );
}

function One({ mode, accountId, jobId, days, block }: { mode: ApiMode; accountId: string; jobId: string; days: number; block: string | null }) {
  const load = useCallback(() => youtubeApi.viewing(accountId, jobId, days).then((data) => ({ available: true as const, data })), [accountId, jobId, days]);
  const r = useSandbox(mode, load);
  const act = useAction();
  const fetchIt = () =>
    void act
      .run(async () => {
        const v = await youtubeApi.fetchViewing(accountId, jobId, days);
        return v.traffic.state === "reported" || v.retention.state === "reported" ? `The answer of the platform is stored${v.synthetic ? " (test data)" : ""}.` : "The platform was asked and gave no figures for these days.";
      })
      .then(r.refresh);
  return (
    <div className="stack">
      <div className="btn-row"><button type="button" className="btn btn-sm" disabled={act.busy || !!block} onClick={fetchIt} data-testid="viewing-fetch">{act.busy ? "Fetching…" : "Fetch for this video"}</button></div>
      <RoleNote reason={block} testId="viewing-role-note" />
      <ActionStatus a={act} testId="viewing-action" />
      <SectionState state={r.state} retry={r.retry} what="Viewers of the video" contract="GET /sandbox/v1/youtube/accounts/{account_id}/analytics/viewing" testId="viewing-state">
        {(v) => <Shown v={v} />}
      </SectionState>
    </div>
  );
}

function Shown({ v }: { v: View }) {
  const columns: Column<TrafficSource>[] = [
    { id: "source", head: "Came from", cell: (x) => x.label },
    { id: "views", head: "Views", num: true, cell: (x) => num(x.views) },
    { id: "engaged", head: "Engaged views", num: true, cell: (x) => num(x.engaged_views), wide: true },
    { id: "minutes", head: "Minutes", num: true, cell: (x) => num(x.minutes), wide: true },
    { id: "share", head: "Part of the views", num: true, cell: (x) => part(x.share) },
    ...(v.traffic.compared_with ? [{ id: "middle", head: "Comparable videos", num: true, cell: (x: TrafficSource) => part(x.middle_share) }] : []),
  ];
  const points = v.retention.points;
  const last = points[points.length - 1];
  return (
    <div className="stack">
      <p className="small" style={{ margin: 0 }}>{v.period_start} to {v.period_end}. {v.synthetic ? <span className="badge badge-warn">test data</span> : null}</p>
      <h4 style={{ margin: 0 }}>Where viewers came from</h4>
      {v.traffic.state === "reported" ? (
        <>
          <DataTable caption="Where viewers came from" columns={columns} rows={v.traffic.sources} rowKey={(x) => x.source} none={null} testId="viewing-traffic" />
          <p className="small muted" style={{ margin: 0 }} data-testid="viewing-compared">{v.traffic.compared_with ? `Beside the middle value of ${v.traffic.compared_with} videos of the same format.` : `No comparison yet: ${v.traffic.missing} more ${v.traffic.missing === 1 ? "video" : "videos"} of the same format with these figures ${v.traffic.missing === 1 ? "is" : "are"} needed.`} A view is not an engaged view; the platform counts both for itself.</p>
          {v.traffic.question ? <p className="small" style={{ margin: 0 }} data-testid="viewing-question">{v.traffic.question.text} <Link href="/learning">Plan a comparison</Link></p> : null}
        </>
      ) : <p className="small muted" style={{ margin: 0 }} data-testid="viewing-traffic-none">{NOT_THERE[v.traffic.state]}</p>}
      <h4 style={{ margin: 0 }}>How far they watched</h4>
      {v.retention.state === "reported" && last ? (
        <>
          <TrendChart label="Still watching, by part of the video" now={points.map((x) => (x.watching === null ? null : Math.round(x.watching * 100)))} days={points.map((x) => `${Math.round(x.at * 100)} %`)} unit="%" step="Part of the video" />
          <p className="small muted" style={{ margin: 0 }} data-testid="viewing-end">At the end: {last.watching === null ? NOT_REPORTED : `${Math.round(last.watching * 100)} % of the views`}. More than 100 % means that a part was watched again.</p>
        </>
      ) : <p className="small muted" style={{ margin: 0 }} data-testid="viewing-retention-none">{NOT_THERE[v.retention.state]}</p>}
    </div>
  );
}
