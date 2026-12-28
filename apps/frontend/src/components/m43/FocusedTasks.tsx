"use client";

/**
 * Mission 43 (operator-approved beyond RC4; sandbox, pre-T00): start one focused task of the Central Brain.
 *
 * A workflow runs its usual capability at every step; a focused task runs another registered one (an opening hook, a
 * carousel storyboard, a sitemap review). The list comes from the backend's router, so nothing is offered that no
 * request can start. The result is an ordinary execution: it waits for a named person or is held, nothing is published.
 */
import Link from "next/link";
import { useCallback, useId, useMemo, useState } from "react";
import type { ChannelList, FocusedTask, FocusedTaskList, ProposedAnnexList, ProposedAnnexRunOut } from "../../contracts/generated";
import { brainMonitorApi, channelsFor, evidenceBody, filterTasks, taskTitle, type FocusedDraft } from "../../lib/brain-monitor";
import { humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { explainError, intentKey } from "../../lib/multiclient-client";
import { sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { ToneBadge } from "../m41ld/common";
import { ResourceGate } from "../ui/resource";

export function FocusedTasks({ mode, brand, canStart, onOpen }: { mode: ApiMode; brand: string | null; canStart: boolean; onOpen: (executionId: string) => void }) {
  const id = useId();
  const tasks = useSandbox<FocusedTaskList>(mode, brainMonitorApi.tasks);
  const [q, setQ] = useState("");
  const [pick, setPick] = useState<FocusedTask | null>(null);
  return (
    <details className="card section" data-testid="focused-tasks">
      <summary className="card-head" style={{ cursor: "pointer" }}>
        <strong>Start a focused task</strong> <span className="small muted">Ask one agent for one specific result</span>
      </summary>
      <div className="card-body stack">
        <ResourceGate resources={[tasks]} header={null} loadingLabel="Reading what can be started…" rows={3}>
          {() => {
            const items = filterTasks(tasks.state.data!.items, q);
            return (
              <>
                {pick ? (
                  <TaskForm key={`${pick.workflow_id}/${pick.format}`} mode={mode} task={pick} brand={brand} onClose={() => setPick(null)} onOpen={onOpen} />
                ) : (
                  <>
                    <div className="field">
                      <label htmlFor={`${id}-q`}>Find a task</label>
                      <input id={`${id}-q`} type="search" className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="For example carousel, sitemap or trend" data-testid="focused-search" />
                    </div>
                    {canStart ? null : <p className="small muted" data-testid="focused-readonly">Only the client&apos;s own team can start a task. This is the list they choose from.</p>}
                    <div className="table-wrap" style={{ maxHeight: 360, overflow: "auto" }}>
                      <table className="table">
                        <thead>
                          <tr>
                            <th scope="col">Task</th>
                            <th scope="col">Agent</th>
                            <th scope="col">Workflow</th>
                            <th scope="col">
                              <span className="sr-only">Start</span>
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          {items.map((t) => (
                            <tr key={`${t.workflow_id}/${t.format}`} data-testid="focused-task" data-format={t.format}>
                              <td>
                                {taskTitle(t)}
                                <div className="small muted">
                                  {t.capability_name}
                                </div>
                              </td>
                              <td className="small">{t.role_name}</td>
                              <td className="small">
                                {t.workflow_name}, step {t.step}
                              </td>
                              <td>
                                {t.start === "page" ? (
                                  <Link className="btn btn-sm" href={`${t.page}?${new URLSearchParams({ variant: t.format })}`} title="This task needs more input than a topic; its form on that page opens with this result chosen">
                                    Open {humanize(t.page!.slice(1))}
                                  </Link>
                                ) : (
                                  <button type="button" className="btn btn-sm" disabled={!canStart || !brand} onClick={() => setPick(t)}>
                                    Start
                                  </button>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      {items.length === 0 ? <p className="small muted">No task matches.</p> : null}
                    </div>
                  </>
                )}
              </>
            );
          }}
        </ResourceGate>
      </div>
    </details>
  );
}

function TaskForm({ mode, task, brand, onClose, onOpen }: { mode: ApiMode; task: FocusedTask; brand: string | null; onClose: () => void; onOpen: (executionId: string) => void }) {
  const id = useId();
  const objective = task.start === "objective";
  const channels = useSandbox<ChannelList | null>(mode, useCallback(() => (objective ? sandboxApi.channels() : Promise.resolve(null)), [objective]));
  const [d, setD] = useState<FocusedDraft>({ topic: "", platform: task.platforms[0] ?? "", channel: "", intent: "informational" });
  const [key, setKey] = useState(() => intentKey("focused"));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ReturnType<typeof explainError> | null>(null);
  const options = useMemo(() => channelsFor(channels.state.data?.items ?? [], brand, d.platform), [channels.state.data, brand, d.platform]);
  const channel = options.some((c) => c.channel_id === d.channel) ? d.channel : (options[0]?.channel_id ?? "");
  const set = (p: Partial<FocusedDraft>) => {
    setD((v) => ({ ...v, ...p }));
    setKey(intentKey("focused")); // another request, another key
  };
  const ready = !!brand && !busy && (!objective || (d.topic.trim().length >= 3 && !!channel));

  async function start() {
    if (!ready || !brand) return;
    setBusy(true);
    setError(null);
    try {
      const r = objective
        ? await brainMonitorApi.startObjective({ objective: d.topic.trim(), brand_id: brand, platform: d.platform, channel_id: channel, format: task.format }, key)
        : await brainMonitorApi.startEvidenceRun(task.prefix!, evidenceBody(task, brand, d), key);
      onOpen(r.execution_id);
    } catch (e) {
      setError(explainError(e));
      setBusy(false);
    }
  }

  return (
    <form
      className="stack"
      data-testid="focused-form"
      onSubmit={(e) => {
        e.preventDefault();
        void start();
      }}
    >
      <div>
        <h3 style={{ margin: 0 }}>{taskTitle(task)}</h3>
        <p className="small muted">
          {task.role_name} works on step {task.step} of {task.workflow_name}. The result waits for a person&apos;s decision; nothing is published.
        </p>
      </div>
      {objective ? (
        <>
          <div className="field">
            <label htmlFor={`${id}-topic`}>What should it be about?</label>
            <textarea id={`${id}-topic`} className="input" rows={3} maxLength={2000} value={d.topic} disabled={busy} onChange={(e) => set({ topic: e.target.value })} data-testid="focused-topic" placeholder="For example: Explain how a stop-loss order limits a loss" />
          </div>
          <div className="form-grid">
            {task.platforms.length > 1 ? (
              <div className="field">
                <label htmlFor={`${id}-p`}>Platform</label>
                <select id={`${id}-p`} className="select" value={d.platform} disabled={busy} onChange={(e) => set({ platform: e.target.value })} data-testid="focused-platform">
                  {task.platforms.map((p) => (
                    <option key={p} value={p}>
                      {humanize(p)}
                    </option>
                  ))}
                </select>
              </div>
            ) : null}
            <div className="field">
              <label htmlFor={`${id}-c`}>Channel</label>
              <select id={`${id}-c`} className="select" value={channel} disabled={busy || options.length === 0} onChange={(e) => set({ channel: e.target.value })} data-testid="focused-channel">
                {options.length === 0 ? <option value="">{channels.state.status === "loading" ? "Loading…" : "This brand has no channel for this platform"}</option> : null}
                {options.map((c) => (
                  <option key={c.channel_id} value={c.channel_id}>
                    {c.label}
                  </option>
                ))}
              </select>
            </div>
          </div>
        </>
      ) : task.workflow_id === "W15" ? (
        <div className="form-grid">
          <div className="field">
            <label htmlFor={`${id}-i`}>What is the reader looking for?</label>
            <select id={`${id}-i`} className="select" value={d.intent} disabled={busy} onChange={(e) => set({ intent: e.target.value as FocusedDraft["intent"] })} data-testid="focused-intent">
              <option value="informational">To learn something</option>
              <option value="navigational">A certain page or channel</option>
              <option value="commercial">To compare or buy</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor={`${id}-tp`}>Platform</label>
            <select id={`${id}-tp`} className="select" value={d.target ?? "whatsapp"} disabled={busy} onChange={(e) => set({ target: e.target.value })}>
              <option value="whatsapp">WhatsApp</option>
              <option value="youtube">YouTube</option>
            </select>
          </div>
        </div>
      ) : null}
      {objective ? null : <p className="small muted">Without measured data the result says what is missing; it is never filled in. Data can be added on the Runs page.</p>}
      {error ? (
        <div className="notice bad" role="alert" data-testid="focused-error">
          {error.message} <code>{error.code}</code>
        </div>
      ) : null}
      <div className="row" style={{ gap: "0.6rem" }}>
        <button type="submit" className="btn btn-primary" disabled={!ready} data-testid="focused-start">
          {busy ? "Working…" : "Start"}
        </button>
        <button type="button" className="btn" onClick={onClose} disabled={busy}>
          Back to the list
        </button>
      </div>
    </form>
  );
}

/** What a proposed result is about, where the plain name says more than "Extra check". */
const PROPOSED_NAME: Record<string, string> = {
  "RA-A18-C022-W06": "This text as a sequence of scenes",
  "RA-A18-C023-W07": "The brand's look for this decision",
};

/** The lines a result says in plain words (none: only its state is shown). */
const plainLines = (r: ProposedAnnexRunOut): string[] => {
  const lines = r.output?.plain;
  return Array.isArray(lines) ? lines.filter((x): x is string => typeof x === "string") : [];
};

/** Extra advisory checks that are proposed for this workflow and not accepted: shown with their state, OFF by default. */
export function ProposedChecks({ mode, workflowId, executionId, brand }: { mode: ApiMode; workflowId: string; executionId: string; brand: string }) {
  const r = useSandbox<ProposedAnnexList>(mode, brainMonitorApi.annexes);
  const [busy, setBusy] = useState<string | null>(null);
  const [out, setOut] = useState<ProposedAnnexRunOut | null>(null);
  const [error, setError] = useState<ReturnType<typeof explainError> | null>(null);
  const mine = (r.state.data?.annexes ?? []).filter((a) => a.workflow_id === workflowId);
  if (!mine.length) return null;
  async function run(proposalId: string) {
    setBusy(proposalId);
    setError(null);
    setOut(null);
    try {
      setOut(await brainMonitorApi.runAnnex(proposalId, { brand_id: brand, target_execution_id: executionId }, `annex-${proposalId}-${executionId}`));
    } catch (e) {
      setError(explainError(e));
    } finally {
      setBusy(null);
    }
  }
  return (
    <section className="card section" data-testid="proposed-checks">
      <div className="card-head">
        <div>
          <h2>Proposed extra checks</h2>
          <p className="small muted">Proposed, not accepted. A check gives advice beside this execution and never changes it.</p>
        </div>
      </div>
      <div className="card-body stack">
        <ul className="list">
          {mine.map((a) => (
            <li key={a.proposal_id} className="list-row" data-testid="proposed-check" data-id={a.proposal_id}>
              <span className="grow">
                {PROPOSED_NAME[a.proposal_id] ?? "Extra check"}
                <span className="small muted"> · {a.proposal_id}</span>
              </span>
              <ToneBadge tone="warn">Proposed</ToneBadge>
              <button type="button" className="btn btn-sm" disabled={!a.enabled || !!busy} onClick={() => void run(a.proposal_id)} title={a.enabled ? undefined : "Switched off in this environment"}>
                {busy === a.proposal_id ? "Working…" : a.enabled ? "Run beside this" : "Switched off"}
              </button>
            </li>
          ))}
        </ul>
        {error ? (
          <div className="notice bad" role="alert">
            {error.message} <code>{error.code}</code>
          </div>
        ) : null}
        {out ? (
          <div className="notice" role="status" data-testid="proposed-result">
            {PROPOSED_NAME[out.proposal_id] ?? out.proposal_id}: {humanize(out.run_status)}
            {out.reason ? ` · ${out.reason}` : ""}
            {out.warnings.length ? ` · ${out.warnings.join("; ")}` : ""}
            {plainLines(out).length ? (
              <ol className="small" data-testid="proposed-plain">
                {plainLines(out).map((x, i) => (
                  <li key={i}>{x}</li>
                ))}
              </ol>
            ) : null}
          </div>
        ) : null}
      </div>
    </section>
  );
}
