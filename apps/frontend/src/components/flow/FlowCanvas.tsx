"use client";

/**
 * Mission 43 (operator-approved, beyond RC4): the one workflow canvas of the product. The Automation Studio edits real
 * definitions with it and the execution pages show stored execution records with it; it never makes up a state.
 *
 * Controlled: the parent owns nodes and edges. Without `position` a node is placed by the automatic layout.
 * Read-only unless `editable`. Zoom, pan, minimap, fit to screen, automatic layout, search and state filter are built in.
 */
import "@xyflow/react/dist/base.css";
import "./flow.css";
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Panel,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Connection,
  type Edge,
  type Node,
  type NodeChangeset,
  type NodeProps,
} from "@xyflow/react";
import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from "react";
import { FLOW_NODE_H, FLOW_NODE_W, FLOW_STATES, fittedLayout, flowState, groupBoxes, matchNodes, type FlowEdgeData, type FlowNodeData } from "../../lib/flow-graph";
import { Icon, type IconName } from "../ui/Icon";

/** Data type of a palette item dragged onto the canvas; set it with `dataTransfer.setData(FLOW_DRAG_TYPE, nodeType)`. */
export const FLOW_DRAG_TYPE = "application/x-bn-node-type";

const KIND_ICON: Record<string, IconName> = {
  trigger: "zap",
  research: "search",
  intelligence: "cpu",
  brain: "cpu",
  agent: "users",
  generation: "studio",
  provider: "plug",
  media: "layers",
  control: "shield",
  approval: "approvals",
  storage: "database",
  delivery: "calendar",
  publishing: "platforms",
  analytics: "analytics",
  learning: "brand",
  error: "alert",
  data: "file",
};

type StepNode = Node<Pick<FlowNodeData, keyof FlowNodeData> & { dimmed: boolean; current: boolean; editable: boolean }, "step">;
type GroupNode = Node<{ label: string }, "frame">;

function Step({ data, selected }: NodeProps<StepNode>) {
  const s = data.state !== undefined ? flowState(data.state) : null;
  const [broken, setBroken] = useState<string | null>(null);
  const picture = data.picture && data.picture !== broken ? data.picture : null;
  return (
    <div
      className={`flow-node kind-${data.kind}${s ? ` tone-${s.tone}` : ""}${selected ? " is-selected" : ""}${data.dimmed ? " is-dimmed" : ""}${data.current ? " is-current" : ""}${data.real ? " is-real" : ""}`}
      data-testid="flow-node"
      data-node={data.id}
      data-state={data.state ?? ""}
    >
      <Handle type="target" position={Position.Left} isConnectable={data.editable} aria-hidden="true" />
      <span className={`flow-node-icon${picture ? " has-picture" : ""}`}>
        {picture ? (
          // eslint-disable-next-line @next/next/no-img-element -- private bytes through the authenticated proxy
          <img src={picture} alt="" loading="lazy" onError={() => setBroken(picture)} />
        ) : (
          <Icon name={KIND_ICON[data.kind] ?? "box"} size={17} />
        )}
      </span>
      <span className="flow-node-text">
        <span className="flow-node-label" title={data.label}>
          {data.label}
        </span>
        {s ? (
          <span className="flow-node-state">
            <span aria-hidden="true">{s.mark}</span> {s.label}
            {data.time ? <span className="flow-node-time"> · {data.time}</span> : null}
          </span>
        ) : null}
        {data.problem ? (
          <span className="flow-node-problem" title={data.problem}>
            {data.problem.split("\n")[0]}
          </span>
        ) : data.sub ? (
          <span className="flow-node-sub" title={data.sub}>
            {data.sub}
          </span>
        ) : null}
      </span>
      {data.issues ? (
        <span className="flow-node-issues" title={data.problem ?? `${data.issues} problem${data.issues > 1 ? "s" : ""}`}>
          {data.issues}
        </span>
      ) : data.locked ? (
        <span className="flow-node-lock" title="Mandatory control: cannot be removed">
          <Icon name="lock" size={12} />
        </span>
      ) : null}
      {data.beside ? (
        <span className="flow-node-beside" title={`Neither waits for the other: ${data.beside.names}`}>
          ∥ side by side
        </span>
      ) : null}
      <Handle type="source" position={Position.Right} isConnectable={data.editable} aria-hidden="true" />
    </div>
  );
}

function Frame({ data }: NodeProps<GroupNode>) {
  return (
    <div className="flow-frame">
      <span>{data.label}</span>
    </div>
  );
}
const NODE_TYPES = { step: Step, frame: Frame };

