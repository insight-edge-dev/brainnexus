"use client";

/** What each engine really delivered for a brand (Mission 45): the stored orders and what people decided, never a ranking. */
import { useCallback } from "react";
import Link from "next/link";
import type { EngineLine, EngineResults as Results } from "../../contracts/generated";
import { creditsText } from "../../lib/credits";
import { durationText } from "../../lib/executions-client";
import type { ApiMode } from "../../lib/mode";
import { optionText, providerName } from "../../lib/studio-client";
import { useClientAudience } from "../../lib/use-audience";
import { useSandbox } from "../../lib/use-sandbox";
import { WORK_OF_ENGINE, engineResults } from "../../lib/work-registry";
import { ToneBadge } from "../m41ld/common";
import { DataTable } from "../ui/kit";
import { EmptyState } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { EngineChanges } from "./EngineChanges";

const people = (x: EngineLine) =>
  x.reviewed ? `${x.approved} approved, ${x.sent_back} sent back, ${x.rejected} rejected` : x.pieces ? "nobody has decided yet" : "not part of a piece";

export function EngineResults({ mode, brand, tenant, platform, roles }: { mode: ApiMode; brand: string; tenant: string | null; platform: boolean; roles: readonly string[] | null }) {
  const client = useClientAudience();
  const load = useCallback(() => engineResults(brand, tenant), [brand, tenant]);
  const res = useSandbox<Results>(mode, load);
  return (
    <section className="card card-pad stack" data-testid="engine-results" aria-label="What the engines delivered">
      <h2 style={{ margin: 0 }}>What the engines delivered</h2>
      <p className="small muted" style={{ margin: 0 }}>
        Counted from the stored orders of this brand. Nothing is switched by itself: people decide, and every choice can be taken back.
        {platform ? <> <Link href="/platform/provider-selection">Choose the engines</Link></> : null}
      </p>
      <ResourceGate resources={[res]} header={null} loadingLabel="Counting the orders…" rows={2}>
        {() => (
          <>
            <DataTable<EngineLine>
            caption="What the engines delivered"
            rows={(res.state.data as Results).lines}
            rowKey={(x) => `${x.provider_id}|${x.model_id}|${x.operation}|${x.practice}`}
            none={<EmptyState icon="cpu" title="No engine has worked for this brand yet." testId="engine-none" />}
            testId="engine"
            columns={[
              { id: "n", head: "Engine", cell: (x) => <>{providerName(x.provider_id)}<div className="cell-sub">{x.provider_id === "mock" ? "no real service" : x.model_id ? optionText(x.model_id) : "no model named"}</div></> },
              { id: "w", head: "Work", cell: (x) => <>{WORK_OF_ENGINE[x.operation] ?? "Other work"} {x.practice ? <ToneBadge tone="idle">Practice</ToneBadge> : null}</> },
              { id: "o", head: "Delivered", cell: (x) => <>{x.delivered} of {x.orders}{x.unclear ? <div className="cell-sub">{x.unclear} with an unclear end</div> : null}</> },
              { id: "t", head: "Usual time", cell: (x) => (x.usual_ms == null ? "not known" : durationText(x.usual_ms)) },
              ...(client ? [] : [{ id: "c", head: "Charged per order", cell: (x: EngineLine) => (x.practice ? "practice, nothing charged" : x.charged_per_order_microcredits == null ? "no confirmed charge" : creditsText(x.charged_per_order_microcredits)) }]),
              { id: "p", head: "What people decided", cell: people },
              { id: "v", head: "Comparison", cell: (x) => x.note, wide: true },
            ]}
          />
          <EngineChanges d={res.state.data as Results} brand={brand} own={tenant === null} roles={roles} onChanged={res.refresh} />
          </>
        )}
      </ResourceGate>
    </section>
  );
}
