"use client";

/**
 * /executions/[kind]/[id] (Mission 43; operator-approved, beyond RC4): one execution on the workflow canvas.
 * GET /executions/{kind}/{id}/graph (polled only while something moves or a person is asked) and …/nodes/{node} for
 * the inspector. The replay steps through the recorded events; it shows nothing that was not stored.
 */
import "./execution.css";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import type { ExecutionGraphOut, NodeInspector, StepAsset } from "../../contracts/generated";
import { collapseGroups, flowState, groupNodeId } from "../../lib/flow-graph";
import { KIND_LABEL, contentHref, durationText, executionHref, executionsApi, pollEvery, replayEdge, replayStates, usdText, type ExecutionKind, type GraphView } from "../../lib/executions-client";
import { formatTimeUtc, formatUtc, humanize, shortId } from "../../lib/format";
import { roleName } from "../../lib/media-library-client";
import type { ApiMode } from "../../lib/mode";
import { qs } from "../../lib/multiclient-client";
import { useSandbox } from "../../lib/use-sandbox";
import { FlowCanvas, FlowLegend } from "../flow/FlowCanvas";
import { ConnectedOnly, ScopeOnNotFound, useWorkspaceScope } from "../m37/common";
import { Notice, PageHeader } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { StateChip } from "./ExecutionHistoryView";

export function ExecutionView({ mode, kind, id }: { mode: ApiMode; kind: ExecutionKind; id: string }) {
  if (mode === "offline-demo")
    return (
      <>
        <PageHeader eyebrow="Executions" title="Execution" />
        <ConnectedOnly what="An execution" />
      </>
    );
  return <Connected key={`${kind}/${id}`} mode={mode} kind={kind} id={id} />;
}

function Connected({ mode, kind, id }: { mode: ApiMode; kind: ExecutionKind; id: string }) {
  const scope = useWorkspaceScope(mode);
  const t = scope.tenantParam;
  const [view, setView] = useState<GraphView>("workflow");
  const load = useCallback(() => executionsApi.graph(t, kind, id, view), [t, kind, id, view]);
  const res = useSandbox<ExecutionGraphOut>(scope.settled ? mode : "offline-demo", load);
  const g = res.state.data;
  const every = g ? pollEvery(g.state, g.moving) : null;
  const { refresh } = res;
  useEffect(() => {
    if (!every) return;
    const h = window.setInterval(() => document.visibilityState === "visible" && refresh(), every);
    return () => window.clearInterval(h);
  }, [every, refresh]);
  return (
    <ResourceGate
      resources={[scope.ctx, res]}
      header={
        <>
          <PageHeader eyebrow={KIND_LABEL[kind]} title="Execution" />
          <ScopeOnNotFound scope={scope} error={res.state.error} />
        </>
      }
      loadingLabel="Loading the execution…"
      rows={3}
    >
      {() => <Body mode={mode} tenant={t} g={g as ExecutionGraphOut} view={view} onView={setView} live={every !== null} />}
    </ResourceGate>
  );
}

