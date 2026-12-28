"use client";

/**
 * Mission 41 Lane D (operator-approved beyond RC4; sandbox, pre-T00): knowledge sources and collection runs for one
 * level: the platform's curated sources (shared level) or one client's private sources. Each source records its
 * permission basis, terms review, robots policy, rate limit and cadence; collection runs as a backfill window then
 * incremental windows, on demand or from its Temporal schedule. In this sandbox only the SYNTHETIC fixture collector
 * and manual entry collect anything: the real collectors (RSS, website fetch, public API) are disabled and make no
 * DNS lookup or connection. GET/POST …/knowledge-sources · POST …/{id}/status|collect · GET …/{id}/runs|schedule ·
 * POST /category-knowledge/url-check (static SSRF rules, no network).
 */
import { useCallback, useId, useState } from "react";
import type { KnowledgeRunList, KnowledgeScheduleOut, KnowledgeSourceList, KnowledgeSourceOut, TaxonomyNodeOut, UrlCheckOut } from "../../contracts/generated";
import {
  COLLECTORS,
  KNOWLEDGE_PERMISSION_BASES,
  IMPORT_COLLECTORS,
  REAL_COLLECTORS,
  clientKnowledgeApi,
  knowledgeRunSummary,
  ldKey,
  parseEntries,
  sourceFormErrors,
  sourcesApi,
  type Collector,
  type SourceForm,
} from "../../lib/category-intel";
import { formatUtc, humanize } from "../../lib/format";
import { freshnessText, freshnessTone } from "../../lib/intelligence";
import { knowledgeOpsApi } from "../../lib/m43-ops";
import type { ApiMode } from "../../lib/mode";
import { flagText } from "../../lib/reported";
import { useSandbox } from "../../lib/use-sandbox";
import { FormErrors } from "../forms/shared";
import { RoleNote, useAction } from "../m37/common";
import { DocumentImport } from "../m43/KnowledgeOps";
import { EmptyState } from "../ui/primitives";
import { LdError, LdStatus, SyntheticMark, ToneBadge } from "./common";
import { NO_AI_ANSWER, aiUseBody } from "../../lib/library-client";
import { AiUseField } from "../m45/AiUse";

type Target = { level: "shared" } | { level: "client"; tenantId: string };
type Api = ReturnType<typeof sourcesApi>;

/** Built from primitives so loaders that depend on it keep a stable identity (no reload loop). */
function apiFor(level: "shared" | "client", tenantKey: string): Api {
  return sourcesApi(level === "client" ? { level: "client", tenantId: tenantKey } : { level: "shared" });
}

