"use client";

/**
 * /executions/[kind]/[id] (Mission 43; operator-approved, beyond RC4): one execution on the workflow canvas.
 * GET /executions/{kind}/{id}/graph (polled only while something moves or a person is asked) and …/nodes/{node} for
 * the inspector. The replay steps through the recorded events; it shows nothing that was not stored.
 */
import "./execution.css";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import type { ExecutionGraphOut, NodeInspector, RunTotals, StepAsset } from "../../contracts/generated";
import { contentHref, contentMediaUrl, contentPackageUrl } from "../../lib/content-client";
import { collapseGroups, flowState, groupNodeId, orderFault } from "../../lib/flow-graph";
import { KIND_LABEL, durationText, executionHref, executionsApi, pollEvery, ranTogether, replayEdge, replayStates, stepTime, usdText, type ExecutionKind, type GraphView, reasonText } from "../../lib/executions-client";
import { formatTimeUtc, formatUtc, humanize, shortId } from "../../lib/format";
import type { ApiMode } from "../../lib/mode";
import { fileKind, libraryHref, stepItem, viewingOrder } from "../../lib/run-files";
import { usePoll } from "../../lib/use-poll";
import { useSandbox, type Lost } from "../../lib/use-sandbox";
import { deskOf } from "../avatar-studio/desk";
import type { Desk } from "../avatar-studio/parts";
import { RunCast } from "../avatar-studio/RunCast";
import { FlowCanvas, FlowLegend } from "../flow/FlowCanvas";
import { MediaBadge } from "../m44/MediaBadge";
import { ProviderOrders } from "../m44/ProviderOrders";
import { Reconnecting } from "../m44/Reconnecting";
import { StepIO } from "../m44/StepIO";
import { UnfinishedRun } from "../m44/UnfinishedRun";
import { ProviderHold } from "../m45/ProviderHold";
import { ConnectedOnly, ScopeOnNotFound, useWorkspaceScope } from "../m37/common";
import { automationHref } from "../../lib/multiclient-client";
import { useTrail } from "../shell/Trail";
import { Notice, PageHeader } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { StateChip } from "./ExecutionHistoryView";
import { MediaDeck } from "./MediaViewer";

