"use client";

/**
 * Mission 45: which stored knowledge a piece was made from. It lists what the run recorded when it asked the knowledge
 * store (knowledge_references), never a guess: without a record it says so. A client viewer sees how many there were.
 */
import Link from "next/link";
import type { ContentItemDetail, ContentResearch } from "../../contracts/generated";
import { formatUtc, humanize } from "../../lib/format";
import { DataTable, type Column } from "../ui/kit";
import { EmptyState, Notice } from "../ui/primitives";

const LEVEL: Record<string, string> = { brand: "this brand", client: "this client", shared: "shared subject knowledge" };
const USE: Record<string, string> = { cited: "A statement rests on it", provided: "Given to the writer", context: "Background for the plan" };
const AGE: Record<string, string> = { fresh: "up to date", aging: "getting old", stale: "out of date", unknown: "not known" };

const COLUMNS: Column<ContentResearch>[] = [
  { id: "title", head: "Source", cell: (r) => <div style={{ minWidth: "14rem" }}>{r.title}<span className="cell-sub" style={{ display: "block" }}>{r.source ?? "source not reported"}{r.source_kind ? ` · ${humanize(r.source_kind)}` : ""}{r.synthetic ? " · practice data" : ""}</span></div> },
  { id: "use", head: "Used for", cell: (r) => USE[r.usage] ?? humanize(r.usage) },
  { id: "level", head: "Belongs to", cell: (r) => LEVEL[r.level] ?? humanize(r.level) },
  { id: "age", head: "Age", cell: (r) => (r.freshness ? (AGE[r.freshness] ?? humanize(r.freshness)) : "not reported") },
  { id: "proof", head: "May prove a statement", wide: true, cell: (r) => (r.supports_claims ? "yes" : "no") },
  { id: "at", head: "Read", wide: true, cell: (r) => (r.used_at ? formatUtc(r.used_at).split(", ").map((x) => <div key={x} style={{ whiteSpace: "nowrap" }}>{x}</div>) : "not reported") },
];

export function PieceSources({ d }: { d: ContentItemDetail }) {
  const { internal } = d.about;
  const rows = internal?.research ?? [];
  const run = d.links.production_run?.match(/[?&]run=([0-9a-f-]{36})/)?.[1];
  return (
    <div className="card" data-testid="content-sources">
      <div className="card-head">
        <h2>Sources</h2>
        <span className="small muted">The stored knowledge that version {d.selected_version} was made from.</span>
        {internal && run ? (
          <Link className="btn btn-sm" href={`/intelligence/why?execution_id=${run}`} data-testid="content-sources-passport">
            What each agent was given
          </Link>
        ) : null}
      </div>
      {!internal ? (
        <div className="card-body">
          <Notice tone="info">
            <span data-testid="content-sources-count">
              {d.knowledge_references === null ? "How many sources were used is not reported." : d.knowledge_references === 0 ? "No stored knowledge was used." : `${d.knowledge_references} source${d.knowledge_references === 1 ? " was" : "s were"} used.`}
            </span>{" "}
            The team of the brand sees which ones.
          </Notice>
        </div>
      ) : (
        <DataTable
          caption="Sources of this piece" columns={COLUMNS} rows={rows} rowKey={(r) => `${r.item_id ?? r.title}-${r.level}`} testId="content-sources-table"
          none={
            <EmptyState title={d.knowledge_references === null ? "Not recorded" : "No stored knowledge was used"} testId="content-sources-empty">
              {d.knowledge_references === null
                ? "This version has no record of what it was made from."
                : "The brand's knowledge had nothing for this topic, or the piece is not that far yet. Its statements count as not proven until a person checks them."}
            </EmptyState>
          }
        />
      )}
    </div>
  );
}