export function KnowledgeSourcesPanel({ mode, target, nodes, blocked, readOnly = false }: { mode: ApiMode; target: Target; nodes: TaxonomyNodeOut[]; blocked: string | null; readOnly?: boolean }) {
  const tenantKey = target.level === "client" ? target.tenantId : "platform";
  const load = useCallback(() => apiFor(target.level, tenantKey).list(), [target.level, tenantKey]);
  const list = useSandbox<KnowledgeSourceList>(mode, load);
  const refresh = list.refresh;
  const [open, setOpen] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const a = useAction();
  const api = apiFor(target.level, tenantKey);
  const d = list.state.data;
  if (list.state.status === "error" && list.state.error) {
    return (
      <div className="notice bad" data-testid="sources-error">
        <div>
          Knowledge sources could not be loaded: {list.state.error.message} (<code>{list.state.error.error_code}</code>){" "}
          <button type="button" className="btn btn-sm" onClick={list.retry}>
            Retry
          </button>
        </div>
      </div>
    );
  }
  if (!d)
    return (
      <p className="muted" role="status">
        <span className="spinner" aria-hidden="true" /> Loading knowledge sources…
      </p>
    );
  return (
    <section className="card" aria-labelledby={`src-h-${tenantKey}`} data-testid="knowledge-sources" data-level={target.level}>
      <div className="card-head">
        <div>
          <h2 id={`src-h-${tenantKey}`}>{target.level === "shared" ? "Curated platform sources" : "Private client sources"}</h2>
          <p className="small muted">
            Network access: <strong data-testid="sources-network">{flagText(d.network_access)}</strong>. Test data, entries by hand and permitted imports work here; collectors that need the internet stay switched off.
          </p>
        </div>
        {!readOnly ? (
          <button type="button" className="btn btn-primary btn-sm" disabled={!!blocked} aria-expanded={creating} onClick={() => setCreating((v) => !v)} data-testid="source-new">
            {creating ? "Close" : "Register source"}
          </button>
        ) : null}
      </div>
      <div className="card-body stack">
        <RoleNote reason={readOnly ? null : blocked} />
        {creating ? (
          <SourceCreateForm
            level={target.level}
            nodes={nodes}
            blocked={blocked}
            onCreate={(body) =>
              a.run(async () => {
                const s = await api.create(body, ldKey("source"));
                setCreating(false);
                refresh();
                return `Registered ${s.name} (${humanize(s.collector)}${s.collector_enabled ? "" : ", collector disabled"}).`;
              })
            }
          />
        ) : null}
        <LdStatus a={a} testId="sources" />
        {d.sources.length === 0 ? (
          <EmptyState icon="database" title="No knowledge source registered." testId="sources-empty">
            {target.level === "shared" ? "Curated platform sources feed shared industry knowledge after independent review." : "Client sources feed this organization's private intelligence."}
          </EmptyState>
        ) : (
          <div className="table-wrap">
            <table data-testid="sources-table">
              <thead>
                <tr>
                  <th scope="col">Source</th>
                  <th scope="col">Collector</th>
                  <th scope="col">Permission</th>
                  <th scope="col">Freshness</th>
                  <th scope="col">Schedule</th>
                  <th scope="col">Actions</th>
                </tr>
              </thead>
              <tbody>
                {d.sources.map((s) => (
                  <SourceRow
                    key={s.source_id}
                    mode={mode}
                    s={s}
                    api={api}
                    level={target.level}
                    tenantKey={tenantKey}
                    blocked={readOnly ? "read only" : blocked}
                    open={open === s.source_id}
                    onToggle={() => setOpen(open === s.source_id ? null : s.source_id)}
                    onChanged={refresh}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}

function SourceRow({
  mode,
  s,
  api,
  level,
  tenantKey,
  blocked,
  open,
  onToggle,
  onChanged,
}: {
  mode: ApiMode;
  s: KnowledgeSourceOut;
  api: Api;
  level: "shared" | "client";
  tenantKey: string;
  blocked: string | null;
  open: boolean;
  onToggle: () => void;
  onChanged: () => void;
}) {
  const a = useAction();
  const [entries, setEntries] = useState("");
  const [rev, setRev] = useState(0);
  const real = REAL_COLLECTORS.includes(s.collector);
  const importing = IMPORT_COLLECTORS.includes(s.collector);
  const manual = s.collector === "manual" || importing; // a person supplies the entries (or a file)
  const parsed = parseEntries(entries);
  const act = (fn: () => Promise<string>) =>
    a.run(async () => {
      try {
        return await fn();
      } finally {
        onChanged(); // a refused run is recorded too (failed, with its code)
        setRev((n) => n + 1);
      }
    });
  return (
    <>
      <tr data-testid="source-row" data-collector={s.collector} data-status={s.status}>
        <td className="cell-title">
          {s.name} <SyntheticMark synthetic={s.synthetic} />
          <div className="cell-sub">{s.node_path ?? "node not reported"}</div>
        </td>
        <td>
          {humanize(s.collector)}
          <div className="cell-sub">{s.collector_enabled ? "enabled (no network)" : <ToneBadge tone="bad">disabled</ToneBadge>}</div>
        </td>
        <td className="small">
          {humanize(s.permission_basis)}
          <div className="cell-sub">
            robots {humanize(s.robots_policy)} · terms {s.terms_reviewed_at ? `reviewed ${formatUtc(s.terms_reviewed_at)}` : "not reviewed"}
          </div>
        </td>
        <td>
          <ToneBadge tone={freshnessTone(s.freshness)}>{freshnessText(s.freshness)}</ToneBadge>
          <div className="cell-sub">last collected {formatUtc(s.last_collected_at)}</div>
        </td>
        <td className="small">
          {s.schedule_state ? humanize(s.schedule_state) : "not reported"}
          <div className="cell-sub">
            every {s.sandbox_interval_seconds ? `${s.sandbox_interval_seconds} s (test)` : `${s.fetch_interval_minutes} min`} · {s.rate_limit_per_minute}/min
          </div>
        </td>
        <td>
          <div className="btn-row">
            {!manual ? (
              <>
                <button type="button" className="btn btn-sm" disabled={!!blocked || a.busy || s.status !== "active"} onClick={() => act(async () => runLine(await api.collect(s.source_id, { mode: "incremental" }, ldKey("collect"))))} data-testid="source-collect">
                  Collect now
                </button>
                <button type="button" className="btn btn-sm" disabled={!!blocked || a.busy || s.status !== "active"} onClick={() => act(async () => runLine(await api.collect(s.source_id, { mode: "backfill" }, ldKey("backfill"))))} data-testid="source-backfill">
                  Backfill {s.backfill_days} d
                </button>
              </>
            ) : null}
            {s.status === "active" ? (
              <button type="button" className="btn btn-sm" disabled={!!blocked || a.busy} onClick={() => act(async () => `${(await api.setStatus(s.source_id, { status: "paused" }, ldKey("pause"))).name} paused.`)}>
                Pause
              </button>
            ) : s.status === "paused" ? (
              <button type="button" className="btn btn-sm" disabled={!!blocked || a.busy} onClick={() => act(async () => `${(await api.setStatus(s.source_id, { status: "active" }, ldKey("resume"))).name} resumed.`)}>
                Resume
              </button>
            ) : null}
            {s.status !== "revoked" ? (
              <button type="button" className="btn btn-sm btn-danger" disabled={!!blocked || a.busy} onClick={() => act(async () => `${(await api.setStatus(s.source_id, { status: "revoked" }, ldKey("revoke"))).name} revoked: it never collects again.`)} data-testid="source-revoke">
                Revoke
              </button>
            ) : (
              <ToneBadge tone="bad">Revoked</ToneBadge>
            )}
            <button type="button" className="btn btn-sm btn-ghost" aria-expanded={open} onClick={onToggle} data-testid="source-details">
              {open ? "Hide" : "Runs"}
            </button>
          </div>
          {real ? <div className="cell-sub">Reading from the internet is switched off here: nothing is asked for.</div> : null}
        </td>
      </tr>
      {a.done || a.error ? (
        <tr>
          <td colSpan={6}>
            <LdStatus a={a} testId="source" />
          </td>
        </tr>
      ) : null}
      {open ? (
        <tr>
          <td colSpan={6}>
            <div className="stack">
              {importing && s.status === "active" ? (
                <DocumentImport
                  sourceId={s.source_id}
                  level={level}
                  tenantKey={tenantKey}
                  blocked={blocked}
                  onImported={() => {
                    onChanged();
                    setRev((n) => n + 1);
                  }}
                />
              ) : null}
              {manual && s.status === "active" ? (
                <form
                  className="stack"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (parsed.errors.length || blocked) return;
                    act(async () => {
                      const r = await api.collect(s.source_id, { mode: "incremental", entries: parsed.entries }, ldKey("entries"));
                      setEntries("");
                      return runLine(r);
                    });
                  }}
                >
                  <label className="small" htmlFor={`entries-${s.source_id}`}>
                    Manual entries: one block per entry, the first line is the title, then the content; blocks separated by a blank line. Instruction-like text is quarantined and credentials are refused.
                  </label>
                  <textarea id={`entries-${s.source_id}`} className="textarea" value={entries} onChange={(e) => setEntries(e.target.value)} data-testid="source-entries" />
                  {entries.trim() ? <FormErrors errors={parsed.errors} testId="source-entries-errors" /> : null}
                  <button type="submit" className="btn btn-sm btn-primary" disabled={!!blocked || a.busy || !entries.trim() || parsed.errors.length > 0} data-testid="source-entries-submit">
                    Add {parsed.entries.length} entr{parsed.entries.length === 1 ? "y" : "ies"}
                  </button>
                </form>
              ) : null}
              <SourceRuns
                key={rev}
                mode={mode}
                level={level}
                tenantKey={tenantKey}
                sourceId={s.source_id}
                onRetry={
                  blocked || manual || s.status !== "active"
                    ? null
                    : (runId) => act(async () => runLine(await knowledgeOpsApi(level, tenantKey).retryRun(s.source_id, runId)))
                }
              />
            </div>
          </td>
        </tr>
      ) : null}
    </>
  );
}

function runLine(r: { status: string; mode: string; new_count: number; duplicate_count: number; rejected_count: number; quarantined_count: number; error_code?: string | null; duplicate?: boolean; synthetic: boolean }): string {
  const base = `${humanize(r.mode)} run: ${knowledgeRunSummary(r)}`;
  return `${base}${r.duplicate ? " (same request: the earlier run is returned)" : ""}${r.synthetic ? " · test data" : ""}.`;
}

function SourceRuns({ mode, level, tenantKey, sourceId, onRetry }: { mode: ApiMode; level: "shared" | "client"; tenantKey: string; sourceId: string; onRetry: ((runId: string) => void) | null }) {
  const loadRuns = useCallback(() => apiFor(level, tenantKey).runs(sourceId), [level, tenantKey, sourceId]);
  const runs = useSandbox<KnowledgeRunList>(mode, loadRuns);
  const loadSchedule = useCallback(() => apiFor(level, tenantKey).schedule(sourceId), [level, tenantKey, sourceId]);
  const sched = useSandbox<KnowledgeScheduleOut>(mode, loadSchedule);
  const sc = sched.state.data;
  return (
    <div className="stack" data-testid="source-runs">
      {sched.state.status === "error" && sched.state.error ? (
        <p className="small muted">Schedule: {sched.state.error.message}</p>
      ) : sc ? (
        <p className="small" data-testid="source-schedule">
          Timetable <code>{sc.temporal_schedule_id}</code>: desired {humanize(sc.desired_state)}, recorded {sc.recorded_state ? humanize(sc.recorded_state) : "not reported"}, every {sc.interval_seconds} s · sync{" "}
          {sc.sync_enabled ? "enabled" : "disabled in this environment"}
          {sc.schedule_error ? <> · last error {sc.schedule_error}</> : null}
        </p>
      ) : null}
      {runs.state.status === "error" && runs.state.error ? (
        <p className="small">Runs could not be loaded: {runs.state.error.message}</p>
      ) : !runs.state.data ? (
        <p className="small muted">Loading runs…</p>
      ) : runs.state.data.runs.length === 0 ? (
        <p className="small muted">No collection run yet.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Started</th>
                <th scope="col">Mode / trigger</th>
                <th scope="col">Window</th>
                <th scope="col">Result</th>
              </tr>
            </thead>
            <tbody>
              {runs.state.data.runs.map((r) => (
                <tr key={r.run_id} data-testid="source-run" data-status={r.status}>
                  <td className="small">{formatUtc(r.started_at)}</td>
                  <td className="small">
                    {humanize(r.mode)} · {humanize(r.trigger)} <SyntheticMark synthetic={r.synthetic} />
                  </td>
                  <td className="small">
                    {formatUtc(r.window_start)} → {formatUtc(r.window_end)}
                  </td>
                  <td className="small">
                    {knowledgeRunSummary(r)}{" "}
                    {r.status === "failed" && onRetry ? (
                      <button type="button" className="btn btn-sm" onClick={() => onRetry(r.run_id)} data-testid="source-run-retry">
                        Retry
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function SourceCreateForm({ level, nodes, blocked, onCreate }: { level: "shared" | "client"; nodes: TaxonomyNodeOut[]; blocked: string | null; onCreate: (b: Parameters<Api["create"]>[0]) => void }) {
  const id = useId();
  const [f, setF] = useState<SourceForm>({
    level,
    node_id: "",
    name: "",
    collector: "fixture",
    url: "",
    permission_basis: level === "client" ? "client_supplied" : "licensed",
    terms_url: "",
    terms_reviewed: false,
    robots_policy: "not_applicable",
  });
  const [ai, setAi] = useState(NO_AI_ANSWER);
  const [interval, setInterval_] = useState(1440);
  const [backfill, setBackfill] = useState(30);
  const [check, setCheck] = useState<UrlCheckOut | null>(null);
  const [checkErr, setCheckErr] = useState<unknown>(null);
  const errors = sourceFormErrors(f);
  if (!Number.isInteger(interval) || interval < 5 || interval > 43200) errors.push("Collection interval: 5–43200 minutes.");
  if (!Number.isInteger(backfill) || backfill < 1 || backfill > 365) errors.push("Backfill: 1–365 days.");
  const set = <K extends keyof SourceForm>(k: K, v: SourceForm[K]) => setF((x) => ({ ...x, [k]: v }));
  const active = nodes.filter((n) => n.effective_status === "active").sort((x, y) => x.path_label.toLowerCase().localeCompare(y.path_label.toLowerCase()));
  return (
    <form
      className="stack"
      data-testid="source-create"
      onSubmit={(e) => {
        e.preventDefault();
        if (errors.length || blocked || !f.permission_basis) return;
        onCreate({
          node_id: f.node_id,
          name: f.name.trim(),
          collector: f.collector,
          url: f.url.trim() || null,
          permission_basis: f.permission_basis,
          terms_url: f.terms_url.trim() || null,
          terms_reviewed: f.terms_reviewed,
          robots_policy: f.robots_policy,
          fetch_interval_minutes: interval,
          backfill_days: backfill,
          ...aiUseBody(ai),
          ...(f.compliance_notes?.trim() ? { compliance_notes: f.compliance_notes.trim() } : {}),
          ...(f.competitor_label?.trim() ? { source_type: "competitor" as const, competitor_label: f.competitor_label.trim() } : {}),
        });
      }}
    >
      <div className="form-grid">
        <div className="field">
          <label htmlFor={`${id}-node`}>Taxonomy node</label>
          <select id={`${id}-node`} className="select" value={f.node_id} onChange={(e) => set("node_id", e.target.value)} data-testid="source-node">
            <option value="">Choose…</option>
            {active.map((n) => (
              <option key={n.node_id} value={n.node_id}>
                {n.path_label}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-name`}>Name</label>
          <input id={`${id}-name`} className="input" value={f.name} maxLength={200} onChange={(e) => set("name", e.target.value)} data-testid="source-name" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-col`}>Collector</label>
          <select id={`${id}-col`} className="select" value={f.collector} onChange={(e) => set("collector", e.target.value as Collector)} data-testid="source-collector">
            {COLLECTORS.filter((c) => level === "client" || c.value !== "client_knowledge").map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-pb`}>Permission basis</label>
          <select id={`${id}-pb`} className="select" value={f.permission_basis} onChange={(e) => set("permission_basis", e.target.value as SourceForm["permission_basis"])} data-testid="source-basis">
            <option value="">Choose…</option>
            {KNOWLEDGE_PERMISSION_BASES.filter((b) => level === "client" || b.value !== "client_supplied").map((b) => (
              <option key={b.value} value={b.value}>
                {b.label}
              </option>
            ))}
          </select>
        </div>
        <AiUseField value={ai} onChange={setAi} />
        <div className="field span-2">
          <label htmlFor={`${id}-url`}>URL (optional for the fixture collector)</label>
          <div className="row" style={{ gap: "0.5rem" }}>
            <input id={`${id}-url`} className="input" value={f.url} maxLength={2048} onChange={(e) => { set("url", e.target.value); setCheck(null); }} data-testid="source-url" />
            <button
              type="button"
              className="btn btn-sm"
              disabled={!f.url.trim()}
              onClick={async () => {
                setCheckErr(null);
                try {
                  setCheck(await clientKnowledgeApi.urlCheck(f.url.trim(), ldKey("url-check")));
                } catch (err) {
                  setCheckErr(err);
                }
              }}
              data-testid="source-url-check"
            >
              Check URL (no network)
            </button>
          </div>
          {check ? (
            <span className="field-hint" data-testid="source-url-result" data-allowed={check.allowed ? "true" : "false"}>
              {check.allowed ? `Passes the static SSRF rules (host ${check.host ?? "not reported"}); DNS answers and redirects would be checked again at fetch time.` : `Refused: ${check.reason_code ?? "reason not reported"} — ${check.message ?? ""}`} Network calls made: {check.network_calls}.
            </span>
          ) : null}
          {checkErr ? <LdError error={checkErr} testId="source-url-error" /> : null}
        </div>
        <div className="field">
          <label htmlFor={`${id}-terms`}>Terms URL</label>
          <input id={`${id}-terms`} className="input" value={f.terms_url} maxLength={2048} onChange={(e) => set("terms_url", e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-robots`}>Robots policy</label>
          <select id={`${id}-robots`} className="select" value={f.robots_policy} onChange={(e) => set("robots_policy", e.target.value as SourceForm["robots_policy"])}>
            {(["not_applicable", "allowed", "disallowed", "unknown"] as const).map((r) => (
              <option key={r} value={r}>
                {humanize(r)}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-ref`}>Licence or authorization reference</label>
          <input id={`${id}-ref`} className="input" value={f.compliance_notes ?? ""} maxLength={500} onChange={(e) => set("compliance_notes", e.target.value)} data-testid="source-compliance" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-comp`}>Competitor covered (only for competitor content)</label>
          <input id={`${id}-comp`} className="input" value={f.competitor_label ?? ""} maxLength={200} onChange={(e) => set("competitor_label", e.target.value)} data-testid="source-competitor" />
        </div>
        <label className="check-row span-2">
          <input type="checkbox" checked={f.terms_reviewed} onChange={(e) => set("terms_reviewed", e.target.checked)} /> I reviewed the source&apos;s terms (recorded with my identity and the time)
        </label>
        <div className="field">
          <label htmlFor={`${id}-int`}>Collection interval (minutes)</label>
          <input id={`${id}-int`} className="input" type="number" min={5} max={43200} value={interval} onChange={(e) => setInterval_(Number(e.target.value))} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-bf`}>Backfill window (days)</label>
          <input id={`${id}-bf`} className="input" type="number" min={1} max={365} value={backfill} onChange={(e) => setBackfill(Number(e.target.value))} />
        </div>
      </div>
      {REAL_COLLECTORS.includes(f.collector) ? (
        <p className="small muted">A real collector can be registered with its compliance record, but it stays disabled: it never runs, resolves or connects here.</p>
      ) : null}
      <FormErrors errors={errors} testId="source-create-errors" />
      <button type="submit" className="btn btn-primary btn-sm" disabled={!!blocked || errors.length > 0} data-testid="source-create-submit">
        Register source
      </button>
    </form>
  );
}
