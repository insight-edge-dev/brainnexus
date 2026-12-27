"use client";

/**
 * Targets and limits per channel and format (Mission 45; GET and PUT /publishing/format-settings). The publish gate keeps the
 * limit of a day; a target is only compared with what happened. Practice is counted in neither.
 */
import Link from "next/link";
import { useId, useState } from "react";
import type { FormatSettingView } from "../../contracts/generated";
import { clockIn } from "../../lib/calendar-view";
import { humanize, platformLabel } from "../../lib/format";
import { PUBLISH_ROLES, publishingApi } from "../../lib/publishing-client";
import { roleBlock } from "../../lib/roles";
import { ActionStatus, RoleNote, useAction } from "../m37/common";
import { DataTable, type Column } from "../ui/kit";
import { Notice } from "../ui/primitives";

const LEVEL: Record<NonNullable<FormatSettingView["level"]>, string> = { main: "Main format", regular: "Regular", occasional: "Now and then" };
const nameOf = (s: FormatSettingView) => `${s.account_name}, ${humanize(s.format).toLowerCase()}`;
const items = (n: number) => `${n} ${n === 1 ? "piece" : "pieces"}`;

/** Days on which more is planned than may go out, or on which nothing more may go out. */
export function dayNotes(settings: FormatSettingView[]): { key: string; over: boolean; text: string }[] {
  return settings.flatMap((s) =>
    s.days
      .filter((d) => d.over || d.full)
      .map((d) => {
        const used = d.published + d.released;
        const over = d.over && d.planned > 0;
        return {
          key: `${s.account_id}|${s.format}|${d.day}`,
          over,
          text: `${d.day}, ${nameOf(s)}: ${over ? `${items(used + d.planned)} on this day, ${s.per_day} allowed. ${used + d.planned - (s.per_day ?? 0)} must move to another day.` : `the limit of ${s.per_day} is reached. Nothing more goes out on this day.`}`,
        };
      }),
  );
}

/** What the limit says about a new time of one publication; null when it fits or nothing is known about that day. */
export function limitAt(settings: FormatSettingView[], job: { account_id: string; format: string; not_before: string | null }, at: string): string | null {
  const s = settings.find((x) => x.account_id === job.account_id && x.format === job.format);
  if (!s || s.per_day === null || Number.isNaN(new Date(at).getTime())) return null;
  const day = clockIn(new Date(at).toISOString(), s.timezone).day;
  const d = s.days.find((x) => x.day === day);
  const own = job.not_before && clockIn(job.not_before, s.timezone).day === day ? 1 : 0;
  const others = d ? d.published + d.released + d.planned - own : 0;
  if (others < s.per_day) return null;
  return `${day} is full for this format on the channel: ${items(others)} already, ${s.per_day} allowed. The publication would be held on that day.`;
}

export function LimitNotice({ settings }: { settings: FormatSettingView[] }) {
  const notes = dayNotes(settings);
  if (!notes.length) return null;
  return (
    <Notice tone={notes.some((n) => n.over) ? "warn" : "info"}>
      <ul data-testid="limit-days" style={{ margin: 0, paddingLeft: "1.1rem" }}>
        {notes.map((n) => <li key={n.key}>{n.text}</li>)}
      </ul>
    </Notice>
  );
}

