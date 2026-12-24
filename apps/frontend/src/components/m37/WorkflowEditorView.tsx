"use client";

/**
 * /automations/[id]/editor: constrained visual workflow editor (Mission 37; PROPOSED beyond RC4; sandbox, pre-T00).
 * GET /automations/catalog (node palette, accepts, config_schema, mandatory) · GET /automations/{id} (latest version) ·
 * POST /automations/validate (live validation of the draft, per-node issues, configured cost ceiling) ·
 * POST /automations/{id}/versions (save as a new draft version, expected_latest_version).
 *
 * Plain React + SVG, no dependency. Connections are only made when the target's `accepts` lists the source type;
 * mandatory controls cannot be deleted (blocked here and rejected by the backend: MANDATORY_CONTROL_MISSING).
 * The editor never executes anything: execution is validate → independent approval → activate → run on the backend.
 * Mission 38: connections can be removed on the canvas (a labelled control at each connection's midpoint); keyboard:
 * arrows move, Delete removes the focused node (never a mandatory control), C starts a connection from the focused
 * node, Enter on another node completes it, Escape cancels; the settings panel edits the Mission 38 settings
 * (instructions, language, audience, creative profile, provider preferences, budgets, approval requirements,
 * accounts from GET /accounts); every validation issue is listed and links to its node.
 */