function Body({ mode, tenant, g, view, onView, live }: { mode: ApiMode; tenant: string | null; g: ExecutionGraphOut; view: GraphView; onView: (v: GraphView) => void; live: boolean }) {
  const [sel, setSel] = useState<string | null>(null);
  const [upto, setUpto] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());
  const groups = useMemo(() => [...new Set(g.nodes.map((n) => n.group).filter((x): x is string => !!x))], [g]);
  const total = g.timeline.length;
  const at = upto === null ? null : Math.min(upto, total);
  useEffect(() => {
    if (!playing) return;
    const h = window.setTimeout(() => {
      const next = (at ?? 0) + 1;
      if (next >= total) {
        setPlaying(false);
        setUpto(null);
      } else setUpto(next);
    }, 650);
    return () => window.clearTimeout(h);
  }, [playing, at, total]);
  const states = useMemo(() => replayStates(g.nodes, g.timeline, at), [g, at]);
  const all = useMemo(
    () =>
      g.nodes.map((n) => ({
        id: n.id,
        label: n.label,
        kind: n.kind,
        state: states[n.id],
        sub: [n.sub, n.duration_ms !== null && at === null ? durationText(n.duration_ms) : null, n.assets ? `${n.assets} file${n.assets > 1 ? "s" : ""}` : null].filter(Boolean).join(" · ") || undefined,
        group: n.group ?? undefined,
        position: n.position ?? undefined,
      })),
    [g, states, at],
  );
  const links = useMemo(() => g.edges.map((e) => ({ source: e.source, target: e.target, state: at === null ? e.state : replayEdge(states[e.source], states[e.target]) })), [g, states, at]);
  const { nodes, edges } = useMemo(() => collapseGroups(all, links, open), [all, links, open]);
  /** Steps inside a closed group are opened on the canvas when they are chosen elsewhere. */
  const choose = (id: string | null) => {
    const group = groups.find((x) => groupNodeId(x) === id) ?? g.nodes.find((n) => n.id === id)?.group;
    if (group && !open.has(group)) setOpen(new Set([...open, group]));
    setSel(id);
  };
  const name = (n: string) => g.nodes.find((x) => x.id === n)?.label ?? n;
  const chosen = sel && g.nodes.some((n) => n.id === sel) ? sel : null;
  const last = at ? g.timeline[at - 1] : null;
  return (
    <div className="stack" data-testid="execution" data-state={g.state} data-moving={g.moving}>
      <PageHeader
        eyebrow={KIND_LABEL[g.kind]}
        title={g.title}
        subtitle={
          <>
            <StateChip state={g.state} /> · started {formatUtc(g.created_at)} · {g.brand_id}
            {g.started_by ? ` · by ${g.started_by}` : ""}
          </>
        }
        actions={
          <>
            {g.parent ? (
              <Link className="btn" href={executionHref(g.parent.kind, g.parent.id)} data-testid="ex-parent">
                Open the {KIND_LABEL[g.parent.kind].toLowerCase()}
              </Link>
            ) : null}
            {g.content_id ? (
              <Link className="btn btn-primary" href={contentHref(g.content_id)} data-testid="ex-content">
                Open the content
              </Link>
            ) : null}
            <Link className="btn" href="/executions">
              All executions
            </Link>
          </>
        }
      />
      {g.stalled ? (
        <Notice tone="warn" icon="clock">
          Nothing has been stored for this run for more than 15 minutes although it is not finished. A worker may be stopped.
        </Notice>
      ) : null}
      <div className="ex-now" role="status" data-testid="ex-now">
        <span className={`ex-live${live ? " on" : ""}`}>{live ? "Live" : "Finished"}</span>
        <span>
          {g.current.length ? `Working on: ${g.current.map(name).join(", ")}.` : g.state === "waiting_approval" ? "Waiting for a person to decide." : "No step is working now."}
          {g.moving && g.next.length ? ` Next: ${g.next.map(name).join(", ")}.` : ""}
        </span>
        <span className="muted">
          {g.origin === "real_provider" ? "At least one step used a real provider." : "Simulated providers only; nothing left this system."}
        </span>
      </div>
      <FlowCanvas
        label={`Steps of ${g.title}`}
        nodes={nodes}
        edges={edges}
        selected={chosen}
        onSelect={choose}
        height="min(72vh, 720px)"
        aside={chosen ? <Inspector mode={mode} tenant={tenant} g={g} view={view} node={chosen} onSelect={setSel} /> : null}
        toolbar={
          <>
          {groups.length ? (
            <button type="button" className="btn btn-sm" aria-pressed={open.size > 0} data-testid="ex-groups" onClick={() => setOpen(open.size ? new Set() : new Set(groups))}>
              {open.size ? "Close sub-workflows" : "Open agents and render jobs"}
            </button>
          ) : null}
          {g.kind === "automation" && !g.client_view ? (
            <div className="ex-switch" role="group" aria-label="Level of detail">
              <button type="button" className="btn btn-sm" aria-pressed={view === "workflow"} onClick={() => onView("workflow")}>
                Workflow steps
              </button>
              <button type="button" className="btn btn-sm" aria-pressed={view === "steps"} onClick={() => onView("steps")} data-testid="ex-steps">
                Every stage and agent
              </button>
            </div>
          ) : null}
          </>
        }
      />
      <FlowLegend states={[...new Set(nodes.map((n) => n.state ?? "not_started"))]} />
      {total ? (
        <section className="card ex-replay" aria-label="Replay" data-testid="ex-replay">
          <button
            type="button"
            className="btn btn-sm"
            data-testid="ex-play"
            onClick={() => {
              if (!playing && at === null) setUpto(0);
              setPlaying(!playing);
            }}
          >
            {playing ? "Pause" : "Replay"}
          </button>
          <input
            type="range"
            min={0}
            max={total}
            value={at ?? total}
            aria-label="Recorded event"
            aria-valuetext={last ? `${formatTimeUtc(last.at)}: ${name(last.node)} ${flowState(last.state).label}` : at === null ? "Now" : "Before the start"}
            data-testid="ex-slider"
            onChange={(e) => {
              const v = Number(e.target.value);
              setPlaying(false);
              setUpto(v >= total ? null : v);
            }}
          />
          <span className="small" data-testid="ex-replay-text">
            {at === null ? `Now · ${total} recorded events` : last ? `${at}/${total} · ${formatTimeUtc(last.at)} · ${name(last.node)}: ${flowState(last.state).label}` : "Before the start"}
          </span>
          {at !== null ? (
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                setPlaying(false);
                setUpto(null);
              }}
            >
              Back to now
            </button>
          ) : null}
        </section>
      ) : null}
      <Timeline g={g} name={name} onSelect={choose} />
    </div>
  );
}

