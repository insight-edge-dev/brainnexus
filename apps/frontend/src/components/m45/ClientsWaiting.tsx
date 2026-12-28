"use client";

/**
 * Approvals, for the administrators of the platform (Mission 45): their own queue holds nothing of a client, and the approvers of
 * each client decide there. So the page says how many pieces wait at every client and leads to them; for the client named in the
 * address (or chosen on the page before) it shows the client's own queue, to read (Mission 46).
 */
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import type { ContentOverview } from "../../contracts/generated";
import { contentApi } from "../../lib/content-client";
import { useSandbox } from "../../lib/use-sandbox";
import { useChosen } from "../../lib/view-choice";
import { SectionGate } from "../m41/common";
import { EmptyState } from "../ui/primitives";
import { ClientQueue } from "./ClientQueue";
import { listHref } from "./CommandHome";

const load = () => contentApi.overview(null);
const waits = (n: number) => (n === 0 ? "nothing waits for a decision" : n === 1 ? "1 piece waits for a decision" : `${n} pieces wait for a decision`);

export function ClientsWaiting() {
  const address = useSearchParams().get("tenant");
  const [chosen] = useChosen();
  const named = address ?? chosen.tenant;
  const r = useSandbox<ContentOverview>("connected-sandbox", load);
  return (
    <section className="card" data-testid="clients-waiting">
      <div className="card-head">
        <h2>{named ? "Waiting at this client" : "Waiting at the clients"}</h2>
        {named ? <Link className="small" href="/content?status=awaiting_approval">See the content of all clients</Link> : null}
      </div>
      <SectionGate state={r.state} retry={r.retry} what="what waits at the clients" testId="clients-waiting-gate">
        {(o) => {
          const rows = o.clients.filter((c) => (named ? c.tenant_id === named : c.awaiting_approval > 0));
          if (!rows.length) return <EmptyState icon="approvals" title={named ? "No content of this client is recorded." : "No piece of a client waits for a decision."} />;
          return (
            <ul className="list">
              {rows.map((c) => (
                <li key={c.tenant_id} className="list-row" data-testid="client-waiting" data-tenant={c.tenant_id}>
                  <span className="grow">
                    <strong>{c.name ?? c.tenant_id}</strong> <span className="small muted">· {waits(c.awaiting_approval)}</span>
                  </span>
                  {c.awaiting_approval ? <Link className="btn btn-sm" href={listHref({ status: ["awaiting_approval"], tenant: c.tenant_id })} aria-label={`See the content of ${c.name ?? c.tenant_id}`}>See the content</Link> : null}
                </li>
              ))}
            </ul>
          );
        }}
      </SectionGate>
      {named ? <ClientQueue key={named} tenant={named} /> : null}
    </section>
  );
}
