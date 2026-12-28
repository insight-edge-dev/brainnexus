"use client";

/**
 * What became of the approved observations of a brand (Mission 46, GET research/observations): how long it took to the first request
 * or brief and to the approved piece, what the pieces achieved, and how many led to a piece, by source. It only shows; a person
 * changes how often a source is read.
 */
import Link from "next/link";
import { useCallback } from "react";
import type { ObservationPiece, ObservationResult, ObservationResultList, ObservationSource } from "../../contracts/generated";
import { contentHref } from "../../lib/content-client";
import { formatUtc, humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { researchApi } from "../../lib/research-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ToneBadge } from "../m41ld/common";
import { DataTable } from "../ui/kit";
import { EmptyState, Notice } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { everyText } from "./SourceManagerView";

const HOW: Record<ObservationResult["how"], string> = { entered: "entered by a person", taken_over: "taken over from a source", found: "found by the analysis" };
const NONE = "not available";

/** How long something took, in the largest unit that still says something. */
function took(minutes: number | null): string {
  if (minutes === null) return NONE;
  if (minutes < 1) return "less than a minute";
  if (minutes < 120) return `${minutes} min`;
  return minutes < 2880 ? `${Math.round(minutes / 60)} hours` : `${Math.round(minutes / 1440)} days`;
}

function Piece({ p }: { p: ObservationPiece }) {
  return (
    <li data-testid="observation-piece">
      {/^(pr|ar)-/.test(p.content_id) ? <Link href={contentHref(p.content_id, null)}>{p.title}</Link> : p.title}
      <div className="small muted">
        {p.results.length ? p.results.map((r) => `${r.label} ${r.value.toLocaleString("en")} (${humanize(r.platform)})`).join(", ") : p.why}
      </div>
    </li>
  );
}

function Sources({ d }: { d: ObservationResultList }) {
  const read = d.sources.some((s) => s.read_every_minutes !== null);
  return (
    <div className="stack" style={{ gap: "0.5rem" }}>
      <h3 style={{ margin: 0 }}>By source</h3>
      <DataTable<ObservationSource>
        caption="Approved observations and pieces by source"
        rows={d.sources}
        rowKey={(s) => `${s.source}|${s.practice}|${s.read_every_minutes}`}
        none={null}
        testId="observation-source"
        columns={[
          { id: "s", head: "Source", cell: (s) => <>{s.source} {s.practice ? <ToneBadge tone="idle">Practice</ToneBadge> : null}</>, wide: true },
          { id: "n", head: "Led to a piece", cell: (s) => `${s.with_piece} of ${s.approved}` },
          { id: "f", head: "Usually to the first step", cell: (s) => took(s.usual_step_minutes) },
          { id: "p", head: "Usually to the piece", cell: (s) => took(s.usual_piece_minutes) },
          { id: "e", head: "Is read", cell: (s) => (s.read_every_minutes === null ? "by people" : <>{everyText(s.read_every_minutes)}<div className="small muted">{s.read_after_minutes === null ? "How soon after publication: not available" : `Usually ${took(s.read_after_minutes)} after publication`}</div></>) },
        ]}
      />
      <p className="small muted" style={{ margin: 0 }}>
        One that several sources saw counts for each of them.{read ? " How often a source is read is set for each source." : ""} What a subject needs before it counts is the same for every brand and is not set here.
      </p>
    </div>
  );
}

export function ObservationResults({ mode, brand }: { mode: ApiMode; brand: string }) {
  const load = useCallback(() => researchApi.observations(brand), [brand]);
  const res = useSandbox<ObservationResultList>(mode, load);
  return (
    <section className="card card-pad stack" data-testid="observation-results" aria-label="What became of the observations">
      <h2 style={{ margin: 0 }}>What became of the observations</h2>
      <p className="small muted" style={{ margin: 0 }}>
        Counted from the moment an observation was approved, or confirmed by the analysis. Only links that were recorded when the work began are used.
      </p>
      <ResourceGate resources={[res]} header={null} loadingLabel="Loading what became of them…" rows={2}>
        {() => {
          const d = res.state.data as ObservationResultList;
          return (
            <div className="stack">
              {d.limited ? <Notice tone="info"><span data-testid="observation-limited">You see the pieces of your property only. Requests and pieces of the rest of the brand are not counted here.</span></Notice> : null}
              {d.sources.length ? <Sources d={d} /> : null}
              {d.items.length ? (
                <DataTable<ObservationResult>
                  caption="Observations and what became of them"
                  rows={d.items}
                  rowKey={(x) => x.ref}
                  none={null}
                  testId="observation"
                  columns={[
                    { id: "t", head: "Observation", cell: (x) => <>{x.topic} {x.practice ? <ToneBadge tone="idle">Practice</ToneBadge> : null}<div className="small muted">{HOW[x.how]}{x.seen_by.length ? `: ${x.seen_by.join(", ")}` : ""}</div></>, wide: true },
                    { id: "c", head: "Approved or confirmed", cell: (x) => (x.confirmed_at ? formatUtc(x.confirmed_at) : "time not recorded") },
                    { id: "f", head: "To the first request or brief", cell: (x) => (x.begun ? took(x.first_step_minutes) : "nothing was begun") },
                    { id: "p", head: "To the approved piece", cell: (x) => (x.why_no_piece === null ? took(x.piece_minutes) : NONE) },
                    { id: "r", head: "What came of it", cell: (x) => (x.pieces.length ? <ul style={{ margin: 0, paddingInlineStart: "1rem" }}>{x.pieces.map((p) => <Piece key={p.content_id} p={p} />)}</ul> : x.why_no_piece), wide: true },
                  ]}
                />
              ) : (
                <EmptyState icon="search" title="No approved observation yet" testId="observations-empty">Enter what you noticed. It appears here after a second person approved it.</EmptyState>
              )}
              {d.more ? <p className="small muted" style={{ margin: 0 }}>{d.more} older ones are not in this list. They are in the counts.</p> : null}
              {d.pieces_not_recorded ? (
                <p className="small" style={{ margin: 0 }} data-testid="observation-not-recorded">
                  {d.pieces_not_recorded === 1 ? "1 approved piece names" : `${d.pieces_not_recorded} approved pieces name`} no observation: where the subject came from is not recorded.
                </p>
              ) : null}
            </div>
          );
        }}
      </ResourceGate>
    </section>
  );
}
