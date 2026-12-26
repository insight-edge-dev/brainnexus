"use client";

/**
 * Mission 43 (PROPOSED beyond RC4; sandbox, pre-T00): the palette and the settings panel of the workflow editor. Every
 * text about what a node does comes from the backend's catalogue (``executes``, ``execution``, ``when``).
 */
import { useId, useState, type ReactNode } from "react";
import { fieldIssue, issueText, sideBySide } from "../../lib/editor-issues";
import type { Desk } from "../avatar-studio/parts";
import { hasStepSettings, StepSettings } from "../avatar-studio/StepSettings";
import { cleanConfig, configFields, connectError, fieldError, groupByCategory, removeError, spec, type ConfigField } from "../../lib/automation-graph";
import { CONTENT_FORMATS, type AutomationRow, type Catalog, type Definition, type Issue } from "../../lib/multiclient-client";
import { humanize } from "../../lib/format";
import { creditsOf } from "../../lib/credits";
import { STEP_DATA } from "../../lib/step-data";
import Link from "next/link";
import { FLOW_DRAG_TYPE } from "../flow/FlowCanvas";
import { CreditsInput } from "../m44/CreditsInput";
import "./editor.css";

/** Where the files or the goal of a step without settings of its own are found. */
const STEP_LINKS: Record<string, { text: string; label: string; href: string }> = {
  compose_video: { text: "No size chosen: the size of the platform format is used. Presenter layout and quality goal come from", label: "the studio preferences", href: "/avatar-studio/preferences" },
  quality_review: { text: "A piece below this score is improved or held, never passed on. The quality goal itself is in", label: "the studio preferences", href: "/avatar-studio/preferences" },
  store_media: { text: "Every file goes to the brand's own library:", label: "Media library", href: "/media/library" },
  preview_output: { text: "Watch, listen and download in the run itself, and in the", label: "Content Command Center", href: "/content" },
};

export function Palette({ catalog, d, disabled, onAdd }: { catalog: Catalog; d: Definition; disabled: boolean; onAdd: (type: string) => void }) {
  const id = useId();
  const [q, setQ] = useState("");
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const hasTrigger = d.nodes.some((n) => spec(catalog, n.type)?.category === "trigger");
  const why = (n: Catalog["nodes"][number]): string | null => {
    if (n.category === "trigger" && hasTrigger) return "Exactly one trigger is allowed.";
    if (n.max_count && d.nodes.filter((x) => x.type === n.type).length >= n.max_count) return `At most ${n.max_count} of this node.`;
    return null;
  };
  const groups = groupByCategory(catalog)
    .map(([cat, nodes]) => [cat, nodes.filter((n) => words.every((w) => `${n.label} ${n.type} ${cat} ${n.executes ?? ""}`.toLowerCase().includes(w)))] as const)
    .filter(([, nodes]) => nodes.length > 0);
  return (
    <nav className="card card-pad palette" aria-label="Node palette" data-testid="editor-palette">
      <div className="field">
        <label htmlFor={id}>Add a node</label>
        <input id={id} className="input" type="search" placeholder="Search nodes" value={q} onChange={(e) => setQ(e.target.value)} data-testid="palette-search" />
      </div>
      {groups.map(([cat, nodes]) => (
        <div key={cat} data-testid={`palette-${cat}`}>
          <h3>{humanize(cat)}</h3>
          <div className="stack" style={{ gap: "0.3rem" }}>
            {nodes.map((n) => {
              const no = why(n);
              return (
                <div
                  key={n.type}
                  className="palette-item"
                  data-testid={`palette-drag-${n.type}`}
                  draggable={!disabled && !no}
                  onDragStart={(e) => {
                    e.dataTransfer.setData(FLOW_DRAG_TYPE, n.type);
                    e.dataTransfer.effectAllowed = "copy";
                  }}
                >
                  <span className="palette-grip" aria-hidden="true">
                    ⠿
                  </span>
                  <button type="button" className="btn btn-sm" data-testid={`palette-add-${n.type}`} disabled={disabled || !!no} title={no ?? n.executes ?? `Add ${n.label}`} onClick={() => onAdd(n.type)}>
                    + {n.label}
                    {n.mandatory ? <span className="badge badge-hold"> required</span> : null}
                  </button>
                </div>
              );
            })}
          </div>
        </div>
      ))}
      {groups.length === 0 ? <p className="small muted">No node matches.</p> : null}
      <p className="small muted">Click a node, or drag it onto the canvas. Only approved node types exist; none runs code or opens an address.</p>
    </nav>
  );
}

