"use client";

import type { ApiMode } from "../../lib/mode";
import type { AgentList, WorkflowExecutionList } from "../../contracts/generated";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll, useSandbox } from "../../lib/use-sandbox";
import { formatUtc, humanize } from "../../lib/format";
import { Icon } from "../ui/Icon";
import { EmptyState, LoadingState, Notice, PageHeader, StatusBadge } from "../ui/primitives";

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Orchestration"
      title="Workflows"
      subtitle="Temporal is the sole durable workflow authority. Each content request runs ContentTaskWorkflow: reserve spend → generate draft → request approval. It never publishes."
      actions={
        onRefresh ? (
          <button type="button" className="btn btn-sm" onClick={onRefresh}>
            <Icon name="refresh" size={14} /> Refresh
          </button>
        ) : undefined
      }
    />
  );
}

function ConnectedWorkflows() {
  const wf = useSandbox<WorkflowExecutionList>("connected-sandbox", sandboxApi.workflows);
  const agents = useSandbox<AgentList>("connected-sandbox", sandboxApi.agents);
  const retryAll = useRetryAll(wf.retry, agents.retry);
  const refreshAll = useRetryAll(wf.refresh, agents.refresh);
  const failed = [wf, agents].find((s) => s.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!wf.state.data || !agents.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading workflow executions…" rows={2} />
      </>
    );
  }
  const runs = [...wf.state.data.items].sort((a, b) => ((a.started_at ?? "") < (b.started_at ?? "") ? 1 : -1));
  return (
    <>
      <Header onRefresh={refreshAll} />
      <div className="stack">
        <section className="card">
          <div className="card-head">
            <div>
              <h2>
                Workflow executions <SyntheticLabel />
              </h2>
              <p>From GET /sandbox/v1/workflows/executions</p>
            </div>
          </div>
          {runs.length === 0 ? (
            <EmptyState icon="workflows" title="No workflow executions yet">
              Executions appear here after a content request is created in Content Studio.
            </EmptyState>
          ) : (
            <div className="table-wrap">
              <table>
                <caption>Sandbox workflow executions</caption>
                <thead>
                  <tr>
                    <th scope="col">Workflow</th>
                    <th scope="col">Type</th>
                    <th scope="col">Status</th>
                    <th scope="col" className="num">Attempt</th>
                    <th scope="col">Started</th>
                    <th scope="col">Closed</th>
                  </tr>
                </thead>
                <tbody>
                  {runs.map((r) => (
                    <tr key={r.id} data-testid="workflow-row">
                      <th scope="row" className="mono" style={{ fontWeight: 500 }}>{r.id}</th>
                      <td>{r.type}</td>
                      <td><StatusBadge value={r.status} /></td>
                      <td className="num">{r.attempt}</td>
                      <td className="nowrap">{formatUtc(r.started_at)}</td>
                      <td className="nowrap">{formatUtc(r.closed_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="card">
          <div className="card-head">
            <div>
              <h2>Agent roster</h2>
              <p>Registry-defined roles run by one shared engine. Each keeps its own tool allowlist.</p>
            </div>
            <span className="badge badge-neutral">{agents.state.data.items.length} roles in sandbox</span>
          </div>
          <div className="card-body grid grid-3">
            {agents.state.data.items.map((a) => (
              <div key={a.role_id} className="card card-pad" style={{ background: "var(--surface-2)", boxShadow: "none" }}>
                <div className="row" style={{ marginBottom: "0.5rem" }}>
                  <span className="kpi-icon"><Icon name="cpu" size={15} /></span>
                  <div className="grow">
                    <h3>{a.name}</h3>
                    <span className="cell-sub mono">{a.role_id}</span>
                  </div>
                </div>
                <div className="chip-row" style={{ marginBottom: "0.4rem" }}>
                  <span className="badge badge-info">{humanize(a.status)}</span>
                </div>
                <p className="small muted">Capabilities: {a.capabilities.join(", ")}</p>
                <p className="small muted">Tools: {a.tools.join(", ")}</p>
              </div>
            ))}
          </div>
        </section>
      </div>
    </>
  );
}

export function WorkflowsView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo") {
    return (
      <>
        <Header />
        <Notice tone="warn">Workflow executions come from the local backend. Offline Demo Mode has none to show.</Notice>
      </>
    );
  }
  return <ConnectedWorkflows />;
}
