"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import type {
  ActiveTimes,
  ActiveTimesList,
  BrandList,
  CalendarEntryDetail,
  CalendarEntryList,
  CalendarEntryOut,
  CalendarExecutionSummary,
  CalendarPage,
  ChannelConfigItem,
  ChannelConfigList,
  ContextResponse,
  FormatSettingView,
  FormatSettingsView,
  PublicationJobList,
  PublicationJobView,
} from "../../contracts/generated";
import { FormatLimits, LimitNotice, limitAt } from "../m45/FormatLimits";
import { PhoneFold } from "../m45/PhoneFold";
import { PlanningEntries } from "../m45/PlanningEntries";
import { TopicQueue } from "../topics/TopicQueue";
import { LifecycleBadge } from "../m44/LifecycleBadge";
import { MediaBadge } from "../m44/MediaBadge";
import { addDays, monthDays, monthName, monthStart } from "../../lib/calendar-days";
import { ACTIVE } from "../../lib/calendar-week";
import { NO_FILTER, STANDS, VIEWS, ZONES, clockIn, matches, myZone, shownAt, writeAddress, type EntryFilter, type View, type Zone } from "../../lib/calendar-view";
import { ROLE_REQUIREMENTS, roleBlock } from "../../lib/roles";
import { FilterRow, FilterSelect } from "../ui/kit";
import { CalendarList, EntryWarnings, type Placed } from "./CalendarList";
import { MonthGrid } from "./MonthGrid";
import { MoveEntry, SlotMeaning } from "./MoveEntry";
import { ProgressBadge } from "../m44/ProgressBadge";
import { SyntheticLabel } from "../SyntheticLabel";
import { ConnectionError } from "../ConnectionError";
import { SandboxApiError, sandboxApi } from "../../lib/sandbox-client";
import { publishingApi } from "../../lib/publishing-client";
import { useRetryAll, useSandbox, type SandboxState } from "../../lib/use-sandbox";
import { formatUtc, humanize, platformLabel, shortId } from "../../lib/format";
import { Icon } from "../ui/Icon";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyState, KpiCard, LoadingState, Notice, PageHeader, StatusBadge } from "../ui/primitives";
import { withKind } from "../../lib/property-kind";
import { WHOLE_BRAND, YOUR_PROPERTY } from "../forms/shared";
import { useLinkedVariant } from "../forms/VariantField";
import { countText } from "../../lib/reported";
import { AppName } from "../shell/Look";
import { SeasonMark, useSeasons, type Seasons } from "../m45/Season";
import "../m45/calendar.css";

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
      subtitle={<>What is planned, on which channel and when. <AppName /> proposes topics from the approved knowledge of the brand; a person approves every piece before it gets a publishing time. Nothing is sent from this page.</>}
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

/** What stopped stands in the calendar as in the content list, not as a draft that waits for somebody. */
function EntryBadge({ e }: { e: CalendarEntryOut }) {
  return e.stopped ? <LifecycleBadge status={e.stopped.status} label={e.stopped.label} /> : <StatusBadge value={e.status} label={ENTRY_STATUS_LABEL[e.status] ?? humanize(e.status)} />;
}

/** W13 proposal counts exactly as reported; an absent count reads "not reported", never 0. */
export function calendarProposalCounts(ex: CalendarExecutionSummary): string {
  return `excluded ${countText(ex.excluded_count)}, unfilled slots ${countText(ex.unfilled_count)}`;
}

function ExecutionOutcome({ ex }: { ex: CalendarExecutionSummary }) {
  const tone = ex.status === "HELD" || ex.status === "FAILED" || ex.status === "DENIED" ? "warn" : "info";
  return (
    <Notice tone={tone} icon="workflows">
      <span data-testid="calendar-outcome" data-workflow={ex.spec_workflow_id ?? undefined}>
        Central Brain · <StatusBadge value={ex.status} label={ex.status === "PREPARED" ? "Prepared — not published" : undefined} /> ·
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

/** For which page or channel of the brand the work is (TR01-01). With only one there is nothing to choose. */
function PagePick({ pages, value, busy, onPick, testId }: { pages: CalendarPage[]; value: string; busy: boolean; onPick: (id: string) => void; testId: string }) {
  const id = useId();
  if (pages.length < 2) return null;
  const now = pages.find((p) => p.property_id === value);
  return (
    <div className="field">
      <label htmlFor={id}>For which page or channel</label>
      <select id={id} className="select" value={value} disabled={busy} data-testid={testId} onChange={(e) => onPick(e.target.value)}>
        <option value="">Choose…</option>
        {pages.map((p) => <option key={p.property_id} value={p.property_id}>{withKind(p.name, p.kind)}</option>)}
      </select>
      {now && now.status !== "active" ? <span className="field-hint" data-testid={`${testId}-waits`}>It is not active yet: nothing is written for it before a person activates it.</span> : null}
    </div>
  );
}

function PlanPanel({ brandId, start, channels, pages, times, block, onDone }: { brandId: string; start: string; channels: ChannelConfigItem[]; pages: CalendarPage[]; times: SandboxState<ActiveTimesList>; block: string | null; onDone: () => void }) {
  const [page, setPage] = useState("");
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
          ...(page ? { property_id: page } : {}),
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
            <span className="field-hint" data-testid="calendar-plan-channels">{channels.length === 1 ? "For the one channel of this brand" : `For all ${channels.length} channels of this brand`}</span>
          </div>
          <div className="field">
            <label htmlFor={ids.research}>Topic requests (optional, one per line)</label>
            <textarea id={ids.research} className="textarea" rows={3} maxLength={4000} value={research} onChange={(e) => setResearch(e.target.value)} disabled={busy}
              placeholder="What you would like to have a piece about" />
          </div>
          <PagePick pages={pages} value={page} busy={busy} onPick={setPage} testId="plan-page" />
        </div>
        <ReaderTimes times={times} channels={channels} />
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !brandId || !!block || (pages.length > 1 && !page)} data-testid="plan-button">
            <Icon name="zap" size={14} /> {busy ? "Planning…" : "Propose plan"}
          </button>
        </div>
        {block ? <p className="small muted" style={{ margin: 0 }}>{block}</p> : null}
        {error && <Notice tone="bad">{error}</Notice>}
        {result && <ExecutionOutcome ex={result} />}
      </div>
    </section>
  );
}