// ---- conditional branch ---------------------------------------------------------------------------------------------
/** workflows/automation/routing.py RoutingRule (the backend validates; empty conditions are left out). */
export interface Rule {
  name: string;
  when: { trigger?: string; event?: string; weekdays?: number[]; timezone?: string; every_nth_run?: number; requested_format?: string };
  then: { content_format?: string; topic_source?: string; hold?: boolean };
}
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const asRules = (v: unknown): Rule[] => (Array.isArray(v) ? (v as Partial<Rule>[]).map((r) => ({ name: r.name ?? "", when: r.when ?? {}, then: r.then ?? {} })) : []);

function RulesEditor({ rules, readOnly, onChange }: { rules: Rule[]; readOnly: boolean; onChange: (r: Rule[]) => void }) {
  const id = useId();
  const put = (i: number, r: Rule) => onChange(rules.map((x, k) => (k === i ? r : x)));
  const without = <T extends object>(o: T, k: keyof T, v: T[keyof T] | undefined): T => {
    const c = { ...o };
    if (v === undefined || v === "" || (Array.isArray(v) && v.length === 0)) delete c[k];
    else c[k] = v;
    return c;
  };
  const pick = (label: string, value: string, options: [string, string][], set: (v: string) => void, key: string, testId: string) => (
    <div className="field">
      <label htmlFor={`${id}-${key}`}>{label}</label>
      <select id={`${id}-${key}`} className="select" disabled={readOnly} value={value} onChange={(e) => set(e.target.value)} data-testid={testId}>
        <option value="">Any</option>
        {options.map(([v, t]) => (
          <option key={v} value={v}>
            {t}
          </option>
        ))}
      </select>
    </div>
  );
  const formats = CONTENT_FORMATS.filter((f) => f !== "article").map((f): [string, string] => [f, humanize(f)]);
  return (
    <div className="stack" data-testid="rules-editor">
      <p className="small muted">The first rule whose conditions all hold decides. No match: the workflow settings apply.</p>
      {rules.map((r, i) => (
        <fieldset key={i} className="card card-pad stack" data-testid="rule">
          <legend className="small">Rule {i + 1}</legend>
          <div className="field">
            <label htmlFor={`${id}-${i}-n`}>Name</label>
            <input id={`${id}-${i}-n`} className="input" maxLength={80} disabled={readOnly} value={r.name} onChange={(e) => put(i, { ...r, name: e.target.value })} data-testid="rule-name" />
          </div>
          {pick("If started by", r.when.trigger ?? "", [["schedule", "A schedule"], ["manual", "A person"], ["event", "An event"], ["test", "A test"]], (v) => put(i, { ...r, when: without(r.when, "trigger", v) }), `${i}-t`, "rule-trigger")}
          {pick("If the event is", r.when.event ?? "", [["research_opportunity", "New research"], ["content_request", "A content request"]], (v) => put(i, { ...r, when: without(r.when, "event", v) }), `${i}-e`, "rule-event")}
          {pick("If the requested format is", r.when.requested_format ?? "", formats, (v) => put(i, { ...r, when: without(r.when, "requested_format", v) }), `${i}-rf`, "rule-requested")}
          <div className="field">
            <label htmlFor={`${id}-${i}-nth`}>On every n-th run (2 to 100)</label>
            <input id={`${id}-${i}-nth`} className="input" inputMode="numeric" disabled={readOnly} value={r.when.every_nth_run ?? ""} onChange={(e) => put(i, { ...r, when: without(r.when, "every_nth_run", Number(e.target.value.replace(/\D/g, "")) || undefined) })} />
          </div>
          <div className="field" role="group" aria-label="Weekdays">
            <span className="field-label">On these weekdays</span>
            <div className="row" style={{ gap: "0.4rem", flexWrap: "wrap" }}>
              {DAYS.map((t, k) => (
                <label key={t} className="check-row small">
                  <input
                    type="checkbox"
                    disabled={readOnly}
                    checked={(r.when.weekdays ?? []).includes(k)}
                    onChange={(e) => put(i, { ...r, when: without(r.when, "weekdays", e.target.checked ? [...(r.when.weekdays ?? []), k].sort() : (r.when.weekdays ?? []).filter((x) => x !== k)) })}
                  />{" "}
                  {t}
                </label>
              ))}
            </div>
          </div>
          {r.when.weekdays?.length ? (
            <div className="field">
              <label htmlFor={`${id}-${i}-tz`}>Timezone of the weekdays</label>
              <input id={`${id}-${i}-tz`} className="input" maxLength={64} placeholder="UTC" disabled={readOnly} value={r.when.timezone ?? ""} onChange={(e) => put(i, { ...r, when: without(r.when, "timezone", e.target.value.trim()) })} />
            </div>
          ) : null}
          {pick("Then use the format", r.then.content_format ?? "", formats, (v) => put(i, { ...r, then: without(r.then, "content_format", v) }), `${i}-cf`, "rule-format")}
          {pick("Then take the topic from", r.then.topic_source ?? "", [["knowledge", "Stored knowledge"], ["requested", "The settings or the request"]], (v) => put(i, { ...r, then: without(r.then, "topic_source", v) }), `${i}-ts`, "rule-topic")}
          <label className="check-row small">
            <input type="checkbox" disabled={readOnly} checked={r.then.hold === true} onChange={(e) => put(i, { ...r, then: without(r.then, "hold", e.target.checked || undefined) })} data-testid="rule-hold" /> Hold the run for a person
          </label>
          {!readOnly ? (
            <button type="button" className="btn btn-sm btn-ghost" onClick={() => onChange(rules.filter((_, k) => k !== i))}>
              Remove rule {i + 1}
            </button>
          ) : null}
        </fieldset>
      ))}
      {!readOnly && rules.length < 10 ? (
        <button type="button" className="btn btn-sm" onClick={() => onChange([...rules, { name: `rule ${rules.length + 1}`, when: {}, then: {} }])} data-testid="rule-add">
          Add a rule
        </button>
      ) : null}
    </div>
  );
}