function Timeline({ g, name, onSelect }: { g: ExecutionGraphOut; name: (n: string) => string; onSelect: (n: string) => void }) {
  return (
    <div className="grid grid-main">
      <section className="card" aria-labelledby="ex-steps-h">
        <div className="card-head">
          <h2 id="ex-steps-h">Steps</h2>
        </div>
        <ol className="card-body ex-steps" data-testid="ex-step-list">
          {g.nodes.map((n) => (
            <li key={n.id}>
              <button type="button" onClick={() => onSelect(n.id)}>
                <span>{n.label}</span>
                <StateChip state={n.state} />
              </button>
              {n.reason ? <p className="small muted">{n.reason}</p> : null}
            </li>
          ))}
        </ol>
      </section>
      <section className="card" aria-labelledby="ex-events-h">
        <div className="card-head">
          <h2 id="ex-events-h">Recorded events</h2>
        </div>
        <ol className="card-body ex-events">
          {g.timeline.map((e, i) => (
            <li key={i}>
              <time dateTime={e.at}>{formatTimeUtc(e.at)}</time> {name(e.node)}: {flowState(e.state).label}
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}

function Inspector({ mode, tenant, g, view, node, onSelect }: { mode: ApiMode; tenant: string | null; g: ExecutionGraphOut; view: GraphView; node: string; onSelect: (n: string | null) => void }) {
  // `revision` changes when a stored state changed: the inspector follows the run without its own timer
  const load = useCallback(() => {
    void g.revision;
    return executionsApi.node(tenant, g.kind, g.id, node, view);
  }, [tenant, g.kind, g.id, g.revision, node, view]);
  const { state } = useSandbox<NodeInspector>(mode, load);
  const [kept, setKept] = useState<NodeInspector | null>(null);
  if (state.data && state.data !== kept) setKept(state.data);
  const d = state.data ?? (kept?.id === node ? kept : null);
  return (
    <section className="card" aria-labelledby="ex-insp-h" data-testid="ex-inspector" data-node={node}>
      <div className="card-head">
        <h2 id="ex-insp-h">{d?.label ?? "Step"}</h2>
        <button type="button" className="btn btn-sm" onClick={() => onSelect(null)}>
          Close
        </button>
      </div>
      <div className="card-body stack">
        {state.error ? <p role="alert">{state.error.message}</p> : null}
        {!d && !state.error ? <p className="muted">Loading the step…</p> : null}
        {d ? <Details d={d} g={g} tenant={tenant} /> : null}
      </div>
    </section>
  );
}

function Row({ name, children }: { name: string; children: ReactNode }) {
  return (
    <>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </>
  );
}

const ORIGIN = { real: "A real provider answered this step", simulated: "Simulated provider", none: "No provider: done by this system" } as const;

function Details({ d, g, tenant }: { d: NodeInspector; g: ExecutionGraphOut; tenant: string | null }) {
  const ops = !g.client_view;
  return (
    <>
      <div>
        <StateChip state={d.state} />
        {d.purpose ? <p style={{ margin: "0.5rem 0 0" }}>{d.purpose}</p> : null}
      </div>
      {d.reason ? (
        <Notice tone={d.state === "failed" ? "bad" : d.state === "held" ? "warn" : "info"}>
          {d.reason}
          {d.error_code ? (
            <>
              {" "}
              (<code>{d.error_code}</code>)
            </>
          ) : null}
          {d.recovery ? ` What to do: ${d.recovery}` : ""}
        </Notice>
      ) : null}
      <dl className="kv">
        <Row name="Started">{d.started_at ? formatUtc(d.started_at) : "not started"}</Row>
        <Row name="Finished">{d.finished_at ? formatUtc(d.finished_at) : "not finished"}</Row>
        <Row name="Duration">{durationText(d.duration_ms)}</Row>
        <Row name="Result comes from">{ORIGIN[d.origin]}</Row>
        {ops && d.attempts ? <Row name="Attempts">{d.attempts}</Row> : null}
        {ops && d.provider?.uses?.length ? <Row name="Provider and model">{d.provider.uses.map((u) => `${u.provider}${u.model ? ` · ${u.model}` : ""}${u.real ? "" : " (simulated)"}`).join("; ")}</Row> : null}
        {ops && d.component ? (
          <Row name="Carried out by">
            <code>{d.component}</code>
          </Row>
        ) : null}
        {ops && d.confidence !== null && d.confidence !== undefined ? <Row name="Confidence">{String(d.confidence)}</Row> : null}
        {ops && d.cost ? (
          <>
            <Row name="Real cost">{usdText(d.cost.actual_microcredits)}</Row>
            <Row name="Most it could have cost">{usdText(d.cost.estimated_bound_microcredits)}</Row>
            <Row name="Provider requests">
              {d.cost.provider_requests} ({d.cost.real_requests} real){d.cost.used_units !== null ? ` · ${d.cost.used_units} units used` : ""}
            </Row>
          </>
        ) : null}
      </dl>
      {d.child ? (
        <Link className="btn btn-sm" href={executionHref(d.child.kind, d.child.id)} data-testid="ex-child">
          Open this sub-workflow
        </Link>
      ) : null}
      {d.approval ? (
        <Block title="Approval">
          <p>
            Decision: <strong>{humanize(d.approval.decision ?? "pending")}</strong>
            {d.approval.revoked ? " (revoked)" : ""}
            {d.approval.approver ? ` by ${d.approval.approver}` : ""}
            {d.approval.note ? `. Note: ${d.approval.note}` : ""}
          </p>
          {ops && d.approval.decision === "PENDING" ? <Link href="/approvals">Go to approvals</Link> : null}
        </Block>
      ) : null}
      {d.stages.length ? (
        <Block title="What happened inside">
          <ol className="ex-events">
            {d.stages.map((s) => (
              <li key={s.id}>
                {s.label}: {flowState(s.state).label}
                {s.reason ? <span className="muted"> ({s.reason})</span> : null}
              </li>
            ))}
          </ol>
        </Block>
      ) : null}
      {d.media.length ? (
        <Block title="Files">
          <div className="ex-media">
            {d.media.map((m) => (
              <Asset key={m.sha256} m={m} contentId={d.content_id} tenant={tenant} />
            ))}
          </div>
          {d.content_id ? <Link href={contentHref(d.content_id)}>See them with the content</Link> : null}
        </Block>
      ) : null}
      {d.agents?.length ? (
        <Block title="Agents">
          <ul className="ex-events">
            {d.agents.map((a, i) => (
              <li key={i}>
                <strong>{a.role ?? a.role_id}</strong>: {a.capability ?? a.capability_id}{" "}
                <span className="muted small">
                  {a.role_id} · {a.capability_id}
                </span>
              </li>
            ))}
          </ul>
        </Block>
      ) : null}
      {d.decision && (d.decision.selected_because.length || d.decision.rejected.length) ? (
        <Block title="Why this agent">
          <ul className="ex-events">
            {d.decision.selected_because.map((x, i) => (
              <li key={i}>{x}</li>
            ))}
            {d.decision.rejected.map((x, i) => (
              <li key={`r${i}`} className="muted">
                Not {x.role_id ?? x.capability_id}: {x.reason}
              </li>
            ))}
          </ul>
        </Block>
      ) : null}
      {d.sources?.length ? (
        <Block title="Sources">
          <ul className="ex-events">
            {d.sources.map((s, i) => (
              <li key={i}>
                {humanize(s.key)}: {humanize(s.status)} <span className="muted small">{[s.source, s.trust ? humanize(s.trust) : null].filter(Boolean).join(" · ")}</span>
                {s.references.length ? <div className="small muted">{s.references.join(", ")}</div> : null}
              </li>
            ))}
          </ul>
        </Block>
      ) : null}
      {d.checks.length ? (
        <Block title="Checks">
          <ul className="ex-checks">
            {d.checks.map((c, i) => (
              <li key={i} data-ok={c.ok}>
                <span aria-hidden="true">{c.ok ? "✓" : "✕"}</span> {c.name} <span className="sr-only">{c.ok ? "passed" : "not passed"}</span>
              </li>
            ))}
          </ul>
        </Block>
      ) : null}
      {d.facts.length ? (
        <Block title="Findings">
          <dl className="kv">
            {d.facts.map((f, i) => (
              <Row key={i} name={humanize(f.name)}>
                {f.value}
              </Row>
            ))}
          </dl>
        </Block>
      ) : null}
      {d.inputs?.length || d.outputs?.length || d.tools?.length || d.evidence_ids?.length ? (
        <Block title="Input and output">
          <dl className="kv">
            {d.inputs?.length ? <Row name="Input">{d.inputs.join(", ")}</Row> : null}
            {d.outputs?.length ? <Row name="Output">{d.outputs.join(", ")}</Row> : null}
            {d.tools?.length ? <Row name="Tools">{d.tools.join(", ")}</Row> : null}
            {d.evidence_ids?.length ? <Row name="Evidence">{d.evidence_ids.map((e) => shortId(e, 12)).join(", ")}</Row> : null}
          </dl>
        </Block>
      ) : null}
    </>
  );
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3>{title}</h3>
      {children}
    </section>
  );
}

function Asset({ m, contentId, tenant }: { m: StepAsset; contentId: string | null; tenant: string | null }) {
  const [gone, setGone] = useState(false);
  const type = m.mime_type ?? "";
  const label = `${m.role ? roleName(m.role) : humanize(type.split("/")[0] || "working file")}${m.synthetic ? " · simulated" : ""}`;
  const url = contentId ? `/api/sandbox/content/items/${contentId}/media/${m.sha256}/preview${qs({ tenant_id: tenant })}` : null;
  return (
    <figure>
      {url && !gone && type.startsWith("image/") ? (
        // eslint-disable-next-line @next/next/no-img-element -- private bytes through the authenticated proxy
        <img src={url} alt={label} loading="lazy" onError={() => setGone(true)} />
      ) : url && !gone && type.startsWith("audio/") ? (
        <audio controls preload="none" src={url} onError={() => setGone(true)} aria-label={label} />
      ) : url && !gone && type.startsWith("video/") ? (
        <video controls preload="metadata" src={url} onError={() => setGone(true)} aria-label={label} />
      ) : (
        <div className="ex-file">{type || "Working file"}</div>
      )}
      <figcaption className="small">
        {label} <span className="muted mono">{m.sha256.slice(0, 8)}</span>
      </figcaption>
    </figure>
  );
}
