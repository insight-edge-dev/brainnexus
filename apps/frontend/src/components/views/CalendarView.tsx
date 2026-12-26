"use client";

import Link from "next/link";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type {
  BrandList,
  CalendarEntryDetail,
  CalendarEntryList,
  CalendarEntryOut,
  CalendarExecutionSummary,
  ChannelConfigItem,
  ChannelConfigList,
  PublicationJobList,
} from "../../contracts/generated";
import { MediaBadge } from "../m44/MediaBadge";
import { addDays, monthDays, monthName, monthStart } from "../../lib/calendar-days";
import { MonthGrid } from "./MonthGrid";
import { ProgressBadge } from "../m44/ProgressBadge";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { SandboxApiError, sandboxApi } from "../../lib/sandbox-client";
import { publishingApi } from "../../lib/publishing-client";
import { useRetryAll, useSandbox } from "../../lib/use-sandbox";
import { formatUtc, humanize, platformLabel, shortId } from "../../lib/format";
import { Icon } from "../ui/Icon";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyState, KpiCard, LoadingState, Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { useLinkedVariant } from "../forms/VariantField";
import { countText } from "../../lib/reported";

/** Labels never suggest that anything was published: the furthest state is a *prepared* schedule. */
export const ENTRY_STATUS_LABEL: Record<string, string> = {
  PROPOSED: "Proposed",
  PLANNED: "Planned",
  DRAFTING: "Drafting",
  AWAITING_APPROVAL: "Awaiting approval",
  APPROVED: "Approved",
  REJECTED: "Rejected",
  SCHEDULE_PREPARED: "Prepared — not published",
  CANCELLED: "Cancelled",
  DISCARDED: "Discarded",
};
const ACTIVE = new Set(["PROPOSED", "PLANNED", "DRAFTING", "AWAITING_APPROVAL", "APPROVED", "REJECTED", "SCHEDULE_PREPARED"]);

function newKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `k-${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

function isoDay(d: Date): string {
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`;
}

function errText(e: unknown): string {
  if (e instanceof SandboxApiError) return `${e.message} (${e.errorCode})`;
  return e instanceof Error ? e.message : "Unknown error";
}