export interface FlowCanvasProps {
  nodes: readonly FlowNodeData[];
  edges: readonly FlowEdgeData[];
  /** What the canvas shows, for screen readers. */
  label: string;
  selected?: string | null;
  onSelect?: (id: string | null) => void;
  editable?: boolean;
  onMove?: (id: string, position: { x: number; y: number }) => void;
  /** Return true only for a connection the backend's node contracts accept. */
  canConnect?: (source: string, target: string) => boolean;
  onConnect?: (source: string, target: string) => void;
  onDisconnect?: (source: string, target: string) => void;
  /** Called for a selected node on Delete; the parent refuses mandatory controls. */
  onRemove?: (id: string) => void;
  onDropType?: (nodeType: string, position: { x: number; y: number }) => void;
  /** Called with a full set of positions when the person asks for the automatic layout in an editable canvas. */
  onLayout?: (positions: Record<string, { x: number; y: number }>) => void;
  height?: number | string;
  /** Extra controls in the top bar. */
  toolbar?: ReactNode;
  /** A panel over the right side of the canvas (below it on narrow screens), e.g. the details of the selected step. */
  aside?: ReactNode;
  /** The overview map; switch it off for a small fixed graph that always fits, where it would only cover steps. */
  minimap?: boolean;
  /** Shown in the canvas when there are no nodes. */
  empty?: ReactNode;
}

export function FlowCanvas(props: FlowCanvasProps) {
  return (
    <ReactFlowProvider>
      <Canvas {...props} />
    </ReactFlowProvider>
  );
}

