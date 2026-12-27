"use client";

/**
 * The figures of a channel week by week (Mission 45; the stored answers of GET …/analytics/snapshots, missing weeks through POST
 * …/analytics/ingest). Only whole weeks, Monday to Sunday, so that a week stays the same week tomorrow. A week without a stored
 * answer is a gap in the line, never a zero.
 */
import { useState } from "react";
import { addDays } from "../../lib/calendar-days";
import { YT_METRIC_LABEL, youtubeApi, type YouTubeSnapshotView } from "../../lib/publishing-client";
import { ActionStatus, useAction } from "../m37/common";
import { FilterSelect } from "../ui/kit";
import { TrendChart } from "../ui/surface";

const WEEKS = 12;
const METRICS = ["views", "estimated_minutes_watched", "average_view_duration_seconds", "likes", "comments", "shares", "subscribers_gained", "subscribers_lost"];

/** The Mondays of the last whole weeks, oldest first. */
export function lastWeeks(today: string, n: number = WEEKS): string[] {
  const back = (new Date(`${today}T00:00:00Z`).getUTCDay() + 6) % 7; // days since this Monday
  const monday = addDays(today, -back);
  return Array.from({ length: n }, (_, i) => addDays(monday, -7 * (n - i)));
}

/** The answer that counts for one week. Once a channel has real figures, its practice figures do not count. */
export function weekOf(items: YouTubeSnapshotView[], monday: string): YouTubeSnapshotView | null {
  const channel = items.filter((s) => s.level === "channel" && !s.superseded);
  const counted = channel.some((s) => !s.synthetic) ? channel.filter((s) => !s.synthetic) : channel;
  return counted.find((s) => s.period_start === monday && s.period_end === addDays(monday, 6)) ?? null;
}

export function WeeklyCourse({ accountId, items, block, onDone }: { accountId: string; items: YouTubeSnapshotView[]; block: string | null; onDone: () => void }) {
  const [metric, setMetric] = useState("views");
  const [weeks] = useState(() => lastWeeks(new Date().toISOString().slice(0, 10)));
  const act = useAction();
  const stored = weeks.map((w) => weekOf(items, w));
  const missing = weeks.filter((_, i) => stored[i] === null);
  const value = (s: YouTubeSnapshotView | null) => {
    const v = s ? (s.metrics as Record<string, unknown>)[metric] : null;
    return typeof v === "number" && Number.isFinite(v) ? v : null;
  };
  const fetchMissing = () =>
    act
      .run(async () => {
        for (const w of missing) await youtubeApi.ingest(accountId, { start: w, end: addDays(w, 6) });
        return `${missing.length} ${missing.length === 1 ? "week is" : "weeks are"} stored.`;
      })
      .then(onDone);
  return (
    <section className="stack" aria-labelledby="weeks-h" data-testid="weekly-course">
      <h3 id="weeks-h">Course of the last {WEEKS} weeks</h3>
      <p className="small">Whole weeks, each named by its Monday{stored.some((s) => s?.synthetic) ? ". These are test data" : ""}.</p>
      <div className="toolbar">
        <FilterSelect label="Figure" value={metric} options={METRICS.map((m) => ({ value: m, label: YT_METRIC_LABEL[m] }))} onChange={setMetric} testId="weekly-metric" />
        {missing.length ? <button type="button" className="btn btn-sm" disabled={act.busy || !!block} title={block ?? undefined} onClick={() => void fetchMissing()} data-testid="weekly-fetch">{act.busy ? "Fetching…" : `Fetch ${missing.length} missing ${missing.length === 1 ? "week" : "weeks"}`}</button> : null}
      </div>
      <ActionStatus a={act} testId="weekly-action" />
      <TrendChart label={`${YT_METRIC_LABEL[metric]} per week`} now={stored.map(value)} days={weeks} step="Week" empty={<p>{missing.length === WEEKS ? "No week is stored yet." : "YouTube did not report this figure for these weeks."}</p>} />
      <p className="small muted" data-testid="weekly-gaps">{missing.length ? `${missing.length} of ${WEEKS} weeks have no stored figures. They stay empty and are not counted as zero.` : "Every week has stored figures. A figure YouTube does not report stays empty."}</p>
    </section>
  );
}