export function NodePanel({
  catalog,
  d,
  nodeId,
  issues,
  readOnly,
  onConfig,
  onGroup,
  onRemove,
  onConnect,
  onDisconnect,
  automations,
  studio,
  record,
}: {
  catalog: Catalog;
  d: Definition;
  nodeId: string;
  issues: Issue[];
  readOnly: boolean;
  onConfig: (cfg: Record<string, unknown>) => void;
  onGroup: (group: string | null) => void;
  onRemove: () => void;
  onConnect: (from: string, to: string) => void;
  onDisconnect: (from: string, to: string) => void;
  /** Other automations of the brand, for the sub-workflow node; null = not loaded. */
  automations: AutomationRow[] | null;
  /** Mission 44: the steps that choose a person or an engine have their own panel (Avatar & Voice Studio). */
  studio?: { desk: Desk; automation: string; language: string | null };
  /** What this step did in the run that is shown on the drawing. */
  record?: ReactNode;
}) {
  const n = d.nodes.find((x) => x.id === nodeId)!;
  const s = spec(catalog, n.type);
  const own = n.type === "conditional_branch" ? "rules" : n.type === "sub_workflow" ? "automation_id" : null; // fields with their own editor
  const all = configFields(s?.config_schema);
  const step = studio && hasStepSettings(n.type) ? studio : null;
  const fields = step ? [] : all.filter((f) => f.key !== own);
  const [target, setTarget] = useState("");
  const targets = d.nodes.filter((x) => connectError(catalog, d, n.id, x.id) === null);
  const mandatoryBlock = removeError(catalog, d, n.id);
  const id = useId();
  const setField = (f: ConfigField, v: unknown) => onConfig(cleanConfig(all, { ...n.config, [f.key]: v }));
  const beside = sideBySide(catalog, d).get(n.id) ?? [];
  const edgesIn = d.edges.filter((e) => e.to === n.id);
  const edgesOut = d.edges.filter((e) => e.from === n.id);
  return (
    <div className="stack" data-testid="node-panel" data-node={n.id}>
      <h2 style={{ margin: 0 }}>{s?.label ?? n.type}</h2>
      <div className="small muted">
        <code>{n.id}</code> · {humanize(s?.category ?? "")}
        {s?.calls_provider ? ` · ${s.operation ?? "provider"} service (simulated until it is switched on)` : ""}
      </div>
      {s?.executes ? (
        <p className="small" data-testid="node-executes" data-when={s.when ?? ""}>
          {s.executes} <span className="muted">Runs as: {s.execution}.</span>
        </p>
      ) : null}
      {record}
      {issues.length ? (
        <ul className="small" data-testid="node-issues" style={{ margin: 0, paddingLeft: "1.1rem" }}>
          {issues.map((i, k) => (
            <li key={k} data-code={i.code} title={`${i.code ?? ""}: ${i.message ?? ""}`}>
              {issueText(catalog, i)}
            </li>
          ))}
        </ul>
      ) : null}
      {beside.length ? (
        <p className="small" data-testid="node-beside">
          Side by side with {beside.map((x) => spec(catalog, d.nodes.find((y) => y.id === x)?.type ?? "")?.label ?? x).join(", ")}: neither waits for the other. The live view of a run shows what really worked at the same time.
        </p>
      ) : null}
      {all.length === 0 ? <p className="small muted">This step has nothing to set.</p> : null}
      {STEP_LINKS[n.type] ? (
        <p className="small" data-testid="node-link">
          {STEP_LINKS[n.type].text} <Link href={STEP_LINKS[n.type].href}>{STEP_LINKS[n.type].label}</Link>
        </p>
      ) : null}
      {n.type === "conditional_branch" ? <RulesEditor rules={asRules(n.config.rules)} readOnly={readOnly} onChange={(rules) => onConfig({ rules })} /> : null}
      {n.type === "sub_workflow" ? (
        <div className="field">
          <label htmlFor={`${id}-sub`}>Automation to start</label>
          <select id={`${id}-sub`} className="select" data-testid="cfg-automation_id" disabled={readOnly || !automations} value={typeof n.config.automation_id === "string" ? n.config.automation_id : ""} onChange={(e) => onConfig({ ...n.config, automation_id: e.target.value || undefined })}>
            <option value="">{automations ? "Choose…" : "Loading…"}</option>
            {(automations ?? []).map((x) => (
              <option key={x.automation_id} value={x.automation_id}>
                {x.name} ({humanize(x.status)})
              </option>
            ))}
          </select>
        </div>
      ) : null}
      {step ? <StepSettings desk={step.desk} automation={step.automation} language={step.language} type={n.type} config={n.config} readOnly={readOnly} onConfig={onConfig} /> : null}
      {fields.map((f) => {
        const v = n.config[f.key];
        const err = fieldError(f, v) ?? fieldIssue(issues, f.key);
        const fid = `${id}-${f.key}`;
        return (
          <div className="field" key={f.key}>
            {f.kind === "boolean" ? (
              <label className="check-row">
                <input type="checkbox" checked={v === true} disabled={readOnly} onChange={(e) => setField(f, e.target.checked)} /> {f.label}
              </label>
            ) : (
              <label htmlFor={fid}>{f.key === "max_microcredits" ? "Limit per run, in credits" : f.label}</label>
            )}
            {f.kind === "enum" ? (
              <select id={fid} className="select" data-testid={`cfg-${f.key}`} value={v === undefined || v === null ? "" : String(v)} disabled={readOnly} onChange={(e) => setField(f, e.target.value || undefined)}>
                <option value="">{f.default !== undefined && f.default !== null ? `Default (${humanize(String(f.default))})` : f.nullable ? "None" : "Choose…"}</option>
                {f.options.map((o) => (
                  <option key={o} value={o}>
                    {humanize(o)}
                  </option>
                ))}
              </select>
            ) : f.key === "max_microcredits" ? (
              <CreditsInput
                id={fid}
                data-testid={`cfg-${f.key}`}
                disabled={readOnly}
                value={v === undefined || v === null || Number.isNaN(v) ? "" : String(v)}
                placeholder={typeof f.default === "number" ? `Default ${creditsOf(String(f.default))}` : undefined}
                aria-invalid={!!err}
                onChange={(t) => setField(f, t === "" ? undefined : Number(t))}
              />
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
                {f.key === "max_microcredits"
                  ? `From ${creditsOf(String(f.min ?? 0))} to ${creditsOf(String(f.max ?? 0))} credits: a limit, not a price`
                  : `Range ${f.min ?? "—"} to ${f.max ?? "—"}`}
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
        {STEP_DATA[n.type] ? (
          <dl className="kv" data-testid="node-data">
            <dt>It gets</dt>
            <dd>{STEP_DATA[n.type].gets}</dd>
            <dt>It gives</dt>
            <dd>{STEP_DATA[n.type].gives}</dd>
          </dl>
        ) : null}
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
        {!readOnly && targets.length ? (
          <div className="field">
            <label htmlFor={`${id}-to`}>Connect to</label>
            <div className="row" style={{ gap: "0.4rem" }}>
              <select id={`${id}-to`} className="select" data-testid="node-connect-to" value={target} onChange={(e) => setTarget(e.target.value)}>
                <option value="">Choose a node…</option>
                {targets.map((x) => (
                  <option key={x.id} value={x.id}>
                    {spec(catalog, x.type)?.label ?? x.type} ({x.id})
                  </option>
                ))}
              </select>
              <button type="button" className="btn btn-sm" data-testid="node-connect" disabled={!targets.some((x) => x.id === target)} onClick={() => { onConnect(n.id, target); setTarget(""); }}>
                Connect
              </button>
            </div>
          </div>
        ) : null}
        <p className="muted">Accepts input from: {(s?.accepts ?? []).map((t) => spec(catalog, t)?.label ?? t).join(", ") || "nothing (trigger)"}</p>
      </div>
      <div className="field">
        <label htmlFor={`${id}-grp`}>Group on the canvas (optional)</label>
        <input id={`${id}-grp`} className="input" data-testid="node-group" maxLength={60} disabled={readOnly} value={n.group ?? ""} onChange={(e) => onGroup(e.target.value || null)} />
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