function Canvas({ nodes, edges, label, selected = null, onSelect, editable = false, onMove, canConnect, onConnect, onDisconnect, onRemove, onDropType, onLayout, height = 520, toolbar, aside, minimap = true, empty }: FlowCanvasProps) {
  const flow = useReactFlow();
  const [q, setQ] = useState("");
  const [only, setOnly] = useState("");
  const [edgeSel, setEdgeSel] = useState<string | null>(null);
  // While a node is being dragged its position lives here; the parent hears about the final position only.
  const [drag, setDrag] = useState<Record<string, { x: number; y: number }>>({});
  const shape = nodes.map((n) => `${n.id}/${n.group ?? ""}`).join("|") + "#" + edges.map((e) => `${e.source}>${e.target}`).join("|");
  const stage = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 1080, h: 600 });
  useEffect(() => {
    const el = stage.current;
    if (!el) return;
    const o = new ResizeObserver(() => {
      const c = el.querySelector(".react-flow")?.getBoundingClientRect();
      if (!c?.width) return;
      const next = { w: Math.max(280, Math.round(c.width / 60) * 60), h: Math.max(260, Math.round(c.height / 60) * 60) };
      setSize((v) => (v.w === next.w && v.h === next.h ? v : next));
    });
    o.observe(el);
    return () => o.disconnect();
  }, []);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- a new state or label must not move the nodes
  const auto = useMemo(() => fittedLayout(nodes, edges, size.w, size.h), [shape, size]);
  // A stored arrangement that would have to be shrunk until nobody can read it is folded for reading; the editor keeps it.
  const placed = nodes.filter((n) => n.position);
  const span = placed.length ? Math.max(...placed.map((n) => n.position!.x)) - Math.min(...placed.map((n) => n.position!.x)) + FLOW_NODE_W : 0;
  const stored = editable || (placed.length === nodes.length && span * 0.6 <= size.w);
  const at = useMemo(() => Object.fromEntries(nodes.map((n) => [n.id, drag[n.id] ?? (stored ? n.position : undefined) ?? auto[n.id]])), [nodes, drag, auto, stored]);
  const hits = useMemo(() => (q.trim() || only ? new Set(matchNodes(nodes, q, only)) : null), [nodes, q, only]);
  const states = useMemo(() => [...new Set(nodes.map((n) => n.state).filter((s): s is string => !!s))], [nodes]);

  const rfNodes = useMemo<(StepNode | GroupNode)[]>(
    () => [
      ...groupBoxes(nodes, at).map(
        (b): GroupNode => ({ id: b.id, type: "frame", position: { x: b.x, y: b.y }, data: { label: b.label }, width: b.width, height: b.height, draggable: false, selectable: false, focusable: false, zIndex: -1 }),
      ),
      ...nodes.map(
        (n): StepNode => ({
          id: n.id,
          type: "step",
          position: at[n.id],
          data: { ...n, dimmed: !!hits && !hits.has(n.id), current: n.state === "running" || n.state === "retrying", editable },
          width: FLOW_NODE_W,
          height: FLOW_NODE_H,
          selected: selected === n.id,
          draggable: editable,
          connectable: editable,
          ariaLabel: `${n.label}${n.state !== undefined ? `: ${flowState(n.state).label}` : ""}${n.issues ? `, ${n.issues} problem${n.issues > 1 ? "s" : ""}: ${n.problem ?? ""}` : ""}${n.beside ? `, side by side with ${n.beside.names}` : ""}`,
        }),
      ),
    ],
    [nodes, at, hits, selected, editable],
  );
  const rfEdges = useMemo<Edge[]>(
    () =>
      edges.map((e) => {
        const id = `${e.source}>${e.target}`;
        return {
          id,
          source: e.source,
          target: e.target,
          label: e.label,
          selected: edgeSel === id,
          selectable: editable,
          animated: e.state === "active",
          type: (at[e.target]?.x ?? 0) < (at[e.source]?.x ?? 0) + FLOW_NODE_W ? "smoothstep" : "default",
          className: `flow-edge edge-${e.state ?? "plain"}`,
          markerEnd: { type: MarkerType.ArrowClosed, width: 16, height: 16 },
        };
      }),
    [edges, edgeSel, editable, at],
  );

  const focus = useRef<string | undefined>(undefined);
  useEffect(() => {
    focus.current = ["running", "retrying", "failed", "held", "waiting_approval"].map((s) => nodes.find((n) => n.state === s)?.id).find(Boolean) ?? nodes[0]?.id;
  });

  const opened = useRef(shape);
  // Fit when the graph itself changes; a poll that only changes states must not move the person's view.
  useEffect(() => {
    if (shape !== opened.current) opened.current = "";
    const t = window.setTimeout(async () => {
      await flow.fitView({ padding: "4%", maxZoom: 1.1 });
      // too much for one readable screen: start at the step that needs attention; the overview map shows the rest.
      // In the editor only on opening: an added step must not throw the person back to the first one.
      const first = focus.current;
      if ((!editable || shape === opened.current) && flow.getZoom() < 0.45 && first) void flow.fitView({ nodes: [{ id: first }], minZoom: 0.7, maxZoom: 0.7 });
    }, 30);
    return () => window.clearTimeout(t);
  }, [flow, shape, size, stored, editable]);

  // The panel covers the right side: a selected step under it moves into view.
  const open = !!aside;
  useEffect(() => {
    const el = stage.current;
    if (!open || !selected || !el) return;
    const t = window.setTimeout(() => {
      const card = el.querySelector(`[data-node="${CSS.escape(selected)}"]`)?.getBoundingClientRect();
      const panel = el.querySelector(".flow-aside")?.getBoundingClientRect();
      if (!card || !panel || panel.top >= el.getBoundingClientRect().bottom - 4 || card.right < panel.left) return;
      const v = flow.getViewport();
      void flow.setViewport({ ...v, x: v.x - (card.right - panel.left + 24) }, { duration: 200 });
    }, 60);
    return () => window.clearTimeout(t);
  }, [flow, selected, open]);

  const find = useCallback(
    (text: string, state: string) => {
      const ids = text.trim() || state ? matchNodes(nodes, text, state) : [];
      if (ids.length) void flow.fitView({ nodes: ids.map((id) => ({ id })), padding: "15%", maxZoom: 1.2, duration: 200 });
    },
    [flow, nodes],
  );
  const onNodesChange = useCallback(
    (changes: NodeChangeset<StepNode | GroupNode>) => {
      for (const c of changes) {
        if (c.type === "position" && c.position && editable) {
          const p = { x: Math.round(c.position.x), y: Math.round(c.position.y) };
          if (c.dragging) setDrag((d) => ({ ...d, [c.id]: p }));
          else {
            setDrag((d) => Object.fromEntries(Object.entries(d).filter(([k]) => k !== c.id)));
            onMove?.(c.id, p);
          }
        } else if (c.type === "select" && c.selected) {
          setEdgeSel(null);
          onSelect?.(c.id);
        } else if (c.type === "remove" && editable) onRemove?.(c.id);
      }
    },
    [editable, onMove, onRemove, onSelect],
  );
  const drop = (ev: DragEvent) => {
    const type = ev.dataTransfer.getData(FLOW_DRAG_TYPE);
    if (!type || !editable || !onDropType) return;
    ev.preventDefault();
    const p = flow.screenToFlowPosition({ x: ev.clientX, y: ev.clientY });
    onDropType(type, { x: Math.round(p.x - FLOW_NODE_W / 2), y: Math.round(p.y - FLOW_NODE_H / 2) });
  };

  return (
    <div className="flow-wrap" data-testid="flow-canvas" data-editable={editable ? "true" : "false"}>
      <div className="flow-bar">
        <input
          className="input"
          type="search"
          placeholder="Find a step"
          aria-label="Find a step"
          data-testid="flow-search"
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            find(e.target.value, only);
          }}
        />
        {states.length > 1 ? (
          <select
            className="select"
            aria-label="Show one state"
            data-testid="flow-state-filter"
            value={only}
            onChange={(e) => {
              setOnly(e.target.value);
              find(q, e.target.value);
            }}
          >
            <option value="">Every state</option>
            {states.map((s) => (
              <option key={s} value={s}>
                {flowState(s).label}
              </option>
            ))}
          </select>
        ) : null}
        {hits ? (
          <span className="small muted" role="status" data-testid="flow-hits">
            {hits.size} of {nodes.length} steps
          </span>
        ) : null}
        <span className="grow" />
        {editable && onLayout ? (
          <button type="button" className="btn btn-sm" data-testid="flow-layout" onClick={() => {
              onLayout(fittedLayout(nodes, edges, size.w, size.h));
              window.setTimeout(() => void flow.fitView({ padding: "4%", maxZoom: 1.1 }), 60);
            }}>
            Arrange
          </button>
        ) : null}
        {editable && edgeSel && onDisconnect ? (
          <button
            type="button"
            className="btn btn-sm btn-danger"
            data-testid="flow-disconnect"
            onClick={() => {
              const [s, t] = edgeSel.split(">");
              onDisconnect(s, t);
              setEdgeSel(null);
            }}
          >
            Remove connection
          </button>
        ) : null}
        {toolbar}
      </div>
      <div
        ref={stage}
        className={`flow-stage${open ? " has-aside" : ""}`}
        style={{ ["--flow-h" as string]: typeof height === "number" ? `${height}px` : height }}
        onDrop={drop}
        onDragOver={(e) => {
          if (editable && e.dataTransfer.types.includes(FLOW_DRAG_TYPE)) e.preventDefault();
        }}
      >
        <ReactFlow
          nodes={rfNodes}
          edges={rfEdges}
          nodeTypes={NODE_TYPES}
          onNodesChange={onNodesChange}
          onNodeClick={(_, n) => {
            if (n.type === "step") onSelect?.(n.id);
          }}
          onEdgeClick={(_, e) => editable && setEdgeSel(e.id)}
          onEdgesDelete={(es) => es.forEach((e) => onDisconnect?.(e.source, e.target))}
          onPaneClick={() => {
            setEdgeSel(null);
            onSelect?.(null);
          }}
          onConnect={(c: Connection) => c.source && c.target && onConnect?.(c.source, c.target)}
          isValidConnection={(c) => !!c.source && !!c.target && c.source !== c.target && (canConnect?.(c.source, c.target) ?? false)}
          nodesDraggable={editable}
          nodesConnectable={editable}
          elementsSelectable
          deleteKeyCode={editable ? ["Delete"] : null}
          minZoom={0.15}
          maxZoom={2}
          fitView
          aria-label={label}
          proOptions={{ hideAttribution: false }}
        >
          <Background gap={22} size={1} />
          <Controls showInteractive={false} />
          {minimap ? <MiniMap pannable zoomable ariaLabel="Overview map" nodeClassName={(n) => (n.type === "step" ? `mini-${flowState((n.data as { state?: string }).state).tone}` : "mini-frame")} /> : null}
          {nodes.length === 0 && empty ? <Panel position="top-center">{empty}</Panel> : null}
        </ReactFlow>
        {aside ? <div className="flow-aside">{aside}</div> : null}
      </div>
    </div>
  );
}

/** The states in use, with their marks, so that colour is never the only sign. */
export function FlowLegend({ states }: { states: readonly string[] }) {
  const known = (Object.keys(FLOW_STATES) as (keyof typeof FLOW_STATES)[]).filter((s) => states.includes(s));
  return (
    <ul className="flow-legend" aria-label="Step states">
      {known.map((s) => (
        <li key={s} className={`tone-${FLOW_STATES[s].tone}`}>
          <span aria-hidden="true">{FLOW_STATES[s].mark}</span> {FLOW_STATES[s].label}
        </li>
      ))}
    </ul>
  );
}