export function FormatLimits({ settings, error, week, period, roles, onSaved }: { settings: FormatSettingView[] | null; error: string | null; week: boolean; period: string; roles: string[] | null; onSaved: () => void }) {
  const [open, setOpen] = useState<FormatSettingView | null>(null);
  const act = useAction();
  const block = roleBlock(roles, { anyOf: PUBLISH_ROLES.formatLimits, what: "Setting targets and limits" });
  const columns: Column<FormatSettingView>[] = [
    { id: "channel", head: "Channel", cell: (s) => <>{s.account_name} <span className="cell-sub">{platformLabel(s.platform)}</span></> },
    { id: "format", head: "Format", cell: (s) => humanize(s.format) },
    { id: "level", head: "Importance", cell: (s) => (s.level ? LEVEL[s.level] : "Not set"), wide: true },
    { id: "target", head: "Wanted per week", num: true, cell: (s) => (s.weekly_target === null ? "No target" : week ? `${s.published} of ${s.weekly_target} published` : s.weekly_target) },
    { id: "limit", head: "Most on one day", num: true, cell: (s) => (s.per_day === null ? "No limit" : s.per_day) },
    { id: "now", head: `In this ${period}`, cell: (s) => `${s.published} published, ${s.planned} planned` },
  ];
  return (
    <section className="card" data-testid="format-limits" aria-labelledby="format-limits-h">
      <div className="card-head">
        <div>
          <h2 id="format-limits-h">Targets and limits per channel and format</h2>
          <p>The limit of a day is kept when a piece goes out: the next one is held for another day. A target only shows how far you are. Practice is not counted.</p>
        </div>
      </div>
      <div className="card-body stack">
        {error ? <Notice tone="warn">The targets and limits could not be read. {error}</Notice> : null}
        {!settings && !error ? <p className="small muted" role="status">Loading the targets and limits…</p> : null}
        {settings ? <DataTable caption="Targets and limits" columns={columns} rows={settings} rowKey={(s) => `${s.account_id}|${s.format}`} openLabel="Change" onOpen={block ? undefined : (s) => { act.reset(); setOpen(s); }} none={<p>No account is set up on a channel of this brand yet. Targets and limits belong to an account. <Link href="/workspace?tab=accounts">Set up an account</Link></p>} testId="limits-table" /> : null}
        <RoleNote reason={block} testId="limits-role-note" />
        {open ? (
          <LimitForm key={`${open.account_id}|${open.format}|${open.version}`} s={open} busy={act.busy} onClose={() => setOpen(null)}
            onSave={(body) => void act.run(async () => {
              await publishingApi.saveFormatSetting(open.account_id, open.format, body);
              setOpen(null);
              onSaved();
              return `Saved for ${nameOf(open)}.`;
            })} />
        ) : null}
        <ActionStatus a={act} testId="limits-action" />
      </div>
    </section>
  );
}

/** An empty field is "none"; anything that is no whole number in the range is an error. */
function whole(v: string, max: number): number | null | undefined {
  if (!v.trim()) return null;
  const n = Number(v);
  return Number.isInteger(n) && n >= 0 && n <= max ? n : undefined;
}

function LimitForm({ s, busy, onSave, onClose }: { s: FormatSettingView; busy: boolean; onSave: (b: { level: "main" | "regular" | "occasional"; weekly_target: number | null; per_day: number | null; reason: string; expected_version: number }) => void; onClose: () => void }) {
  const id = useId();
  const [level, setLevel] = useState(s.level ?? "regular");
  const [target, setTarget] = useState(s.weekly_target === null ? "" : String(s.weekly_target));
  const [limit, setLimit] = useState(s.per_day === null ? "" : String(s.per_day));
  const [reason, setReason] = useState("");
  const weekly = whole(target, 200), daily = whole(limit, 100);
  const wrong = weekly === undefined ? "Wanted per week: a whole number up to 200, or empty." : daily === undefined ? "Most on one day: a whole number up to 100, or empty." : null;
  return (
    <form className="stack" data-testid="limit-form" onSubmit={(e) => { e.preventDefault(); if (weekly !== undefined && daily !== undefined) onSave({ level, weekly_target: weekly, per_day: daily, reason: reason.trim(), expected_version: s.version }); }}>
      <h3>{nameOf(s)}</h3>
      <div className="grid grid-2">
        <div className="field">
          <label htmlFor={`${id}-l`}>Importance</label>
          <select id={`${id}-l`} className="select" value={level} onChange={(e) => setLevel(e.target.value as typeof level)} data-testid="limit-level">
            {Object.entries(LEVEL).map(([v, t]) => <option key={v} value={v}>{t}</option>)}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-w`}>Wanted per week (empty: no target)</label>
          <input id={`${id}-w`} className="input" type="number" min={0} max={200} value={target} onChange={(e) => setTarget(e.target.value)} data-testid="limit-target" />
        </div>
        <div className="field">
          <label htmlFor={`${id}-d`}>Most on one day (empty: no limit)</label>
          <input id={`${id}-d`} className="input" type="number" min={0} max={100} value={limit} onChange={(e) => setLimit(e.target.value)} data-testid="limit-day" />
          <span className="field-hint">The day of the channel ({s.timezone}). 0 stops this format.</span>
        </div>
        <div className="field">
          <label htmlFor={`${id}-r`}>Reason</label>
          <input id={`${id}-r`} className="input" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} data-testid="limit-reason" />
          {s.version ? <span className="field-hint">Last change by {s.changed_by}: {s.reason}</span> : null}
        </div>
      </div>
      {wrong ? <p className="small" role="alert">{wrong}</p> : null}
      <div className="btn-row">
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !!wrong || reason.trim().length < 3} data-testid="limit-save">{busy ? "Saving…" : "Save"}</button>
        <button type="button" className="btn btn-sm btn-ghost" onClick={onClose}>Close</button>
      </div>
    </form>
  );
}