export function ExecutionView({ mode, kind, id }: { mode: ApiMode; kind: ExecutionKind; id: string }) {
  if (mode === "offline-demo")
    return (
      <>
        <PageHeader eyebrow="Runs" title="Run" />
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
  const fault = g ? orderFault(g.nodes, g.edges) : null;
  usePoll(res.poll, res.lost ? Math.min(30_000, 3_000 * res.lost.tries) : (every ?? 5_000), every !== null);
  return (
    <ResourceGate
      resources={[scope.ctx, res]}
      header={
        <>
          <PageHeader eyebrow={KIND_LABEL[kind]} title="Run" />
          <ScopeOnNotFound scope={scope} error={res.state.error} />
        </>
      }
      loadingLabel="Loading the execution…"
      rows={3}
    >
      {() => fault ? <BrokenOrder g={g as ExecutionGraphOut} fault={fault} onRetry={res.retry} /> : <Body mode={mode} tenant={t} brand={scope.brands.find((b) => b.brand_id === (g as ExecutionGraphOut).brand_id)?.name ?? (g as ExecutionGraphOut).brand_id} desk={{ ...deskOf(mode, scope), at: { tenant: t, brand: (g as ExecutionGraphOut).brand_id } }} g={g as ExecutionGraphOut} view={view} onView={setView} live={every !== null} lost={res.lost} onReconnect={res.poll} onChanged={res.refresh} />}
    </ResourceGate>
  );
}

/** An execution whose steps contradict each other: what was reported as a plain list, no picture, no result, no action. */
function BrokenOrder({ g, fault, onRetry }: { g: ExecutionGraphOut; fault: string; onRetry: () => void }) {
  return (
    <div className="stack" data-testid="execution-broken">
      <PageHeader eyebrow={KIND_LABEL[g.kind]} title={g.title} subtitle={`started ${formatUtc(g.created_at)}`} actions={<Link className="btn" href="/executions">All executions</Link>} />
      <Notice tone="bad" icon="alert">
        <strong>The order of the steps does not add up: {fault}.</strong> The run is not shown as finished or successful, and nothing can be decided, repeated or continued here. Nothing was changed. Load it again; if it stays like this, tell the platform team.
      </Notice>
      <section className="card">
        <div className="card-head"><h2>What was reported</h2><button type="button" className="btn btn-sm" onClick={onRetry}>Load again</button></div>
        <ul className="list">
          {g.nodes.map((n, i) => <li key={`${n.id}-${i}`} className="list-row" data-testid="broken-step"><span className="grow cell-title">{n.label}</span><span className="muted small">reported as: {n.state.replace(/_/g, " ")}</span></li>)}
        </ul>
      </section>
    </div>
  );
}

function Body({ mode, tenant, brand, desk, g, view, onView, live, lost, onReconnect, onChanged }: { mode: ApiMode; tenant: string | null; brand: string; desk: Desk; g: ExecutionGraphOut; view: GraphView; onView: (v: GraphView) => void; live: boolean; lost: Lost | null; onReconnect: () => void; onChanged: () => void }) {
  useTrail([
    tenant && { level: "client", label: tenant, href: `/platform/clients/${encodeURIComponent(tenant)}` },
    { level: "brand", label: brand },
    g.automation_id && { level: "workflow", label: "Automation", href: automationHref(g.automation_id, tenant) },
    { level: "task", label: g.title },
  ]);
  const [sel, setSel] = useState<string | null>(null);
  const [upto, setUpto] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());
  const groups = useMemo(() => [...new Set(g.nodes.map((n) => n.group).filter((x): x is string => !!x))], [g]);
  const now = useNow(live && g.moving && !lost); // without news the seconds do not run on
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
        sub:
          [
            n.made_with ?? n.sub,
            at === null && n.cost_microcredits !== null && n.cost_microcredits !== undefined ? usdText(n.cost_microcredits) : null,
            n.assets ? `${n.assets} file${n.assets > 1 ? "s" : ""}` : null,
            (n.attempts ?? 0) > 1 ? `attempt ${n.attempts}` : null,
          ]
            .filter(Boolean)
            .join(" · ") || undefined,
        time: at === null ? (stepTime(n, now) ?? undefined) : undefined,
        picture: (g.content_id && n.preview_sha256 && contentMediaUrl(g.content_id, n.preview_sha256, "preview", tenant)) || undefined,
        real: n.origin === "real",
        group: n.group ?? undefined,
        position: n.position ?? undefined,
      })),
    [g, states, at, now, tenant],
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
  const working = (n: string) => {
    const by = g.nodes.find((x) => x.id === n)?.made_with; // operators see who works on it
    return by ? `${name(n)} (${by})` : name(n);
  };
  const chosen = sel && g.nodes.some((n) => n.id === sel) ? sel : null;
  const last = at ? g.timeline[at - 1] : null;
  return (
    <div className="stack" data-testid="execution" data-state={g.state} data-moving={g.moving}>
      <PageHeader
        eyebrow={KIND_LABEL[g.kind]}
        title={g.title}
        subtitle={
          <>
            <StateChip state={g.state} /> {g.media_status ? <MediaBadge of={g} long /> : null} {g.test_run ? <span className="badge badge-info">Test of a draft</span> : null}
            <span style={{ display: "block" }} data-testid="execution-when">
              started {formatUtc(g.created_at)} · {brand}
              {g.started_by ? ` · by ${g.started_by}` : ""}
            </span>
          </>
        }
        actions={
          <>
            {g.parent ? (
              <Link className="btn" href={executionHref(g.parent.kind, g.parent.id, tenant)} data-testid="ex-parent">
                Open the {KIND_LABEL[g.parent.kind].toLowerCase()}
              </Link>
            ) : null}
            {g.content_id && !g.test_run ? (
              <Link className="btn btn-primary" href={contentHref(g.content_id, tenant)} data-testid="ex-content">
                Open the content
              </Link>
            ) : null}
            {!tenant && !g.client_view && productionRun(g) && (g.state === "failed" || g.state === "held") ? (
              <Link className="btn" href={`/recovery?execution=${encodeURIComponent(productionRun(g)!)}&brand=${encodeURIComponent(g.brand_id)}`} data-testid="ex-repair">
                Repair this run
              </Link>
            ) : null}
            <Link className="btn" href="/executions">
              All executions
            </Link>
          </>
        }
      />
      <UnfinishedRun g={g} tenant={tenant} onDone={onChanged} />
      <ProviderHold g={g} tenant={tenant} author={desk.author} onDone={onChanged} />
      {g.stalled && !g.unfinished ? (
        <Notice tone="warn" icon="clock">
          Nothing has been stored for this run for more than 15 minutes although it is not finished. A worker may be stopped.
        </Notice>
      ) : null}
      <Reconnecting lost={lost} onRetry={onReconnect} />
      <div className="ex-now" role="status" data-testid="ex-now">
        <span className={`ex-live${live && !lost ? " on" : ""}`}>{lost ? "Reconnecting" : live ? "Live" : "Finished"}</span>
        <span>
          {g.current.length > 1 ? `${g.current.length} steps are working at the same time: ${g.current.map(working).join(", ")}.` : g.current.length ? `Working on: ${working(g.current[0])}.` : g.state === "waiting_approval" ? "Waiting for a person to decide." : "No step is working now."}
          {g.moving && g.next.length ? ` Next: ${g.next.map(name).join(", ")}.` : ""}
        </span>
        <span className="muted">
          {g.origin === "real_provider" ? "At least one step used a real provider." : "Simulated providers only; nothing left this system."}
        </span>
      </div>
      <Summary g={g} now={now} />
      <FlowCanvas
        label={`Steps of ${g.title}`}
        nodes={nodes}
        edges={edges}
        selected={chosen}
        onSelect={choose}
        height="min(72vh, 720px)"
        aside={chosen ? <Inspector mode={mode} tenant={tenant} g={g} view={view} node={chosen} onSelect={setSel} desk={desk} /> : null}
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
      {productionRun(g) ? <RunCast desk={desk} run={productionRun(g)!} moving={g.moving} /> : null}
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
      <Results g={g} tenant={tenant} name={name} onSelect={choose} />
      <Timeline g={g} name={name} onSelect={choose} />
    </div>
  );
}

