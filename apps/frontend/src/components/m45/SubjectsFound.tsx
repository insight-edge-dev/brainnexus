"use client";

/**
 * Every subject found for a brand in the last 30 days (Mission 45, TR01-02): how sure it is, which checks it passed and what to
 * do with it, and the twenty ways of looking, also those without a source (GET research/subjects). Nothing starts here.
 */
import { useCallback } from "react";
import type { SubjectEngine, SubjectFound, SubjectsFound as Found } from "../../contracts/generated";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { researchApi } from "../../lib/research-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ToneBadge } from "../m41ld/common";
import { DataTable } from "../ui/kit";
import { EmptyState } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

const TODO = { act: ["Make it now", "ok"], prepare: ["Prepare it", "warn"], observe: ["Only watch it", "idle"] } as const;
const FAMILY: Record<SubjectEngine["family"], string> = { demand: "What is wanted", audience: "Who it is for", compounding: "What spreads by itself", conversion: "What leads to customers" };
const FROM: Record<SubjectFound["found_by"], string> = { plan: "content plan", observation: "observation", market: "market research" };
const CHECK: Record<SubjectFound["gates"][number]["name"], string> = { evidence: "Support", current: "Still true", wording: "Wording", rights: "Rights", repeat: "Not a repeat", rules: "Rules" };

function Checks({ x }: { x: SubjectFound }) {
  const left = x.gates.filter((g) => g.outcome !== "passed");
  if (!left.length) return <>All {x.gates.length} passed</>;
  return (
    <ul style={{ margin: 0, paddingInlineStart: "1rem" }}>
      {left.map((g) => <li key={g.name}>{CHECK[g.name]}: {g.why}</li>)}
    </ul>
  );
}

export function SubjectsFound({ mode, brand }: { mode: ApiMode; brand: string }) {
  const load = useCallback(() => researchApi.subjects(brand), [brand]);
  const res = useSandbox<Found>(mode, load);
  return (
    <section className="card card-pad stack" data-testid="subjects-found" aria-label="Subjects found">
      <h2 style={{ margin: 0 }}>Subjects found</h2>
      <p className="small muted" style={{ margin: 0 }}>
        From content plans, observations and market research of the last 30 days. A subject that fails a check is only watched, however well it scores. Nothing starts by itself.
      </p>
      <ResourceGate resources={[res]} header={null} loadingLabel="Loading the subjects…" rows={2}>
        {() => {
          const d = res.state.data as Found;
          return (
            <div className="stack">
              {d.items.length ? (
                <DataTable<SubjectFound>
                  caption="Subjects found and what to do with them"
                  rows={d.items}
                  rowKey={(x) => `${x.engine}|${x.topic}`}
                  none={null}
                  testId="subject-found"
                  columns={[
                    { id: "t", head: "Subject", cell: (x) => <>{x.topic} {x.practice ? <ToneBadge tone="idle">Practice</ToneBadge> : null}</>, wide: true },
                    { id: "d", head: "What to do", cell: (x) => <ToneBadge tone={TODO[x.decision][1]}>{TODO[x.decision][0]}</ToneBadge> },
                    { id: "c", head: "How sure", cell: (x) => `${Math.round(x.confidence * 100)} of 100` },
                    { id: "g", head: "Checks", cell: (x) => <Checks x={x} /> },
                    { id: "f", head: "Found by", cell: (x) => <>{x.engine_name}<div className="small muted">{FROM[x.found_by]}{x.expires_at ? `, until ${formatUtc(x.expires_at)}` : ""}</div></> },
                  ]}
                />
              ) : (
                <EmptyState icon="search" title="No subject yet" testId="subjects-empty">Enter what you noticed, or let a content plan be made.</EmptyState>
              )}
              <details data-testid="subject-engines">
                <summary>Where subjects can come from ({d.engines.filter((e) => e.source).length} of {d.engines.length} have a source)</summary>
                <DataTable<SubjectEngine>
                  caption="The ways of looking for subjects"
                  rows={d.engines}
                  rowKey={(e) => e.key}
                  none={null}
                  testId="subject-engine"
                  columns={[
                    { id: "n", head: "Looks for", cell: (e) => <>{e.name}<div className="small muted">{FAMILY[e.family]}</div></>, wide: true },
                    { id: "l", head: "That means", cell: (e) => e.looks_at },
                    { id: "s", head: "Reads", cell: (e) => e.source ?? <ToneBadge tone="idle">Nothing is connected</ToneBadge> },
                    { id: "f", head: "Found", cell: (e) => (e.source ? e.found : "–") },
                  ]}
                />
              </details>
            </div>
          );
        }}
      </ResourceGate>
    </section>
  );
}
