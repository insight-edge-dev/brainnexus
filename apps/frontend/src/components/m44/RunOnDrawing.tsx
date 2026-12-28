"use client";

/**
 * Mission 44 (beyond RC4): one stored run on the drawing of the workflow editor. The states, times, files and findings are
 * the run's own record (GET /executions/automation/{id}/graph and …/nodes/{node}); the drawing keeps the person's edits.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { ExecutionGraphOut, ExecutionPage, NodeInspector } from "../../contracts/generated";
import { durationText, executionHref, executionsApi, reasonText, stepTime, usdText } from "../../lib/executions-client";
import { flowState, type FlowNodeData } from "../../lib/flow-graph";
import { contentMediaUrl } from "../../lib/content-client";
import { formatUtc, humanize } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { stepItem, viewingOrder } from "../../lib/run-files";
import { usePoll } from "../../lib/use-poll";
import { useSandbox } from "../../lib/use-sandbox";
import { MediaDeck } from "../m43/MediaViewer";
import { StateChip } from "../m43/ExecutionHistoryView";
import { MediaBadge } from "./MediaBadge";
import { Reconnecting } from "./Reconnecting";
import { StepIO } from "./StepIO";

const NO_FILTER = { kind: "automation", state: "", workflow: "", role_id: "", since: "", until: "", q: "", include_children: false, cursor: null };

export function useRunOnDrawing(mode: ApiMode, tenant: string | null, automation: { id: string; brand: string }, tested: string | null) {
  const [picked, setPicked] = useState<{ id: string | null; after: string | null }>({ id: null, after: null });
  const shown = tested && picked.after !== tested ? tested : picked.id; // a test that was just started is shown at once
  const { id, brand } = automation;
  const loadPast = useCallback(() => {
    void tested; // a new test belongs in the list
    return executionsApi.history({ ...NO_FILTER, tenant_id: tenant, brand_id: brand, automation_id: id });
  }, [tenant, brand, id, tested]);
  const past = useSandbox<ExecutionPage>(mode, loadPast);
  const load = useCallback(() => (shown ? executionsApi.graph(tenant, "automation", shown, "workflow") : Promise.resolve(null)), [tenant, shown]);
  const run = useSandbox<ExecutionGraphOut | null>(mode, load);
  const g = shown ? run.state.data : null;
  usePoll(run.poll, 3000, !!g?.moving);
  return { past, run, g, shown, tenant, mode, pick: (next: string | null) => setPicked({ id: next, after: tested }) };
}
export type RunOnDrawing = ReturnType<typeof useRunOnDrawing>;

/** What the run adds to a step of the drawing. */
export function runLayer(r: RunOnDrawing, node: string): Partial<FlowNodeData> {
  const n = r.g?.nodes.find((x) => x.id === node);
  if (!r.g || !n) return {};
  return {
    state: n.state,
    time: stepTime(n, null) ?? undefined,
    real: n.origin === "real",
    picture: (r.g.content_id && n.preview_sha256 && contentMediaUrl(r.g.content_id, n.preview_sha256, "preview", r.tenant)) || undefined,
  };
}

export function RunPicker({ r }: { r: RunOnDrawing }) {
  const id = useId();
  const items = r.past.state.data?.items ?? [];
  const g = r.g;
  if (!items.length && !r.shown) return null;
  return (
    <div className="card card-pad stack" style={{ gap: "0.5rem" }} data-testid="editor-run" data-run={r.shown ?? ""}>
      <div className="row" style={{ flexWrap: "wrap", gap: "0.6rem" }}>
        <label htmlFor={id} className="small">
          Show a run on the drawing
        </label>
        <select id={id} className="select" style={{ maxWidth: "min(420px, 100%)" }} data-testid="editor-run-select" value={r.shown ?? ""} onChange={(e) => r.pick(e.target.value || null)}>
          <option value="">None: only the drawing</option>
          {r.shown && !items.some((x) => x.id === r.shown) ? <option value={r.shown}>The test you just started</option> : null}
          {items.slice(0, 20).map((x) => (
            <option key={x.id} value={x.id}>
              {formatUtc(x.created_at)} · {x.test_run || x.trigger === "test" ? "test" : humanize(x.trigger ?? "run")} · {flowState(x.state).label}
            </option>
          ))}
        </select>
        {g ? (
          <>
            <StateChip state={g.state} /> {g.media_status ? <MediaBadge of={g} /> : null}
            <span className="small muted">{g.moving ? "working now" : durationText(g.duration_ms)}</span>
            <Link className="btn btn-sm" href={executionHref("automation", g.id, r.tenant)} data-testid="editor-run-open">
              Open the run
            </Link>
          </>
        ) : null}
      </div>
      {r.shown && r.run.state.error ? <p className="small" role="alert">{r.run.state.error.message}</p> : null}
      <Reconnecting lost={r.run.lost} onRetry={r.run.poll} />
      {g ? <p className="small muted">Choose a step to see what it received and what it made in this run. Steps you added since then have no state.</p> : null}
    </div>
  );
}

/** The record of one step of the shown run, under its settings. */
export function StepOfRun({ r, node, onSelect }: { r: RunOnDrawing; node: string; onSelect: (id: string) => void }) {
  const g = r.g;
  const at = g?.nodes.some((n) => n.id === node) ? g : null;
  const { tenant } = r;
  const id = at?.id ?? null;
  const revision = at?.revision;
  const load = useCallback(() => {
    void revision;
    return id ? executionsApi.node(tenant, "automation", id, node, "workflow") : Promise.resolve(null);
  }, [tenant, id, revision, node]);
  const { state } = useSandbox<NodeInspector | null>(r.mode, load);
  const [index, setIndex] = useState(0);
  if (!g) return null;
  if (!at)
    return (
      <p className="small muted" data-testid="node-run">
        This step was not part of the shown run.
      </p>
    );
  const d = state.data;
  const files = viewingOrder(d?.media ?? []);
  const i = Math.min(index, Math.max(0, files.length - 1));
  return (
    <section className="stack" style={{ gap: "0.5rem" }} data-testid="node-run" data-state={d?.state ?? "loading"}>
      <h3 style={{ margin: 0 }}>In the shown run</h3>
      {state.error ? <p role="alert">{state.error.message}</p> : null}
      {!d && !state.error ? <p className="muted small">Loading…</p> : null}
      {d ? (
        <>
          <div className="small">
            <StateChip state={d.state} />{" "}
            {[d.duration_ms !== null ? durationText(d.duration_ms) : null, d.made_with, (d.attempts ?? 0) > 1 ? `${d.attempts} attempts` : null, d.cost_microcredits !== null && d.cost_microcredits !== undefined ? usdText(d.cost_microcredits) : null].filter(Boolean).join(" · ")}
          </div>
          {d.reason ? <p className="small">{reasonText(d.reason)}{d.recovery ? ` What to do: ${d.recovery}` : ""}</p> : null}
          <StepIO g={at} node={node} tenant={tenant} onSelect={onSelect} />
          {files.length ? <MediaDeck items={files.map((f) => stepItem(f, { contentId: g.content_id, tenant, brand: g.brand_id }, g.files))} index={i} onIndex={setIndex} title={`Files of ${d.label}`} /> : null}
          {d.facts.length ? (
            <dl className="kv small">
              {d.facts.slice(0, 8).map((f, k) => (
                <div key={k} style={{ display: "contents" }}>
                  <dt>{humanize(f.name)}</dt>
                  <dd>{f.value}</dd>
                </div>
              ))}
            </dl>
          ) : null}
        </>
      ) : null}
    </section>
  );
}
