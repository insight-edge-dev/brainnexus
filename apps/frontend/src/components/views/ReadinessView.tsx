"use client";

/**
 * /readiness: AI execution status and agent/workflow readiness, read-only.
 *
 * - AI execution: real provider execution (GET /sandbox/v1/providers), the routing method and whether an LLM decides
 *   routing (GET /sandbox/v1/brain/registry: deterministic rules, llm_reasoning false).
 * - Registry counts and every agent as EXECUTABLE or blocked, with the reason the backend's own status gives
 *   (DEFINED/REGISTERED/IMPLEMENTED/TESTED) and the owned capabilities that are not executable.
 * - Recent Central Brain executions with their status and stop reason (GET /sandbox/v1/brain/executions).
 * Nothing on this page activates an agent, a capability, a workflow or a provider.
 */
import Link from "next/link";
import { useCallback } from "react";
import type { ApiMode } from "../../lib/mode";
import type { BrainAgentItem, BrainExecutionList, BrainExecutionOut, BrainRegistryResponse } from "../../contracts/generated";
import { providersApi, type ProvidersResult } from "../../lib/providers-client";
import { sandboxGet } from "../../lib/sandbox-client";
import { useConsoleResource } from "../../lib/use-workflow";
import { formatUtc, humanize, shortId } from "../../lib/format";
import { MOCK_PROVIDERS } from "../../mock/providers";
import { MOCK_BRAIN_EXECUTIONS, MOCK_BRAIN_REGISTRY } from "../../mock/readiness";
import { SyntheticLabel } from "../SyntheticLabel";
import { Icon } from "../ui/Icon";
import { EmptyState, KpiCard, Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { ApiUnavailable, ResourceGate, SectionState } from "../ui/resource";
import type { BrainTaskReadinessList } from "../../contracts/generated";
import { optionalGet, type Optional } from "../../lib/optional";
import { MOCK_BRAIN_TASKS } from "../../mock/intelligence";
import { OfflineSampleNotice } from "../ui/workflow";

const PROVIDERS_SAMPLE: ProvidersResult = { available: true, data: MOCK_PROVIDERS };
const TASKS_SAMPLE: Optional<BrainTaskReadinessList> = { available: true, data: MOCK_BRAIN_TASKS };
const TASKS_CONTRACT = "GET /sandbox/v1/brain/intelligence/tasks → BrainTaskReadinessList";

/** Mirrors registry.agent_status (Central Brain): the first rule that holds names why an agent is not executable. */
const BLOCK_REASON: Record<Exclude<BrainAgentItem["status"], "EXECUTABLE">, string> = {
  DEFINED: "Defined in the registry only",
  REGISTERED: "No capability handler is implemented for this role",
  IMPLEMENTED: "Handler implemented, but not every implementation carries acceptance tests",
  TESTED: "Tested, but no pair is authorized for execution (or the role is disabled)",
};

const registryApi = {
  registry: () => sandboxGet<BrainRegistryResponse>("brain/registry"),
  executions: () => sandboxGet<BrainExecutionList>("brain/executions?limit=25"),
  tasks: () => optionalGet<BrainTaskReadinessList>("brain/intelligence/tasks", "intelligence task readiness"),
};

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Insights · Central Brain"
      title="AI Execution & Readiness"
      subtitle="Whether anything can reach a real AI provider, how steps are routed, and which agents and capabilities are executable versus blocked (with the reason), read from the backend registry."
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

function AgentRow({ a }: { a: BrainAgentItem }) {
  const executable = a.status === "EXECUTABLE";
  const missing = a.owned_capabilities.filter((c) => !a.executable_capabilities.includes(c));
  return (
    <tr data-testid="agent-row" data-role={a.role_id} data-status={a.status} data-executable={String(executable)}>
      <th scope="row">
        <code>{a.role_id}</code> {a.name}
      </th>
      <td>
        <StatusBadge value={executable ? "ok" : "hold"} label={humanize(a.status)} />
      </td>
      <td data-testid="agent-reason">{a.status === "EXECUTABLE" ? "Executable" : BLOCK_REASON[a.status]}</td>
      <td>{a.executable_capabilities.length ? a.executable_capabilities.join(", ") : "None"}</td>
      <td data-testid="agent-missing">{missing.length ? missing.join(", ") : "None"}</td>
    </tr>
  );
}

function failureText(e: BrainExecutionOut): string | null {
  const f = e.failure;
  if (!f) return null;
  const code = typeof f.code === "string" ? f.code : typeof f.failure_class === "string" ? f.failure_class : null;
  const msg = typeof f.message === "string" ? f.message : null;
  return [code ? humanize(code) : null, msg].filter(Boolean).join(": ") || "stopped (no reason recorded)";
}

export function ReadinessView({ mode }: { mode: ApiMode }) {
  const offline = mode === "offline-demo";
  const providers = useConsoleResource<ProvidersResult>(mode, useCallback(() => providersApi.health(), []), PROVIDERS_SAMPLE);
  const registry = useConsoleResource<BrainRegistryResponse>(mode, registryApi.registry, MOCK_BRAIN_REGISTRY);
  const execs = useConsoleResource<BrainExecutionList>(mode, registryApi.executions, MOCK_BRAIN_EXECUTIONS);
  const tasks = useConsoleResource<Optional<BrainTaskReadinessList>>(mode, registryApi.tasks, TASKS_SAMPLE);
  const all = [providers, registry, execs];
  return (
    <ResourceGate resources={all} header={<Header />} loadingLabel="Loading AI execution status and registry…" kpis={4} rows={2}>
      {() => {
        const pr = providers.state.data as ProvidersResult;
        const r = registry.state.data as BrainRegistryResponse;
        const ex = (execs.state.data as BrainExecutionList).items;
        const realExec = pr.available ? pr.data.real_execution ?? "UNKNOWN" : "UNKNOWN";
        const executable = r.agents.filter((a) => a.status === "EXECUTABLE");
        const blocked = r.agents.filter((a) => a.status !== "EXECUTABLE");
        const count = (k: string) => (typeof r.counts[k] === "number" ? String(r.counts[k]) : "Unknown");
        return (
          <>
            <Header onRefresh={offline ? undefined : () => [...all, tasks].forEach((x) => x.refresh())} />
            <div className="stack" data-testid="readiness">
              {offline && <OfflineSampleNotice what="registry, provider and execution values" />}
              <section className="card" data-testid="ai-execution">
                <div className="card-head">
                  <div>
                    <h2>
                      AI execution status <SyntheticLabel />
                    </h2>
                    <p>Deterministic code decides routing, authorization, cost reservation and approvals; an LLM never does.</p>
                  </div>
                </div>
                <div className="card-body stack">
                  <dl className="kv">
                    <dt>Real provider execution</dt>
                    <dd data-testid="ai-real-execution" data-state={realExec}>
                      {realExec}
                    </dd>
                    <dt>Routing</dt>
                    <dd data-testid="ai-routing">{r.routing ?? "Unknown"}</dd>
                    <dt>LLM reasoning in routing</dt>
                    <dd data-testid="ai-llm-reasoning">{r.llm_reasoning === false ? "No (rule based)" : r.llm_reasoning === undefined ? "Unknown" : "Yes"}</dd>
                    <dt>Registry hash</dt>
                    <dd>
                      <code title={r.registry_sha256}>{shortId(r.registry_sha256, 12)}</code>
                    </dd>
                  </dl>
                  {!pr.available && <ApiUnavailable what="Provider readiness" reason={pr.reason} contract="GET /sandbox/v1/providers" testId="readiness-providers-unavailable" />}
                  <p className="muted">
                    Per-provider detail: <Link href="/providers">Provider Readiness</Link>. Synthetic mock output is never real evidence.
                  </p>
                </div>
              </section>
              <section className="card" data-testid="brain-tasks">
                <div className="card-head">
                  <div>
                    <h2>
                      Intelligence tasks: model readiness <SyntheticLabel />
                    </h2>
                    <p>Each task&apos;s template, schemas and budgets. &quot;Model ready&quot; means the mock path and deterministic fallback are tested; no task is live-validated against a real model.</p>
                  </div>
                </div>
                <div className="card-body stack">
                  <SectionState state={tasks.state} retry={tasks.retry} what="Intelligence task readiness" contract={TASKS_CONTRACT} testId="brain-tasks-state">
                    {(t) => (
                      <>
                        <dl className="kv">
                          <dt>Model ready</dt>
                          <dd data-testid="tasks-model-ready">
                            {t.model_ready} of {t.items.length}
                          </dd>
                          <dt>Live validated</dt>
                          <dd data-testid="tasks-live-validated" data-value={t.live_validated}>
                            {t.live_validated} of {t.items.length}
                          </dd>
                          <dt>Real provider calls</dt>
                          <dd data-testid="tasks-real-calls">{t.real_provider_calls}</dd>
                          <dt>Checked</dt>
                          <dd>{formatUtc(t.checked_at)}</dd>
                        </dl>
                        {t.items.length === 0 ? (
                          <EmptyState icon="cpu" title="No intelligence tasks registered" testId="tasks-empty" />
                        ) : (
                          <div className="table-wrap">
                            <table>
                              <caption>Intelligence task readiness (read-only)</caption>
                              <thead>
                                <tr>
                                  {["Task", "Operation", "Complexity", "Output schema", "Fallback", "Model ready", "Live validated", "Blockers"].map((h) => (
                                    <th key={h} scope="col">
                                      {h}
                                    </th>
                                  ))}
                                </tr>
                              </thead>
                              <tbody>
                                {t.items.map((x) => (
                                  <tr key={x.task_kind} data-testid="brain-task" data-task={x.task_kind} data-model-ready={String(x.model_ready)} data-live-validated={String(x.live_validated)}>
                                    <th scope="row">
                                      {x.title} <code>{x.task_kind}</code>
                                    </th>
                                    <td>{x.operation}</td>
                                    <td>{x.complexity}</td>
                                    <td>
                                      <code>{x.output_schema}</code>
                                    </td>
                                    <td>{humanize(x.fallback)}</td>
                                    <td>{x.model_ready ? "Yes (mock path)" : "No"}</td>
                                    <td data-testid="task-live">{String(x.live_validated) === "true" ? "Yes" : "No"}</td>
                                    <td data-testid="task-blockers">{x.blockers.length ? x.blockers.join("; ") : "None"}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        )}
                      </>
                    )}
                  </SectionState>
                </div>
              </section>
              <div className="grid grid-kpi" data-testid="registry-counts">
                <KpiCard label="Executable roles" value={<span data-testid="count-executable">{count("executable")}</span>} note={`of ${count("defined")} defined`} icon="cpu" tone="green" />
                <KpiCard label="Executable capabilities" value={<span data-testid="count-executable-capabilities">{count("executable_capabilities")}</span>} note={`of ${count("capabilities")} in the registry`} icon="zap" />
                <KpiCard label="Workflows" value={<span data-testid="count-workflows">{count("workflows")}</span>} note="defined in the registry" icon="workflows" />
                <KpiCard label="Role mappings" value={<span data-testid="count-mappings">{count("role_mappings")}</span>} note="(role, capability, workflow)" icon="layers" />
              </div>
              <ApiUnavailable
                what="A per-workflow executable/blocked list"
                reason="the registry endpoint reports workflow counts and per-agent status only"
                contract="GET /sandbox/v1/brain/workflows → {items: [{workflow_id, executable, blocked_reason, steps}]}"
                testId="workflow-status-unavailable"
              />
              <section className="card" data-testid="agents">
                <div className="card-head">
                  <div>
                    <h2>
                      Agents: {executable.length} executable, {blocked.length} blocked <SyntheticLabel />
                    </h2>
                    <p>Status and capabilities exactly as the registry returns them. A blocked agent shows why.</p>
                  </div>
                </div>
                <div className="card-body">
                  {r.agents.length === 0 ? (
                    <EmptyState icon="cpu" title="No agents in the registry" testId="agents-empty" />
                  ) : (
                    <div className="table-wrap">
                      <table>
                        <caption>Agent readiness (read-only)</caption>
                        <thead>
                          <tr>
                            {["Role", "Status", "Reason", "Executable capabilities", "Owned, not executable"].map((h) => (
                              <th key={h} scope="col">
                                {h}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {r.agents.map((a) => (
                            <AgentRow key={a.role_id} a={a} />
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </section>
              <section className="card" data-testid="brain-executions">
                <div className="card-head">
                  <div>
                    <h2>
                      Recent Central Brain executions <SyntheticLabel />
                    </h2>
                    <p>
                      Latest {ex.length} returned by the backend. Decisions happen only in <Link href="/approvals">Approvals</Link>.
                    </p>
                  </div>
                </div>
                <div className="card-body">
                  {ex.length === 0 ? (
                    <EmptyState icon="activity" title="No executions yet" testId="executions-empty" />
                  ) : (
                    <div className="table-wrap">
                      <table>
                        <caption>Central Brain executions (read-only)</caption>
                        <thead>
                          <tr>
                            {["Execution", "Workflow", "Status", "Stop reason", "Approval", "Updated"].map((h) => (
                              <th key={h} scope="col">
                                {h}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {ex.map((e) => (
                            <tr key={e.execution_id} data-testid="brain-execution" data-status={e.status}>
                              <th scope="row">
                                <code title={e.execution_id}>{shortId(e.execution_id)}</code>
                              </th>
                              <td>{e.spec_workflow_id ?? "Unknown"}</td>
                              <td>
                                <StatusBadge value={e.status} label={humanize(e.status)} />
                              </td>
                              <td data-testid="execution-reason">{failureText(e) ?? "None"}</td>
                              <td>{e.approval_id ? <code title={e.approval_id}>{shortId(e.approval_id)}</code> : "None"}</td>
                              <td>{formatUtc(e.updated_at)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </section>
              <Notice tone="info">This page cannot activate an agent, capability, workflow or provider; registry status changes only with code, tests and review.</Notice>
            </div>
          </>
        );
      }}
    </ResourceGate>
  );
}