/** Which times a plan proposed now would use, and why: when readers come, or that there are too few figures to say so. */
function ReaderTimes({ times, channels }: { times: SandboxState<ActiveTimesList>; channels: ChannelConfigItem[] }) {
  if (times.error) return <p className="small muted" style={{ margin: 0 }} data-testid="reader-times-error">When readers come could not be read now. A plan can still be proposed.</p>;
  const rows = times.data?.items ?? [];
  if (!rows.length) return null;
  const known = rows.filter((t) => t.state === "known").length;
  return (
    <details data-testid="reader-times">
      <summary className="small">{known ? `When readers come is known for ${known} of ${rows.length} ${rows.length === 1 ? "channel" : "channels"}` : rows.some((t) => t.state === "none") ? "Readers come at all hours: no time stands out" : "Too few figures yet to say when readers come"}</summary>
      <ul className="list small" style={{ margin: 0, padding: 0 }}>
        {rows.map((t) => (
          <li key={t.channel_id} className="list-row stack" data-testid="reader-times-row" data-state={t.state} style={{ gap: 2, paddingLeft: 0, paddingRight: 0, overflowWrap: "anywhere" }}>
            <strong>{platformLabel(t.platform)} · {channels.find((c) => c.channel_id === t.channel_id)?.label ?? t.channel_id}: <span className="mono">{t.plan_slots.join(", ")}</span></strong>
            <span className="muted">{t.plan_text}</span>
          </li>
        ))}
      </ul>
    </details>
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
function AddEntryPanel({ brandId, start, config, pages, block, onDone }: { brandId: string; start: string; config: ChannelConfigItem[]; pages: CalendarPage[]; block: string | null; onDone: () => void }) {
  const [page, setPage] = useState("");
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
        { brand_id: brandId, ...(page ? { property_id: page } : {}), channel_id: channel.channel_id, planned_date: day, slot_local: slot.slice(0, 5), topic: topic.trim(), format: fmt.value },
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
          <PagePick pages={pages} value={page} busy={busy} onPick={setPage} testId="entry-page" />
          <div className="field span-2">
            <label htmlFor={ids.topic}>Topic</label>
            <input id={ids.topic} className="input" type="text" maxLength={200} value={topic} onChange={(e) => setTopic(e.target.value)} disabled={busy}
              placeholder="e.g. Risk management for forex beginners (educational; no signals or promises)" />
          </div>
        </div>
        {channel ? <SlotMeaning brandId={brandId} channelId={channel.channel_id} date={day} slot={slot.slice(0, 5)} zone={null} /> : null}
        <div className="btn-row">
          <button type="button" className="btn btn-primary" onClick={submit} disabled={busy || !brandId || !channel || topic.trim().length < 3 || !!block || (pages.length > 1 && !page)} data-testid="add-entry-button">
            <Icon name="calendar" size={14} /> {busy ? "Adding…" : "Add entry"}
          </button>
        </div>
        {block ? <p className="small muted" style={{ margin: 0 }}>{block}</p> : null}
        {error && <Notice tone="bad">{error}</Notice>}
        {created && (
          <Notice tone="info" icon="calendar">
            Added {created.topic} · {humanize(created.format)} · {ENTRY_STATUS_LABEL[created.status] ?? created.status}. Open it in the calendar to draft it.
          </Notice>
        )}
      </div>
    </section>
  );
}

function EntryDetail({ entryId, block: role, property, topics, seasons, onChanged, onClose }: { entryId: string; block: string | null; property: string | null; topics: Record<string, string>; seasons: Seasons; onChanged: () => void; onClose: () => void }) {
  const [detail, setDetail] = useState<CalendarEntryDetail | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<CalendarExecutionSummary | null>(null);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [move, setMove] = useState(false);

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
  const block = role ?? (!property || e.property_id === property ? null : e.property_id ? YOUR_PROPERTY : WHOLE_BRAND);
  const prepared = detail.schedules.find((s) => s.state === "PREPARED");
  const canMove = ACTIVE.has(e.status) && e.status !== "DRAFTING";
  return (
    <section className="card" data-testid="calendar-detail" data-status={e.status}>
      <div className="card-head">
        <div>
          <h2>{e.topic}</h2>
          <p>
            {platformLabel(e.platform)} · <span className="mono">{e.channel_id}</span> · {e.planned_date} {e.slot_local} {e.timezone}
            {e.scheduled_at_utc ? ` (${formatUtc(e.scheduled_at_utc)})` : ""} · {humanize(e.format)} · priority {e.priority}
          </p>
          {e.property_name ? <p className="small" style={{ margin: 0 }} data-testid="detail-page">For {withKind(e.property_name, e.property_kind)}</p> : null}
          <SeasonMark seasons={seasons} subject={e.topic} day={e.planned_date} long />
        </div>
        <div className="row">
          <EntryBadge e={e} />
          <ProgressBadge p={e.publication_progress} />
          <EntryWarnings e={e} />
          <button type="button" className="btn btn-sm btn-ghost" onClick={onClose} aria-label="Close entry"><Icon name="x" size={14} /></button>
        </div>
      </div>
      <div className="card-body stack">
        <p className="small muted">
          {e.angle ? `Angle: ${e.angle} · ` : ""}Category: {e.category} · source {e.source}
          {e.financial ? " · a subject about money: a second person approves it" : ""} · version {e.version} {e.media_status ? <MediaBadge of={e} long /> : <SyntheticLabel />}
        </p>
        {e.last_error && <Notice tone="warn">Last attempt: {e.last_error}</Notice>}
        {e.conflicts?.length ? (
          <Notice tone="warn"><span data-testid="detail-conflict">Closer than the smallest gap of this channel to: {e.conflicts.map((id) => topics[id] ?? `another entry (${shortId(id)})`).join("; ")}. Move one of them.</span></Notice>
        ) : null}
        {e.publication_planned_for ? (
          <p className="small" style={{ margin: 0 }} data-testid="detail-publication">
            Its publication is planned for {formatUtc(e.publication_planned_for)}{e.publication_planned_for === e.scheduled_at_utc ? "" : ", which is not the time of this entry"}. {e.publication_progress?.text}
          </p>
        ) : null}
        {e.status === "PROPOSED" && <Notice tone="warn" icon="approvals">Waiting for the portfolio approval. <Link href="/approvals">Open Approvals →</Link></Notice>}
        {e.stopped ? (
          <Notice tone="warn">
            <span data-testid="detail-stopped">{e.stopped.reason}{/[.!?]$/.test(e.stopped.reason) ? "" : "."}{e.stopped.next_step ? <> <strong>Next:</strong> {e.stopped.next_step}.</> : null} <Link href={`/content/${encodeURIComponent(e.stopped.content_id)}`}>Open the piece →</Link></span>
          </Notice>
        ) : null}
        {e.status === "AWAITING_APPROVAL" && !e.stopped && <Notice tone="warn" icon="approvals">Draft is waiting for human approval. <Link href="/approvals">Open Approvals →</Link></Notice>}
        {prepared && (
          <Notice tone="info" icon="lock">
            <span data-testid="prepared-schedule">
              Time prepared: {formatUtc(prepared.scheduled_at_utc)} ({prepared.local_time} {prepared.timezone}). Nothing is published and nothing goes out by itself.
            </span>
          </Notice>
        )}
        <div className="btn-row">
          {(e.status === "PLANNED" || e.status === "REJECTED") && (
            <button type="button" className="btn btn-primary btn-sm" disabled={busy || !!block} data-testid="generate-button"
              onClick={() => act(() => sandboxApi.generateEntry(e.entry_id, newKey()))}>
              <Icon name="studio" size={14} /> {busy ? "Working…" : "Write the draft"}
            </button>
          )}
          {e.status === "APPROVED" && (
            <button type="button" className="btn btn-primary btn-sm" disabled={busy || !!block} data-testid="schedule-button"
              onClick={() => act(() => sandboxApi.scheduleEntry(e.entry_id, newKey()))}>
              <Icon name="clock" size={14} /> {busy ? "Working…" : "Prepare schedule"}
            </button>
          )}
          {prepared && (
            <button type="button" className="btn btn-sm" disabled={busy || !!block} data-testid="cancel-schedule-button"
              onClick={() => act(() => sandboxApi.cancelSchedule(prepared.intent_id, { reason: "cancelled from calendar" }, newKey()))}>
              Cancel prepared schedule
            </button>
          )}
          {canMove && (
            <button type="button" className="btn btn-sm" disabled={busy || !!block} aria-expanded={move} onClick={() => setMove(!move)} data-testid="move-button">
              Reschedule
            </button>
          )}
          {ACTIVE.has(e.status) && (
            <button type="button" className="btn btn-sm btn-danger" disabled={busy || !!block} onClick={() => setConfirmCancel(true)} data-testid="cancel-entry-button">
              Cancel entry
            </button>
          )}
        </div>
        {block ? <p className="small muted" style={{ margin: 0 }} data-testid="detail-block">{block}</p> : null}
        {move ? (
          <MoveEntry key={e.version} e={e} busy={busy} onClose={() => setMove(false)}
            onSave={(v) => act(async () => {
              const r = await sandboxApi.rescheduleEntry(e.entry_id, v, newKey());
              setMove(false);
              return r;
            })} />
        ) : null}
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
          The entry, its prepared time{e.publication_planned_for || e.publication_progress ? " and the open publication of its piece" : ""} are cancelled. The history stays.
        </ConfirmDialog>
      )}
    </section>
  );
}

