"use client";

/**
 * /executions (Mission 43; operator-approved, beyond RC4): every stored execution of the selected client, searchable.
 * GET /executions. An automation run, a content production or a Central Brain workflow opens as a visual graph.
 */
import "./execution.css";
import Link from "next/link";
import { useCallback, useEffect, useId, useState } from "react";
import type { ExecutionPage } from "../../contracts/generated";
import { FLOW_STATES, runState } from "../../lib/flow-graph";
import { KIND_LABEL, STARTED, durationText, executionHref, executionsApi, type ExecutionKind, type HistoryQuery } from "../../lib/executions-client";
import { formatUtc, humanize, shortId, workTitle } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { ConnectionError } from "../ConnectionError";
import { ChooseClient, ConnectedOnly, ScopeBar, useWorkspaceScope } from "../m37/common";
import { useShellStatus } from "../shell/ShellStatus";
import { EmptyState, LoadingState, PageHeader } from "../ui/primitives";

const NONE = { kind: "", state: "", workflow: "", role_id: "", since: "", until: "", q: "", include_children: false };

export function StateChip({ state }: { state: string }) {
  const s = runState(state);
  return (
    <span className={`ex-state tone-${s.tone}`} data-state={state}>
      <span aria-hidden="true">{s.mark}</span> {s.label}
    </span>
  );
}

export function ExecutionHistoryView({ mode }: { mode: ApiMode }) {
  const { portal } = useShellStatus();
  const own = portal.data?.portal === "client"; // a client's people: no codes of workflows and agents, words instead
  const header = (
    <PageHeader
      eyebrow="Automation"
      title="Runs"
      subtitle={own ? "Every run of your automations and pieces, live and past. Open one to see its steps, sources and decisions." : "Every stored run, live and past. Open one to see its steps, agents, sources, media and decisions on the workflow canvas."}
    />
  );
  if (mode === "offline-demo")
    return (
      <>
        {header}
        <ConnectedOnly what="The execution history" />
      </>
    );
  return (
    <>
      {header}
      <Connected mode={mode} own={own} />
    </>
  );
}

