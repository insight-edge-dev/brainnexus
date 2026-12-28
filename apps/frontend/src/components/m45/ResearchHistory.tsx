"use client";

/** The approved figures and signals of a brand (Mission 45): what the next calculation counts as well (GET research/history). */
import Link from "next/link";
import { useCallback, useState } from "react";
import type { HistoryHeld, HistorySeries, HistorySignal, ResearchHistory as History } from "../../contracts/generated";
import { formatUtc, humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { researchApi } from "../../lib/research-client";
import { SPANS, periodOf, type Span } from "../../lib/research-entry";
import { useSandbox } from "../../lib/use-sandbox";
import { ToneBadge } from "../m41ld/common";
import { DataTable, FilterSelect } from "../ui/kit";
import { EmptyState, Notice } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { Segments, TrendChart } from "../ui/surface";
import { SeasonMark, useSeasons } from "./Season";
import { SignalPieces } from "./SignalPieces";

const nameOf = (s: HistorySeries) => `${humanize(s.metric)}${s.region ? `, ${s.region}` : ""}, per ${s.covers}, ${s.source_id}${s.practice ? " (practice)" : ""}`;
const keyOf = (s: HistorySeries) => [s.source_id, s.metric, s.unit, s.kind, s.practice, s.covers, s.region].join("|");

type Time = Span | "all";
const TIMES: { id: Time; label: string }[] = [...SPANS, { id: "all", label: "Everything" }];

/** One figure over the chosen time, against the same time before. */
function Figure({ s }: { s: HistorySeries }) {
  const [time, setTime] = useState<Time>("all");
  const p = periodOf(s.points, time === "all" ? null : Number(time));
  const label = TIMES.find((t) => t.id === time)?.label ?? "";
  const n = (v: number) => v.toLocaleString("en", { maximumFractionDigits: 2 });
  return (
    <div className="stack">
      <Segments<Time> label="Time shown" value={time} options={TIMES} onChange={setTime} testId="history-time" />
      <p className="small" style={{ margin: 0 }} data-testid="history-change">
        {p.now === null
          ? `No figure here covers ${label} or less, so this says nothing about ${label}.`
          : time === "all"
            ? `${s.points.length} figures, average ${n(p.now)}.`
            : p.before === null
              ? `Average ${n(p.now)}. There is no figure for the ${label} before, so no change is given.`
              : `Average ${n(p.now)}, the ${label} before ${n(p.before)}${p.change === null ? "" : `: ${p.change > 0 ? "+" : ""}${p.change} %`}.`}
      </p>
      {p.points.length ? <TrendChart label={nameOf(s)} now={p.points.map((x) => x.value)} days={p.points.map((x) => x.start_at.slice(0, 10))} unit={humanize(s.unit).toLowerCase()} /> : null}
    </div>
  );
}

/** Approved, but not counted: AI may not read where it comes from, or nobody has said that it may. */
function Held({ held }: { held: HistoryHeld[] }) {
  const of = (v: HistoryHeld["ai_use"]) => held.filter((x) => x.ai_use === v).map((x) => x.source_id).join(", ");
  const unknown = of("unknown"), refused = of("refused");
  return (
    <Notice tone="warn">
      <span data-testid="history-held" style={{ overflowWrap: "anywhere" }}>
        {unknown ? <>Approved entries from {unknown} do not count: nobody recorded that AI may read them. <a href="#research-entry-h">Enter them again</a> and answer &quot;May AI read it?&quot;. </> : null}
        {refused ? <>Entries from {refused} do not count, because AI may not read them. <Link href="/intelligence/sources#ai-use-h">May AI read it?</Link></> : null}
      </span>
    </Notice>
  );
}

export function ResearchHistory({ mode, brand }: { mode: ApiMode; brand: string }) {
  const load = useCallback(() => researchApi.history(brand), [brand]);
  const res = useSandbox<History>(mode, load);
  const [chosen, setChosen] = useState("");
  const seasons = useSeasons(mode, brand, (res.state.data?.signals ?? []).map((x) => x.topic));
  return (
    <section className="card card-pad stack" data-testid="research-history" aria-label="Approved figures and signals">
      <h2 style={{ margin: 0 }}>Approved figures and signals</h2>
      <p className="small muted" style={{ margin: 0 }}>
        What people entered and a second person approved. The next calculation of this brand counts it as well. To correct a figure, enter it again for the same source and period: the newer one replaces it after its approval.
      </p>
      <ResourceGate resources={[res]} header={null} loadingLabel="Loading the approved figures…" rows={2}>
        {() => {
          const d = res.state.data as History;
          const held = d.held_back ?? [];
          if (!d.series.length && !d.signals.length && !held.length && !d.pieces.length)
            return <EmptyState icon="database" title="Nothing is approved yet" testId="history-empty">Enter figures or what you noticed. They count after a second person approved them.</EmptyState>;
          const s = d.series.find((x) => keyOf(x) === chosen) ?? d.series[0];
          return (
            <div className="stack">
              {held.length ? <Held held={held} /> : null}
              {s ? (
                <>
                  {d.series.length > 1 ? <FilterSelect label="Figure" value={keyOf(s)} onChange={setChosen} options={d.series.map((x) => ({ value: keyOf(x), label: nameOf(x) }))} testId="history-series" /> : <p className="small" style={{ margin: 0 }}>{nameOf(s)}</p>}
                  <Figure key={keyOf(s)} s={s} />
                </>
              ) : null}
              {d.pieces.length ? <SignalPieces brand={brand} pieces={d.pieces} mayAsk={d.can_ask} onSent={res.refresh} /> : null}
              {d.signals.length ? (
                <DataTable<HistorySignal>
                  caption="Approved signals"
                  rows={d.signals}
                  rowKey={(x) => `${x.topic}|${x.source_id}`}
                  none={null}
                  testId="history-signal"
                  columns={[
                    { id: "t", head: "Subject", cell: (x) => <>{x.topic} <SeasonMark seasons={seasons} subject={x.topic} /></>, wide: true },
                    { id: "s", head: "Seen by", cell: (x) => <>{x.source_id} {x.practice ? <ToneBadge tone="idle">Practice</ToneBadge> : null}</> },
                    { id: "o", head: "Seen on", cell: (x) => formatUtc(x.observed_at) },
                    { id: "f", head: "Counts", cell: (x) => (x.in_force ? <ToneBadge tone="ok">{`until ${formatUtc(x.expires_at)}`}</ToneBadge> : <ToneBadge tone="idle">no longer, it ran out</ToneBadge>) },
                  ]}
                />
              ) : null}
            </div>
          );
        }}
      </ResourceGate>
    </section>
  );
}
