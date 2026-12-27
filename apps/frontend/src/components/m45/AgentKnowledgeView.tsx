"use client";

/** /intelligence/agents (Mission 45): every agent, what it has to know, what of it is stored, and when it last got it. */
import { useCallback, useState } from "react";
import type { AgentKnowledgeList } from "../../contracts/generated";
import { needText, readiness, intelApi } from "../../lib/intelligence-use";
import { formatUtc } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { ConnectedOnly, ScopeBar, useWorkspaceScope } from "../m37/common";
import { LdHeader, LdTabs, NoBrandInScope, ToneBadge } from "../m41ld/common";
import { EmptyState, KpiCard } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

function Header() {
  return (
    <LdHeader
      area="client"
      title="What the agents know"
      subtitle="Each agent has a written list of what it needs. Before a task it gets the approved entries that fit the subject, never the whole memory. Storing a document does not train a model."
      actions={<LdTabs area="client" current="/intelligence/agents" />}
    />
  );
}

export function AgentKnowledgeView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="What the agents know" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  return (
    <ResourceGate resources={[scope.ctx]} header={<Header />} loadingLabel="Loading your memberships…" rows={1}>
      {() => (
        <>
          <Header />
          <ScopeBar scope={scope} testId="agents-scope" />
          {scope.tenantId && scope.brandId ? (
            <Agents key={`${scope.tenantId}|${scope.brandId}`} mode={mode} brand={scope.brandId} tenant={scope.tenantParam} />
          ) : (
            <NoBrandInScope loading={scope.client.state.status === "loading"} testId="agents-no-brand" />
          )}
        </>
      )}
    </ResourceGate>
  );
}

function Agents({ mode, brand, tenant }: { mode: ApiMode; brand: string; tenant: string | null }) {
  const load = useCallback(() => intelApi.agents(brand, tenant), [brand, tenant]);
  const list = useSandbox<AgentKnowledgeList>(mode, load);
  const [dep, setDep] = useState("");
  const [gaps, setGaps] = useState(false);
  return (
    <ResourceGate resources={[list]} header={null} loadingLabel="Loading the agents…" rows={3}>
      {() => {
        const all = list.state.data?.items ?? [];
        const needing = all.filter((a) => a.needs.length > 0);
        const shown = all.filter((a) => (!dep || a.department === dep) && (!gaps || a.needs.some((n) => !n.stored)));
        return (
          <div className="stack section" data-testid="agents-knowledge">
            <div className="grid grid-kpi">
              <KpiCard icon="users" label="Agents" value={all.length} note={`${needing.length} of them need knowledge`} />
              <KpiCard icon="check" label="Everything stored" value={needing.filter((a) => a.needs.every((n) => n.stored)).length} note="All sources on their list hold something" />
              <KpiCard icon="activity" label="Worked for this brand" value={all.filter((a) => a.times > 0).length} note="Since the agents keep a record" />
            </div>
            <div className="row" style={{ gap: "0.75rem", flexWrap: "wrap", alignItems: "end" }}>
              <div className="field">
                <label htmlFor="agents-dep">Department</label>
                <select id="agents-dep" className="select" value={dep} onChange={(e) => setDep(e.target.value)} data-testid="agents-department">
                  <option value="">All departments</option>
                  {Array.from(new Set(all.map((a) => a.department))).sort().map((d) => (
                    <option key={d}>{d}</option>
                  ))}
                </select>
              </div>
              <label className="check-row">
                <input type="checkbox" checked={gaps} onChange={(e) => setGaps(e.target.checked)} data-testid="agents-gaps" /> Only agents with a gap
              </label>
            </div>
            {shown.length === 0 ? (
              <EmptyState icon="users" title="No agent fits this choice." testId="agents-empty" />
            ) : (
              <div className="table-wrap">
                <table data-testid="agents-table">
                  <thead>
                    <tr>
                      <th scope="col">Agent</th>
                      <th scope="col">What it needs</th>
                      <th scope="col">Stored for this brand</th>
                      <th scope="col">Last given</th>
                    </tr>
                  </thead>
                  <tbody>
                    {shown.map((a) => {
                      const r = readiness(a);
                      return (
                        <tr key={a.role_id} data-testid="agents-row" data-role={a.role_id}>
                          <td className="cell-title">
                            {a.name}
                            <div className="cell-sub">{a.department}</div>
                          </td>
                          <td className="small">
                            {a.why}
                            {a.needs.length ? (
                              <ul style={{ margin: "0.25rem 0 0", paddingLeft: "1.1rem" }}>
                                {a.needs.map((n) => (
                                  <li key={n.source} className={n.stored ? undefined : "muted"} data-stored={n.stored}>
                                    {needText(n)}
                                  </li>
                                ))}
                              </ul>
                            ) : null}
                          </td>
                          <td>
                            <ToneBadge tone={r.tone}>{r.text}</ToneBadge>
                          </td>
                          <td className="small">
                            {a.last_at ? formatUtc(a.last_at) : "Has not worked for this brand yet"}
                            {a.times ? (
                              <div className="cell-sub">
                                {a.with_knowledge} of {a.times} {a.times === 1 ? "task" : "tasks"} had fitting knowledge
                              </div>
                            ) : null}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        );
      }}
    </ResourceGate>
  );
}
