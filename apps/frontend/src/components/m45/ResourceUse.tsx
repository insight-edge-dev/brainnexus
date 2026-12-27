"use client";

/** Processor and memory each agent really used for a brand (Mission 45): measured per step, "not measured" where it is not. */
import { useCallback, useState } from "react";
import type { ResourceTotal, ResourceUse as Use, RoleResources } from "../../contracts/generated";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { memoryText, processorText, resourceUse, type Hours } from "../../lib/work-registry";
import { DataTable } from "../ui/kit";
import { EmptyState } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { Segments } from "../ui/surface";

const PERIODS: { id: `${Hours}`; label: string }[] = [{ id: "24", label: "One day" }, { id: "168", label: "Seven days" }, { id: "720", label: "30 days" }];
const measured = (x: ResourceTotal) => (x.measured === x.steps ? `${x.steps}, all measured` : `${x.steps}, ${x.not_measured} not measured`);

export function ResourceUse({ mode, brand, tenant }: { mode: ApiMode; brand: string; tenant: string | null }) {
  const [hours, setHours] = useState<Hours>(24);
  const load = useCallback(() => resourceUse(brand, hours, tenant), [brand, hours, tenant]);
  const res = useSandbox<Use>(mode, load);
  return (
    <section className="card card-pad stack" data-testid="resource-use" aria-label="Processor and memory">
      <h2 style={{ margin: 0 }}>Processor and memory</h2>
      <p className="small muted" style={{ margin: 0 }}>
        Measured while an agent does a step. Waiting for an answer is not part of the processor time. The memory is what the whole program held, so it is an upper limit and no agent&apos;s own share. Films are made by a separate program and are not measured here.
      </p>
      <Segments<`${Hours}`> label="Period" value={`${hours}`} onChange={(h) => setHours(Number(h) as Hours)} options={PERIODS} testId="resource-hours" />
      <ResourceGate resources={[res]} header={null} loadingLabel="Adding up the steps…" rows={2}>
        {() => {
          const d = res.state.data as Use;
          return (
            <>
              <dl className="kv" data-testid="resource-totals">
                <dt>This brand</dt>
                <dd>{total(d.brand)}</dd>
                {d.client ? (
                  <>
                    <dt>The whole client</dt>
                    <dd>{total(d.client)} Brands with work: {d.client.brands}.</dd>
                  </>
                ) : null}
                {d.without_role.steps ? (
                  <>
                    <dt>Work of no single agent</dt>
                    <dd>{d.without_role.steps} stages of the production, {d.without_role.measured ? processorText(d.without_role.cpu_ms) : "not measured"}</dd>
                  </>
                ) : null}
              </dl>
              <DataTable<RoleResources>
                caption="Processor and memory by agent"
                rows={d.roles}
                rowKey={(x) => x.id}
                none={<EmptyState icon="cpu" title="No agent did a step for this brand in this period." testId="resource-none" />}
                testId="resource"
                columns={[
                  { id: "n", head: "Agent", cell: (x) => x.name },
                  { id: "s", head: "Steps", cell: measured },
                  { id: "c", head: "Processor time", cell: (x) => processorText(x.cpu_ms) },
                  { id: "m", head: "Most for one step", cell: (x) => processorText(x.most_cpu_ms) },
                  { id: "r", head: "Memory at most", cell: (x) => memoryText(x.memory_mb) },
                ]}
              />
              {d.roles.length && d.resting.length ? <p className="small muted" style={{ margin: 0 }} data-testid="resource-resting">{d.resting.length} other agents did nothing in this period and used nothing.</p> : null}
            </>
          );
        }}
      </ResourceGate>
    </section>
  );
}

function total(x: ResourceTotal): string {
  if (!x.steps) return "no steps in this period.";
  return x.measured ? `${processorText(x.cpu_ms)} of processor time, at most ${memoryText(x.memory_mb)} of memory. Steps: ${measured(x)}.` : `not measured. Steps: ${x.steps}.`;
}
