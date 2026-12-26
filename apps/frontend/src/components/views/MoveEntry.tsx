"use client";

/** Another time for a calendar entry (Mission 45). The backend says what the time means before anybody saves it. */
import { useCallback, useId, useState } from "react";
import type { CalendarEntryOut, CalendarSlotCheck } from "../../contracts/generated";
import { clockIn, myZone } from "../../lib/calendar-view";
import { formatUtc } from "../../lib/format";
import { SandboxApiError, sandboxApi } from "../../lib/sandbox-client";
import { useSandbox } from "../../lib/use-sandbox";
import { Notice } from "../ui/primitives";

const READY = { date: /^\d{4}-\d{2}-\d{2}$/, slot: /^([01]\d|2[0-3]):[0-5]\d$/ };

/** What a time means: the instant, the reader's own clock, and what stands in its way. */
export function SlotMeaning({ brandId, channelId, date, slot, zone, entryId }: { brandId: string; channelId: string; date: string; slot: string; zone: string | null; entryId?: string }) {
  const ready = READY.date.test(date) && READY.slot.test(slot) && !!channelId;
  const load = useCallback(
    () => (ready ? sandboxApi.calendarSlot({ brand_id: brandId, channel_id: channelId, planned_date: date, slot_local: slot, timezone: zone || undefined, entry_id: entryId }) : Promise.resolve(null)),
    [ready, brandId, channelId, date, slot, zone, entryId],
  );
  const { state } = useSandbox<CalendarSlotCheck | null>("connected-sandbox", load);
  if (!ready) return <p className="small muted" style={{ margin: 0 }}>Choose a date and a time.</p>;
  if (state.error) return <Notice tone="warn"><span data-testid="slot-problem">{state.error instanceof SandboxApiError ? state.error.message : "The time could not be checked."}</span></Notice>;
  const c = state.data;
  if (!c || c.channel_id !== channelId) return <p className="small muted" role="status" style={{ margin: 0 }}>Checking the time…</p>;
  const own = clockIn(c.scheduled_at_utc, myZone());
  return (
    <div className="stack" role="status" data-testid="slot-meaning">
      <p className="small" style={{ margin: 0 }}>
        {formatUtc(c.scheduled_at_utc)} · on your clock {own.day} {own.time} ({myZone()})
        {c.notes.map((n) => ` · ${n}`)}
      </p>
      {c.past ? <Notice tone="warn">This time has passed. Choose a later one.</Notice> : null}
      {c.conflicts.length ? (
        <Notice tone="warn">
          <span data-testid="slot-conflict">
            {c.taken ? "This time is taken on the channel:" : `Closer than ${c.min_gap_minutes} minutes to:`}
            {c.conflicts.map((n) => ` ${n.slot_local} ${n.topic}`).join(";")}. {c.taken ? "Choose another time." : "You can save it, but it cannot get a publishing time while the other one keeps its own."}
          </span>
        </Notice>
      ) : null}
    </div>
  );
}

export function MoveEntry({ e, busy, onSave, onClose }: { e: CalendarEntryOut; busy: boolean; onSave: (v: { planned_date: string; slot_local: string; timezone: string; expected_version: number }) => void; onClose: () => void }) {
  const ids = { date: useId(), slot: useId(), tz: useId() };
  const [v, set] = useState({ date: e.planned_date, slot: e.slot_local.slice(0, 5), tz: e.timezone });
  const same = v.date === e.planned_date && v.slot === e.slot_local && v.tz.trim() === e.timezone;
  return (
    <div className="stack" data-testid="move-entry">
      <div className="grid grid-3">
        <div className="field">
          <label htmlFor={ids.date}>Date</label>
          <input id={ids.date} className="input" type="date" value={v.date} onChange={(ev) => set({ ...v, date: ev.target.value })} />
        </div>
        <div className="field">
          <label htmlFor={ids.slot}>Local time</label>
          <input id={ids.slot} className="input" type="time" value={v.slot} onChange={(ev) => set({ ...v, slot: ev.target.value.slice(0, 5) })} />
        </div>
        <div className="field">
          <label htmlFor={ids.tz}>Time zone</label>
          <input id={ids.tz} className="input" type="text" value={v.tz} onChange={(ev) => set({ ...v, tz: ev.target.value })} placeholder="Asia/Kolkata" />
        </div>
      </div>
      <SlotMeaning brandId={e.brand_id} channelId={e.channel_id} date={v.date} slot={v.slot} zone={v.tz.trim()} entryId={e.entry_id} />
      {e.publication_planned_for ? <p className="small muted" style={{ margin: 0 }}>The planned publication of this piece moves to the same time.</p> : null}
      {e.status === "SCHEDULE_PREPARED" ? <p className="small muted" style={{ margin: 0 }}>The prepared time ends with this. Prepare it again afterwards.</p> : null}
      <div className="btn-row">
        <button type="button" className="btn btn-sm btn-primary" disabled={busy || same || !v.date || !v.slot || !v.tz.trim()} data-testid="move-save" onClick={() => onSave({ planned_date: v.date, slot_local: v.slot, timezone: v.tz.trim(), expected_version: e.version })}>
          {busy ? "Saving…" : "Save new time"}
        </button>
        <button type="button" className="btn btn-sm btn-ghost" onClick={onClose}>Keep the old time</button>
      </div>
    </div>
  );
}
