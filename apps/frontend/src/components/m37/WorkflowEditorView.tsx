"use client";

/**
 * /automations/[id]/editor: the visual workflow editor of the Automation Studio (Mission 37, 38, 43; PROPOSED beyond
 * RC4; sandbox, pre-T00). GET /automations/catalog (nodes, contracts, what each node really executes) · GET
 * /automations/{id} · POST /automations/validate (live validation of the draft) · POST /automations/test-definition (Mission 44: a
 * mock test of the draft as drawn, saved or not) · POST /automations/{id}/versions (save as
 * a new draft) · GET {id}/compare · POST {id}/versions/{v}/restore · POST {id}/versions/{v}/test-run (mock) · POST {id}/clone.
 *
 * The drawing is the definition: the canvas edits real nodes and connections, the backend validates every change and
 * compiles exactly this graph. A connection is made only when the target's contract accepts the source; mandatory
 * controls cannot be deleted (blocked here and rejected by the backend: MANDATORY_CONTROL_MISSING).
 * Keyboard: Tab to a node; arrows move it, Delete removes it (never a mandatory control), C starts a connection, Enter on
 * another node completes it, Escape cancels; Delete or Backspace on a focused connection removes it. Ctrl+Z undoes, Ctrl+Y
 * or Ctrl+Shift+Z redoes (outside a text field, where the browser's own undo works).
 */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent as ReactPointerEvent } from "react";