import Link from "next/link";
import { useCallback, useEffect, useId, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import type { ApiMode } from "../../lib/mode";
import {
  NODE_H,
  NODE_W,
  addNode,
  cleanConfig,
  configFields,
  connect,
  connectError,
  disconnect,
  edgeMidpoint,
  fieldError,
  groupByCategory,
  isMandatory,
  issuesByNode,
  layout,
  moveNode,
  removeError,
  removeNode,
  setConfig,
  spec,
  type ConfigField,
} from "../../lib/automation-graph";
import { settingsErrors } from "../../lib/automation-settings";
import { automationsApi, microcredits, type AutomationDetail, type Catalog, type Definition, type Estimate, type Issue, type ValidationOut } from "../../lib/multiclient-client";
import { formatUtc, humanize } from "../../lib/format";
import { lengthText } from "../../lib/reported";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { SettingsFields, useBrandAccounts } from "../m38/AutomationSettings";
import { ActionError, ActionStatus, ConnectedOnly, RoleNote, ScopeOnNotFound, useAction, useWorkspaceScope, type Action, type WorkspaceScope } from "./common";

function Header({ a }: { a?: AutomationDetail }) {
  return (
    <PageHeader
      eyebrow="Automation Studio · Workflow editor"
      title={a ? `Edit ${a.name}` : "Workflow editor"}
      subtitle="Compose a workflow from the approved node catalogue. Saving creates a new draft version; it runs only after backend validation, an independent approval and activation. The editor itself executes nothing."
      actions={
        a ? (
          <Link href={`/automations/${encodeURIComponent(a.automation_id)}`} className="btn">
            Back to automation
          </Link>
        ) : undefined
      }
    />
  );
}

export function WorkflowEditorView({ mode, automationId }: { mode: ApiMode; automationId: string }) {
  if (mode === "offline-demo")
    return (
      <>
        <Header />
        <ConnectedOnly what="The workflow editor" />
      </>
    );
  return <Connected key={automationId} mode={mode} automationId={automationId} />;
}

function Connected({ mode, automationId }: { mode: ApiMode; automationId: string }) {
  const scope = useWorkspaceScope(mode);
  const tp = scope.tenantParam;
  const ready = scope.settled;
  const load = useCallback(() => automationsApi.get(tp, automationId), [tp, automationId]);
  const auto = useSandbox<AutomationDetail>(ready ? mode : "offline-demo", load);
  const catalog = useSandbox<Catalog>(mode, automationsApi.catalog);
  // Held here, not in Editor: a save changes latest_version, which remounts Editor and would discard its confirmation.
  const save = useAction();
  return (
    <ResourceGate
      resources={[scope.ctx, auto, catalog]}
      header={
        <>
          <Header />
          <ScopeOnNotFound scope={scope} error={auto.state.error} />
        </>
      }
      loadingLabel="Loading the editor…"
      rows={2}
    >
      {() => {
        const a = auto.state.data as AutomationDetail;
        return (
          <>
            <Header a={a} />
            {a.latest_definition ? (
              <Editor key={`${a.automation_id}-${a.latest_version}`} mode={mode} scope={scope} a={a} catalog={catalog.state.data as Catalog} save={save} onSaved={auto.refresh} />
            ) : (
              <Notice tone="warn">The backend did not report the latest definition of this automation; nothing can be edited.</Notice>
            )}
          </>
        );
      }}
    </ResourceGate>
  );
}

type Validation = { state: "idle" | "checking" | "ok" | "error"; result: ValidationOut | null; error: unknown };

function Editor({ mode, scope, a, catalog, save, onSaved }: { mode: ApiMode; scope: WorkspaceScope; a: AutomationDetail; catalog: Catalog; save: Action; onSaved: () => void }) {
  const tp = scope.tenantParam;
  const [d, setD] = useState<Definition>(() => layout(a.latest_definition as Definition));
  const [selected, setSelected] = useState<string | null>(null);
  const [linkFrom, setLinkFrom] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: "warn" | "bad" | "ok"; text: string } | null>(null);
  const [val, setVal] = useState<Validation>({ state: "idle", result: null, error: null });
  // Mission 40 PB: a removed connection reports what the backend's validation says about exactly that new draft.
  const afterEdit = useRef<{ text: string; of: Definition } | null>(null);
  const [dirty, setDirty] = useState(false);
  const block = roleBlock(scope.roles, ROLE_REQUIREMENTS.automationAuthor);
  const readOnly = a.status === "archived";
  const accounts = useBrandAccounts(mode, tp, a.brand_id);
  const settingsIssues = settingsErrors(d.settings, { spendLimit: scope.client.state.data?.entitlements?.spend_limit_microcredits ?? null });

  const update = (next: Definition) => {
    setD(next);
    setDirty(true);
    if (save.done) save.reset(); // the confirmation describes the saved version, not this edit
  };

  // Live validation: debounced POST /automations/validate on every change (the backend is the authority).
  useEffect(() => {
    let cancelled = false;
    const t = window.setTimeout(() => {
      setVal((v) => ({ ...v, state: "checking" }));
      automationsApi.validateDraft(tp, a.brand_id, d).then(
        (result) => {
          if (cancelled) return;
          setVal({ state: "ok", result, error: null });
          const edit = afterEdit.current;
          if (edit?.of !== d) return; // only the validation of the edited draft answers the edit, never a stale one
          afterEdit.current = null;
          setMessage(
            result.valid
              ? { tone: "ok", text: `${edit.text} The draft is still valid.` }
              : { tone: "warn", text: `${edit.text} The draft now has ${lengthText(result.issues)} validation issue(s): fix them before saving (listed below).` },
          );
        },
        (error: unknown) => {
          if (cancelled) return;
          setVal({ state: "error", result: null, error });
          const edit = afterEdit.current;
          if (edit?.of !== d) return;
          afterEdit.current = null;
          setMessage({ tone: "warn", text: `${edit.text} The backend could not validate the new draft (see the validation error).` });
        },
      );
    }, 450);
    return () => {
      cancelled = true;
      window.clearTimeout(t);
    };
  }, [d, tp, a.brand_id]);

  const byNode = useMemo(() => issuesByNode(val.result?.issues as Issue[] | undefined), [val.result]);

  const tryConnect = (to: string) => {
    if (!linkFrom) return;
    const err = connectError(catalog, d, linkFrom, to);
    if (err) setMessage({ tone: "bad", text: err });
    else {
      update(connect(d, linkFrom, to));
      setMessage({ tone: "ok", text: `Connected ${linkFrom} → ${to}.` });
    }
    setLinkFrom(null);
  };

  const removeEdge = (from: string, to: string) => {
    const next = disconnect(d, from, to);
    update(next);
    const text = `Removed the connection ${from} → ${to}.`;
    setMessage({ tone: "ok", text: `${text} Re-validating the draft…` });
    afterEdit.current = { text, of: next };
  };

  const tryRemove = (id: string) => {
    const err = removeError(catalog, d, id);
    if (err) {
      setMessage({ tone: "bad", text: err });
      return;
    }
    update(removeNode(d, id));
    setSelected(null);
    setMessage({ tone: "ok", text: `Removed ${id}.` });
  };

  const sel = d.nodes.find((n) => n.id === selected) ?? null;
  const est = (val.result?.estimate ?? null) as Estimate | null;

  return (
    <div className="stack">
      <div className="card card-pad row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem" }} data-testid="editor-bar">
        <div className="small">
          Editing from <strong>v{a.latest_version}</strong> · <StatusBadge value={a.status} />
          {dirty ? <span className="badge badge-warn" data-testid="editor-dirty"> unsaved changes</span> : null}
        </div>
        <ValidationBadge v={val} />
        <div className="small" data-testid="editor-ceiling">
          Configured ceiling, not a price: <strong>{microcredits(est?.ceiling_microcredits)}</strong>
          {est ? ` · budget ${microcredits(d.settings.budget_microcredits)} · real execution ${est.real_execution_authorized === true ? "authorized" : est.real_execution_authorized === false ? "not authorized" : "not reported"}` : ""}
        </div>
        <button
          type="button"
          className="btn btn-primary"
          data-testid="editor-save"
          disabled={!!block || readOnly || save.busy || !dirty || settingsIssues.length > 0}
          onClick={() =>
            void save.run(async () => {
              const r = await automationsApi.saveVersion(tp, a.automation_id, { expected_latest_version: a.latest_version, definition: d });
              setDirty(false);
              onSaved();
              return `Saved as draft v${r.latest_version}. Validate and get an independent approval before it can run.`;
            })
          }
        >
          {save.busy ? "Saving…" : "Save as new draft version"}
        </button>
      </div>
      <RoleNote reason={block} testId="editor-role-note" />
      {readOnly ? <Notice tone="warn">This automation is archived and cannot change.</Notice> : null}
      <ActionStatus a={save} testId="editor-save" />
      {message ? (
        <div className={`notice ${message.tone}`} role={message.tone === "bad" ? "alert" : "status"} data-testid="editor-message" data-tone={message.tone}>
          <div>{message.text}</div>
        </div>
      ) : null}
      {linkFrom ? (
        <Notice tone="info">
          Connecting from <code>{linkFrom}</code>: choose the target node&apos;s “Connect here”, or{" "}
          <button type="button" className="btn btn-sm" onClick={() => setLinkFrom(null)} data-testid="editor-link-cancel">
            cancel
          </button>
          .
        </Notice>
      ) : null}
      <div className="editor">
        <Palette catalog={catalog} d={d} disabled={readOnly} onAdd={(type) => {
          const r = addNode(catalog, d, type);
          if ("error" in r) setMessage({ tone: "bad", text: r.error });
          else {
            update(r.d);
            setSelected(r.id);
            setMessage({ tone: "ok", text: `Added ${r.id}. Connect it to the workflow.` });
          }
        }} />
        <Canvas
          catalog={catalog}
          d={d}
          selected={selected}
          linkFrom={linkFrom}
          byNode={byNode}
          readOnly={readOnly}
          onSelect={setSelected}
          onMove={(id, x, y) => update(moveNode(d, id, x, y))}
          onStartLink={(id) => {
            setLinkFrom(id);
            setMessage(null);
          }}
          onLink={tryConnect}
          onCancelLink={() => setLinkFrom(null)}
          onRemoveEdge={removeEdge}
          onRemoveNode={tryRemove}
        />
        <aside className="card card-pad stack" aria-label="Node configuration" data-testid="editor-panel">
          {sel ? (
            <NodePanel
              key={sel.id}
              catalog={catalog}
              d={d}
              nodeId={sel.id}
              issues={byNode.get(sel.id) ?? []}
              readOnly={readOnly}
              onConfig={(cfg) => update(setConfig(d, sel.id, cfg))}
              onRemove={() => tryRemove(sel.id)}
              onDisconnect={removeEdge}
            />
          ) : (
            <div className="stack" data-testid="settings-panel">
              <h2 style={{ margin: 0 }}>Workflow settings</h2>
              <p className="small muted">Select a node on the canvas to configure it.</p>
              <SettingsFields s={d.settings} onChange={(s) => update({ ...d, settings: s })} readOnly={readOnly} accounts={accounts.state.data?.items ?? null} brandId={a.brand_id} testIdPrefix="set" />
              {settingsIssues.length ? (
                <ul className="small muted" data-testid="set-errors">
                  {settingsIssues.map((x) => (
                    <li key={x}>{x}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          )}
          {sel ? (
            <button type="button" className="btn btn-sm btn-ghost" data-testid="editor-show-settings" onClick={() => setSelected(null)}>
              Workflow settings
            </button>
          ) : null}
          <IssueList issues={(val.result?.issues as Issue[] | undefined) ?? null} onSelect={(id) => setSelected(id)} known={new Set(d.nodes.map((n) => n.id))} />
          {est?.lines?.length ? (
            <div data-testid="editor-estimate">
              <strong className="small">Configured ceiling by node (not a price)</strong>
              <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
                {est.lines.map((l) => (
                  <li key={l.node}>
                    <code>{l.node}</code> · {l.provider} · {microcredits(l.ceiling_microcredits)}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </aside>
      </div>
      <VersionHistory a={a} />
    </div>
  );
}

function ValidationBadge({ v }: { v: Validation }) {
  if (v.state === "error") return <ActionError error={v.error} testId="editor-validation-error" />;
  if (v.state === "checking" || v.state === "idle" || !v.result)
    return (
      <span className="small muted" data-testid="editor-validation" data-state="checking" role="status">
        <span className="spinner" aria-hidden="true" /> Validating…
      </span>
    );
  return (
    <span className={`badge ${v.result.valid ? "badge-ok" : "badge-bad"}`} data-testid="editor-validation" data-state={v.result.valid ? "valid" : "invalid"} role="status">
      {v.result.valid ? "Valid draft" : `${v.result.issues.length} issue(s)`}
    </span>
  );
}

function Palette({ catalog, d, disabled, onAdd }: { catalog: Catalog; d: Definition; disabled: boolean; onAdd: (type: string) => void }) {
  const hasTrigger = d.nodes.some((n) => spec(catalog, n.type)?.category === "trigger");
  return (
    <nav className="card card-pad palette" aria-label="Node palette" data-testid="editor-palette">
      {groupByCategory(catalog).map(([cat, nodes]) => (
        <div key={cat} data-testid={`palette-${cat}`}>
          <h3>{humanize(cat)}</h3>
          <div className="stack" style={{ gap: "0.3rem" }}>
            {nodes.map((n) => (
              <button
                key={n.type}
                type="button"
                className="btn btn-sm"
                data-testid={`palette-add-${n.type}`}
                disabled={disabled || (n.category === "trigger" && hasTrigger)}
                title={n.category === "trigger" && hasTrigger ? "Exactly one trigger is allowed." : `Add ${n.label}${n.calls_provider ? " (calls a provider; mock unless authorized)" : ""}`}
                onClick={() => onAdd(n.type)}
              >
                + {n.label}
                {n.mandatory ? <span className="badge badge-hold"> required</span> : null}
              </button>
            ))}
          </div>
        </div>
      ))}
      <p className="small muted">Only approved node types exist. There is no node that runs arbitrary code or fetches an arbitrary URL.</p>
    </nav>
  );
}

function Canvas({
  catalog,
  d,
  selected,
  linkFrom,
  byNode,
  readOnly,
  onSelect,
  onMove,
  onStartLink,
  onLink,
  onCancelLink,
  onRemoveEdge,
  onRemoveNode,
}: {
  catalog: Catalog;
  d: Definition;
  selected: string | null;
  linkFrom: string | null;
  byNode: Map<string | null, Issue[]>;
  readOnly: boolean;
  onSelect: (id: string) => void;
  onMove: (id: string, x: number, y: number) => void;
  onStartLink: (id: string) => void;
  onLink: (to: string) => void;
  onCancelLink: () => void;
  onRemoveEdge: (from: string, to: string) => void;
  onRemoveNode: (id: string) => void;
}) {
  const drag = useRef<{ id: string; dx: number; dy: number; moved: boolean } | null>(null);
  const canvasRef = useRef<HTMLDivElement | null>(null);
  const pos = (id: string) => d.nodes.find((n) => n.id === id)?.position ?? { x: 0, y: 0 };
  const width = Math.max(900, ...d.nodes.map((n) => (n.position?.x ?? 0) + NODE_W + 60));
  const height = Math.max(600, ...d.nodes.map((n) => (n.position?.y ?? 0) + NODE_H + 60));
  const down = (e: ReactPointerEvent<HTMLDivElement>, id: string) => {
    if (readOnly || (e.target as HTMLElement).closest("button")) return;
    const p = pos(id);
    drag.current = { id, dx: e.clientX - p.x, dy: e.clientY - p.y, moved: false };
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  };
  const move = (e: ReactPointerEvent<HTMLDivElement>) => {
    const g = drag.current;
    if (!g) return;
    g.moved = true;
    onMove(g.id, e.clientX - g.dx, e.clientY - g.dy);
  };
  const up = () => {
    drag.current = null;
  };
  return (
    <div
      ref={canvasRef}
      tabIndex={-1}
      className="canvas"
      data-testid="editor-canvas"
      role="application"
      aria-label="Workflow canvas. Tab to a node; arrow keys move it, Delete removes it, C starts a connection and Enter on another node completes it, Escape cancels. Each connection has a remove button: Enter, Space or Delete on it removes the connection."
    >
      <div className="canvas-inner" style={{ width, height }}>
        <svg width={width} height={height} aria-hidden="true" data-testid="editor-edges">
          <defs>
            <marker id="wf-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="currentColor" />
            </marker>
          </defs>
          {d.edges.map((e) => {
            const a = pos(e.from);
            const b = pos(e.to);
            const x1 = a.x + NODE_W;
            const y1 = a.y + NODE_H / 2;
            const x2 = b.x;
            const y2 = b.y + NODE_H / 2;
            const mx = (x1 + x2) / 2;
            return (
              <path
                key={`${e.from}->${e.to}`}
                data-testid="editor-edge"
                data-edge={`${e.from}->${e.to}`}
                d={`M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`}
                fill="none"
                stroke="currentColor"
                strokeOpacity={0.55}
                strokeWidth={1.6}
                markerEnd="url(#wf-arrow)"
                style={{ color: "var(--text-3)" }}
              />
            );
          })}
        </svg>
        {!readOnly
          ? d.edges.map((e) => {
              const m = edgeMidpoint(pos(e.from), pos(e.to));
              return (
                <button
                  key={`del-${e.from}->${e.to}`}
                  type="button"
                  className="wf-edge-del"
                  style={{ left: m.x - 11, top: m.y - 11 }}
                  data-testid="edge-delete"
                  data-edge={`${e.from}->${e.to}`}
                  aria-label={`Remove the connection ${e.from} to ${e.to}`}
                  title={`Remove ${e.from} → ${e.to} (Delete)`}
                  onClick={() => onRemoveEdge(e.from, e.to)}
                  onKeyDown={(ev) => {
                    if (ev.key !== "Delete" && ev.key !== "Backspace") return;
                    ev.preventDefault();
                    onRemoveEdge(e.from, e.to);
                    window.requestAnimationFrame(() => canvasRef.current?.focus()); // keep keyboard focus on the canvas
                  }}
                >
                  ×
                </button>
              );
            })
          : null}
        {d.nodes.map((n) => {
          const s = spec(catalog, n.type);
          const p = n.position ?? { x: 0, y: 0 };
          const issues = byNode.get(n.id) ?? [];
          const mandatory = isMandatory(catalog, n.type);
          return (
            <div
              key={n.id}
              className="wf-node"
              role="button"
              tabIndex={0}
              aria-pressed={selected === n.id}
              aria-label={`${s?.label ?? n.type} node ${n.id}${mandatory ? ", mandatory control" : ""}${issues.length ? `, ${issues.length} issue(s)` : ""}`}
              data-testid="editor-node"
              data-node={n.id}
              data-type={n.type}
              data-issue={issues.length > 0 ? "true" : "false"}
              data-mandatory={mandatory ? "true" : "false"}
              style={{ left: p.x, top: p.y }}
              onPointerDown={(e) => down(e, n.id)}
              onPointerMove={move}
              onPointerUp={up}
              onClick={() => onSelect(n.id)}
              onKeyDown={(e) => {
                const step = e.shiftKey ? 60 : 20;
                const dir: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
                if (e.target !== e.currentTarget) return; // keys inside the node's own buttons keep their meaning
                if (dir[e.key] && !readOnly) {
                  e.preventDefault();
                  onMove(n.id, p.x + dir[e.key][0], p.y + dir[e.key][1]);
                } else if ((e.key === "Delete" || e.key === "Backspace") && !readOnly) {
                  e.preventDefault();
                  onRemoveNode(n.id);
                } else if ((e.key === "c" || e.key === "C") && !readOnly && !linkFrom) {
                  e.preventDefault();
                  onStartLink(n.id);
                } else if (e.key === "Escape" && linkFrom) {
                  e.preventDefault();
                  onCancelLink();
                } else if ((e.key === "Enter" || e.key === " ") && linkFrom && linkFrom !== n.id) {
                  e.preventDefault();
                  onLink(n.id);
                } else if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onSelect(n.id);
                }
              }}
            >
              <div className="wf-type">{humanize(s?.category ?? "unknown")}{mandatory ? " · mandatory" : ""}</div>
              <strong>{s?.label ?? n.type}</strong>
              <div className="wf-type">
                <code>{n.id}</code>
                {issues.length ? <span className="badge badge-bad"> {issues.length}</span> : null}
              </div>
              {!readOnly ? (
                <div className="wf-port">
                  {linkFrom && linkFrom !== n.id ? (
                    <button type="button" className="btn btn-sm btn-primary" data-testid="node-connect-here" onClick={() => onLink(n.id)}>
                      Connect here
                    </button>
                  ) : (
                    <button type="button" className="btn btn-sm" data-testid="node-connect-from" onClick={() => onStartLink(n.id)} disabled={!!linkFrom}>
                      Connect →
                    </button>
                  )}
                </div>
              ) : null}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function NodePanel({
  catalog,
  d,
  nodeId,
  issues,
  readOnly,
  onConfig,
  onRemove,
  onDisconnect,
}: {
  catalog: Catalog;
  d: Definition;
  nodeId: string;
  issues: Issue[];
  readOnly: boolean;
  onConfig: (cfg: Record<string, unknown>) => void;
  onRemove: () => void;
  onDisconnect: (from: string, to: string) => void;
}) {
  const n = d.nodes.find((x) => x.id === nodeId)!;
  const s = spec(catalog, n.type);
  const fields = configFields(s?.config_schema);
  const mandatoryBlock = removeError(catalog, d, n.id);
  const id = useId();
  const setField = (f: ConfigField, v: unknown) => onConfig(cleanConfig(fields, { ...n.config, [f.key]: v }));
  const edgesIn = d.edges.filter((e) => e.to === n.id);
  const edgesOut = d.edges.filter((e) => e.from === n.id);
  return (
    <div className="stack" data-testid="node-panel" data-node={n.id}>
      <h2 style={{ margin: 0 }}>{s?.label ?? n.type}</h2>
      <div className="small muted">
        <code>{n.id}</code> · {humanize(s?.category ?? "")}
        {s?.calls_provider ? ` · ${s.operation ?? "provider"} provider (mock unless authorized)` : ""}
      </div>
      {issues.length ? (
        <ul className="small" data-testid="node-issues" style={{ margin: 0, paddingLeft: "1.1rem" }}>
          {issues.map((i, k) => (
            <li key={k} data-code={i.code}>
              <code>{i.code}</code>: {i.message}
            </li>
          ))}
        </ul>
      ) : null}
      {fields.length === 0 ? <p className="small muted">This node has no configuration.</p> : null}
      {fields.map((f) => {
        const v = n.config[f.key];
        const err = fieldError(f, v);
        const fid = `${id}-${f.key}`;
        return (
          <div className="field" key={f.key}>
            {f.kind === "boolean" ? (
              <label className="check-row">
                <input type="checkbox" checked={v === true} disabled={readOnly} onChange={(e) => setField(f, e.target.checked)} /> {f.label}
              </label>
            ) : (
              <label htmlFor={fid}>{f.label}</label>
            )}
            {f.kind === "enum" ? (
              <select id={fid} className="select" data-testid={`cfg-${f.key}`} value={v === undefined || v === null ? "" : String(v)} disabled={readOnly} onChange={(e) => setField(f, e.target.value || undefined)}>
                <option value="">{f.default !== undefined && f.default !== null ? `Default (${String(f.default)})` : f.nullable ? "None" : "Choose…"}</option>
                {f.options.map((o) => (
                  <option key={o} value={o}>
                    {o}
                  </option>
                ))}
              </select>
            ) : f.kind === "integer" || f.kind === "number" ? (
              <input
                id={fid}
                className="input"
                inputMode={f.kind === "integer" ? "numeric" : "decimal"}
                data-testid={`cfg-${f.key}`}
                disabled={readOnly}
                value={v === undefined || v === null ? "" : String(v)}
                placeholder={f.default !== undefined ? `Default ${String(f.default)}` : undefined}
                aria-invalid={!!err}
                onChange={(e) => setField(f, e.target.value.trim() === "" ? undefined : Number(e.target.value))}
              />
            ) : f.kind === "string-list" ? (
              <input
                id={fid}
                className="input"
                data-testid={`cfg-${f.key}`}
                disabled={readOnly}
                value={Array.isArray(v) ? (v as string[]).join(", ") : ""}
                placeholder="Comma-separated"
                onChange={(e) => setField(f, e.target.value.split(",").map((x) => x.trim()).filter(Boolean))}
              />
            ) : f.kind === "string" ? (
              <input id={fid} className="input" data-testid={`cfg-${f.key}`} disabled={readOnly} maxLength={f.maxLength} value={typeof v === "string" ? v : ""} onChange={(e) => setField(f, e.target.value || undefined)} />
            ) : null}
            {f.min !== undefined || f.max !== undefined ? (
              <span className="field-hint">
                Range {f.min ?? "—"} to {f.max ?? "—"}
                {f.key === "max_microcredits" ? " µcr (a configured ceiling, not a price)" : ""}
              </span>
            ) : null}
            {err ? (
              <span className="field-hint" role="alert" data-testid="cfg-error">
                {err}
              </span>
            ) : null}
          </div>
        );
      })}
      <div className="small">
        <strong>Inputs</strong>
        {edgesIn.length === 0 ? <span className="muted"> none</span> : null}
        <ul style={{ margin: 0, paddingLeft: "1.1rem" }}>
          {edgesIn.map((e) => (
            <li key={e.from}>
              {e.from}{" "}
              {!readOnly ? (
                <button type="button" className="btn btn-sm btn-ghost" data-testid="edge-remove" onClick={() => onDisconnect(e.from, e.to)}>
                  Disconnect
                </button>
              ) : null}
            </li>
          ))}
        </ul>
        <strong>Outputs</strong>
        {edgesOut.length === 0 ? <span className="muted"> none</span> : null}
        <ul style={{ margin: 0, paddingLeft: "1.1rem" }}>
          {edgesOut.map((e) => (
            <li key={e.to}>
              {e.to}{" "}
              {!readOnly ? (
                <button type="button" className="btn btn-sm btn-ghost" data-testid="edge-remove" onClick={() => onDisconnect(e.from, e.to)}>
                  Disconnect
                </button>
              ) : null}
            </li>
          ))}
        </ul>
        <p className="muted">Accepts input from: {(s?.accepts ?? []).map((t) => spec(catalog, t)?.label ?? t).join(", ") || "nothing (trigger)"}</p>
      </div>
      <button type="button" className="btn btn-danger btn-sm" data-testid="node-remove" disabled={readOnly || !!mandatoryBlock} title={mandatoryBlock ?? undefined} onClick={onRemove}>
        Remove node
      </button>
      {mandatoryBlock ? (
        <p className="small muted" data-testid="node-mandatory-note">
          {mandatoryBlock}
        </p>
      ) : null}
    </div>
  );
}

function IssueList({ issues, onSelect, known }: { issues: Issue[] | null; onSelect: (id: string) => void; known: Set<string> }) {
  if (!issues || issues.length === 0) return null;
  return (
    <div data-testid="editor-issues">
      <strong className="small">
        Validation issues ({issues.length})
      </strong>
      <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
        {issues.map((i, k) => (
          <li key={k} data-testid="editor-issue" data-code={i.code} data-node={i.node ?? ""}>
            <code>{i.code ?? "not reported"}</code>
            {typeof i.node === "string" && known.has(i.node) ? (
              <>
                {" "}
                at{" "}
                <button type="button" className="btn btn-sm btn-ghost" data-testid="editor-issue-node" onClick={() => onSelect(i.node as string)}>
                  {i.node}
                </button>
              </>
            ) : i.node ? (
              <>
                {" "}
                at <code>{i.node}</code>
              </>
            ) : (
              " (workflow)"
            )}
            : {i.message ?? "not reported"}
          </li>
        ))}
      </ul>
    </div>
  );
}

function VersionHistory({ a }: { a: AutomationDetail }) {
  const versions = a.versions ?? [];
  return (
    <section className="card" aria-labelledby="vh-h" data-testid="editor-history">
      <div className="card-head">
        <h2 id="vh-h">Version history</h2>
      </div>
      {versions.length === 0 ? (
        <p className="card-body muted">No versions reported.</p>
      ) : (
        <ul className="list card-body">
          {versions.map((v) => (
            <li key={v.version} className="list-row">
              <div>
                <div className="list-title">
                  v{v.version} <StatusBadge value={v.state} />
                </div>
                <div className="list-sub">
                  by {v.created_by ?? "not reported"}
                  {v.created_at ? ` · ${formatUtc(v.created_at)}` : ""}
                  {v.approved_by ? ` · approved by ${v.approved_by}` : ""}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