/** The time of day, once a second while something works: only to count the running seconds, never to invent a state. */
function useNow(on: boolean): number | null {
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    if (!on) return;
    const h = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(h);
  }, [on]);
  return on ? now : null;
}

function Summary({ g, now }: { g: ExecutionGraphOut; now: number | null }) {
  const main = g.nodes.filter((n) => !n.group);
  const done = main.filter((n) => n.state === "completed").length;
  const running = now !== null ? Math.max(0, now - Date.parse(g.created_at)) : null;
  const t = g.totals;
  const cost = (r: RunTotals) =>
    !g.costs_visible ? "shown to the account owner" : r.real_requests === 0 ? "no real provider was used" : `${usdText(r.cost_microcredits)}${r.without_cost ? ` + ${r.without_cost} order${r.without_cost > 1 ? "s" : ""} without a confirmed cost` : ""}`;
  return (
    <dl className="ex-totals" data-testid="ex-totals">
      <div>
        <dt>Steps done</dt>
        <dd>
          {done} of {main.length}
        </dd>
      </div>
      <div>
        <dt>{g.moving ? "Running for" : "Duration"}</dt>
        <dd>{g.moving ? (running === null ? "…" : durationText(Math.floor(running / 1000) * 1000)) : durationText(g.duration_ms)}</dd>
      </div>
      <div>
        <dt>Files</dt>
        <dd>{g.files.length}</dd>
      </div>
      {t ? (
        <>
          <div>
            <dt>Provider requests</dt>
            <dd data-testid="ex-requests">
              {t.provider_requests}, {t.real_requests} real
            </dd>
          </div>
          <div>
            <dt>Real cost</dt>
            <dd data-testid="ex-cost">
              {cost(t)}
              {g.costs_visible && t.reserved_microcredits !== null ? <span className="muted"> (up to {usdText(t.reserved_microcredits)} reserved)</span> : null}
            </dd>
          </div>
          {t.by_provider.length ? (
            <div>
              <dt>By provider</dt>
              <dd>{t.by_provider.map((x) => `${x.provider}: ${x.requests} order${x.requests > 1 ? "s" : ""}${g.costs_visible ? `, ${usdText(x.cost_microcredits)}` : ""}`).join("; ")}</dd>
            </div>
          ) : null}
        </>
      ) : null}
    </dl>
  );
}