import type { ApiMode } from "../../lib/mode";
import { addNode, connect, connectError, disconnect, isMandatory, issuesByNode, layout, moveNode, removeError, removeNode, setConfig, setGroup, spec } from "../../lib/automation-graph";
import { emptyHistory, record, redo, undo, type History } from "../../lib/editor-history";
import { issueText, sideBySide } from "../../lib/editor-issues";
import { accountIneligible, settingsErrors } from "../../lib/automation-settings";
import { FLOW_NODE_W, FLOW_NODE_H, foldedLayout, type FlowEdgeData, type FlowNodeData } from "../../lib/flow-graph";
import { automationHref, automationsApi, intentKey, microcredits, type AutomationDetail, type Catalog, type Definition, type Estimate, type Issue, type ValidationOut } from "../../lib/multiclient-client";
import { humanize } from "../../lib/format";
import { lengthText } from "../../lib/reported";
import { roleBlock, ROLE_REQUIREMENTS } from "../../lib/roles";
import { useSandbox } from "../../lib/use-sandbox";
import { FlowCanvas } from "../flow/FlowCanvas";
import { Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { ResourceGate } from "../ui/resource";
import { SettingsFields, useBrandAccounts } from "../m38/AutomationSettings";
import { VersionHistoryDiff } from "../m38/VersionDiff";
import { NodePanel, Palette } from "../m43/EditorPanels";
import { RunPicker, StepOfRun, runLayer, useRunOnDrawing } from "../m44/RunOnDrawing";
import { TestProgress, type StartedTest } from "../m44/TestProgress";
import { Schedules } from "./AutomationDetailView";
import "../avatar-studio/studio.css";
import { deskOf } from "../avatar-studio/desk";
import { ActionError, ActionStatus, ConnectedOnly, ReasonDialog, RoleNote, ScopeOnNotFound, useAction, useWorkspaceScope, type Action, type WorkspaceScope } from "./common";

function Header({ a, tenant = null }: { a?: AutomationDetail; tenant?: string | null }) {
  return (
    <PageHeader
      eyebrow="Automation Studio · Workflow editor"
      title={a ? `Edit ${a.name}` : "Workflow editor"}
      subtitle="Compose a workflow from the approved node catalogue. Saving creates a new draft version; it runs only after backend validation, an independent approval and activation. The editor itself executes nothing."
      actions={
        a ? (
          <Link href={automationHref(a.automation_id, tenant, a.brand_id)} className="btn">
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
            <Header a={a} tenant={tp} />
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

/** When a node acts, for the line under its name. */
const WHEN_TEXT: Record<string, string> = { create: "when the run starts", run: "during the run", after: "after the run", approved: "after approval", later: "outside the run" };

/** Older definitions were drawn for smaller boxes: when boxes would touch, arrange them once (layout only). */
function spread(d: Definition): Definition {
  const p = d.nodes.map((n) => n.position ?? { x: 0, y: 0 });
  const tight = p.some((a, i) => p.some((b, j) => j > i && Math.abs(a.x - b.x) < FLOW_NODE_W + 30 && Math.abs(a.y - b.y) < FLOW_NODE_H));
  if (!tight) return d;
  const at = foldedLayout(d.nodes.map((n) => ({ id: n.id, label: n.id, kind: "", group: n.group ?? undefined })), d.edges.map((e) => ({ source: e.from, target: e.to })));
  return { ...d, nodes: d.nodes.map((n) => ({ ...n, position: at[n.id] })) };
}

type Validation = { state: "idle" | "checking" | "ok" | "error"; result: ValidationOut | null; error: unknown };

function Editor({ mode, scope, a, catalog, save, onSaved }: { mode: ApiMode; scope: WorkspaceScope; a: AutomationDetail; catalog: Catalog; save: Action; onSaved: () => void }) {
  const tp = scope.tenantParam;
  const [d, setD] = useState<Definition>(() => spread(layout(a.latest_definition as Definition)));
  const [saved, setSaved] = useState<Definition>(d); // the drawing without unsaved changes; undoing back to it is clean
  const [hist, setHist] = useState<History<Definition>>(emptyHistory);
  const [selected, setSelected] = useState<string | null>(null);
  const [linkFrom, setLinkFrom] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: "warn" | "bad" | "ok"; text: string } | null>(null);
  const [val, setVal] = useState<Validation>({ state: "idle", result: null, error: null });
  // Mission 40 PB: a removed connection reports what the backend's validation says about exactly that new draft.
  const afterEdit = useRef<{ text: string; of: Definition } | null>(null);
  const dirty = d !== saved;
  const block = roleBlock(scope.roles, ROLE_REQUIREMENTS.automationAuthor);
  const readOnly = a.status === "archived";
  const accounts = useBrandAccounts(mode, tp, a.brand_id);
  const router = useRouter();
  const extra = useAction();
  const [copying, setCopying] = useState(false);
  const [tested, setTested] = useState<StartedTest | null>(null);
  const shown = useRunOnDrawing(mode, tp, { id: a.automation_id, brand: a.brand_id }, tested?.kind === "automation" ? tested.id : null);
  const testKey = useRef(intentKey("test-version")); // one key per saved version: a second click starts nothing twice
  const draftKey = useRef<{ of: Definition; key: string } | null>(null); // the same for one state of the unsaved draft
  const wrap = useRef<HTMLDivElement | null>(null);
  const refusal = useRef<string | null>(null);
  const others = useCallback(() => automationsApi.list(tp, { brand_id: a.brand_id, limit: 200 }), [tp, a.brand_id]);
  const siblings = useSandbox(mode, others);
  const settingsIssues = settingsErrors(d.settings, { spendLimit: scope.client.state.data?.entitlements?.spend_limit_microcredits ?? null });

  /** `tag` names what changes; quick changes of the same thing are one step for undo. */
  const update = (next: Definition, tag: string | null = null) => {
    setHist((h) => record(h, d, tag, Date.now()));
    setD(next);
    if (save.done) save.reset(); // the confirmation describes the saved version, not this edit
  };
  const travel = (go: typeof undo, word: string) => {
    const r = go(hist, d);
    if (!r || readOnly) return;
    setHist(r.h);
    setD(r.value);
    setMessage({ tone: "ok", text: word });
    if (save.done) save.reset();
  };
  const back = () => travel(undo, "Undone.");
  const forward = () => travel(redo, "Done again.");
  const shortcuts = useRef({ back, forward });
  useEffect(() => {
    shortcuts.current = { back, forward };
  });
  useEffect(() => {
    const on = (e: globalThis.KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.defaultPrevented) return;
      if ((e.target as HTMLElement | null)?.closest?.("input:not([type=checkbox]), textarea, [contenteditable=true], [role=dialog]")) return;
      const k = e.key.toLowerCase();
      if (k !== "z" && k !== "y") return;
      e.preventDefault();
      if (k === "y" || e.shiftKey) shortcuts.current.forward();
      else shortcuts.current.back();
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  const test = () =>
    void extra.run(async () => {
      if (!dirty) {
        const r = await automationsApi.testVersion(tp, a.automation_id, a.latest_version, testKey.current);
        setTested({ kind: "automation", id: r.run_id, automationId: a.automation_id, what: `Test of v${a.latest_version}` });
        return `The test of v${a.latest_version} started. Its progress is below.`;
      }
      if (draftKey.current?.of !== d) draftKey.current = { of: d, key: intentKey("test-definition") };
      const r = await automationsApi.testDefinition(tp, { brand_id: a.brand_id, definition: d as unknown as Record<string, unknown>, automation_id: a.automation_id }, draftKey.current.key);
      setTested({ kind: "production", id: r.run_id, automationId: a.automation_id, what: "Test of this draft" });
      return "The test of this draft started. The draft is not saved by it.";
    });

  // Live validation: debounced POST /automations/validate on every change (the backend is the authority).
  useEffect(() => {
    let cancelled = false;
    const t = window.setTimeout(() => {
      setVal((v) => ({ ...v, state: "checking" }));
      automationsApi.validateDraft(tp, a.brand_id, d, a.automation_id).then(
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
  }, [d, tp, a.brand_id, a.automation_id]);

  const byNode = useMemo(() => issuesByNode(val.result?.issues as Issue[] | undefined), [val.result]);

  const link = (from: string, to: string) => {
    const err = connectError(catalog, d, from, to);
    if (err) setMessage({ tone: "bad", text: err });
    else {
      update(connect(d, from, to));
      setMessage({ tone: "ok", text: `Connected ${from} → ${to}.` });
    }
    setLinkFrom(null);
  };

  const add = (type: string, at?: { x: number; y: number }) => {
    const r = addNode(catalog, d, type, at);
    if ("error" in r) setMessage({ tone: "bad", text: r.error });
    else {
      update(r.d);
      setSelected(r.id);
      setMessage({ tone: "ok", text: `Added ${r.id}. Connect it to the workflow.` });
    }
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
  const flowNodes = useMemo<FlowNodeData[]>(() => {
    const beside = sideBySide(catalog, d);
    const name = (id: string) => spec(catalog, d.nodes.find((x) => x.id === id)?.type ?? "")?.label ?? id;
    return d.nodes.map((n) => {
        const s = spec(catalog, n.type);
        const rules = n.type === "conditional_branch" && Array.isArray(n.config.rules) ? n.config.rules.length : null;
        const others = beside.get(n.id) ?? [];
        return {
          id: n.id,
          label: s?.label ?? n.type,
          kind: n.type === "error_handling" ? "error" : n.type === "brand_memory_storage" ? "storage" : n.type === "human_approval" ? "approval" : (s?.category ?? "unknown"),
          sub: rules !== null ? `${rules} rule${rules === 1 ? "" : "s"}: the first that fits decides` : typeof n.config.provider === "string" && n.config.provider !== "mock" ? `${n.config.provider} (held, runs on mock)` : humanize(s?.when ? WHEN_TEXT[s.when] ?? s.when : (s?.category ?? "")),
          tags: [n.type],
          issues: byNode.get(n.id)?.length,
          problem: byNode.get(n.id)?.map((i) => issueText(catalog, i)).join("\n"),
          beside: others.length ? { count: others.length, names: others.map(name).join(", ") } : undefined,
          locked: isMandatory(catalog, n.type),
          group: n.group ?? undefined,
          position: n.position ?? undefined,
        };
    });
  }, [d, catalog, byNode]);
  const flowEdges = useMemo<FlowEdgeData[]>(() => d.edges.map((e) => ({ source: e.from, target: e.to })), [d.edges]);
  const drawn = shown.g ? flowNodes.map((n) => ({ ...n, ...runLayer(shown, n.id) })) : flowNodes;
  const wires = shown.g ? flowEdges.map((e) => ({ ...e, state: shown.g?.edges.find((x) => x.source === e.source && x.target === e.target)?.state })) : flowEdges;

  // The canvas' own keys work on a selected element; these work on the focused one and say why something is refused.
  const keys = (e: KeyboardEvent<HTMLDivElement>) => {
    const t = e.target as HTMLElement;
    const done = () => {
      e.preventDefault();
      e.stopPropagation();
    };
    if (e.key === "Escape" && linkFrom) {
      done();
      return setLinkFrom(null);
    }
    const edge = t.classList.contains("react-flow__edge") ? t.getAttribute("data-id") : null;
    if (edge && (e.key === "Delete" || e.key === "Backspace") && !readOnly) {
      done();
      const [from, to] = edge.split(">");
      removeEdge(from, to);
      window.requestAnimationFrame(() => wrap.current?.focus()); // keep keyboard focus on the canvas
      return;
    }
    const id = t.classList.contains("react-flow__node") ? t.getAttribute("data-id") : null;
    const n = d.nodes.find((x) => x.id === id);
    if (!n) return;
    const step = e.shiftKey ? 60 : 20;
    const by: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if ((e.key === "Enter" || e.key === " ") && linkFrom && linkFrom !== n.id) {
      done();
      link(linkFrom, n.id);
    } else if (e.key === "Enter" || e.key === " ") {
      done();
      setSelected(n.id);
    } else if (readOnly) {
      return;
    } else if (by[e.key]) {
      done();
      update(moveNode(d, n.id, (n.position?.x ?? 0) + by[e.key][0], (n.position?.y ?? 0) + by[e.key][1]), `move:${n.id}`);
    } else if (e.key === "Delete" || e.key === "Backspace") {
      done();
      tryRemove(n.id);
    } else if (e.key.toLowerCase() === "c" && !e.ctrlKey && !e.metaKey && !linkFrom) {
      done();
      setMessage(null);
      setLinkFrom(n.id);
    }
  };
  // Dragging a connection onto a node that does not accept it: say why instead of silently dropping it.
  const dropped = (e: ReactPointerEvent) => {
    const over = document.elementFromPoint(e.clientX, e.clientY)?.closest(".react-flow__node");
    if (refusal.current && over) setMessage({ tone: "bad", text: refusal.current });
    refusal.current = null;
  };

  return (
    <div className="stack">
      <div className="card card-pad row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem" }} data-testid="editor-bar">
        <div className="small">
          Editing from <strong>v{a.latest_version}</strong> · <StatusBadge value={a.status} />
          {dirty ? <span className="badge badge-warn" data-testid="editor-dirty"> unsaved changes</span> : null}
        </div>
        <ValidationBadge v={val} />
        <div className="small" data-testid="editor-ceiling">
          Limit per run, not a price: <strong>{microcredits(est?.ceiling_microcredits)}</strong>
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
              setSaved(d);
              onSaved();
              return `Saved as draft v${r.latest_version}. Validate and get an independent approval before it can run.`;
            })
          }
        >
          {save.busy ? "Saving…" : "Save as new draft version"}
        </button>
        <button
          type="button"
          className="btn"
          data-testid="editor-test"
          disabled={!!block || readOnly || extra.busy || (dirty && (val.state !== "ok" || !val.result?.valid || settingsIssues.length > 0))}
          title={dirty ? (val.result?.valid === false ? "Fix the problems shown on the steps first." : "Runs this draft once as drawn, with simulated providers. It is not saved.") : "Runs this version once with simulated providers. Nothing is published or approved."}
          onClick={test}
        >
          {extra.busy ? "Starting…" : dirty ? "Test this draft" : `Test v${a.latest_version}`}
        </button>
        <button type="button" className="btn" data-testid="editor-duplicate" disabled={!!block || extra.busy} onClick={() => setCopying(true)}>
          Duplicate
        </button>
      </div>
      <RoleNote reason={block} testId="editor-role-note" />
      {readOnly ? <Notice tone="warn">This automation is archived and cannot change.</Notice> : null}
      <ActionStatus a={save} testId="editor-save" />
      <ActionStatus a={extra} testId="editor-extra" />
      {tested ? <TestProgress key={tested.id} mode={mode} test={tested} tenant={tp} /> : null}
      {copying ? (
        <ReasonDialog
          title={`Duplicate ${a.name}`}
          reasonLabel="Name of the copy"
          confirmLabel="Duplicate"
          minLength={1}
          busy={extra.busy}
          testId="editor-duplicate-dialog"
          onCancel={() => setCopying(false)}
          onConfirm={(name) =>
            void extra.run(async () => {
              const r = await automationsApi.clone(tp, a.automation_id, name);
              setCopying(false);
              router.push(automationHref(r.automation_id, tp, a.brand_id, "/editor"));
              return `Duplicated as ${r.name}.`;
            })
          }
        >
          <p>The copy is made from v{a.latest_version} as saved. It starts as a draft and needs its own validation and approval.</p>
        </ReasonDialog>
      ) : null}
      {message ? (
        <div className={`notice ${message.tone}`} role={message.tone === "bad" ? "alert" : "status"} data-testid="editor-message" data-tone={message.tone}>
          <div>{message.text}</div>
        </div>
      ) : null}
      {linkFrom ? (
        <Notice tone="info">
          Connecting from <code>{linkFrom}</code>: choose the target node (click it, or focus it and press Enter), or{" "}
          <button type="button" className="btn btn-sm" onClick={() => setLinkFrom(null)} data-testid="editor-link-cancel">
            cancel
          </button>
          .
        </Notice>
      ) : null}
      <RunPicker r={shown} />
      <div className={`editor-wide${sel ? " has-node" : ""}`}>
        <Palette catalog={catalog} d={d} disabled={readOnly} onAdd={add} />
        <div
          ref={wrap}
          tabIndex={-1}
          role="group"
          aria-label="Workflow canvas. Tab to a node; arrow keys move it, Delete removes it, C starts a connection and Enter on another node completes it, Escape cancels. Tab to a connection; Delete or Backspace removes it."
          data-testid="editor-canvas"
          onKeyDownCapture={keys}
          onPointerUpCapture={dropped}
        >
          <FlowCanvas
            label={`Workflow of ${a.name}`}
            nodes={drawn}
            edges={wires}
            editable={!readOnly}
            selected={selected}
            onSelect={(id) => (id && linkFrom && id !== linkFrom ? link(linkFrom, id) : setSelected(id))}
            onMove={(id, p) => update(moveNode(d, id, p.x, p.y))}
            canConnect={(from, to) => {
              refusal.current = connectError(catalog, d, from, to);
              return refusal.current === null;
            }}
            onConnect={link}
            onDisconnect={removeEdge}
            onRemove={tryRemove}
            onDropType={add}
            onLayout={(at) => update({ ...d, nodes: d.nodes.map((n) => ({ ...n, position: at[n.id] ?? n.position })) })}
            height={640}
            toolbar={
              readOnly ? null : (
                <>
                  <button type="button" className="btn btn-sm" data-testid="editor-undo" disabled={!hist.past.length} title="Undo (Ctrl+Z)" onClick={back}>
                    Undo
                  </button>
                  <button type="button" className="btn btn-sm" data-testid="editor-redo" disabled={!hist.future.length} title="Redo (Ctrl+Y)" onClick={forward}>
                    Redo
                  </button>
                </>
              )
            }
          />
        </div>
        <aside className="card card-pad stack" aria-label="Node configuration" data-testid="editor-panel">
          {sel ? (
            <NodePanel
              key={sel.id}
              catalog={catalog}
              d={d}
              nodeId={sel.id}
              issues={byNode.get(sel.id) ?? []}
              readOnly={readOnly}
              onConfig={(cfg) => update(setConfig(d, sel.id, cfg), `config:${sel.id}`)}
              onGroup={(g) => update(setGroup(d, sel.id, g), `group:${sel.id}`)}
              onRemove={() => tryRemove(sel.id)}
              onConnect={link}
              onDisconnect={removeEdge}
              record={<StepOfRun key={`${shown.shown}/${sel.id}`} r={shown} node={sel.id} onSelect={setSelected} />}
              studio={{ desk: { ...deskOf(mode, scope), at: { tenant: scope.tenantParam, brand: a.brand_id } }, automation: a.automation_id, language: typeof d.settings.language === "string" ? d.settings.language : null }}
              automations={(siblings.state.data?.items ?? null)?.filter((x) => x.automation_id !== a.automation_id && x.status !== "archived") ?? null}
            />
          ) : (
            <div className="stack" data-testid="settings-panel">
              <h2 style={{ margin: 0 }}>Workflow settings</h2>
              <p className="small muted">
                Client <strong>{a.tenant_id}</strong> · brand <strong>{a.brand_id}</strong>. Select a node to configure it.
              </p>
              <div className="settings-flow">
              <SettingsFields s={d.settings} onChange={(s) => update({ ...d, settings: s }, "settings")} readOnly={readOnly} accounts={accounts.state.data?.items ?? null} brandId={a.brand_id} testIdPrefix="set" />
              </div>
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
          <IssueList catalog={catalog} issues={(val.result?.issues as Issue[] | undefined) ?? null} onSelect={(id) => setSelected(id)} known={new Set(d.nodes.map((n) => n.id))} />
          {est?.lines?.length ? (
            <div data-testid="editor-estimate">
              <strong className="small">Limit per step (not a price)</strong>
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
      <details className="card card-pad small" data-testid="editor-keys">
        <summary>Work with the keyboard</summary>
        <ul className="plain">
          <li>Tab goes from step to step. Enter opens the settings of a step.</li>
          <li>Arrow keys move a step, with Shift in larger strides. Delete removes it, unless it is a required control.</li>
          <li>C starts a connection. Go to the other step and press Enter. Escape stops.</li>
          <li>Tab also reaches connections. Delete removes one.</li>
          <li>Ctrl+Z undoes, Ctrl+Y does it again. “Arrange” places every step for you.</li>
        </ul>
      </details>
      <Schedules mode={mode} scope={scope} a={a} accounts={(accounts.state.data?.items ?? []).filter((x) => !accountIneligible(x, a.brand_id, d.settings.content_format))} onChanged={onSaved} />
      <VersionHistoryDiff tp={tp} a={a} blocked={block} onRestored={onSaved} dirty={dirty} />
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

function IssueList({ catalog, issues, onSelect, known }: { catalog: Catalog; issues: Issue[] | null; onSelect: (id: string) => void; known: Set<string> }) {
  if (!issues || issues.length === 0) return null;
  return (
    <div data-testid="editor-issues">
      <strong className="small">
        To fix before saving ({issues.length})
      </strong>
      <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
        {issues.map((i, k) => (
          <li key={k} data-testid="editor-issue" data-code={i.code} data-node={i.node ?? ""}>
            {issueText(catalog, i)}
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
            {" "}
            <code className="muted" title={i.message ?? undefined}>
              {i.code ?? "not reported"}
            </code>
          </li>
        ))}
      </ul>
    </div>
  );
}

