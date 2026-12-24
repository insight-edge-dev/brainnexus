"use client";

import Link from "next/link";
import { useCallback, useId, useState, useSyncExternalStore } from "react";
import type { ApiMode } from "../../lib/mode";
import type {
  BrandList,
  ChannelList,
  EvidenceDefinitionsOut,
  EvidenceTicketOut,
  ManualEvidenceCreate,
  ManualEvidenceList,
  ManualEvidenceResult,
} from "../../contracts/generated";
import { MOCK_EVIDENCE_DEFINITIONS, MOCK_TENANTS, PLATFORM_ROWS } from "../../mock/data";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { SandboxApiError, sandboxApi } from "../../lib/sandbox-client";
import { useRetryAll, useSandbox } from "../../lib/use-sandbox";
import { formatInt, formatUtc, humanize, platformLabel, shortId } from "../../lib/format";
import { Icon } from "../ui/Icon";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyState, KpiCard, LoadingState, Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { VariantField, VariantOutcome, useLinkedVariant, useVariant } from "../forms/VariantField";
import { NOT_REPORTED, countText, percentText, sumReportedLengths } from "../../lib/reported";

type EvidencePlatform = "whatsapp" | "youtube";

/** W23 snapshot counts exactly as reported; absent counts (or an absent counts map) read "not reported", never 0. */
export function evidenceCountsSummary(counts: Record<string, number> | null | undefined): string {
  if (!counts) return `counts ${NOT_REPORTED}`;
  return (
    `${countText(counts.accepted)} accepted, ${countText(counts.missing)} missing (kept missing, never zero), ` +
    `${countText(counts.stale)} stale, ${countText(counts.rejected)} rejected, ${countText(counts.conflict)} in conflict`
  );
}
/** Mission 43: the specific result a filing can ask for (its `variant`); the backend holds it on any other platform. */
const W04_VARIANTS: Record<EvidencePlatform, readonly NonNullable<ManualEvidenceCreate["variant"]>[]> = {
  whatsapp: ["whatsapp_channel_performance"],
  youtube: ["youtube_search_diagnostics"],
};
const ALL_W04_VARIANTS = Object.values(W04_VARIANTS).flat();

type AccessReason = ManualEvidenceCreate["access_reason"];
type Method = ManualEvidenceCreate["method"];
type Collector = ManualEvidenceCreate["collector_role"];
type Purpose = ManualEvidenceCreate["purposes"][number];
type Definitions = Omit<EvidenceDefinitionsOut, "synthetic">;

interface ChannelOption {
  channel_id: string;
  label: string;
  platform: EvidencePlatform;
}

const ACCESS_REASONS: { value: AccessReason; label: string }[] = [
  { value: "connector_missing", label: "No analytics connector" },
  { value: "quota_exhausted", label: "Connector quota exhausted" },
  { value: "access_denied", label: "Connector access denied" },
  { value: "data_delayed", label: "Connector data delayed" },
  { value: "restricted", label: "Restricted data (never AI-eligible)" },
];
/** Every method the backend accepts. Methods outside the platform's registry are offered only so the refusal is
 * recorded: the backend blocks scraping and API claims and holds an independent source for a human. */
const ALL_METHODS: Method[] = ["native_ui_export", "native_ui_reading", "owner_report", "independent_source", "api_export", "scrape"];
const REFUSED_NOTE: Partial<Record<Method, string>> = {
  independent_source: "held for a human source-permission review",
  api_export: "refused: an API export needs an authorized connector",
  scrape: "refused: scraping is never permitted",
};
const COLLECTORS: { value: Collector; label: string }[] = [
  { value: "account_owner", label: "Account owner" },
  { value: "brand_editor", label: "Brand editor" },
  { value: "analyst", label: "Analyst" },
];
const PURPOSES: { value: Purpose; label: string }[] = [
  { value: "reporting", label: "Reporting" },
  { value: "ai_analysis", label: "AI analysis (separately authorized; never for restricted data)" },
  { value: "retention", label: "Retention (90 sandbox days)" },
];
const ENTRY_LABEL: Record<string, string> = {
  COVERED_MANUAL: "Covered (manual)",
  MISSING: "Missing (not zero)",
  NOT_REQUESTED: "Not requested",
};
const ENTRY_TONE: Record<string, string> = { COVERED_MANUAL: "accepted", MISSING: "hold", NOT_REQUESTED: "idle" };

interface DraftObs {
  id: string;
  metric: string;
  value: string;
  window_start: string;
  window_end: string;
  observed_at: string; // datetime-local text, read as UTC
  note: string;
}

function newKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `k-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function errText(e: unknown): string {
  if (e instanceof SandboxApiError) return `${e.message} (${e.errorCode})`;
  return e instanceof Error ? e.message : "Unknown error";
}

function isoDay(offset: number): string {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + offset);
  return d.toISOString().slice(0, 10);
}

/** "YYYY-MM-DDTHH:MM" (UTC), one minute ago: the default time a value was read. */
function utcMinuteAgo(): string {
  return new Date(Date.now() - 60_000).toISOString().slice(0, 16);
}

/** datetime-local text (entered as UTC) → the backend's "YYYY-MM-DDTHH:MM[:SS]Z". */
function toObservedAt(local: string): string {
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?$/.test(local) ? `${local}Z` : local;
}

function parseValue(v: string): number | null | "invalid" {
  if (v.trim() === "") return null;
  const n = Number(v);
  return Number.isFinite(n) && n >= 0 && n <= 1e12 ? n : "invalid";
}

function fmtValue(v: number | null | undefined, unit: string | undefined): string {
  if (v === null || v === undefined) return "MISSING (not zero)";
  if (unit === "count") return formatInt(v);
  if (unit === "hours") return `${v} h`;
  if (unit === "ratio_0_1") return `${v} (${(v * 100).toFixed(1)}%)`;
  return String(v);
}

function metricLabel(defs: Definitions | null, key: string): string {
  return defs?.metrics.find((m) => m.key === key)?.label ?? humanize(key);
}

function metricUnit(defs: Definitions | null, key: string): string | undefined {
  return defs?.metrics.find((m) => m.key === key)?.unit;
}

function rowsFor(defs: Definitions, start: string, end: string): DraftObs[] {
  const at = utcMinuteAgo();
  return defs.metrics.map((m) => ({ id: newKey(), metric: m.key, value: "", window_start: start, window_end: end, observed_at: at, note: "" }));
}

/** Status of one W04 run in plain words. A filed snapshot is never "live data"; it waits for a human. */
export function outcomeOf(r: ManualEvidenceResult): { tone: string; label: string } {
  if (r.status === "AWAITING_APPROVAL") {
    if (r.approval_decision === "GO") return { tone: "accepted", label: "Approved by a human" };
    if (r.approval_decision === "REJECTED") return { tone: "rejected", label: "Rejected by a human" };
    if (r.approval_decision === "REVOKED") return { tone: "rejected", label: "Revoked by a policy change" };
    return { tone: "pending", label: "Pending human approval" };
  }
  if (r.status === "HELD" && r.permission_decision === "BLOCK") return { tone: "denied", label: "Blocked" };
  if (r.status === "HELD") return { tone: "held", label: "Held" };
  if (r.status === "DENIED") return { tone: "denied", label: "Refused" };
  return { tone: r.status.toLowerCase(), label: humanize(r.status) };
}

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Analytics"
      title="Manual Evidence"
      subtitle="W04 permitted manual data fallback: when a connector is missing, out of quota, denied, delayed or restricted, an authorized person files what they read on the platform's own screens. Platform Compliance checks the method and purposes (scraping and API claims are blocked), Data Verification labels each observation manual (stale readings become refresh tickets, a gap stays missing and is never zero), Analytics updates coverage and Knowledge & Memory assembles a snapshot that a human approves. Nothing is fetched, scraped or published."
      actions={
        onRefresh ? (
          <button type="button" className="btn btn-sm" onClick={onRefresh}>
            <Icon name="refresh" size={14} /> Refresh
          </button>
        ) : undefined
      }
    />
  );
}

function DefinitionsCard({ defs, offline }: { defs: Definitions; offline?: boolean }) {
  return (
    <section className="card" data-testid="evidence-definitions" data-platform={defs.platform}>
      <div className="card-head">
        <div>
          <h2>
            {platformLabel(defs.platform)} metric definitions <SyntheticLabel />
          </h2>
          <p>{offline ? "Offline copy of the sandbox registry. " : ""}Native definitions only: never comparable with another platform, and people counts are never summed into unique people.</p>
        </div>
      </div>
      <div className="card-body stack">
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Metric</th>
                <th scope="col">Key</th>
                <th scope="col">Unit</th>
                <th scope="col">Aggregation</th>
                <th scope="col">Counts people</th>
              </tr>
            </thead>
            <tbody>
              {defs.metrics.map((m) => (
                <tr key={m.key} data-testid="evidence-metric" data-metric={m.key}>
                  <th scope="row">{m.label}</th>
                  <td><code>{m.key}</code></td>
                  <td>{m.unit === "ratio_0_1" ? "ratio (0 to 1)" : m.unit}</td>
                  <td>
                    {m.aggregation === "sum" ? "sum over windows" : m.aggregation === "latest" ? "latest level (never summed)" : `ratio of parts (over ${m.denominator ?? "its denominator"})`}
                  </td>
                  <td>{m.people ? "yes" : "no"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="stack">
          <h3>Permitted methods</h3>
          <ul className="list" aria-label="Permitted methods">
            {defs.permitted_methods.map((m) => (
              <li key={m.method} className="list-row" data-testid="evidence-method" data-method={m.method}>
                <code>{m.method}</code> <span className="grow muted">{m.description}</span>
              </li>
            ))}
          </ul>
        </div>
        <p className="muted small">
          A reading older than {defs.freshness_days} days is stale and becomes a refresh ticket. Gates: {defs.gates.join(" ")}
        </p>
        <Notice tone="info">{defs.note}</Notice>
      </div>
    </section>
  );
}

function TicketList({ title, tickets, testId }: { title: string; tickets: EvidenceTicketOut[]; testId: string }) {
  if (tickets.length === 0) return null;
  return (
    <div className="stack" data-testid={testId}>
      <h3>{title}</h3>
      <ul className="list">
        {tickets.map((t) => (
          <li key={t.ticket} className="list-row">
            <code>{t.ticket}</code>
            <span className="grow">
              {humanize(t.metric)} · {t.window.join(" to ")} · <span className="muted">{t.action}</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Outcome({ result, defs }: { result: ManualEvidenceResult; defs: Definitions | null }) {
  const o = outcomeOf(result);
  const entries = result.entries ?? [];
  const refresh = result.refresh_tickets ?? [];
  const conflicts = result.conflict_tickets ?? [];
  return (
    <div role="status" className="stack" data-testid="evidence-result" data-status={result.status} data-decision={result.permission_decision ?? ""}>
      {result.status === "AWAITING_APPROVAL" ? (
        <Notice tone="ok" icon="file">
          {o.label}: snapshot <code>{result.snapshot_id}</code> for {result.channel_id}, window {result.window.join(" to ")}. Coverage{" "}
          {percentText(result.coverage_ratio)} of the requested metrics; {evidenceCountsSummary(result.counts)}. Manual observation: not live API data, not full-market data. AI index:{" "}
          {result.ai_index_reason ?? (result.ai_index_eligible ? "eligible" : "not eligible")}. Nothing was fetched, scraped or published.{" "}
          <Link href="/approvals">Approve or reject the snapshot in Approvals</Link>.
        </Notice>
      ) : result.status === "HELD" && result.permission_decision === "BLOCK" ? (
        <Notice tone="bad" icon="ban">
          Blocked at the source-permission check: {result.failure_message ?? result.failure_code ?? "the method or scope is not permitted"}. No snapshot or approval was written.
        </Notice>
      ) : (
        <Notice tone="warn">
          {o.label}: {result.failure_message ?? result.failure_code ?? "the evidence was not accepted"}.{" "}
          {result.approval_id ? "" : "No snapshot or approval was written."}
          {refresh.length > 0 ? " Re-read the stale values from the permitted source and file them again." : ""}
        </Notice>
      )}
      {result.instruction && result.status === "AWAITING_APPROVAL" && <p className="muted small">Collection instruction: {result.instruction}</p>}
      {entries.length > 0 && (
        <div className="table-wrap" data-testid="evidence-entries">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Metric</th>
                <th scope="col">Coverage</th>
                <th scope="col">Value (manual)</th>
                <th scope="col">Read at</th>
                <th scope="col">Reason</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((e) => (
                <tr key={e.metric} data-testid="evidence-entry" data-status={e.status}>
                  <th scope="row">{metricLabel(defs, e.metric)}</th>
                  <td><StatusBadge value={ENTRY_TONE[e.status] ?? "idle"} label={ENTRY_LABEL[e.status] ?? humanize(e.status)} /></td>
                  <td>{fmtValue(e.value, metricUnit(defs, e.metric))}</td>
                  <td className="nowrap">{e.observed_at ?? "—"}</td>
                  <td className="muted">{e.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <TicketList title={`Refresh tickets (${refresh.length})`} tickets={refresh} testId="evidence-refresh-tickets" />
      <TicketList title={`Conflict tickets (${conflicts.length})`} tickets={conflicts} testId="evidence-conflict-tickets" />
    </div>
  );
}

function EvidenceForm({
  brandId,
  channel,
  defs,
  offline,
  onDone,
}: {
  brandId: string;
  channel: ChannelOption;
  defs: Definitions;
  offline: boolean;
  onDone: () => void;
}) {
  const ids = { variant: useId(), reason: useId(), method: useId(), collector: useId(), source: useId(), start: useId(), end: useId(), restricted: useId() };
  const variant = useVariant(W04_VARIANTS[channel.platform]);
  const [reason, setReason] = useState<AccessReason>("connector_missing");
  const [method, setMethod] = useState<Method>((defs.permitted_methods[0]?.method as Method | undefined) ?? "native_ui_reading");
  const [collector, setCollector] = useState<Collector>("account_owner");
  const [purposes, setPurposes] = useState<Purpose[]>(["reporting"]);
  const [restricted, setRestricted] = useState(false);
  const [source, setSource] = useState("");
  const [start, setStart] = useState(() => isoDay(-7));
  const [end, setEnd] = useState(() => isoDay(-1));
  const [rows, setRows] = useState<DraftObs[]>(() => rowsFor(defs, isoDay(-7), isoDay(-1)));
  const [review, setReview] = useState<{ key: string; body: ManualEvidenceCreate } | null>(null);
  const [busy, setBusy] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [result, setResult] = useState<ManualEvidenceResult | null>(null);
  const [asked, setAsked] = useState<string | null>(null);
  const [offlineDone, setOfflineDone] = useState(false);
  const permitted = new Set(defs.permitted_methods.map((m) => m.method));
  const valuesOk = rows.every((r) => parseValue(r.value) !== "invalid");
  const ready =
    source.trim().length >= 3 && purposes.length > 0 && !!start && !!end && rows.length > 0 && valuesOk && rows.every((r) => r.metric && r.window_start && r.window_end && r.observed_at);

  function update(id: string, patch: Partial<DraftObs>) {
    setRows((rs) => rs.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  }

  /** Moving the reporting window moves every observation that still uses it. */
  function moveWindow(which: "window_start" | "window_end", next: string) {
    const prev = which === "window_start" ? start : end;
    if (which === "window_start") setStart(next);
    else setEnd(next);
    setRows((rs) => rs.map((r) => (r[which] === prev ? { ...r, [which]: next } : r)));
  }

  function togglePurpose(p: Purpose, on: boolean) {
    setPurposes((ps) => (on ? [...ps, p].filter((x, i, a) => a.indexOf(x) === i) : ps.filter((x) => x !== p)));
  }

  function openReview() {
    const body: ManualEvidenceCreate = {
      brand_id: brandId,
      channel_id: channel.channel_id,
      access_reason: reason,
      method,
      collector_role: collector,
      purposes: PURPOSES.map((p) => p.value).filter((p) => purposes.includes(p)),
      restricted,
      source_description: source.trim(),
      window_start: start,
      window_end: end,
      observations: rows.map((r) => {
        const v = parseValue(r.value);
        return {
          metric: r.metric,
          value: v === "invalid" ? null : v,
          window_start: r.window_start,
          window_end: r.window_end,
          observed_at: toObservedAt(r.observed_at),
          note: r.note.trim(),
        };
      }),
      ...(variant.value ? { variant: variant.value as ManualEvidenceCreate["variant"] } : {}),
    };
    setDialogError(null);
    setReview({ key: newKey(), body }); // one Idempotency-Key per reviewed intent: a double confirm cannot file twice
  }

  async function confirm() {
    if (!review) return;
    if (offline) {
      setReview(null);
      setResult(null);
      setOfflineDone(true);
      return;
    }
    setBusy(true);
    setDialogError(null);
    try {
      const out = await sandboxApi.fileManualEvidence(review.body, review.key);
      setResult(out);
      setAsked(review.body.variant ?? null);
      setOfflineDone(false);
      setReview(null);
      if (out.status === "AWAITING_APPROVAL") setRows(rowsFor(defs, start, end));
      onDone();
    } catch (err) {
      setDialogError(errText(err));
    } finally {
      setBusy(false);
    }
  }

  const methodNote = (m: Method): string => (permitted.has(m) ? "" : REFUSED_NOTE[m] ?? `not permitted for ${platformLabel(channel.platform)}`);

  return (
    <section className="card" data-testid="evidence-form">
      <div className="card-head">
        <div>
          <h2>File manual observations</h2>
          <p>
            {channel.label} ({platformLabel(channel.platform)}) · <code>{channel.channel_id}</code>. Each value is labelled manual with its method, collector role and the time it was
            read. Leave a value empty when the screen does not show it: it stays missing and is never entered as 0.
          </p>
        </div>
      </div>
      <div className="card-body stack">
        <div className="grid grid-3">
          <VariantField id={ids.variant} options={W04_VARIANTS[channel.platform]} choice={variant} testId="w04-variant" disabled={busy} />
          <div className="field">
            <label htmlFor={ids.reason}>Why the connector cannot supply it</label>
            <select id={ids.reason} className="select" value={reason} disabled={busy} onChange={(e) => setReason(e.target.value as AccessReason)} data-testid="evidence-reason">
              {ACCESS_REASONS.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor={ids.method}>Method</label>
            <select id={ids.method} className="select" value={method} disabled={busy} onChange={(e) => setMethod(e.target.value as Method)} data-testid="evidence-method-select">
              {ALL_METHODS.map((m) => (
                <option key={m} value={m}>
                  {humanize(m)}{methodNote(m) ? ` (${methodNote(m)})` : ""}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor={ids.collector}>Collector role</label>
            <select id={ids.collector} className="select" value={collector} disabled={busy} onChange={(e) => setCollector(e.target.value as Collector)} data-testid="evidence-collector">
              {COLLECTORS.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor={ids.start}>Reporting window from</label>
            <input id={ids.start} className="input" type="date" value={start} disabled={busy} onChange={(e) => moveWindow("window_start", e.target.value)} data-testid="evidence-window-start" />
          </div>
          <div className="field">
            <label htmlFor={ids.end}>Reporting window to</label>
            <input id={ids.end} className="input" type="date" value={end} disabled={busy} onChange={(e) => moveWindow("window_end", e.target.value)} data-testid="evidence-window-end" />
          </div>
          <div className="field">
            <label htmlFor={ids.source}>Source description</label>
            <input id={ids.source} className="input" type="text" maxLength={300} value={source} disabled={busy} onChange={(e) => setSource(e.target.value)}
              placeholder="Which screen, read by whom" data-testid="evidence-source" />
          </div>
        </div>
        <fieldset className="stack" aria-label="Authorized purposes">
          <legend className="muted">Authorized purposes (collection, AI use and retention are authorized separately)</legend>
          {PURPOSES.map((p) => (
            <label key={p.value} className="check-row">
              <input type="checkbox" checked={purposes.includes(p.value)} disabled={busy} onChange={(e) => togglePurpose(p.value, e.target.checked)} data-testid={`evidence-purpose-${p.value}`} />{" "}
              {p.label}
            </label>
          ))}
          <label htmlFor={ids.restricted} className="check-row">
            <input id={ids.restricted} type="checkbox" checked={restricted} disabled={busy} onChange={(e) => setRestricted(e.target.checked)} data-testid="evidence-restricted" />{" "}
            This data is restricted (excluded from the AI index and not transformed)
          </label>
        </fieldset>
        <fieldset className="stack" aria-label="Observations">
          <legend className="muted">Observations (times are UTC)</legend>
          {rows.map((r, i) => {
            const bad = parseValue(r.value) === "invalid";
            return (
              <div key={r.id} className="obs-row" data-testid="evidence-obs-row" data-metric={r.metric}>
                <select className="select" aria-label={`Observation ${i + 1} metric`} value={r.metric} disabled={busy} onChange={(e) => update(r.id, { metric: e.target.value })}
                  data-testid="evidence-obs-metric">
                  {defs.metrics.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
                </select>
                <input className="input" type="number" min={0} step="any" aria-label={`Observation ${i + 1} value (${metricLabel(defs, r.metric)})`} aria-invalid={bad || undefined}
                  value={r.value} disabled={busy} onChange={(e) => update(r.id, { value: e.target.value })} placeholder="empty = missing" data-testid="evidence-obs-value" />
                <input className="input" type="date" aria-label={`Observation ${i + 1} window from`} value={r.window_start} disabled={busy}
                  onChange={(e) => update(r.id, { window_start: e.target.value })} />
                <input className="input" type="date" aria-label={`Observation ${i + 1} window to`} value={r.window_end} disabled={busy}
                  onChange={(e) => update(r.id, { window_end: e.target.value })} />
                <input className="input" type="datetime-local" aria-label={`Observation ${i + 1} read at (UTC)`} value={r.observed_at} disabled={busy}
                  onChange={(e) => update(r.id, { observed_at: e.target.value })} data-testid="evidence-obs-read-at" />
                <input className="input" type="text" maxLength={200} aria-label={`Observation ${i + 1} note`} value={r.note} disabled={busy}
                  onChange={(e) => update(r.id, { note: e.target.value })} placeholder="note (optional)" />
                <button type="button" className="btn btn-sm" onClick={() => setRows((rs) => rs.filter((x) => x.id !== r.id))} disabled={busy || rows.length === 1}
                  aria-label={`Remove observation ${i + 1}`}>
                  Remove
                </button>
              </div>
            );
          })}
          <div>
            <button type="button" className="btn btn-sm" disabled={busy || rows.length >= 50}
              onClick={() => setRows((rs) => [...rs, { id: newKey(), metric: defs.metrics[0]?.key ?? "", value: "", window_start: start, window_end: end, observed_at: utcMinuteAgo(), note: "" }])}>
              Add observation
            </button>
          </div>
          {!valuesOk && <Notice tone="bad">A value must be a number of 0 or more. Leave it empty when the screen does not show it.</Notice>}
        </fieldset>
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={openReview} disabled={busy || !brandId || !ready} data-testid="evidence-review">
            <Icon name="file" size={14} /> Review before filing (W04)
          </button>
        </div>
        {offlineDone && (
          <div role="status" data-testid="evidence-result" data-status="NOT_FILED">
            <Notice tone="warn">Offline Demo Mode: nothing was filed and no snapshot exists. Connect the local backend to run W04.</Notice>
          </div>
        )}
        {result && <Outcome result={result} defs={defs} />}
        {result && <VariantOutcome variant={asked} executionId={result.execution_id} />}
      </div>
      {review && (
        <ConfirmDialog
          title="File this manual evidence?"
          confirmLabel={offline ? "Confirm (offline: nothing is filed)" : "File manual evidence (W04)"}
          busy={busy}
          onConfirm={confirm}
          onCancel={() => setReview(null)}
        >
          <dl className="kv" data-testid="evidence-review-summary">
            <dt>Channel</dt>
            <dd>
              {channel.label} ({platformLabel(channel.platform)}) · <code>{channel.channel_id}</code>
            </dd>
            {review.body.variant ? (
              <>
                <dt>Result</dt>
                <dd>{humanize(review.body.variant)}</dd>
              </>
            ) : null}
            <dt>Window</dt>
            <dd>
              {review.body.window_start} to {review.body.window_end}
            </dd>
            <dt>Method</dt>
            <dd>
              {humanize(review.body.method)}
              {permitted.has(review.body.method) ? ` · ${defs.permitted_methods.find((m) => m.method === review.body.method)?.description ?? ""}` : ""}
            </dd>
            <dt>Reason</dt>
            <dd>{ACCESS_REASONS.find((r) => r.value === review.body.access_reason)?.label}</dd>
            <dt>Collector</dt>
            <dd>{COLLECTORS.find((c) => c.value === review.body.collector_role)?.label}</dd>
            <dt>Purposes</dt>
            <dd>
              {review.body.purposes.map((p) => humanize(p)).join(", ")}
              {review.body.restricted ? " · restricted" : ""}
            </dd>
          </dl>
          {!permitted.has(review.body.method) && (
            <Notice tone={review.body.method === "independent_source" ? "warn" : "bad"} icon="ban">
              {humanize(review.body.method)} is {methodNote(review.body.method)}. The request is recorded with its reason; no snapshot will be made.
            </Notice>
          )}
          <ul className="list" aria-label="Observations to file" data-testid="evidence-review-obs">
            {review.body.observations.map((o, i) => (
              <li key={i} className="list-row">
                <span className="grow">
                  {metricLabel(defs, o.metric)}: <strong>{fmtValue(o.value, metricUnit(defs, o.metric))}</strong>{" "}
                  <span className="muted">
                    · {o.window_start} to {o.window_end} · read {o.observed_at}
                  </span>
                </span>
              </li>
            ))}
          </ul>
          <Notice tone="warn" icon="lock">
            Manual observation, labelled manual: never shown as live API data or full-market data. A valid filing ends as a snapshot <strong>pending human approval</strong> in
            Approvals (the filer cannot approve it). Nothing is fetched, scraped or published.
            {offline ? " Offline Demo Mode: confirming files nothing." : ""}
          </Notice>
          {dialogError && (
            <div role="alert">
              <Notice tone="bad">{dialogError}</Notice>
            </div>
          )}
        </ConfirmDialog>
      )}
    </section>
  );
}

function SnapshotList({ items }: { items: ManualEvidenceResult[] }) {
  return (
    <section className="card" data-testid="evidence-snapshots">
      <div className="card-head">
        <div>
          <h2>
            Snapshots and runs <SyntheticLabel />
          </h2>
          <p>Every W04 run of this brand, newest first. Approving a snapshot keeps it as manual evidence; it is still never written to the AI index here.</p>
        </div>
      </div>
      <div className="card-body">
        {items.length === 0 ? (
          <EmptyState icon="file" title="No manual evidence yet" testId="evidence-empty">
            File observations above. Blocked and held runs are listed too, with their reasons.
          </EmptyState>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Status</th>
                  <th scope="col">Channel</th>
                  <th scope="col">Window</th>
                  <th scope="col">Coverage</th>
                  <th scope="col">Detail</th>
                  <th scope="col">Recorded</th>
                </tr>
              </thead>
              <tbody>
                {items.map((i) => {
                  const o = outcomeOf(i);
                  const c = i.counts;
                  return (
                    <tr key={i.execution_id} data-testid="evidence-row" data-status={i.status} data-decision={i.approval_decision ?? ""}>
                      <td><StatusBadge value={o.tone} label={o.label} /></td>
                      <td>
                        {i.platform ? platformLabel(i.platform) : "—"} <code title={i.channel_id}>{i.channel_id}</code>
                      </td>
                      <td className="nowrap">{i.window.join(" to ") || "—"}</td>
                      <td>{i.coverage_ratio === null || i.coverage_ratio === undefined ? "—" : `${Math.round(i.coverage_ratio * 100)}%`}</td>
                      <td className="muted">
                        {i.status === "AWAITING_APPROVAL" ? (
                          <>
                            snapshot <code title={i.snapshot_id ?? ""}>{shortId(i.snapshot_id)}</code> · {countText(c?.accepted)} accepted · {countText(c?.missing)} missing · {countText(c?.stale)} stale
                            {(i.refresh_tickets?.length ?? 0) > 0 ? ` · ${i.refresh_tickets?.length} refresh ticket(s)` : ""}
                          </>
                        ) : (
                          i.failure_message ?? i.failure_code ?? "—"
                        )}
                      </td>
                      <td className="nowrap"><time dateTime={i.created_at ?? undefined}>{formatUtc(i.created_at)}</time></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}

function ChannelPicker({ channels, value, onChange }: { channels: ChannelOption[]; value: string; onChange: (id: string) => void }) {
  return (
    <div className="field">
      <label htmlFor="evidence-channel">Channel</label>
      <select id="evidence-channel" className="select" value={value} onChange={(e) => onChange(e.target.value)} data-testid="evidence-channel">
        {channels.map((c) => (
          <option key={c.channel_id} value={c.channel_id}>
            {platformLabel(c.platform)} · {c.label}
          </option>
        ))}
      </select>
    </div>
  );
}

function ConnectedEvidence() {
  const brands = useSandbox<BrandList>("connected-sandbox", sandboxApi.brands);
  const channelsState = useSandbox<ChannelList>("connected-sandbox", sandboxApi.channels);
  const [brandId, setBrandId] = useState("");
  const [channelId, setChannelId] = useState("");
  const brand = brandId || brands.state.data?.items[0]?.brand_id || "";
  const channels: ChannelOption[] = (channelsState.state.data?.items ?? [])
    .filter((c) => c.brand_id === brand && c.planning_scope && (c.platform === "whatsapp" || c.platform === "youtube"))
    .map((c) => ({ channel_id: c.channel_id, label: c.label, platform: c.platform as EvidencePlatform }));
  const linked = useLinkedVariant(ALL_W04_VARIANTS);
  const channel = channels.find((c) => c.channel_id === channelId) ?? channels.find((c) => W04_VARIANTS[c.platform].some((v) => v === linked)) ?? channels[0] ?? null;
  const platform = channel?.platform ?? null;
  const loadDefs = useCallback(() => (platform ? sandboxApi.evidenceDefinitions(platform) : Promise.resolve(null)), [platform]);
  const defs = useSandbox<EvidenceDefinitionsOut | null>("connected-sandbox", loadDefs);
  const loadList = useCallback(
    () => (brand ? sandboxApi.evidenceSnapshots(brand) : Promise.resolve<ManualEvidenceList>({ items: [], next_cursor: null })),
    [brand],
  );
  const list = useSandbox<ManualEvidenceList>("connected-sandbox", loadList);
  const retryAll = useRetryAll(brands.retry, channelsState.retry, defs.retry, list.retry);
  const failed = [brands, channelsState, defs, list].find((s) => s.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !channelsState.state.data || !list.state.data || defs.state.status !== "ok") {
    return (
      <>
        <Header />
        <LoadingState label="Loading manual evidence…" rows={3} kpis={4} />
      </>
    );
  }
  const items = list.state.data.items;
  const pending = items.filter((i) => outcomeOf(i).tone === "pending").length;
  const approved = items.filter((i) => i.approval_decision === "GO").length;
  const stopped = items.filter((i) => i.status !== "AWAITING_APPROVAL").length;
  const refresh = sumReportedLengths(items.map((i) => i.refresh_tickets)); // Mission 40 PB: never a partial sum
  const d = defs.state.data && defs.state.data.platform === platform ? defs.state.data : null;
  return (
    <>
      <Header onRefresh={list.refresh} />
      <div className="stack">
        <div className="grid grid-2">
          {brands.state.data.items.length > 1 && (
            <div className="field">
              <label htmlFor="evidence-brand">Brand</label>
              <select id="evidence-brand" className="select" value={brand} data-testid="evidence-brand"
                onChange={(e) => { setBrandId(e.target.value); setChannelId(""); }}>
                {brands.state.data.items.map((b) => <option key={b.brand_id} value={b.brand_id}>{b.name ?? b.brand_id}</option>)}
              </select>
            </div>
          )}
          {channels.length > 0 && channel && <ChannelPicker channels={channels} value={channel.channel_id} onChange={setChannelId} />}
        </div>
        <div className="grid grid-kpi">
          <KpiCard label="Pending human approval" value={pending} note="Snapshots wait for an independent approver" icon="clock" tone={pending ? "amber" : ""} testId="kpi-evidence-pending" />
          <KpiCard label="Approved snapshots" value={approved} note="Manual evidence, never live data" icon="check" testId="kpi-evidence-approved" />
          <KpiCard label="Blocked or held" value={stopped} note="Recorded with their reasons" icon="ban" testId="kpi-evidence-stopped" />
          <KpiCard label="Refresh tickets" value={countText(refresh)} note="Stale readings to re-read" icon="refresh" testId="kpi-evidence-refresh" />
        </div>
        {!channel ? (
          <EmptyState icon="platforms" title="No WhatsApp or YouTube channel in planning scope" testId="evidence-no-channel">
            Manual evidence is defined for planning-scope WhatsApp and YouTube channels only.
          </EmptyState>
        ) : !d ? (
          <LoadingState label="Loading metric definitions…" rows={1} />
        ) : (
          <>
            <DefinitionsCard defs={d} />
            <EvidenceForm key={`${brand}:${channel.channel_id}`} brandId={brand} channel={channel} defs={d} offline={false} onDone={list.refresh} />
          </>
        )}
        <SnapshotList items={items} />
      </div>
    </>
  );
}

const noSubscribe = () => () => undefined;

function OfflineEvidence() {
  const brand = MOCK_TENANTS[0].brands[0];
  const channels: ChannelOption[] = PLATFORM_ROWS.filter(
    (r) => r.state === "PLANNING_SCOPE_LIVE_OFF" && (r.platform === "whatsapp" || r.platform === "youtube"),
  ).map((r) => ({ channel_id: `${brand.brand_id}-${r.id}`, label: r.label, platform: r.platform as EvidencePlatform }));
  const [channelId, setChannelId] = useState(channels[0]?.channel_id ?? "");
  const channel = channels.find((c) => c.channel_id === channelId) ?? channels[0];
  const defs = MOCK_EVIDENCE_DEFINITIONS[channel.platform];
  // The form's defaults depend on the current UTC time: render it on the client only (no hydration drift).
  const hydrated = useSyncExternalStore(noSubscribe, () => true, () => false);
  return (
    <>
      <Header />
      <div className="stack">
        <Notice tone="warn">
          Offline Demo Mode: the definitions below are a synthetic offline copy of the sandbox registry for {brand.label}. Evidence is filed and snapshots are stored only by the local
          backend; nothing is filed here.
        </Notice>
        <div className="grid grid-2">
          <ChannelPicker channels={channels} value={channel.channel_id} onChange={setChannelId} />
        </div>
        <DefinitionsCard defs={defs} offline />
        {hydrated ? (
          <EvidenceForm key={channel.channel_id} brandId={brand.brand_id} channel={channel} defs={defs} offline onDone={() => undefined} />
        ) : (
          <LoadingState label="Preparing the form…" rows={1} />
        )}
        <Notice tone="info">Snapshots and runs are stored by the local backend. Offline Demo Mode has none to show.</Notice>
      </div>
    </>
  );
}

export function EvidenceView({ mode }: { mode: ApiMode }) {
  return mode === "offline-demo" ? <OfflineEvidence /> : <ConnectedEvidence />;
}