/** The files of this run in the shared viewer; each one leads to the step that made it. */
function Results({ g, tenant, name, onSelect }: { g: ExecutionGraphOut; tenant: string | null; name: (n: string) => string; onSelect: (n: string) => void }) {
  const [all, setAll] = useState(false);
  const [sel, setSel] = useState<string | null>(null);
  if (!g.files.length) return null;
  const shown = viewingOrder(g.files.filter((f) => (all || f.in_content !== false) && (all || fileKind(f.mime_type) !== "document")));
  const files = shown.length ? shown : viewingOrder(g.files);
  const index = Math.max(0, files.findIndex((f) => f.sha256 === sel));
  const at = { contentId: g.content_id, tenant, brand: g.brand_id };
  const pack = g.content_id && !g.test_run ? contentPackageUrl(g.content_id, tenant, null) : null;
  return (
    <section className="card" aria-labelledby="ex-files-h" data-testid="ex-files">
      <div className="card-head">
        <h2 id="ex-files-h">Files of this run</h2>
        <span className="btn-row">
          {g.files.length > files.length || all ? (
            <button type="button" className="btn btn-sm" aria-pressed={all} onClick={() => setAll(!all)} data-testid="ex-files-all">
              {all ? "Only the finished files" : `Show the working files too (${g.files.length - files.length})`}
            </button>
          ) : null}
          {pack ? (
            <a className="btn btn-sm" href={pack} download data-testid="ex-package">
              Download all (zip)
            </a>
          ) : null}
        </span>
      </div>
      <div className="card-body">
        <MediaDeck items={files.map((f) => stepItem(f, at, g.files))} index={index} onIndex={(i) => setSel(files[i].sha256)} title={`Files of ${g.title}`}>
          <button type="button" className="btn btn-sm" onClick={() => onSelect(files[index].node)} data-testid="ex-file-step">
            Made by: {name(files[index].node)}
          </button>
          <Link className="btn btn-sm" href={libraryHref(files[index].sha256, tenant, g.brand_id)}>
            In the media library
          </Link>
        </MediaDeck>
      </div>
    </section>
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
                <span>
                  {n.label} {n.duration_ms !== null ? <span className="muted small">{durationText(n.duration_ms)}</span> : null}
                </span>
                <StateChip state={n.state} />
              </button>
              {n.reason ? <p className="small muted">{reasonText(n.reason)}</p> : null}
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

/** The production run whose stored choice of presenter and voice counts here. */
const productionRun = (g: ExecutionGraphOut): string | null => (g.kind === "production" ? g.id : (g.production_run_id ?? null));

function Inspector({ mode, tenant, g, view, node, onSelect, desk }: { mode: ApiMode; tenant: string | null; g: ExecutionGraphOut; view: GraphView; node: string; onSelect: (n: string | null) => void; desk: Desk }) {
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
        {d ? <Details d={d} g={g} tenant={tenant} desk={desk} onSelect={onSelect} /> : null}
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

function Details({ d, g, tenant, desk, onSelect }: { d: NodeInspector; g: ExecutionGraphOut; tenant: string | null; desk: Desk; onSelect: (n: string | null) => void }) {
  const ops = !g.client_view;
  const casting = d.id.startsWith("select_avatar") || d.kind === "select_avatar" ? "avatar" : d.id.startsWith("select_voice") || d.kind === "select_voice" ? "voice" : null;
  const run = productionRun(g);
  const together = ranTogether(g.nodes, d.id).map((x) => g.nodes.find((n) => n.id === x)?.label ?? x);
  return (
    <>
      <div>
        <StateChip state={d.state} />
        {d.purpose ? <p style={{ margin: "0.5rem 0 0" }}>{d.purpose}</p> : null}
      </div>
      {d.reason ? (
        <Notice tone={d.state === "failed" ? "bad" : d.state === "held" ? "warn" : "info"}>
          {reasonText(d.reason)}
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
        {together.length ? <Row name="Ran at the same time">{together.slice(0, 6).join(", ")}{together.length > 6 ? ` and ${together.length - 6} more` : ""}</Row> : null}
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
            <Row name="Real cost">{!g.costs_visible ? "shown to the account owner" : d.cost.real_requests || d.requests?.some((r) => r.real) ? usdText(d.cost_microcredits) : "no real provider was used"}</Row>
            <Row name="Provider requests">
              {d.cost.provider_requests} ({d.cost.real_requests} real){d.cost.used_units !== null ? ` · ${d.cost.used_units} units used` : ""}
            </Row>
          </>
        ) : null}
      </dl>
      {d.child ? (
        <Link className="btn btn-sm" href={executionHref(d.child.kind, d.child.id, tenant)} data-testid="ex-child">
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
      <Block title="From step to step">
        <StepIO g={g} node={d.id} tenant={tenant} onSelect={onSelect} />
      </Block>
      {d.media.length ? (
        <Block title="Files this step made">
          <StepFiles files={d.media} all={g.files} at={{ contentId: d.content_id, tenant, brand: g.brand_id }} title={`Files of ${d.label}`} />
        </Block>
      ) : null}
      {d.requests?.length ? (
        <Block title={d.requests.length > 1 ? `Orders to providers (${d.requests.length})` : "Order to a provider"}>
          <ProviderOrders orders={d.requests} money={g.costs_visible} />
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
      {casting && run ? <RunCast desk={desk} run={run} moving={g.moving} only={casting} /> : null}
      {!casting && d.decision && (d.decision.selected_because.length || d.decision.rejected.length) ? (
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
        <Block title={d.kind === "research" || d.sources.some((s) => s.status === "cited") ? "Research retrieved" : "Sources"}>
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
        <Block title="Input and output in the contract">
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

function StepFiles({ files, all, at, title }: { files: readonly StepAsset[]; all: readonly StepAsset[]; at: { contentId: string | null; tenant: string | null; brand: string }; title: string }) {
  const [index, setIndex] = useState(0);
  const list = viewingOrder(files);
  const i = Math.min(index, list.length - 1);
  return (
    <div data-testid="ex-step-files">
      <MediaDeck items={list.map((f) => stepItem(f, at, all))} index={i} onIndex={setIndex} title={title}>
        {at.contentId ? (
          <Link className="btn btn-sm" href={contentHref(at.contentId, at.tenant)}>
            Content item
          </Link>
        ) : null}
        <Link className="btn btn-sm" href={libraryHref(list[i].sha256, at.tenant, at.brand)} data-testid="ex-library">
          Media library
        </Link>
      </MediaDeck>
    </div>
  );
}