function Connected({ mode, own }: { mode: ApiMode; own: boolean }) {
  const scope = useWorkspaceScope(mode);
  const viewer = !!scope.roles?.includes("client_viewer");
  const plain = own || viewer;
  const brandName = (b: string | null) => (b ? (scope.brands.find((x) => x.brand_id === b)?.name ?? b) : "not reported");
  const id = useId();
  const [f, setF] = useState(NONE);
  const [text, setText] = useState("");
  const [allBrands, setAllBrands] = useState(true);
  // the page marker belongs to one set of filters: a changed filter starts at the first page again
  const [page, setPage] = useState<{ key: string; stack: string[] }>({ key: "", stack: [] });
  useEffect(() => {
    const t = window.setTimeout(() => setF((v) => (v.q === text ? v : { ...v, q: text })), 300);
    return () => window.clearTimeout(t);
  }, [text]);
  const brand = allBrands ? null : scope.brandId;
  const key = JSON.stringify([f, scope.tenantParam, brand]);
  const stack = page.key === key ? page.stack : [];
  const cursor = stack[stack.length - 1] ?? null;
  const load = useCallback(() => {
    const [filters, tenant_id, brand_id] = JSON.parse(key) as [typeof NONE, string | null, string | null];
    return executionsApi.history({ ...filters, tenant_id, brand_id, cursor } satisfies HistoryQuery);
  }, [key, cursor]);
  const res = useSandbox<ExecutionPage>(scope.ready ? mode : "offline-demo", load);
  const data = res.state.data;
  const live = !!data?.items.some((r) => ["queued", "running", "retrying"].includes(r.state));
  usePoll(res.poll, 5000, live);
  const set = (p: Partial<typeof NONE>) => setF((v) => ({ ...v, ...p }));
  const field = (label: string, name: string, control: (cid: string) => React.ReactNode) => (
    <div className="field">
      <label htmlFor={`${id}-${name}`}>{label}</label>
      {control(`${id}-${name}`)}
    </div>
  );
  if (scope.ctx.state.status === "error" && scope.ctx.state.error) return <ConnectionError error={scope.ctx.state.error} onRetry={scope.ctx.retry} />;
  if (scope.choose)
    return (
      <div className="stack">
        <ScopeBar scope={scope} />
        <ChooseClient />
      </div>
    );
  return (
    <div className="stack">
      <section className="card">
        <ScopeBar scope={scope} />
        <div className="toolbar ex-filters" role="search" aria-label="Filter executions">
          {field("Search", "q", (i) => (
            <input id={i} className="input" type="search" placeholder={plain ? "Title" : "Title, id or correlation id"} value={text} onChange={(e) => setText(e.target.value)} data-testid="ex-q" maxLength={120} />
          ))}
          {field("Kind", "kind", (i) => (
            <select id={i} className="select" value={f.kind} onChange={(e) => set({ kind: e.target.value })} data-testid="ex-kind">
              <option value="">Every kind</option>
              {(Object.keys(KIND_LABEL) as ExecutionKind[])
                .filter((k) => !plain || k !== "workflow")
                .map((k) => (
                  <option key={k} value={k}>
                    {KIND_LABEL[k]}
                  </option>
                ))}
            </select>
          ))}
          {field("State", "state", (i) => (
            <select id={i} className="select" value={f.state} onChange={(e) => set({ state: e.target.value })} data-testid="ex-state">
              <option value="">Every state</option>
              {Object.entries(FLOW_STATES)
                .filter(([k]) => k !== "not_started")
                .map(([k]) => (
                  <option key={k} value={k}>
                    {runState(k).label}
                  </option>
                ))}
            </select>
          ))}
          {plain
            ? null
            : field("Workflow", "wf", (i) => (
                <input id={i} className="input" style={{ width: 120 }} placeholder="W06" value={f.workflow} onChange={(e) => set({ workflow: e.target.value.trim() })} data-testid="ex-workflow" maxLength={80} />
              ))}
          {plain
            ? null
            : field("Agent", "role", (i) => (
                <input id={i} className="input" style={{ width: 120 }} placeholder="Role id" value={f.role_id} onChange={(e) => set({ role_id: e.target.value.trim() })} data-testid="ex-role" maxLength={80} />
              ))}
          {field("From", "since", (i) => (
            <input id={i} className="input" type="date" value={f.since} onChange={(e) => set({ since: e.target.value })} data-testid="ex-since" />
          ))}
          {field("To", "until", (i) => (
            <input id={i} className="input" type="date" value={f.until} onChange={(e) => set({ until: e.target.value })} data-testid="ex-until" />
          ))}
          {own && scope.brands.length < 2 ? null : <label className="ex-check">
            <input type="checkbox" checked={!allBrands} onChange={(e) => setAllBrands(!e.target.checked)} data-testid="ex-brand-only" /> Selected brand only
          </label>}
          {plain ? null : (
            <label className="ex-check">
              <input type="checkbox" checked={f.include_children} onChange={(e) => set({ include_children: e.target.checked })} data-testid="ex-children" /> Include sub-workflows
            </label>
          )}
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              setF(NONE);
              setText("");
            }}
          >
            Clear
          </button>
        </div>
      </section>
      {res.state.error ? <ConnectionError error={res.state.error} onRetry={res.retry} /> : null}
      {!data && !res.state.error ? <LoadingState label="Loading executions…" rows={4} /> : null}
      {data ? (
        <>
          <div className="ex-counts" aria-label="Runs per state" data-testid="ex-counts">
            {data.counts.map((c) => (
              <button key={c.state} type="button" className={`ex-count tone-${runState(c.state).tone}`} aria-pressed={f.state === c.state} onClick={() => set({ state: f.state === c.state ? "" : c.state })}>
                <strong>{c.count}</strong> {runState(c.state).label}
              </button>
            ))}
          </div>
          {data.items.length === 0 ? (
            <EmptyState icon="activity" title="No execution matches">
              Change the filters, or start an automation or a content request.
            </EmptyState>
          ) : (
            <section className="card">
              <div className="table-wrap">
                <table className="data-table" data-testid="ex-table">
                  <caption>Executions, newest first (times in UTC)</caption>
                  <thead>
                    <tr>
                      <th scope="col">Execution</th>
                      <th scope="col">State</th>
                      <th scope="col">Brand</th>
                      <th scope="col">Started</th>
                      <th scope="col">Duration</th>
                      <th scope="col">Result comes from</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((r) => (
                      <tr key={`${r.kind}-${r.id}`} data-testid="ex-row" data-id={r.id}>
                        <th scope="row">
                          <Link href={executionHref(r.kind, r.id, scope.tenantParam)} className="ex-title">
                            {workTitle(r.title)}
                          </Link>
                          <div className="small muted">
                            {KIND_LABEL[r.kind]}
                            {!plain && r.workflow && r.kind !== "automation" ? ` · ${r.workflow}` : ""}
                            {plain ? "" : ` · ${shortId(r.id)}`}
                            {r.trigger ? ` · ${STARTED[r.trigger] ?? humanize(r.trigger)}` : ""}
                            {r.attempt > 1 ? ` · attempt ${r.attempt}` : ""}
                            {r.test_run ? " · test run" : ""}
                            {r.parent ? (
                              <>
                                {" · part of "}
                                <Link href={executionHref(r.parent.kind, r.parent.id, scope.tenantParam)}>{KIND_LABEL[r.parent.kind].toLowerCase()}</Link>
                              </>
                            ) : null}
                          </div>
                        </th>
                        <td data-label="State"><div>
                          <StateChip state={r.state} />
                          {r.stalled ? <div className="small muted">stands still: open it to continue or end it</div> : null}
                          {r.error_code ? <div className="small muted">{plain ? "open it to see what stopped it" : r.error_code}</div> : null}
                        </div></td>
                        <td data-label="Brand">{brandName(r.brand_id)}</td>
                        <td data-label="Started">{formatUtc(r.created_at)}</td>
                        <td className="nowrap" data-label="Duration">{r.duration_ms === null ? "in progress" : durationText(r.duration_ms)}</td>
                        <td data-label="Result comes from">
                          {r.origin === "real_provider" ? "Real provider" : "Simulated"}
                          {r.published_externally ? <strong> · published</strong> : ""}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="toolbar">
                <button type="button" className="btn btn-sm" disabled={!stack.length} onClick={() => setPage({ key, stack: stack.slice(0, -1) })}>
                  Newer
                </button>
                <span className="small muted">Page {stack.length + 1}</span>
                <button type="button" className="btn btn-sm" disabled={!data.next_cursor} onClick={() => data.next_cursor && setPage({ key, stack: [...stack, data.next_cursor] })} data-testid="ex-older">
                  Older
                </button>
              </div>
            </section>
          )}
        </>
      ) : null}
    </div>
  );
}
