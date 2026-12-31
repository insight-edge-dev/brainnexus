"use client";

/**
 * What ends soon (Mission 48): every permission, right, budget and certificate with its last day, what stops then, and who renews it on
 * which page. The records themselves are read; nothing is renewed here, and an end nobody knows is said as such.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { EndsItem, EndsList } from "../../contracts/generated";
import { guardianApi } from "../../lib/guardian-ops-client";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { SectionGate } from "../m41/common";
import { EmptyState } from "../ui/primitives";
import { Card, GuardianFrame, StateBadge } from "./GuardianFrame";

const AHEAD: [number, string][] = [[14, "14 days"], [60, "60 days"], [180, "6 months"], [400, "13 months"]];
const PLATFORM = "platform-operator";
const upper = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function EndsSoonView({ mode, client = false }: { mode: ApiMode; client?: boolean }) {
  const id = useId();
  const [days, setDays] = useState(60);
  const [whose, setWhose] = useState("");
  const load = useCallback(() => guardianApi.endsSoon(days), [days]);
  const list = useSandbox<EndsList>(mode, load);
  const owner = (t: string, brand: string | null) => [client ? "" : t === PLATFORM ? "Platform" : t, brand ?? ""].filter(Boolean).join(" · ");
  const mine = <T extends { tenant_id: string }>(xs: T[]) => (whose ? xs.filter((x) => x.tenant_id === whose) : xs);
  return (
    <GuardianFrame mode={mode} client={client} section="soon" title="What ends soon" subtitle="Every permission, right, budget and certificate with its last day. A warning comes 14, 7, 3 and 1 day before. Nothing is renewed by itself.">
      <SectionGate state={list.state} retry={list.retry} what="The list" testId="ends-state" rows={4}>
        {(d) => {
          const tenants = [...new Set([...d.items, ...d.no_end_known].map((x) => x.tenant_id))].sort((a, b) => (a === PLATFORM ? -1 : b === PLATFORM ? 1 : a.localeCompare(b)));
          const items = mine(d.items);
          const unknown = mine(d.no_end_known);
          return (
            <div className="stack">
              <div className="row" style={{ gap: "0.75rem", flexWrap: "wrap" }}>
                <div className="field"><label htmlFor={`${id}-d`}>Look ahead</label><select id={`${id}-d`} className="select" value={days} onChange={(e) => setDays(Number(e.target.value))} data-testid="ends-days">{AHEAD.map(([n, t]) => <option key={n} value={n}>{t}</option>)}</select></div>
                {client ? null : <div className="field"><label htmlFor={`${id}-w`}>Whose</label><select id={`${id}-w`} className="select" value={whose} onChange={(e) => setWhose(e.target.value)} data-testid="ends-whose"><option value="">Platform and all clients</option>{tenants.map((t) => <option key={t} value={t}>{t === PLATFORM ? "Platform" : t}</option>)}</select></div>}
              </div>
              <Card id="ends" title="Ends soon" sub="The nearest first. What has ended stays here for 30 days.">
                {items.length ? (
                  <div className="table-wrap" tabIndex={0} role="region" aria-label="What ends soon">
                    <table className="data-table">
                      <thead><tr><th scope="col">What</th><th scope="col">Last day</th><th scope="col">What stops then</th><th scope="col">Who renews it</th></tr></thead>
                      <tbody>{items.map((x) => <Row key={`${x.tenant_id}-${x.key}`} x={x} owner={owner(x.tenant_id, x.brand_id)} />)}</tbody>
                    </table>
                  </div>
                ) : <EmptyState icon="calendar" title="Nothing ends in this time">Choose a longer time to look further ahead.</EmptyState>}
              </Card>
              {unknown.length ? (
                <Card id="no-end-known" title="End not known" sub="Nobody can warn before these end.">
                  <ul className="list">
                    {unknown.map((x, i) => (
                      <li key={`${x.kind}-${x.tenant_id}-${x.name}-${i}`} className="list-row" data-testid="ends-unknown">
                        <div className="grow"><div className="list-title">{x.name}</div><div className="list-sub">{[x.kind_label, owner(x.tenant_id, x.brand_id)].filter(Boolean).join(" · ")}</div><div className="small">{x.why}</div></div>
                        {x.page ? <Link className="btn btn-sm" href={x.page}>Open</Link> : null}
                      </li>
                    ))}
                  </ul>
                </Card>
              ) : null}
            </div>
          );
        }}
      </SectionGate>
    </GuardianFrame>
  );
}

function Row({ x, owner }: { x: EndsItem; owner: string }) {
  return (
    <tr data-testid="ends-item" data-kind={x.kind} data-state={x.state}>
      <th scope="row"><strong>{x.name}</strong><div className="small muted">{[x.kind_label, owner].filter(Boolean).join(" · ")}</div>{x.note ? <div className="small">{x.note}</div> : null}</th>
      <td data-label="Last day"><div>{x.last_day}<div><StateBadge state={x.state} label={upper(x.words)} /></div></div></td>
      <td data-label="What stops then"><div>{x.stops}</div></td>
      <td data-label="Who renews it"><div>{x.who}{x.page ? <div><Link href={x.page}>Open the page</Link></div> : <div className="small muted">Ask the platform team.</div>}</div></td>
    </tr>
  );
}