function ConfigPanel({ brandId, config, times, block, onSaved }: { brandId: string; config: ChannelConfigItem[]; times: ActiveTimes[]; block: string | null; onSaved: () => void }) {
  const ids = { tz: useId(), ppw: useId(), slots: useId(), gap: useId(), from: useId(), to: useId() };
  const [editing, setEditing] = useState<ChannelConfigItem | null>(null);
  const [form, setForm] = useState({ tz: "", ppw: 0, slots: "", gap: 60, from: "", to: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const seen = times.find((t) => t.channel_id === editing?.channel_id);
  function edit(c: ChannelConfigItem) {
    setEditing(c);
    setError(null);
    setForm({ tz: c.timezone, ppw: c.posts_per_week, slots: c.slots.join(", "), gap: c.min_gap_minutes, from: c.quiet_from ?? "", to: c.quiet_to ?? "" });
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
        quiet_from: form.from || null,
        quiet_to: form.to || null,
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
          <p>Per channel. Until you save your own, the usual values are used for planning. A gap and quiet hours you saved are also kept when something goes out.</p>
        </div>
      </div>
      <div className="table-wrap">
        <table className="data-table" data-testid="calendar-config">
          <caption className="sr-only">Channel posting configuration</caption>
          <thead>
            <tr>
              <th scope="col">Channel</th>
              <th scope="col">Timezone</th>
              <th scope="col" className="num">Posts / week</th>
              <th scope="col">Slots</th>
              <th scope="col" className="num">Min gap</th>
              <th scope="col">Quiet hours</th>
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
                <td data-label="Timezone">{c.timezone}</td>
                <td data-label="Posts / week" className="num">{c.posts_per_week}</td>
                <td data-label="Slots" style={{ overflowWrap: "normal" }}><span className="mono">{c.slots.join(", ")}</span></td>
                <td data-label="Min gap" className="num">{c.min_gap_minutes} min</td>
                <td data-label="Quiet hours" style={{ overflowWrap: "normal" }}>{c.quiet_from && c.quiet_to ? <span className="mono">{`${c.quiet_from}–${c.quiet_to}`}</span> : "none"}</td>
                <td data-label="Source">{c.source === "configured" ? `configured by ${c.updated_by}` : "usual values"}</td>
                <td className="data-table-open"><button type="button" className="btn btn-sm btn-ghost" disabled={!!block} title={block ?? undefined} onClick={() => edit(c)}>Edit</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {block ? <p className="small muted card-pad" style={{ margin: 0 }} data-testid="config-block">{block}</p> : null}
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
              <input id={ids.slots} className="input" value={form.slots} onChange={(e) => setForm({ ...form, slots: e.target.value })} data-testid="config-slots" />
              {seen ? <span className="field-hint" data-testid="config-reader-times">{seen.text}</span> : null}
              {seen?.times.length ? <div className="btn-row"><button type="button" className="btn btn-sm" onClick={() => setForm({ ...form, slots: seen.times.map((t) => t.start).join(", ") })} data-testid="config-use-times">Use the times when readers come</button></div> : null}
            </div>
            <div className="field">
              <label htmlFor={ids.gap}>Minimum gap between posts (minutes)</label>
              <input id={ids.gap} className="input" type="number" min={0} max={1440} value={form.gap} onChange={(e) => setForm({ ...form, gap: Number(e.target.value) })} />
            </div>
            <div className="field">
              <label htmlFor={ids.from}>Quiet hours from (empty: none)</label>
              <input id={ids.from} className="input" type="time" value={form.from} onChange={(e) => setForm({ ...form, from: e.target.value })} data-testid="config-quiet-from" />
            </div>
            <div className="field">
              <label htmlFor={ids.to}>Quiet hours until</label>
              <input id={ids.to} className="input" type="time" value={form.to} onChange={(e) => setForm({ ...form, to: e.target.value })} data-testid="config-quiet-to" />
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

/** A publication without a calendar entry gets its new time here; one with an entry moves with its entry (the backend says so). */
function MovePublication({ job, limits, onDone }: { job: PublicationJobView; limits: FormatSettingView[]; onDone: () => void }) {
  const id = useId();
  const [at, setAt] = useState(() => {
    const c = clockIn(job.not_before ?? new Date().toISOString(), myZone());
    return `${c.day}T${c.time}`;
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function save() {
    setBusy(true);
    setError(null);
    try {
      await publishingApi.moveJob(job.job_id, new Date(at).toISOString());
      onDone();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  const full = at ? limitAt(limits, job, at) : null;
  return (
    <div className="stack" style={{ flexBasis: "100%" }} data-testid="move-publication">
      <div className="row" style={{ flexWrap: "wrap" }}>
        <label className="small" htmlFor={id}>New time on your clock ({myZone()})</label>
        <input id={id} className="input" style={{ width: "auto" }} type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} />
        <button type="button" className="btn btn-sm btn-primary" disabled={busy || !at} onClick={save}>{busy ? "Saving…" : "Save new time"}</button>
      </div>
      {full ? <Notice tone="warn"><span data-testid="move-full">{full}</span></Notice> : null}
      {error ? <Notice tone="bad">{error}</Notice> : null}
    </div>
  );
}

/** Where a person has to act on the piece itself before anything can be posted. */
const AGAIN: readonly string[] = ["APPROVE_AGAIN", "PLAN_AGAIN", "CORRECTING"];
const nameOf = (j: PublicationJobView) => String(j.content.title ?? j.content.text ?? "").slice(0, 90) || humanize(j.format);
const MOVABLE: readonly string[] = ["PENDING", "HELD", "FAILED_RETRYABLE"];

/** Publications of the shown days, also those of pieces without a calendar entry, open and closed. A plan is not a publication. */
function PlannedPublications({ brandId, from, to, period, block, property, limits, onChanged }: { property: string | null; brandId: string; from: string; to: string; period: string; block: string | null; limits: FormatSettingView[]; onChanged: () => void }) {
  const load = useCallback(() => (brandId ? publishingApi.jobs({ brand_id: brandId, limit: 500 }) : Promise.resolve({ items: [] })), [brandId]);
  const { state, refresh } = useSandbox<PublicationJobList>("connected-sandbox", load);
  const [open, setOpen] = useState<string | null>(null);
  const [cancel, setCancel] = useState<PublicationJobView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const when = (j: PublicationJobView) => j.not_before ?? j.updated_at;
  const notTheirs = (j: PublicationJobView) => (!property || j.property_id === property ? null : j.property_id ? YOUR_PROPERTY : WHOLE_BRAND);
  const rows = (state.data?.items ?? [])
    .filter((j) => when(j).slice(0, 10) >= from && when(j).slice(0, 10) <= to)
    .sort((a, b) => when(a).localeCompare(when(b)));
  const done = () => {
    setOpen(null);
    refresh();
    onChanged();
  };
  async function stop(j: PublicationJobView) {
    setCancel(null);
    setBusy(true);
    setError(null);
    try {
      await publishingApi.cancel(j.job_id, "cancelled from the calendar");
      done();
    } catch (e) {
      setError(errText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card" data-testid="calendar-publications" aria-labelledby="calendar-publications-h">
      <div className="card-head">
        <div>
          <h2 id="calendar-publications-h">Publications of this {period}</h2>
          <p>Planned, open and finished ones, times in UTC. Nothing goes out by itself: people release each one by hand.</p>
        </div>
        <Link className="btn btn-sm" href="/platforms">Open publishing</Link>
      </div>
      <div className="card-body stack">
        {state.error ? <Notice tone="warn">The publications could not be read. {errText(state.error)}</Notice> : null}
        {error ? <Notice tone="bad">{error}</Notice> : null}
        <LimitNotice settings={limits} />
        {!state.data && !state.error ? <p className="small muted" role="status">Loading the publications…</p> : null}
        {state.data && !rows.length ? <p className="small muted" style={{ margin: 0 }}>There is no publication for this {period}.</p> : null}
        {rows.length ? (
          <ul className="list" style={{ margin: 0, padding: 0 }}>
            {rows.map((j) => (
              <li key={j.job_id} className="list-row" style={{ flexWrap: "wrap" }} data-testid="calendar-publication">
                <span style={{ flex: "1 1 14rem", minWidth: 0, overflowWrap: "anywhere" }}>
                  {j.not_before ? formatUtc(j.not_before) : `no planned time, last change ${formatUtc(j.updated_at)}`} · {platformLabel(j.platform)} ·{" "}
                  {j.content_id ? <Link href={`/content/${j.content_id}`} data-testid="publication-piece">{nameOf(j)}</Link> : nameOf(j)}
                  {j.progress && AGAIN.includes(j.progress.key) ? <span className="cell-sub" style={{ display: "block" }}>{j.progress.text}</span> : null}
                </span>
                <ProgressBadge p={j.progress} />
                {MOVABLE.includes(j.state) ? (
                  <span className="row">
                    <button type="button" className="btn btn-sm btn-ghost" disabled={busy || !!block || !!notTheirs(j)} title={block ?? undefined} aria-expanded={open === j.job_id} onClick={() => setOpen(open === j.job_id ? null : j.job_id)} data-testid="publication-move">Move</button>
                    <button type="button" className="btn btn-sm btn-ghost" disabled={busy || !!block || !!notTheirs(j)} title={block ?? undefined} onClick={() => setCancel(j)} data-testid="publication-cancel">Cancel</button>
                  </span>
                ) : null}
                {!block && MOVABLE.includes(j.state) && notTheirs(j) ? <span className="cell-sub" style={{ flex: "1 1 100%" }} data-testid="publication-not-yours">{notTheirs(j)}</span> : null}
                {open === j.job_id ? <MovePublication job={j} limits={limits} onDone={done} /> : null}
              </li>
            ))}
          </ul>
        ) : null}
      </div>
      {cancel ? (
        <ConfirmDialog title="Cancel this publication?" confirmLabel="Cancel publication" confirmTone="danger" busy={busy} onCancel={() => setCancel(null)} onConfirm={() => stop(cancel)}>
          It will not be published. To publish the piece later, plan it again.
        </ConfirmDialog>
      ) : null}
    </section>
  );
}

/** Every channel with something in it; without any, the first of each platform. The rest open on request. */
export function shownRows(config: ChannelConfigList["items"], entries: CalendarEntryList["items"], all: boolean): ChannelConfigList["items"] {
  if (all) return config;
  const used = config.filter((c) => entries.some((e) => e.channel_id === c.channel_id));
  return used.length ? used : config.filter((c, i) => config.findIndex((x) => x.platform === c.platform) === i);
}

const WEEKDAY = new Intl.DateTimeFormat("en", { weekday: "short", timeZone: "UTC" });

function WeekGrid({ days, config, rows, selected, onSelect }: {
  days: string[];
  config: ChannelConfigItem[];
  rows: Placed[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const byCell = useMemo(() => {
    const m = new Map<string, Placed[]>();
    for (const r of rows) {
      const k = `${r.entry.channel_id}|${r.day}`;
      m.set(k, [...(m.get(k) ?? []), r]);
    }
    for (const list of m.values()) list.sort((a, b) => a.time.localeCompare(b.time));
    return m;
  }, [rows]);
  return (
    <div className="table-wrap week-grid">
      <table data-testid="calendar-grid" style={{ minWidth: 960 }}>
        <caption className="sr-only">Calendar entries by channel and day</caption>
        <thead>
          <tr>
            <th scope="col">Channel</th>
            {days.map((d) => <th scope="col" key={d}>{d} <span className="cell-sub">{WEEKDAY.format(new Date(`${d}T00:00:00Z`))}</span></th>)}
          </tr>
        </thead>
        <tbody>
          {config.map((c) => (
            <tr key={c.channel_id} data-testid="calendar-channel-row" data-platform={c.platform}>
              <th scope="row">
                <span className="row"><Icon name={c.platform === "youtube" ? "youtube" : "whatsapp"} size={14} /> {c.label ?? c.channel_id}</span>
              </th>
              {days.map((d) => (
                <td key={d}>
                  {(byCell.get(`${c.channel_id}|${d}`) ?? []).map(({ entry: e, time }) => (
                    <button
                      key={e.entry_id}
                      type="button"
                      className={`btn btn-sm ${selected === e.entry_id ? "btn-primary" : "btn-ghost"}`}
                      style={{ opacity: ACTIVE.has(e.status) || selected === e.entry_id ? 1 : 0.7 }}
                      onClick={() => onSelect(e.entry_id)}
                      data-testid="calendar-entry"
                      data-status={e.status}
                    >
                      <span className="mono small">{time}</span> {e.topic}
                      <span style={{ display: "block", marginTop: 2 }}><EntryBadge e={e} /> {e.media_status ? <MediaBadge of={e} /> : null} <ProgressBadge p={e.publication_progress} /> <EntryWarnings e={e} /></span>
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

const PERIOD: Record<View, string> = { week: "week", month: "month", list: "30 days" };

function ConnectedCalendar() {
  const [today] = useState(() => isoDay(new Date()));
  const asked = useSearchParams();
  const one = <T extends string>(k: string, of: readonly T[], d: T): T => (of.includes(asked.get(k) as T) ? (asked.get(k) as T) : d);
  const [view, setView] = useState<View>(() => one("view", VIEWS, "week"));
  const [zone, setZone] = useState<Zone>(() => one("times", ZONES, "channel"));
  const [start, setStart] = useState(() => (/^\d{4}-\d{2}-\d{2}$/.test(asked.get("day") ?? "") ? (asked.get("day") as string) : today));
  const [filter, setFilter] = useState<EntryFilter>(() => ({ platform: asked.get("platform") ?? "", format: asked.get("format") ?? "", channel: asked.get("channel") ?? "", stand: one("show", STANDS.map((s) => s.value), "" as never) }));
  const [selected, setSelected] = useState<string | null>(null);
  const brands = useSandbox<BrandList>("connected-sandbox", sandboxApi.brands);
  const context = useSandbox<ContextResponse>("connected-sandbox", sandboxApi.context);
  const [brandId, setBrandId] = useState(() => asked.get("brand") ?? "");
  const [all, setAll] = useState(false);
  const known = brands.state.data?.items ?? [];
  const brand = (known.some((b) => b.brand_id === brandId) ? brandId : known[0]?.brand_id) ?? "";
  const mine = myZone();
  const month = view === "month";
  useEffect(() => {
    writeAddress({ view, times: zone, day: start, brand: brandId, platform: filter.platform, format: filter.format, channel: filter.channel, show: filter.stand }, { view: "week", times: "channel", day: today });
  }, [view, zone, start, brandId, filter, today]);

  const days = useMemo(() => (month ? monthDays(start) : Array.from({ length: view === "list" ? 30 : 7 }, (_, i) => addDays(start, i))), [month, view, start]);
  const from = days[0], to = days[days.length - 1];
  const move = (n: number) => setStart(month ? monthStart(start, n) : addDays(start, days.length * n));
  // On another clock an entry can fall on the day before or after: one more day on each side is read.
  const edge = zone === "channel" ? 0 : 1;
  const loadEntries = useCallback(
    () => (brand ? sandboxApi.calendarEntries(brand, addDays(from, -edge), addDays(to, edge)) : Promise.resolve<CalendarEntryList>({ items: [], counts: {}, next_cursor: null })),
    [brand, from, to, edge],
  );
  const loadConfig = useCallback(
    () => (brand ? sandboxApi.calendarConfig(brand) : Promise.resolve<ChannelConfigList>({ items: [] })),
    [brand],
  );
  const entries = useSandbox<CalendarEntryList>("connected-sandbox", loadEntries);
  const config = useSandbox<ChannelConfigList>("connected-sandbox", loadConfig);
  const retryAll = useRetryAll(brands.retry, entries.retry, config.retry);
  const loadLimits = useCallback(() => (brand ? publishingApi.formatSettings(brand, from, to) : Promise.resolve<FormatSettingsView>({ start: from, end: to, items: [] })), [brand, from, to]);
  const limits = useSandbox<FormatSettingsView>("connected-sandbox", loadLimits);
  const loadTimes = useCallback(() => (brand ? sandboxApi.calendarActiveTimes(brand) : Promise.resolve<ActiveTimesList>({ items: [] })), [brand]);
  const times = useSandbox<ActiveTimesList>("connected-sandbox", loadTimes);
  const refreshAll = useRetryAll(entries.refresh, config.refresh, limits.refresh, times.refresh);
  const seasons = useSeasons("connected-sandbox", brand, (entries.state.data?.items ?? []).map((e) => e.topic));
  const block = roleBlock(context.state.data?.roles, ROLE_REQUIREMENTS.calendarWriter);
  const property = context.state.data?.limited_to_property ?? null; // this person works for one property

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
  const channels = config.state.data.items;
  const pages = (config.state.data.pages ?? []).filter((p) => !property || p.property_id === property); // theirs is what the server takes without a choice
  const placed: Placed[] = entries.state.data.items.map((entry) => ({ entry, ...shownAt(entry, zone, mine) })).filter((r) => r.day >= from && r.day <= to);
  const rows = placed.filter((r) => matches(r.entry, filter));
  const items = rows.map((r) => r.entry);
  const count = (s: string) => items.filter((e) => e.status === s && !e.stopped).length;
  const filtered = Object.values(filter).some(Boolean);
  const formats = [...new Set(placed.map((r) => r.entry.format).concat(ALL_ENTRY_FORMATS))];
  const topics = Object.fromEntries(entries.state.data.items.map((e) => [e.entry_id, `${e.slot_local} ${e.topic}`]));
  const set = (over: Partial<EntryFilter>) => setFilter({ ...filter, ...over });
  // for an account that may only look they stay closed, with the reason in the line itself
  const tools = (
    <>
      <PhoneFold title="Propose a plan" testId="fold-plan"><PlanPanel key={brand} brandId={brand} start={start} channels={channels} pages={pages} times={times.state} block={block} onDone={refreshAll} /></PhoneFold>
      <PhoneFold title="Add an entry" testId="fold-add" startOpen={asked.has("variant")}><AddEntryPanel key={brand} brandId={brand} start={start} config={channels} pages={pages} block={block} onDone={refreshAll} /></PhoneFold>
      <PhoneFold title="Posting frequency" testId="fold-frequency"><ConfigPanel brandId={brand} config={channels} times={times.state.data?.items ?? []} block={block ?? (property ? WHOLE_BRAND : null)} onSaved={refreshAll} /></PhoneFold>
    </>
  );
  return (
    <>
      <Header onRefresh={refreshAll} />
      <div className="stack">
        <Notice tone="info" icon="lock">
          This page plans. Nothing is sent from it, also not a piece with a publishing time.
        </Notice>
        <div className="grid grid-kpi">
          <KpiCard label={month ? "Entries this month" : view === "week" ? "Entries this week" : "Entries in 30 days"} value={items.filter((e) => ACTIVE.has(e.status)).length} note={`${from} → ${to}, without cancelled ones`} icon="calendar" />
          <KpiCard label="Waiting for a decision" value={count("PROPOSED") + count("AWAITING_APPROVAL")} note="A plan or a draft" icon="approvals" tone="amber" />
          <KpiCard label="Approved" value={count("APPROVED")} note="Ready for a publishing time" icon="check" tone="green" />
          <KpiCard label="Prepared — not published" value={count("SCHEDULE_PREPARED")} note="Time is set; publishing is off" icon="lock" testId="kpi-prepared" />
        </div>

        <section className="card">
          <div className="card-head">
            <div>
              <h2>{month ? monthName(start) : view === "week" ? `Week of ${start}` : `30 days from ${start}`}</h2>
              <p>{zone === "channel" ? "Times are the local times of each channel." : `All times in ${zone === "utc" ? "UTC" : mine}.`}</p>
            </div>
            <div className="row">
              <div className="tabs" role="group" aria-label="What to show">
                {VIEWS.map((v) => (
                  <button key={v} type="button" className="tab" aria-pressed={view === v} onClick={() => setView(v)} data-testid={`calendar-${v}-tab`}>{humanize(v)}</button>
                ))}
              </div>
              {known.length > 1 && (
                <select className="select" aria-label="Brand" value={brand} onChange={(e) => { setBrandId(e.target.value); setSelected(null); set({ channel: "" }); }}>
                  {known.map((b) => <option key={b.brand_id} value={b.brand_id}>{b.name}</option>)}
                </select>
              )}
              <button type="button" className="btn btn-sm" onClick={() => move(-1)} aria-label={`Previous ${PERIOD[view]}`}>←</button>
              <button type="button" className="btn btn-sm" onClick={() => setStart(today)} disabled={start === today}>Today</button>
              <input className="input" type="date" style={{ width: "10.5rem" }} aria-label={month ? "A day of the month" : view === "week" ? "Week start" : "First day"} value={start} onChange={(e) => e.target.value && setStart(e.target.value)} />
              <button type="button" className="btn btn-sm" onClick={() => move(1)} aria-label={`Next ${PERIOD[view]}`}>→</button>
            </div>
          </div>
          <FilterRow testId="calendar-filters" count={filtered ? `${rows.length} of ${placed.length} entries` : `${placed.length} ${placed.length === 1 ? "entry" : "entries"}`} onReset={filtered ? () => setFilter(NO_FILTER) : undefined}>
            <FilterSelect label="State" testId="calendar-filter-show" value={filter.stand} onChange={(stand) => set({ stand })} options={[{ value: "", label: "Every state" }, ...STANDS]} />
            <FilterSelect label="Platform" testId="calendar-filter-platform" value={filter.platform} onChange={(platform) => set({ platform, channel: "" })} options={[{ value: "", label: "Every platform" }, ...[...new Set(channels.map((c) => c.platform))].map((p) => ({ value: p, label: platformLabel(p) }))]} />
            <FilterSelect label="Channel" testId="calendar-filter-channel" value={filter.channel} onChange={(channel) => set({ channel })} options={[{ value: "", label: "Every channel" }, ...channels.filter((c) => !filter.platform || c.platform === filter.platform).map((c) => ({ value: c.channel_id, label: `${platformLabel(c.platform)} · ${c.label ?? c.channel_id}` }))]} />
            <FilterSelect label="Kind of content" testId="calendar-filter-format" value={filter.format} onChange={(format) => set({ format })} options={[{ value: "", label: "Every kind" }, ...formats.map((f) => ({ value: f, label: humanize(f) }))]} />
            <FilterSelect label="Times shown in" testId="calendar-zone" value={zone} onChange={(z) => setZone(z as Zone)} options={[{ value: "channel", label: "Times of each channel" }, { value: "mine", label: `Your time (${mine})` }, { value: "utc", label: "UTC" }]} />
          </FilterRow>
          {channels.length === 0 ? (
            <EmptyState icon="calendar" title="No channels yet">This brand has no WhatsApp or YouTube channel to plan for. Connect one under Platforms &amp; Channels.</EmptyState>
          ) : month ? (
            <MonthGrid day={start} today={today} rows={rows} selected={selected} onSelect={setSelected} />
          ) : view === "list" ? (
            <CalendarList rows={rows} zone={zone} config={channels} labels={ENTRY_STATUS_LABEL} selected={selected} onSelect={setSelected} seasons={seasons} />
          ) : (
            <>
              <WeekGrid days={days} config={shownRows(channels.filter((c) => (!filter.platform || c.platform === filter.platform) && (!filter.channel || c.channel_id === filter.channel)), items, all)} rows={rows} selected={selected} onSelect={setSelected} />
              <label className="check-row small card-pad">
                <input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} data-testid="calendar-all" /> Show the empty channels too ({channels.length} in all)
              </label>
            </>
          )}
          {placed.length === 0 ? <p className="small muted card-pad">Nothing is planned here yet. Let <AppName /> propose a plan below, or add an entry yourself.</p> : rows.length === 0 ? <p className="small muted card-pad" data-testid="calendar-none-left">No entry of these days fits the filters.</p> : null}
        </section>

        {selected && <EntryDetail key={selected} entryId={selected} block={block} property={property} topics={topics} seasons={seasons} onChanged={refreshAll} onClose={() => setSelected(null)} />}
        <PlannedPublications brandId={brand} from={from} to={to} period={month ? "month" : view === "week" ? "week" : "period"} block={block} property={property} limits={limits.state.data?.items ?? []} onChanged={refreshAll} />
        <PhoneFold title="Targets and limits per channel and format" testId="fold-limits"><FormatLimits settings={limits.state.data?.items ?? null} error={limits.state.error ? errText(limits.state.error) : null} week={view === "week"} period={month ? "month" : view === "week" ? "week" : "period"} roles={context.state.data?.roles ?? null} onSaved={limits.refresh} /></PhoneFold>
        {brand ? <PhoneFold title="Subjects for the next pieces" testId="fold-topics"><TopicQueue key={brand} tenant={known.find((b) => b.brand_id === brand)?.tenant_id ?? null} brand={brand} /></PhoneFold> : null}
        {brand ? <PhoneFold title="Events, search words and seasons" testId="fold-seasons"><PlanningEntries key={brand} tenant={known.find((b) => b.brand_id === brand)?.tenant_id ?? null} brand={brand} /></PhoneFold> : null}
        {block ? (
          <details className="card fold" data-testid="calendar-tools-closed">
            <summary>Plan pieces and set the times of the channels <span className="muted small">· {block}</span></summary>
            <div className="card-body stack">{tools}</div>
          </details>
        ) : tools}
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