function Header({ onRefresh }: { onRefresh?: () => void }) {
  return (
    <PageHeader
      eyebrow="Planning"
      title="Content Calendar"
      subtitle="What is planned, on which channel and when. Brain Nexus proposes topics from the approved knowledge of the brand; a person approves every piece before it gets a publishing time. Nothing is sent from this page."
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

function EntryBadge({ status }: { status: string }) {
  return <StatusBadge value={status} label={ENTRY_STATUS_LABEL[status] ?? humanize(status)} />;
}

/** W13 proposal counts exactly as reported; an absent count reads "not reported", never 0. */
export function calendarProposalCounts(ex: CalendarExecutionSummary): string {
  return `excluded ${countText(ex.excluded_count)}, unfilled slots ${countText(ex.unfilled_count)}`;
}

function ExecutionOutcome({ ex }: { ex: CalendarExecutionSummary }) {
  const tone = ex.status === "HELD" || ex.status === "FAILED" || ex.status === "DENIED" ? "warn" : "info";
  return (
    <Notice tone={tone} icon="workflows">
      <span data-testid="calendar-outcome">
        {ex.spec_workflow_id ?? "Central Brain"} · <StatusBadge value={ex.status} label={ex.status === "PREPARED" ? "Prepared — not published" : undefined} /> ·
        execution <span className="mono">{shortId(ex.execution_id)}</span>
        {ex.entry_ids && ex.entry_ids.length > 0 && <> · {ex.entry_ids.length} entries proposed ({calendarProposalCounts(ex)})</>}
        {ex.failure_message && <> · {ex.failure_message}</>}
        {ex.approval_id && ex.status === "AWAITING_APPROVAL" && <> · <Link href="/approvals">Decide in Approvals →</Link></>}
      </span>
      {ex.notes && ex.notes.length > 0 && (
        <ul className="small muted mt-1">
          {ex.notes.slice(0, 6).map((n) => <li key={n}>{n}</li>)}
        </ul>
      )}
    </Notice>
  );
}

function PlanPanel({ brandId, start, onDone }: { brandId: string; start: string; onDone: () => void }) {
  const ids = { horizon: useId(), research: useId() };
  const [horizon, setHorizon] = useState(7);
  const [research, setResearch] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<CalendarExecutionSummary | null>(null);

  async function submit() {
    setBusy(true);
    setError(null);
    const lines = research.split("\n").map((l) => l.trim()).filter((l) => l.length >= 3).slice(0, 20);
    try {
      const ex = await sandboxApi.planCalendar(
        {
          brand_id: brandId,
          start_date: start,
          horizon_days: horizon,
          research_inputs: lines.map((text, i) => ({
            input_id: `ui-${i + 1}`,
            kind: "topic_request" as const,
            text: text.slice(0, 500),
            source_ref: "operator:calendar-ui",
            synthetic: true,
          })),
        },
        newKey(),
      );
      setResult(ex);
      onDone();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" data-testid="calendar-plan">
      <div className="card-head">
        <div>
          <h2>Propose a plan</h2>
          <p>Opportunities come from approved brand knowledge and the topic requests you enter. No market data is fetched or invented.</p>
        </div>
      </div>
      <div className="card-body stack">
        <div className="grid grid-2">
          <div className="field">
            <label htmlFor={ids.horizon}>Horizon from {start}</label>
            <select id={ids.horizon} className="select" value={horizon} onChange={(e) => setHorizon(Number(e.target.value))} disabled={busy}>
              <option value={7}>7 days</option>
              <option value={14}>14 days</option>
            </select>
            <span className="field-hint">All 10 authorized channels (7 WhatsApp + 3 YouTube)</span>
          </div>
          <div className="field">
            <label htmlFor={ids.research}>Topic requests (optional, one per line)</label>
            <textarea id={ids.research} className="textarea" rows={3} maxLength={4000} value={research} onChange={(e) => setResearch(e.target.value)} disabled={busy}
              placeholder="Caller-supplied and unverified; instruction-like text is dropped" />
          </div>
        </div>
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !brandId} data-testid="plan-button">
            <Icon name="zap" size={14} /> {busy ? "Planning…" : "Propose plan"}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {result && <ExecutionOutcome ex={result} />}
      </div>
    </section>
  );
}

const ENTRY_FORMATS: Record<string, { value: "text_post" | "short_video" | "long_video" | "static_post" | "carousel"; label: string }[]> = {
  whatsapp: [
    { value: "text_post", label: "Text post" },
    { value: "static_post", label: "Static image post" },
    { value: "carousel", label: "Image sequence / carousel" },
  ],
  youtube: [
    { value: "short_video", label: "Short video" },
    { value: "long_video", label: "Long-form video" },
    { value: "static_post", label: "Community image" },
    { value: "carousel", label: "Multi-image post" },
  ],
};

const ALL_ENTRY_FORMATS = [...new Set(Object.values(ENTRY_FORMATS).flatMap((l) => l.map((f) => f.value as string)))];

/** Manual entry: a human picks the channel, slot, topic and format. Drafting runs W12, W09, W08 or W10 later. */
function AddEntryPanel({ brandId, start, config, onDone }: { brandId: string; start: string; config: ChannelConfigItem[]; onDone: () => void }) {
  const ids = { channel: useId(), date: useId(), slot: useId(), topic: useId(), format: useId() };
  const [channelId, setChannelId] = useState("");
  const [day, setDay] = useState(start);
  const [slot, setSlot] = useState("10:00");
  const [topic, setTopic] = useState("");
  const linked = useLinkedVariant(ALL_ENTRY_FORMATS); // `?variant=long_video` from the Central Brain page
  const [format, setFormat] = useState<string>(linked);
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    if (linked) panel.current?.scrollIntoView({ block: "center" });
  }, [linked]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<CalendarEntryOut | null>(null);
  const offers = (c: ChannelConfigItem) => (ENTRY_FORMATS[c.platform] ?? []).some((f) => f.value === linked);
  const channel = config.find((c) => c.channel_id === channelId) ?? config.find(offers) ?? config[0] ?? null;
  const formats = ENTRY_FORMATS[channel?.platform ?? ""] ?? [];
  const fmt = formats.find((f) => f.value === format) ?? formats[0] ?? null;

  async function submit() {
    if (!channel || !fmt) return;
    setBusy(true);
    setError(null);
    try {
      const e = await sandboxApi.createCalendarEntry(
        { brand_id: brandId, channel_id: channel.channel_id, planned_date: day, slot_local: slot.slice(0, 5), topic: topic.trim(), format: fmt.value },
        newKey(),
      );
      setCreated(e);
      setTopic("");
      onDone();
    } catch (err) {
      setError(errText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card" data-testid="calendar-add-entry" ref={panel}>
      <div className="card-head">
        <div>
          <h2>Add an entry</h2>
          <p>For a picture or a carousel this step writes the text and the picture plan; the pictures themselves are made by a production run.</p>
        </div>
      </div>
      <div className="card-body stack">
        <div className="grid grid-2">
          <div className="field">
            <label htmlFor={ids.channel}>Channel</label>
            <select id={ids.channel} className="select" value={channel?.channel_id ?? ""} onChange={(e) => { setChannelId(e.target.value); setFormat(""); }} disabled={busy}>
              {config.map((c) => <option key={c.channel_id} value={c.channel_id}>{platformLabel(c.platform)} · {c.label ?? c.channel_id}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor={ids.format}>Format</label>
            <select id={ids.format} className="select" value={fmt?.value ?? ""} onChange={(e) => setFormat(e.target.value)} disabled={busy} data-testid="entry-format">
              {formats.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor={ids.date}>Date</label>
            <input id={ids.date} className="input" type="date" value={day} onChange={(e) => e.target.value && setDay(e.target.value)} disabled={busy} />
          </div>
          <div className="field">
            <label htmlFor={ids.slot}>Local time ({channel?.timezone ?? "channel timezone"})</label>
            <input id={ids.slot} className="input" type="time" value={slot} onChange={(e) => setSlot(e.target.value)} disabled={busy} />
          </div>
          <div className="field span-2">
            <label htmlFor={ids.topic}>Topic</label>
            <input id={ids.topic} className="input" type="text" maxLength={200} value={topic} onChange={(e) => setTopic(e.target.value)} disabled={busy}
              placeholder="e.g. Risk management for forex beginners (educational; no signals or promises)" />
          </div>
        </div>
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !brandId || !channel || topic.trim().length < 3} data-testid="add-entry-button">
            <Icon name="calendar" size={14} /> {busy ? "Adding…" : "Add entry"}
          </button>
        </div>
        {error && <Notice tone="bad">{error}</Notice>}
        {created && (
          <Notice tone="info" icon="calendar">
            Added {created.topic} · {created.workflow_id} · {humanize(created.format)} · {ENTRY_STATUS_LABEL[created.status] ?? created.status}. Open it in the grid to draft it.
          </Notice>
        )}
      </div>
    </section>
  );
}

function EntryDetail({ entryId, onChanged, onClose }: { entryId: string; onChanged: () => void; onClose: () => void }) {
  const ids = { date: useId(), slot: useId(), tz: useId() };
  const [detail, setDetail] = useState<CalendarEntryDetail | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<CalendarExecutionSummary | null>(null);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [move, setMove] = useState<{ date: string; slot: string; tz: string } | null>(null);

  const load = useCallback(() => {
    sandboxApi.calendarEntry(entryId).then(
      (d) => {
        setDetail(d);
        setLoadError(null);
      },
      (e: unknown) => setLoadError(errText(e)),
    );
  }, [entryId]);
  useEffect(() => {
    load();
  }, [load]);

  async function act(fn: () => Promise<{ execution?: CalendarExecutionSummary | null } | unknown>) {
    setBusy(true);
    setError(null);
    try {
      const r = await fn();
      const ex = (r as { execution?: CalendarExecutionSummary | null })?.execution;
      if (ex) setOutcome(ex);
      load();
      onChanged();
    } catch (e) {
      setError(errText(e));
      load();
    } finally {
      setBusy(false);
    }
  }

  if (loadError) return <Notice tone="bad">{loadError}</Notice>;
  if (!detail) return <LoadingState label="Loading entry…" rows={1} />;
  const e = detail.entry;
  const prepared = detail.schedules.find((s) => s.state === "PREPARED");
  const canMove = ACTIVE.has(e.status) && e.status !== "DRAFTING";
  return (
    <section className="card" data-testid="calendar-detail" data-status={e.status}>
      <div className="card-head">
        <div>
          <h2>{e.topic}</h2>
          <p>
            {platformLabel(e.platform)} · <span className="mono">{e.channel_id}</span> · {e.planned_date} {e.slot_local} {e.timezone}
            {e.scheduled_at_utc ? ` (${formatUtc(e.scheduled_at_utc)})` : ""} · {e.workflow_id} · {humanize(e.format)} · P{e.priority}
          </p>
        </div>
        <div className="row">
          <EntryBadge status={e.status} />
          <ProgressBadge p={e.publication_progress} />
          <button type="button" className="btn btn-sm btn-ghost" onClick={onClose} aria-label="Close entry"><Icon name="x" size={14} /></button>
        </div>
      </div>
      <div className="card-body stack">
        <p className="small muted">
          {e.angle ? `Angle: ${e.angle} · ` : ""}Category: {e.category} · source {e.source}
          {e.financial ? " · financial topic (L4 human approval)" : ""} · version {e.version} {e.media_status ? <MediaBadge of={e} long /> : <SyntheticLabel />}
        </p>
        {e.last_error && <Notice tone="warn">Last attempt: {e.last_error}</Notice>}
        {e.status === "PROPOSED" && <Notice tone="warn" icon="approvals">Waiting for the portfolio approval. <Link href="/approvals">Open Approvals →</Link></Notice>}
        {e.status === "AWAITING_APPROVAL" && <Notice tone="warn" icon="approvals">Draft is waiting for human approval. <Link href="/approvals">Open Approvals →</Link></Notice>}
        {prepared && (
          <Notice tone="info" icon="lock">
            <span data-testid="prepared-schedule">
              Schedule prepared for {formatUtc(prepared.scheduled_at_utc)} ({prepared.local_time} {prepared.timezone}) · state {prepared.state} ·
              publish state <strong>{prepared.publish_state}</strong>. Nothing has been sent: live publishing is OFF and the retry plan is not armed.
            </span>
          </Notice>
        )}
        <div className="btn-row">
          {(e.status === "PLANNED" || e.status === "REJECTED") && (
            <button type="button" className="btn btn-primary btn-sm" disabled={busy} data-testid="generate-button"
              onClick={() => act(() => sandboxApi.generateEntry(e.entry_id, newKey()))}>
              <Icon name="studio" size={14} /> {busy ? "Working…" : `Draft with ${e.workflow_id}`}
            </button>
          )}
          {e.status === "APPROVED" && (
            <button type="button" className="btn btn-primary btn-sm" disabled={busy} data-testid="schedule-button"
              onClick={() => act(() => sandboxApi.scheduleEntry(e.entry_id, newKey()))}>
              <Icon name="clock" size={14} /> {busy ? "Working…" : "Prepare schedule"}
            </button>
          )}
          {prepared && (
            <button type="button" className="btn btn-sm" disabled={busy} data-testid="cancel-schedule-button"
              onClick={() => act(() => sandboxApi.cancelSchedule(prepared.intent_id, { reason: "cancelled from calendar" }, newKey()))}>
              Cancel prepared schedule
            </button>
          )}
          {canMove && (
            <button type="button" className="btn btn-sm" disabled={busy} onClick={() => setMove({ date: e.planned_date, slot: e.slot_local, tz: e.timezone })}>
              Reschedule
            </button>
          )}
          {ACTIVE.has(e.status) && (
            <button type="button" className="btn btn-sm btn-danger" disabled={busy} onClick={() => setConfirmCancel(true)} data-testid="cancel-entry-button">
              Cancel entry
            </button>
          )}
        </div>
        {move && (
          <div className="grid grid-3">
            <div className="field">
              <label htmlFor={ids.date}>Date</label>
              <input id={ids.date} className="input" type="date" value={move.date} onChange={(ev) => setMove({ ...move, date: ev.target.value })} />
            </div>
            <div className="field">
              <label htmlFor={ids.slot}>Local time</label>
              <input id={ids.slot} className="input" type="time" value={move.slot} onChange={(ev) => setMove({ ...move, slot: ev.target.value })} />
            </div>
            <div className="field">
              <label htmlFor={ids.tz}>Timezone (IANA)</label>
              <input id={ids.tz} className="input" type="text" value={move.tz} onChange={(ev) => setMove({ ...move, tz: ev.target.value })} />
            </div>
            <div className="btn-row">
              <button type="button" className="btn btn-sm btn-primary" disabled={busy}
                onClick={() => act(async () => {
                  const r = await sandboxApi.rescheduleEntry(e.entry_id, { planned_date: move.date, slot_local: move.slot.slice(0, 5), timezone: move.tz, expected_version: e.version }, newKey());
                  setMove(null);
                  return r;
                })}>
                Save new slot
              </button>
              <button type="button" className="btn btn-sm btn-ghost" onClick={() => setMove(null)}>Cancel</button>
            </div>
            {e.status === "SCHEDULE_PREPARED" && <p className="small muted">Rescheduling supersedes the prepared schedule; prepare it again afterwards.</p>}
          </div>
        )}
        {error && <Notice tone="bad">{error}</Notice>}
        {outcome && <ExecutionOutcome ex={outcome} />}
        <details>
          <summary className="small muted" style={{ cursor: "pointer" }}>History ({detail.events.length} events, append-only)</summary>
          <ol className="steps mt-1" data-testid="calendar-events">
            {detail.events.map((ev) => (
              <li key={ev.event_id} className="step">
                <div>
                  <div className="step-name">{humanize(ev.kind)}{ev.to_status ? ` → ${ENTRY_STATUS_LABEL[ev.to_status] ?? ev.to_status}` : ""}</div>
                  <div className="step-meta">{ev.actor_id} · {formatUtc(ev.created_at)}</div>
                </div>
              </li>
            ))}
          </ol>
        </details>
      </div>
      {confirmCancel && (
        <ConfirmDialog
          title="Cancel this calendar entry?"
          confirmLabel="Cancel entry"
          confirmTone="danger"
          busy={busy}
          onCancel={() => setConfirmCancel(false)}
          onConfirm={() => {
            setConfirmCancel(false);
            act(() => sandboxApi.cancelEntry(e.entry_id, { reason: "cancelled from calendar" }, newKey()));
          }}
        >
          The entry and any prepared schedule are cancelled. The history stays in the append-only trail.
        </ConfirmDialog>
      )}
    </section>
  );
}

function ConfigPanel({ brandId, config, onSaved }: { brandId: string; config: ChannelConfigItem[]; onSaved: () => void }) {
  const ids = { tz: useId(), ppw: useId(), slots: useId(), gap: useId() };
  const [editing, setEditing] = useState<ChannelConfigItem | null>(null);
  const [form, setForm] = useState({ tz: "", ppw: 0, slots: "", gap: 60 });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function edit(c: ChannelConfigItem) {
    setEditing(c);
    setError(null);
    setForm({ tz: c.timezone, ppw: c.posts_per_week, slots: c.slots.join(", "), gap: c.min_gap_minutes });
  }
  async function save() {
    if (!editing) return;
    setBusy(true);
    setError(null);
    try {
      await sandboxApi.updateCalendarConfig(brandId, editing.channel_id, {
        timezone: form.tz.trim(),
        posts_per_week: form.ppw,
        slots: form.slots.split(",").map((s) => s.trim()).filter(Boolean),
        min_gap_minutes: form.gap,
      });
      setEditing(null);
      onSaved();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2>Posting frequency</h2>
          <p>Per channel. Until you save your own, the usual values are used.</p>
        </div>
      </div>
      <div className="table-wrap">
        <table data-testid="calendar-config">
          <caption>Channel posting configuration</caption>
          <thead>
            <tr>
              <th scope="col">Channel</th>
              <th scope="col">Timezone</th>
              <th scope="col" className="num">Posts / week</th>
              <th scope="col">Slots</th>
              <th scope="col" className="num">Min gap</th>
              <th scope="col">Source</th>
              <th scope="col"><span className="sr-only">Edit</span></th>
            </tr>
          </thead>
          <tbody>
            {config.map((c) => (
              <tr key={c.channel_id} data-testid="config-row" data-platform={c.platform}>
                <th scope="row">
                  <span className="row"><Icon name={c.platform === "youtube" ? "youtube" : "whatsapp"} size={14} /> {c.label ?? c.channel_id}</span>
                  <span className="cell-sub mono">{c.channel_id}</span>
                </th>
                <td>{c.timezone}</td>
                <td className="num">{c.posts_per_week}</td>
                <td className="mono">{c.slots.join(", ")}</td>
                <td className="num">{c.min_gap_minutes} min</td>
                <td>{c.source === "configured" ? `configured by ${c.updated_by}` : "usual values"}</td>
                <td><button type="button" className="btn btn-sm btn-ghost" onClick={() => edit(c)}>Edit</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {editing && (
        <div className="card-body stack">
          <h3>Edit {editing.label ?? editing.channel_id}</h3>
          <div className="grid grid-2">
            <div className="field">
              <label htmlFor={ids.tz}>Timezone (IANA)</label>
              <input id={ids.tz} className="input" value={form.tz} onChange={(e) => setForm({ ...form, tz: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor={ids.ppw}>Posts per week (0–21)</label>
              <input id={ids.ppw} className="input" type="number" min={0} max={21} value={form.ppw} onChange={(e) => setForm({ ...form, ppw: Number(e.target.value) })} />
            </div>
            <div className="field">
              <label htmlFor={ids.slots}>Slots (HH:MM, comma separated)</label>
              <input id={ids.slots} className="input" value={form.slots} onChange={(e) => setForm({ ...form, slots: e.target.value })} />
            </div>
            <div className="field">
              <label htmlFor={ids.gap}>Minimum gap between posts (minutes)</label>
              <input id={ids.gap} className="input" type="number" min={0} max={1440} value={form.gap} onChange={(e) => setForm({ ...form, gap: Number(e.target.value) })} />
            </div>
          </div>
          <div className="btn-row">
            <button type="button" className="btn btn-primary btn-sm" onClick={save} disabled={busy}>{busy ? "Saving…" : "Save"}</button>
            <button type="button" className="btn btn-sm btn-ghost" onClick={() => setEditing(null)}>Cancel</button>
          </div>
          {error && <Notice tone="bad">{error}</Notice>}
        </div>
      )}
    </section>
  );
}

/** Publications planned for this week, also those of pieces without a calendar entry. A plan is not a publication. */
function PlannedPublications({ brandId, from, to, month }: { brandId: string; from: string; to: string; month: boolean }) {
  const load = useCallback(() => (brandId ? publishingApi.jobs({ brand_id: brandId, limit: 500 }) : Promise.resolve({ items: [] })), [brandId]);
  const { state } = useSandbox<PublicationJobList>("connected-sandbox", load);
  const rows = (state.data?.items ?? [])
    .filter((j) => j.not_before && j.not_before.slice(0, 10) >= from && j.not_before.slice(0, 10) <= to)
    .sort((a, b) => (a.not_before ?? "").localeCompare(b.not_before ?? ""));
  return (
    <section className="card" data-testid="calendar-publications" aria-labelledby="calendar-publications-h">
      <div className="card-head">
        <div>
          <h2 id="calendar-publications-h">Publications planned for this {month ? "month" : "week"}</h2>
          <p>Approved pieces with a planned time (UTC). Nothing goes out by itself: people release each one by hand.</p>
        </div>
      </div>
      <div className="card-body">
        {state.error ? <Notice tone="warn">The planned publications could not be read. {errText(state.error)}</Notice> : null}
        {!state.data && !state.error ? <p className="small muted" role="status">Loading the planned publications…</p> : null}
        {state.data && !rows.length ? <p className="small muted" style={{ margin: 0 }}>No publication is planned for this {month ? "month" : "week"}.</p> : null}
        {rows.length ? (
          <ul className="list" style={{ margin: 0, padding: 0 }}>
            {rows.map((j) => (
              <li key={j.job_id} className="list-row" data-testid="calendar-publication">
                <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>
                  {formatUtc(j.not_before)} · {platformLabel(j.platform)} · {String(j.content.title ?? j.content.text ?? "").slice(0, 90) || humanize(j.format)}
                </span>
                <ProgressBadge p={j.progress} />
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    </section>
  );
}

/** Every channel with something in it; without any, the first of each platform. The rest open on request. */
export function shownRows(config: ChannelConfigList["items"], entries: CalendarEntryList["items"], all: boolean): ChannelConfigList["items"] {
  if (all) return config;
  const used = config.filter((c) => entries.some((e) => e.channel_id === c.channel_id));
  return used.length ? used : config.filter((c, i) => config.findIndex((x) => x.platform === c.platform) === i);
}

function WeekGrid({ days, config, entries, selected, onSelect }: {
  days: string[];
  config: ChannelConfigItem[];
  entries: CalendarEntryOut[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const byCell = useMemo(() => {
    const m = new Map<string, CalendarEntryOut[]>();
    for (const e of entries) {
      const k = `${e.channel_id}|${e.planned_date}`;
      m.set(k, [...(m.get(k) ?? []), e]);
    }
    for (const list of m.values()) list.sort((a, b) => a.slot_local.localeCompare(b.slot_local));
    return m;
  }, [entries]);
  return (
    <div className="table-wrap">
      <table data-testid="calendar-grid">
        <caption>Calendar entries by channel and day (local slot times)</caption>
        <thead>
          <tr>
            <th scope="col">Channel</th>
            {days.map((d) => <th scope="col" key={d} className="nowrap">{d}</th>)}
          </tr>
        </thead>
        <tbody>
          {config.map((c) => (
            <tr key={c.channel_id} data-testid="calendar-channel-row" data-platform={c.platform}>
              <th scope="row" className="nowrap">
                <span className="row"><Icon name={c.platform === "youtube" ? "youtube" : "whatsapp"} size={14} /> {c.label ?? c.channel_id}</span>
              </th>
              {days.map((d) => (
                <td key={d} style={{ verticalAlign: "top", minWidth: 120 }}>
                  {(byCell.get(`${c.channel_id}|${d}`) ?? []).map((e) => (
                    <button
                      key={e.entry_id}
                      type="button"
                      className={`btn btn-sm ${selected === e.entry_id ? "btn-primary" : "btn-ghost"}`}
                      style={{ display: "block", width: "100%", textAlign: "left", whiteSpace: "normal", marginBottom: 4, opacity: ACTIVE.has(e.status) ? 1 : 0.55 }}
                      onClick={() => onSelect(e.entry_id)}
                      data-testid="calendar-entry"
                      data-status={e.status}
                    >
                      <span className="mono small">{e.slot_local}</span> {e.topic}
                      <span style={{ display: "block", marginTop: 2 }}><EntryBadge status={e.status} /> {e.media_status ? <MediaBadge of={e} /> : null} <ProgressBadge p={e.publication_progress} /></span>
                    </button>
                  ))}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ConnectedCalendar() {
  const [today] = useState(() => isoDay(new Date()));
  const [start, setStart] = useState(today);
  const [month, setMonth] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const brands = useSandbox<BrandList>("connected-sandbox", sandboxApi.brands);
  const [brandId, setBrandId] = useState("");
  const [all, setAll] = useState(false);
  const brand = brandId || brands.state.data?.items[0]?.brand_id || "";
  const days = useMemo(() => Array.from({ length: 7 }, (_, i) => addDays(start, i)), [start]);

  const [from, to] = useMemo(() => {
    const d = month ? monthDays(start) : [start, addDays(start, 6)];
    return [d[0], d[d.length - 1]];
  }, [month, start]);
  const move = (n: number) => setStart(month ? monthStart(start, n) : addDays(start, 7 * n));
  const loadEntries = useCallback(
    () => (brand ? sandboxApi.calendarEntries(brand, from, to) : Promise.resolve<CalendarEntryList>({ items: [], counts: {}, next_cursor: null })),
    [brand, from, to],
  );
  const loadConfig = useCallback(
    () => (brand ? sandboxApi.calendarConfig(brand) : Promise.resolve<ChannelConfigList>({ items: [] })),
    [brand],
  );
  const entries = useSandbox<CalendarEntryList>("connected-sandbox", loadEntries);
  const config = useSandbox<ChannelConfigList>("connected-sandbox", loadConfig);
  const retryAll = useRetryAll(brands.retry, entries.retry, config.retry);
  const refreshAll = useRetryAll(entries.refresh, config.refresh);

  const failed = [brands, entries, config].find((s) => s.state.status === "error");
  if (failed?.state.error) {
    return (
      <>
        <Header />
        <ConnectionError error={failed.state.error} onRetry={retryAll} />
      </>
    );
  }
  if (!brands.state.data || !entries.state.data || !config.state.data) {
    return (
      <>
        <Header />
        <LoadingState label="Loading calendar…" rows={3} kpis={4} />
      </>
    );
  }
  const items = entries.state.data.items;
  const count = (s: string) => items.filter((e) => e.status === s).length;
  return (
    <>
      <Header onRefresh={refreshAll} />
      <div className="stack">
        <Notice tone="info" icon="lock">
          This page plans. Nothing is sent from it, also not a piece with a publishing time.
        </Notice>
        <div className="grid grid-kpi">
          <KpiCard label={month ? "Entries this month" : "Entries this week"} value={items.filter((e) => ACTIVE.has(e.status)).length} note={`${from} → ${to}`} icon="calendar" />
          <KpiCard label="Waiting for a decision" value={count("PROPOSED") + count("AWAITING_APPROVAL")} note="A plan or a draft" icon="approvals" tone="amber" />
          <KpiCard label="Approved" value={count("APPROVED")} note="Ready for a publishing time" icon="check" tone="green" />
          <KpiCard label="Prepared — not published" value={count("SCHEDULE_PREPARED")} note="Time is set; publishing is off" icon="lock" testId="kpi-prepared" />
        </div>

        <section className="card">
          <div className="card-head">
            <div>
              <h2>{month ? monthName(start) : `Week of ${start}`}</h2>
              <p>WhatsApp and YouTube. Times are the local times of each channel.</p>
            </div>
            <div className="row">
              <div className="tabs" role="group" aria-label="What to show">
                <button type="button" className="tab" aria-pressed={!month} onClick={() => setMonth(false)} data-testid="calendar-week-tab">Week</button>
                <button type="button" className="tab" aria-pressed={month} onClick={() => setMonth(true)} data-testid="calendar-month-tab">Month</button>
              </div>
              {brands.state.data.items.length > 1 && (
                <select className="select" aria-label="Brand" value={brand} onChange={(e) => { setBrandId(e.target.value); setSelected(null); }}>
                  {brands.state.data.items.map((b) => <option key={b.brand_id} value={b.brand_id}>{b.name}</option>)}
                </select>
              )}
              <button type="button" className="btn btn-sm" onClick={() => move(-1)} aria-label={month ? "Previous month" : "Previous week"}>←</button>
              <input className="input" type="date" style={{ width: "10.5rem" }} aria-label={month ? "A day of the month" : "Week start"} value={start} onChange={(e) => e.target.value && setStart(e.target.value)} />
              <button type="button" className="btn btn-sm" onClick={() => move(1)} aria-label={month ? "Next month" : "Next week"}>→</button>
            </div>
          </div>
          {config.state.data.items.length === 0 ? (
            <EmptyState icon="calendar" title="No channels yet">This brand has no WhatsApp or YouTube channel to plan for. Connect one under Platforms &amp; Channels.</EmptyState>
          ) : month ? (
            <MonthGrid day={start} today={today} entries={items} selected={selected} onSelect={setSelected} />
          ) : (
            <>
              <WeekGrid days={days} config={shownRows(config.state.data.items, items, all)} entries={items} selected={selected} onSelect={setSelected} />
              <label className="check-row small card-pad">
                <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} data-testid="calendar-all" /> Show the empty channels too ({config.state.data.items.length} in all)
              </label>
            </>
          )}
          {items.length === 0 && <p className="small muted card-pad">Nothing is planned here yet. Let Brain Nexus propose a plan below, or add an entry yourself.</p>}
        </section>

        <PlannedPublications brandId={brand} from={from} to={to} month={month} />
        {selected && <EntryDetail key={selected} entryId={selected} onChanged={refreshAll} onClose={() => setSelected(null)} />}
        <PlanPanel brandId={brand} start={start} onDone={refreshAll} />
        <AddEntryPanel brandId={brand} start={start} config={config.state.data.items} onDone={refreshAll} />
        <ConfigPanel brandId={brand} config={config.state.data.items} onSaved={refreshAll} />
      </div>
    </>
  );
}

export function CalendarView({ mode }: { mode: ApiMode }) {
  if (mode === "offline-demo") {
    return (
      <>
        <Header />
        <Notice tone="warn">The offline demonstration has no calendar.</Notice>
      </>
    );
  }
  return <ConnectedCalendar />;
}
