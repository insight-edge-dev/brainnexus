"use client";

/**
 * /intelligence/brain: the Central Brain monitor (Mission 43, operator-approved beyond RC4; sandbox, pre-T00).
 * GET /brain-monitor/overview · /executions · /executions/{id} · /executions/{id}/lineage. A platform administrator sees
 * every client; everybody else only its own organization, and a client viewer without agents, routing or providers.
 * It shows decision summaries, evidence references and reason codes from stored records; prompts, reasoning and drafts
 * are never sent by the backend. A stage without a record says "Not recorded".
 */
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Fragment, useCallback, useId, useState } from "react";
import type { MonitorExecution, MonitorExecutionList, MonitorExplanation, MonitorLineage, MonitorOverview } from "../../contracts/generated";
import { PATH_TEXT, brainMonitorApi, filterAgents, lineageGraph, type AgentFilter } from "../../lib/brain-monitor";
import { UUID_RE } from "../../lib/category-intel";
import { usdText } from "../../lib/executions-client";
import { flowState } from "../../lib/flow-graph";
import { formatUtc, humanize, shortId } from "../../lib/format";
import { withoutCodes } from "../../lib/plain-text";
import type { ApiMode } from "../../lib/mode";
import { useSandbox } from "../../lib/use-sandbox";
import { FlowCanvas } from "../flow/FlowCanvas";
import { FocusedTasks, ProposedChecks } from "./FocusedTasks";
import { ConnectedOnly, rememberScope, useWorkspaceScope } from "../m37/common";
import { LdHeader, LevelBadge, SyntheticMark, ToneBadge } from "../m41ld/common";
import { EmptyState, KpiCard } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";

type Tone = "ok" | "warn" | "bad" | "idle";
const toneOf = (state: string | null | undefined): Tone => {
  const t = flowState(state).tone;
  return t === "ok" ? "ok" : t === "bad" ? "bad" : t === "wait" ? "warn" : "idle";
};
const NOT = "not reported";

function Header() {
  return (
    <LdHeader
      area="client"
      title="Central Brain monitor"
      subtitle="Which agents really work, why the Central Brain decided what it did, and the path of one piece of content from its source to what was learned. Everything here is read from stored records."
    />
  );
}

/** From the router: right after a click on a link the window still shows the old address. */
function fromUrl(at: { get(name: string): string | null } | null, name: string, re: RegExp): string | null {
  const v = at?.get(name);
  return v && re.test(v) ? v : null;
}

export function BrainMonitorView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="The Central Brain monitor" />
      </>
    );
  return <Connected mode={mode} />;
}

function Connected({ mode }: { mode: ApiMode }) {
  const scope = useWorkspaceScope(mode);
  const at = useSearchParams();
  const id = useId();
  const client = (scope.roles ?? []).includes("client_viewer");
  const [tenant, setTenant] = useState<string>(() => fromUrl(at, "tenant_id", /^[a-z0-9][a-z0-9_-]{0,62}$/) ?? "");
  const [open, setOpen] = useState<{ id: string; tenant: string | null } | null>(null);
  const [linked, setLinked] = useState<string | null>(() => fromUrl(at, "execution_id", UUID_RE));
  const [role, setRole] = useState("");
  const chosen = scope.admin ? tenant || null : null;
  const shown = open ?? (linked ? { id: linked, tenant: chosen } : null);
  return (
    <ResourceGate resources={[scope.ctx]} header={<Header />} loadingLabel="Loading your memberships…" rows={1}>
      {() => (
        <>
          <Header />
          {scope.admin ? (
            <div className="toolbar" role="group" aria-label="Client">
              <div className="field">
                <label htmlFor={`${id}-t`}>Client</label>
                <select
                  id={`${id}-t`}
                  className="select"
                  value={tenant}
                  data-testid="brain-client"
                  onChange={(e) => {
                    setTenant(e.target.value);
                    setOpen(null);
                    setLinked(null);
                  }}
                >
                  <option value="">All clients</option>
                  {scope.options.filter((o) => o.tenant_id !== "platform-operator").map((o) => (
                    <option key={o.tenant_id} value={o.tenant_id}>
                      {o.label}
                    </option>
                  ))}
                </select>
              </div>
              <p className="small muted" style={{ alignSelf: "end", margin: 0 }}>
                Every read of a client&apos;s records is written to the operator audit trail.
              </p>
            </div>
          ) : null}
          {shown ? (
            <Execution
              key={shown.id}
              mode={mode}
              tenant={shown.tenant}
              team={!client && !scope.admin}
              executionId={shown.id}
              onOpen={(e) => setOpen({ id: e, tenant: shown.tenant })}
              onBack={() => {
                setOpen(null);
                setLinked(null);
              }}
            />
          ) : (
            <>
              {client ? null : <Overview mode={mode} tenant={chosen} role={role} onRole={setRole} />}
              {client ? null : <FocusedTasks mode={mode} brand={scope.admin ? null : scope.brandId} canStart={!scope.admin} onOpen={(e) => setOpen({ id: e, tenant: null })} />}
              <Executions mode={mode} tenant={chosen} admin={scope.admin} client={client} role={role} onRole={setRole} onOpen={(e) => setOpen({ id: e.execution_id, tenant: scope.admin ? e.tenant_id : null })} />
            </>
          )}
        </>
      )}
    </ResourceGate>
  );
}

