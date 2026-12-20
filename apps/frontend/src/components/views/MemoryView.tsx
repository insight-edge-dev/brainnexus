"use client";

/**
 * /memory: brand memory and knowledge, read-only.
 *
 * The base contract exposes per-brand memory only as summary fields on GET /sandbox/v1/brands (memory_item_count,
 * voice_summary). There is no endpoint to read memory items, so that section shows an honest unavailable state.
 * Memory is per brand by default; cross-brand sharing is disabled. Research runs live on /research.
 */
import Link from "next/link";
import type { ApiMode } from "../../lib/mode";
import type { BrandList } from "../../contracts/generated";
import { sandboxApi } from "../../lib/sandbox-client";
import { useConsoleResource } from "../../lib/use-workflow";
import { formatInt } from "../../lib/format";
import { MOCK_WORKFLOW_BRANDS } from "../../mock/workflows";
import { SyntheticLabel } from "../SyntheticLabel";
import { EmptyState, Notice, PageHeader } from "../ui/primitives";
import { ApiUnavailable, ResourceGate } from "../ui/resource";
import { OfflineSampleNotice } from "../ui/workflow";

export const MEMORY_CONTRACT = "GET /sandbox/v1/brands/{brand_id}/memory?limit=&cursor= → {items: [{memory_id, kind, title, source, trust, created_at, synthetic}], next_cursor}";

function Header() {
  return (
    <PageHeader
      eyebrow="Operations · Knowledge"
      title="Brand Memory"
      subtitle="Per-brand memory and voice, as the backend reports them. Memory is isolated per brand (cross-brand sharing disabled) and untrusted input stays quarantined."
    />
  );
}

export function MemoryView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const brands = useConsoleResource<BrandList>(mode, sandboxApi.brands, MOCK_WORKFLOW_BRANDS);
  return (
    <ResourceGate resources={[brands]} header={<Header />} loadingLabel="Loading brand memory summaries…" rows={1}>
      {() => {
        const items = (brands.state.data as BrandList).items;
        return (
          <>
            <Header />
            <div className="stack" data-testid="memory">
              {offline && <OfflineSampleNotice what="brand summaries" />}
              <section className="card" data-testid="memory-brands">
                <div className="card-head">
                  <div>
                    <h2>
                      Brands in scope <SyntheticLabel />
                    </h2>
                    <p>Memory item count and voice summary from GET /sandbox/v1/brands.</p>
                  </div>
                </div>
                <div className="card-body">
                  {items.length === 0 ? (
                    <EmptyState icon="brand" title="No brand in scope" testId="memory-empty">
                      The principal has no brand in scope, so no memory can be read.
                    </EmptyState>
                  ) : (
                    <div className="table-wrap">
                      <table>
                        <caption>Brand memory summary (read-only)</caption>
                        <thead>
                          <tr>
                            <th scope="col">Brand</th>
                            <th scope="col" className="num">
                              Memory items
                            </th>
                            <th scope="col">Voice summary</th>
                          </tr>
                        </thead>
                        <tbody>
                          {items.map((b) => (
                            <tr key={b.brand_id} data-testid="memory-brand" data-brand={b.brand_id}>
                              <th scope="row">
                                {b.name} <code>{b.brand_id}</code>
                              </th>
                              <td className="num" data-testid="memory-count">
                                {typeof b.memory_item_count === "number" ? formatInt(b.memory_item_count) : "Unknown"}
                              </td>
                              <td>{b.voice_summary || "None recorded"}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </section>
              <ApiUnavailable what="Reading individual memory items" reason="the base contract has no brand memory read endpoint" contract={MEMORY_CONTRACT} testId="memory-unavailable" />
              <Notice tone="info">
                Research and signals: <Link href="/research">Research &amp; Signals</Link>. Articles and knowledge rules: <Link href="/articles">Articles &amp; Knowledge</Link>.
              </Notice>
            </div>
          </>
        );
      }}
    </ResourceGate>
  );
}