// ---- agents and workflows ---------------------------------------------------------------------------------------------
function Overview({ mode, tenant, role, onRole }: { mode: ApiMode; tenant: string | null; role: string; onRole: (r: string) => void }) {
  const id = useId();
  const [days, setDays] = useState(7);
  const [q, setQ] = useState("");
  const [f, setF] = useState<AgentFilter>("all");
  const [view, setView] = useState<"agents" | "workflows">("agents");
  const load = useCallback(() => brainMonitorApi.overview(tenant, days), [tenant, days]);
  const r = useSandbox<MonitorOverview>(mode, load);
  return (
    <ResourceGate resources={[r]} header={null} loadingLabel="Reading agent activity…" kpis={4} rows={3}>
      {() => {
        const o = r.state.data!;
        const agents = filterAgents(o.agents, q, f);
        const work = new Map(o.workflows.map((w) => [w.workflow_id, w.name]));
        const who = new Map(o.agents.map((a) => [a.role_id, a.name]));
        const names = (ids: string[], of: Map<string, string>) => [...new Set(ids.map((x) => of.get(x) ?? "another one"))].join(", ");
        return (
          <>
            <div className="grid grid-kpi section" data-testid="brain-kpis">
              <KpiCard label="Registered agents" value={o.counts.registered} icon="users" note="All agents of this version" testId="brain-registered" />
              <KpiCard label="Executable" value={o.counts.executable} icon="cpu" tone="cyan" note="They can work and the rules allow it" testId="brain-executable" />
              <KpiCard label="Recently active" value={o.counts.recently_active} icon="activity" tone="green" note={`Ran a step in the last ${o.window_days} days`} testId="brain-active" />
              <KpiCard label="Executions" value={o.counts.executions} icon="workflows" tone="amber" note={`Last ${o.window_days} days, ${tenant ? "this client" : o.clients === 1 ? "one client" : `${o.clients} clients`}`} testId="brain-executions" />
            </div>
            <section className="card section" aria-labelledby={`${id}-h`}>
              <div className="card-head">
                <h2 id={`${id}-h`}>{view === "agents" ? "Agents" : "Workflows"}</h2>
                <div className="tabs" role="group" aria-label="Show">
                  {(["agents", "workflows"] as const).map((v) => (
                    <button key={v} type="button" className="tab" aria-pressed={view === v} onClick={() => setView(v)} data-testid={`brain-view-${v}`}>
                      {humanize(v)}
                    </button>
                  ))}
                </div>
              </div>
              <div className="card-body stack">
                <div className="row" style={{ gap: "0.6rem", flexWrap: "wrap", alignItems: "end" }}>
                  {view === "agents" ? (
                    <>
                      <div className="field">
                        <label htmlFor={`${id}-q`}>Find an agent</label>
                        <input id={`${id}-q`} type="search" className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Name or kind of work" data-testid="brain-agent-search" />
                      </div>
                      <div className="field">
                        <label htmlFor={`${id}-f`}>Show</label>
                        <select id={`${id}-f`} className="select" value={f} onChange={(e) => setF(e.target.value as AgentFilter)} data-testid="brain-agent-filter">
                          <option value="all">Every agent</option>
                          <option value="active">Recently active</option>
                          <option value="idle">Executable, not used recently</option>
                          <option value="not_executable">Not executable</option>
                        </select>
                      </div>
                    </>
                  ) : null}
                  <div className="field">
                    <label htmlFor={`${id}-d`}>Period</label>
                    <select id={`${id}-d`} className="select" value={days} onChange={(e) => setDays(Number(e.target.value))} data-testid="brain-days">
                      {[1, 7, 30, 90].map((d) => (
                        <option key={d} value={d}>
                          Last {d === 1 ? "day" : `${d} days`}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
                {view === "agents" ? (
                  <div className="table-wrap" style={{ maxHeight: 420, overflow: "auto" }}>
                    <table className="table" data-testid="brain-agents">
                      <thead>
                        <tr>
                          <th scope="col">Agent</th>
                          <th scope="col">Path</th>
                          <th scope="col">Owns steps in</th>
                          <th scope="col">Ran in</th>
                          <th scope="col">Steps</th>
                          <th scope="col">Last active</th>
                        </tr>
                      </thead>
                      <tbody>
                        {agents.map((a) => (
                          <tr key={a.role_id} data-testid="brain-agent" data-role={a.role_id}>
                            <td>
                              <button type="button" className="btn btn-ghost btn-sm" aria-pressed={role === a.role_id} onClick={() => onRole(role === a.role_id ? "" : a.role_id)} title="Show the executions this agent worked in">
                                {a.name}
                              </button>
                              <div className="small muted">
                                {a.department ?? NOT}
                              </div>
                            </td>
                            <td title={a.path_reason ?? undefined}>
                              <ToneBadge tone={PATH_TEXT[a.path].tone}>{PATH_TEXT[a.path].label}</ToneBadge>
                            </td>
                            <td className="small">{names(a.owns_steps_in, work) || "none"}</td>
                            <td className="small">{names(a.ran_in, work) || "—"}</td>
                            <td>
                              {a.steps}
                              {a.failed_steps ? <span className="small muted"> · {a.failed_steps} failed</span> : null}
                            </td>
                            <td className="small">{a.last_active_at ? formatUtc(a.last_active_at) : "Not in this period"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    {agents.length === 0 ? <p className="small muted">No agent matches.</p> : null}
                  </div>
                ) : (
                  <div className="table-wrap" style={{ maxHeight: 420, overflow: "auto" }}>
                    <table className="table" data-testid="brain-workflows">
                      <thead>
                        <tr>
                          <th scope="col">Workflow</th>
                          <th scope="col">Executable steps</th>
                          <th scope="col">Agents</th>
                          <th scope="col">Executions</th>
                        </tr>
                      </thead>
                      <tbody>
                        {o.workflows.map((w) => (
                          <tr key={w.workflow_id}>
                            <td>
                              {w.name}
                            </td>
                            <td>
                              {w.executable_steps} of {w.steps} <ToneBadge tone={PATH_TEXT[w.path].tone}>{PATH_TEXT[w.path].label}</ToneBadge>
                            </td>
                            <td className="small">{names(w.agents, who)}</td>
                            <td className="small">{w.executions ? w.status_counts.map((c) => `${humanize(c.status)} ${c.count}`).join(", ") : "None in this period"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                <p className="small muted">An agent can work when a plan, a format or a page reaches it and the rules allow it. It was active when it recorded a step in this period.</p>
              </div>
            </section>
          </>
        );
      }}
    </ResourceGate>
  );
}

// ---- executions --------------------------------------------------------------------------------------------------------
const STATUSES = ["RUNNING", "AWAITING_APPROVAL", "HELD", "DENIED", "FAILED", "CANCELLED"];

function Executions({ mode, tenant, admin, client, role, onRole, onOpen }: { mode: ApiMode; tenant: string | null; admin: boolean; client: boolean; role: string; onRole: (r: string) => void; onOpen: (e: MonitorExecution) => void }) {
  const id = useId();
  const [status, setStatus] = useState("");
  const load = useCallback(() => brainMonitorApi.executions(tenant, { status, role_id: client ? "" : role }), [tenant, status, role, client]);
  const r = useSandbox<MonitorExecutionList>(mode, load);
  return (
    <section className="card section" aria-labelledby={`${id}-h`}>
      <div className="card-head">
        <h2 id={`${id}-h`}>Executions</h2>
        <div className="row" style={{ gap: "0.5rem" }}>
          {role ? (
            <button type="button" className="btn btn-sm" onClick={() => onRole("")} data-testid="brain-role-clear">
              Only one agent ✕
            </button>
          ) : null}
          <select className="select" aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)} data-testid="brain-status">
            <option value="">Every status</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {humanize(s)}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="card-body">
        <ResourceGate resources={[r]} header={null} loadingLabel="Loading executions…" rows={3}>
          {() =>
            r.state.data!.items.length === 0 ? (
              <EmptyState icon="workflows" title="No execution found">
                Nothing was recorded for this selection.
              </EmptyState>
            ) : (
              <>
                <ul className="list" data-testid="brain-execution-list">
                  {r.state.data!.items.map((e) => (
                    <li key={e.execution_id} className="list-row" data-testid="brain-execution">
                      <button type="button" className="btn btn-ghost btn-sm grow" style={{ justifyContent: "flex-start", textAlign: "left", whiteSpace: "normal" }} onClick={() => onOpen(e)}>
                        <span>
                          <span className="list-title">{e.topic ?? (e.kind === "production_run" ? "Production run" : "Planned work")}</span>
                          <span className="small muted">
                            {" "}
                            {e.kind === "production_run" ? `Production run · ${humanize(e.pipeline ?? NOT)}` : "Planned work"} · {shortId(e.execution_id)}
                            {admin ? ` · ${e.tenant_id}` : ""} · {e.brand_id}
                          </span>
                        </span>
                      </button>
                      <ToneBadge tone={toneOf(e.state)}>{flowState(e.state).label}</ToneBadge>
                      <span className="small muted">{formatUtc(e.created_at)}</span>
                    </li>
                  ))}
                </ul>
                {r.state.data!.more ? <p className="small muted">Only the newest {r.state.data!.items.length} are shown. Filter to see others.</p> : null}
              </>
            )
          }
        </ResourceGate>
      </div>
    </section>
  );
}

// ---- one execution ------------------------------------------------------------------------------------------------------
function Execution({ mode, tenant, team, executionId, onOpen, onBack }: { mode: ApiMode; tenant: string | null; team: boolean; executionId: string; onOpen: (id: string) => void; onBack: () => void }) {
  const loadX = useCallback(() => brainMonitorApi.explain(tenant, executionId), [tenant, executionId]);
  const loadL = useCallback(() => brainMonitorApi.lineage(tenant, executionId), [tenant, executionId]);
  const x = useSandbox<MonitorExplanation>(mode, loadX);
  const l = useSandbox<MonitorLineage>(mode, loadL);
  return (
    <>
      <button type="button" className="btn btn-sm section" onClick={onBack} data-testid="brain-back">
        ← All executions
      </button>
      <ResourceGate resources={[x, l]} header={null} loadingLabel="Reading the records of this execution…" rows={3}>
        {() => (
          <>
            <Decision x={x.state.data!} onOpen={onOpen} />
            <Lineage l={l.state.data!} />
            <Records x={x.state.data!} />
            {team && x.state.data!.decision.workflow_id ? (
              <ProposedChecks mode={mode} workflowId={x.state.data!.decision.workflow_id} executionId={executionId} brand={x.state.data!.execution.brand_id} />
            ) : null}
          </>
        )}
      </ResourceGate>
    </>
  );
}

function Decision({ x, onOpen }: { x: MonitorExplanation; onOpen: (id: string) => void }) {
  const d = x.decision;
  const id = useId();
  const facts: [string, string][] = [
    ["Workflow", d.workflow_id ? (d.workflow_name ?? NOT) : "No plan recorded"],
    ["Topic", d.topic ?? NOT],
    ["Why this topic", d.topic_reason ?? NOT],
    ["Strategy used", d.strategy_refs.length ? d.strategy_refs.join(", ") : "No approved strategy was used"],
    ["Approval", [d.approval_level ? humanize(d.approval_level) : NOT, ...d.approval_reasons].join(" · ")],
    ["Context that was missing", d.missing_context.map((m) => humanize(m)).join(", ") || "Nothing"],
  ];
  return (
    <section className="card section" aria-labelledby={`${id}-h`} data-testid="brain-decision">
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>{x.execution.topic ?? "Execution"}</h2>
          <p className="small muted">
            {shortId(x.execution.execution_id)} · {x.execution.brand_id} · {formatUtc(x.execution.created_at)}
          </p>
        </div>
        <div className="chip-row">
          <Link
            className="btn btn-sm"
            href={`/executions/${x.execution.kind === "production_run" ? "production" : "workflow"}/${x.execution.execution_id}`}
            onClick={() => rememberScope(x.execution.tenant_id, x.execution.brand_id)}
            data-testid="brain-open-run"
          >
            Open the run
          </Link>
          <ToneBadge tone={toneOf(x.execution.state)}>{flowState(x.execution.state).label}</ToneBadge>
          <SyntheticMark synthetic={x.synthetic} />
        </div>
      </div>
      <div className="card-body stack">
        <p data-testid="brain-summary">{withoutCodes(d.summary)}</p>
        {d.reason_codes.length ? (
          <p className="chip-row" aria-label="Reason codes" data-testid="brain-codes">
            {d.reason_codes.map((c) => (
              <code key={c}>{c}</code>
            ))}
          </p>
        ) : null}
        <dl className="kv">
          {facts.map(([k, v]) => (
            <Fragment key={k}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </Fragment>
          ))}
        </dl>
        {x.family.length > 1 ? (
          <div className="chip-row" data-testid="brain-family" role="group" aria-label="Executions of the same piece of work">
            {x.family.map((f) => (
              <button key={f.execution_id} type="button" className="btn btn-sm" disabled={f.relation === "this"} onClick={() => onOpen(f.execution_id)}>
                {f.kind === "production_run" ? "Production run" : "Planned work"} · {humanize(f.relation)} · {flowState(f.state).label}
              </button>
            ))}
          </div>
        ) : null}
      </div>
    </section>
  );
}

function Lineage({ l }: { l: MonitorLineage }) {
  const id = useId();
  const [sel, setSel] = useState<string>("central_brain");
  const g = lineageGraph(l);
  const n = l.nodes.find((x) => x.id === sel) ?? null;
  return (
    <section className="card section" aria-labelledby={`${id}-h`} data-testid="brain-lineage">
      <div className="card-head">
        <div>
          <h2 id={`${id}-h`}>From source to learning</h2>
          <p className="small muted">Choose a stage to see the records behind it. {l.missing.length ? `${l.missing.length} stage(s) have no record.` : "Every stage has a record."}</p>
        </div>
      </div>
      <div className="card-body">
        <FlowCanvas label="Lineage from source to learning" nodes={g.nodes} edges={g.edges} selected={sel} onSelect={(s) => s && setSel(s)} height={520} minimap={false} />
        {n ? (
          <div className="stack" style={{ marginTop: 16 }} data-testid="lineage-panel" data-stage={n.id}>
            <h3 style={{ margin: 0 }}>{n.label}</h3>
            <div>
              {n.recorded ? <ToneBadge tone={toneOf(n.state)}>{flowState(n.state).label}</ToneBadge> : <ToneBadge tone="idle">Not recorded</ToneBadge>}
            </div>
            <p className="small">{n.summary}</p>
            {n.evidence.length ? (
              <ul className="list">
                {n.evidence.map((e) => (
                  <li key={`${e.type}:${e.id}`} className="list-row small" data-testid="lineage-evidence">
                    <span className="grow">
                      <strong>{e.label ?? humanize(e.type)}</strong>
                      <br />
                      <span className="muted">
                        {humanize(e.type)} · <code title={e.id}>{e.id.length > 40 ? `${e.id.slice(0, 40)}…` : e.id}</code>
                        {e.at ? ` · ${formatUtc(e.at)}` : ""}
                      </span>
                    </span>
                    {e.state ? <ToneBadge tone={toneOf(e.state)}>{flowState(e.state).label}</ToneBadge> : null}
                    <SyntheticMark synthetic={e.synthetic} />
                  </li>
                ))}
              </ul>
            ) : null}
            {n.count > n.evidence.length ? <p className="small muted">{n.count - n.evidence.length} more record(s) not listed.</p> : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}

function Block({ title, count, testId, open = false, children }: { title: string; count: number; testId: string; open?: boolean; children: React.ReactNode }) {
  return (
    <details className="card section" open={open} data-testid={testId}>
      <summary className="card-head" style={{ cursor: "pointer" }}>
        <strong>{title}</strong> <span className="small muted">{count}</span>
      </summary>
      <div className="card-body">{count ? children : <p className="small muted">Nothing was recorded.</p>}</div>
    </details>
  );
}

function Records({ x }: { x: MonitorExplanation }) {
  const internal = x.detail_level === "internal";
  return (
    <>
      <Block title="Sources consulted" count={x.sources.length} testId="brain-sources" open>
        <ul className="list">
          {x.sources.map((s) => (
            <li key={s.source_ref} className="list-row">
              <span className="grow">
                {s.label ?? NOT}{" "}
                <span className="small muted">
                  {humanize(s.kind ?? NOT)} · {humanize(s.permission_basis ?? NOT)} · {s.items} record(s) used
                </span>
              </span>
              <LevelBadge level={s.level} />
              <SyntheticMark synthetic={s.synthetic} />
            </li>
          ))}
        </ul>
      </Block>
      <Block title="Knowledge and memory used" count={x.knowledge.length} testId="brain-knowledge">
        <p className="small muted">
          {x.memory.category} category and {x.memory.brand} brand reference(s) were given to a step; {x.memory.written.length} memory record(s) were written, quarantined until reviewed.
        </p>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Record</th>
                <th scope="col">Level</th>
                <th scope="col">Use</th>
                <th scope="col">Step</th>
                <th scope="col">Freshness</th>
              </tr>
            </thead>
            <tbody>
              {x.knowledge.map((k) => (
                <tr key={`${k.execution_id}:${k.step_id}:${k.item_ref}`}>
                  <td>
                    {k.title ?? "Shared record (title withheld)"}
                    <div className="small muted">{k.node_path ?? k.source_label ?? NOT}</div>
                  </td>
                  <td>
                    <LevelBadge level={k.level} />
                  </td>
                  <td>{humanize(k.usage)}</td>
                  <td className="small">{humanize(k.purpose)}</td>
                  <td className="small">{k.freshness ? humanize(k.freshness) : NOT}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Block>
      {internal ? (
        <Block title="Routing decisions" count={x.routing.length} testId="brain-routing">
          <ul className="list">
            {x.routing.map((r) => (
              <li key={`${r.execution_id}:${r.step_id}`} className="list-row" style={{ display: "block" }}>
                <div>
                  <strong>{r.role_name ?? "Another agent"}</strong>{" "}
                  <span className="small muted">
                    {humanize(r.status)}
                  </span>{" "}
                  <ToneBadge tone={r.authorized ? "ok" : "bad"}>{r.authorized ? "Authorized" : "Not authorized"}</ToneBadge>
                </div>
                <details>
                  <summary className="small">Why, limits and {r.rejected.length} rejected candidate(s)</summary>
                  <ul className="small">
                    {r.selected_because.map((s) => (
                      <li key={s}>{withoutCodes(s)}</li>
                    ))}
                    {r.restrictions.map((s) => (
                      <li key={s}>Limit: {withoutCodes(s)}</li>
                    ))}
                    {r.rejected.map((j) => (
                      <li key={`${j.role_id}${j.capability_id}`}>
                        Not another one: {withoutCodes(j.reason ?? NOT)}
                      </li>
                    ))}
                  </ul>
                </details>
              </li>
            ))}
          </ul>
        </Block>
      ) : null}
      {internal ? (
        <Block title="Provider requests" count={x.providers.length} testId="brain-providers">
          <ul className="list">
            {x.providers.map((p) => (
              <li key={p.request_id} className="list-row">
                <span className="grow">
                  {p.provider_id} · {humanize(p.operation)} <span className="small muted">{p.model_id ?? NOT}</span>
                </span>
                <span className="small">
                  {humanize(p.state)}
                  {p.error_kind ? ` (${p.error_kind})` : ""} · {p.cost_microcredits === null ? (x.costs_visible ? "cost not reported" : "cost hidden for this role") : usdText(p.cost_microcredits)}
                </span>
                <SyntheticMark synthetic={p.synthetic} />
              </li>
            ))}
          </ul>
        </Block>
      ) : null}
      <Block title="Checks" count={x.checks.length} testId="brain-checks" open>
        <ul className="list">
          {x.checks.map((c) => (
            <li key={c.id} className="list-row">
              <span className="grow">
                {withoutCodes(c.name ?? c.id)} <span className="small muted">{withoutCodes(c.reason ?? "")}</span>
              </span>
              <ToneBadge tone={toneOf(c.state)}>{flowState(c.state).label}</ToneBadge>
            </li>
          ))}
        </ul>
      </Block>
      <Block title="Proposals" count={x.proposals.length} testId="brain-proposals">
        <ul className="list">
          {x.proposals.map((p) => (
            <li key={`${p.kind}:${p.id}:${p.at}`} className="list-row">
              <span className="grow">
                {humanize(p.kind)}: {p.label} <span className="small muted">{p.id}</span>
              </span>
              <span className="small">{p.status ? humanize(p.status) : NOT}</span>
            </li>
          ))}
        </ul>
      </Block>
      <p className="small muted" data-testid="brain-withheld">
        Never shown here: {x.withheld.join(", ")}.
      </p>
    </>
  );
}
