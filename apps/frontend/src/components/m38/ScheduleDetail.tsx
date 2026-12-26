"use client";

/**
 * Mission 38 (PROPOSED beyond RC4; sandbox, pre-T00): one schedule's Temporal state and its editor.
 * GET /automations/schedules/{id} (ScheduleStateOut: schedule, temporal {state present|paused|absent|unknown|
 * sync_disabled, next_action_times, recent_actions, overlap_policy, catchup_window_s}, fires, in_sync; flattened by
 * scheduleDetailFromWire) · PATCH /automations/schedules/{id} {spec?, timezone?, missed_policy?, overlap_policy?,
 * expected_version} (VERSION_CONFLICT when someone changed it first; returns the schedule row).
 * Mission 40 PB: recent fires with outcome, reason, attempts and queueing delay (fairness deferrals included), the
 * DB/Temporal sync state, and a 404 shown as "not found" (no retry).
 * Firing is automatic: Temporal Schedules start the runs on the backend. Nothing here starts a run.
 */
import Link from "next/link";
import { useCallback, useId, useState } from "react";
import type { ApiMode } from "../../lib/mode";
import { ERROR_TEXT, INTERVALS, automationHref, automationsApi, secondsText, type FireRow, type ScheduleDetail, type SchedulePatch } from "../../lib/multiclient-client";
import { formatUtc, humanize, shortId } from "../../lib/format";
import { NOT_REPORTED, reported } from "../../lib/reported";
import { OVERLAP_POLICIES, WEEKDAYS, buildSpec, describeSpec, scheduleErrors } from "../../lib/schedule-form";
import { useSandbox } from "../../lib/use-sandbox";
import { Notice, StatusBadge } from "../ui/primitives";
import { ActionError, RoleNote, useAction } from "../m37/common";

export function TemporalBadge({ state }: { state: string | null | undefined }) {
  const cls = state === "active" ? "badge-ok" : state === "paused" ? "badge-warn" : state === "absent" ? "badge-bad" : "badge-neutral";
  return (
    <span className={`badge ${cls}`} data-testid="temporal-state" data-state={state ?? "not_reported"}>
      clock: {state ? humanize(state).toLowerCase() : NOT_REPORTED}
    </span>
  );
}

export function SchedulePanel({
  mode,
  tp,
  automationId,
  scheduleId,
  block,
  onChanged,
}: {
  mode: ApiMode;
  tp: string | null;
  automationId: string;
  scheduleId: string;
  block: string | null;
  onChanged: () => void;
}) {
  const load = useCallback(() => automationsApi.schedule(tp, scheduleId), [tp, scheduleId]);
  const d = useSandbox<ScheduleDetail>(mode, load);
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);
  if (d.state.status === "error" && d.state.error && d.state.error.status === 404)
    return (
      <div className="notice warn small" data-testid="sched-detail-not-found" data-code={d.state.error.error_code}>
        <div>Schedule not found: it no longer exists or is outside this principal&apos;s brand scope (<code>{d.state.error.error_code}</code>).</div>
      </div>
    );
  if (d.state.status === "error" && d.state.error)
    return (
      <div className="notice bad small" data-testid="sched-detail-error" data-code={d.state.error.error_code}>
        <div>
          Schedule details could not be loaded: {d.state.error.message} (<code>{d.state.error.error_code}</code>).{" "}
          <button type="button" className="btn btn-sm" onClick={d.retry}>
            Retry
          </button>
        </div>
      </div>
    );
  const s = d.state.data;
  if (!s)
    return (
      <p className="small muted" role="status" data-testid="sched-detail-loading">
        <span className="spinner" aria-hidden="true" /> Loading the schedule…
      </p>
    );
  const t = s.temporal ?? null;
  const next = t?.next_action_times ?? null;
  const recent = t?.recent_actions ?? null;
  return (
    <div className="stack" data-testid="sched-detail" data-schedule={s.schedule_id}>
      <div className="row" style={{ gap: "0.5rem", flexWrap: "wrap" }}>
        <span className="badge badge-info" data-testid="sched-automatic">
          starts by itself
        </span>
        <TemporalBadge state={t?.state ?? null} />
        {typeof s.in_sync === "boolean" ? (
          <span className={`badge ${s.in_sync ? "badge-ok" : "badge-warn"}`} data-testid="sched-in-sync" data-in-sync={String(s.in_sync)}>
            {s.in_sync ? "the clock knows this schedule" : "the clock is being updated"}
          </span>
        ) : null}
        <span className="small muted">
          when one run is still working: {(t?.overlap_policy ?? s.overlap_policy) ? humanize(String(t?.overlap_policy ?? s.overlap_policy)).toLowerCase() : NOT_REPORTED} · starts late by at most {typeof t?.catchup_window_s === "number" ? secondsText(t.catchup_window_s) : NOT_REPORTED}
        </span>
      </div>
      {t === null ? <p className="small muted" data-testid="sched-temporal-missing">The state of the clock for this schedule is not known.</p> : null}
      {t?.state === "absent" ? (
        <p className="small" data-testid="sched-temporal-absent">
          The clock does not know this schedule yet, so nothing starts by itself. This is repaired by itself; nothing is started from here.
        </p>
      ) : null}
      <div className="grid grid-2">
        <div>
          <strong className="small">Next starts</strong>
          {next === null ? (
            <p className="small muted">{NOT_REPORTED}</p>
          ) : next.length === 0 ? (
            <p className="small muted">None scheduled.</p>
          ) : (
            <ul className="small" data-testid="sched-next" style={{ margin: 0, paddingLeft: "1.1rem" }}>
              {next.slice(0, 5).map((x) => (
                <li key={x} data-testid="sched-next-time">
                  {formatUtc(x)}
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <strong className="small">Recent automatic starts</strong>
          {recent === null ? (
            <p className="small muted">{NOT_REPORTED}</p>
          ) : recent.length === 0 ? (
            <p className="small muted">None yet.</p>
          ) : (
            <ul className="small" data-testid="sched-recent" style={{ margin: 0, paddingLeft: "1.1rem" }}>
              {recent.slice(0, 5).map((r, i) => (
                <li key={`${r.scheduled_at ?? i}`} data-testid="sched-recent-row">
                  planned {r.scheduled_at ? formatUtc(r.scheduled_at) : NOT_REPORTED} · started {r.started_at ? formatUtc(r.started_at) : NOT_REPORTED}
                  {r.run_id ? (
                    <>
                      {" "}
                      ·{" "}
                      <Link href={automationHref(automationId, tp, null, `/runs/${encodeURIComponent(r.run_id)}`)} data-testid="sched-recent-run">
                        run {shortId(r.run_id)}
                      </Link>
                    </>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
      <FireHistory fires={s.fires ?? null} automationId={automationId} tp={tp} />
      {s.status !== "archived" ? (
        <div>
          <button type="button" className="btn btn-sm" data-testid="sched-edit" aria-expanded={editing} disabled={!!block} onClick={() => setEditing((v) => !v)}>
            {editing ? "Close editor" : "Edit schedule"}
          </button>
        </div>
      ) : null}
      <RoleNote reason={block} testId="sched-edit-role-note" />
      {saved ? (
        <div role="status" data-testid="sched-edit-done">
          <Notice tone="ok">{saved}</Notice>
        </div>
      ) : null}
      {editing ? (
        <ScheduleEditForm
          tp={tp}
          s={s}
          onSaved={(msg) => {
            setSaved(msg);
            setEditing(false);
            d.refresh();
            onChanged();
          }}
        />
      ) : null}
    </div>
  );
}

/** Mission 40 PB: the schedule's recent fires (latest first): outcome, reason, attempts, queueing delay, run. */
function FireHistory({ fires, automationId, tp }: { fires: FireRow[] | null; automationId: string; tp: string | null }) {
  if (fires === null)
    return (
      <p className="small muted" data-testid="sched-fires-missing">
        Earlier starts {NOT_REPORTED}.
      </p>
    );
  if (fires.length === 0)
    return (
      <p className="small muted" data-testid="sched-fires-empty">
        Nothing was started yet.
      </p>
    );
  return (
    <div>
      <strong className="small">Recent starts</strong>
      <ul className="small" data-testid="sched-fires" style={{ margin: 0, paddingLeft: "1.1rem" }}>
        {fires.slice(0, 10).map((f, i) => {
          const t = f.detail?.timing ?? null;
          const busy = f.detail?.tenant_busy ?? null;
          return (
            <li key={f.fire_id ?? `${f.slot}-${f.source}-${i}`} data-testid="sched-fire" data-outcome={f.outcome ?? ""} data-reason={f.reason ?? ""}>
              {f.slot ? formatUtc(f.slot) : NOT_REPORTED} · {reported(f.source)} · <StatusBadge value={f.outcome ?? "not_reported"} />
              {f.reason ? (
                <>
                  {" "}
                  <code>{f.reason}</code>
                  {f.explanation ? ` — ${f.explanation}` : ERROR_TEXT[f.reason] ? ` — ${ERROR_TEXT[f.reason]}` : ""}
                </>
              ) : null}
              {" "}· attempts {reported(f.attempts)}
              {t ? <span data-testid="sched-fire-delay"> · started {secondsText(t.queue_delay_s)} after the planned time</span> : null}
              {busy && busy.retry_in_s ? <span> · retry in {busy.retry_in_s} s (attempt {reported(busy.attempt)} of {reported(busy.max_attempts)})</span> : null}
              {f.run_id ? (
                <>
                  {" "}
                  ·{" "}
                  <Link href={automationHref(automationId, tp, null, `/runs/${encodeURIComponent(f.run_id)}`)} data-testid="sched-fire-run">
                    run {shortId(f.run_id)}
                  </Link>
                </>
              ) : null}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function ScheduleEditForm({ tp, s, onSaved }: { tp: string | null; s: ScheduleDetail; onSaved: (message: string) => void }) {
  const id = useId();
  const spec = s.spec ?? {};
  const [times, setTimes] = useState(Array.isArray(spec.times) ? (spec.times as string[]).join(", ") : "09:00");
  const [weekdays, setWeekdays] = useState<number[]>(Array.isArray(spec.weekdays) ? (spec.weekdays as number[]) : [0]);
  const [every, setEvery] = useState<number>(typeof spec.every_minutes === "number" ? spec.every_minutes : 240);
  const [anchor, setAnchor] = useState(typeof spec.anchor === "string" ? spec.anchor : "06:00");
  const [tz, setTz] = useState(s.timezone);
  const [missed, setMissed] = useState<"skip" | "run_once">(s.missed_policy === "run_once" ? "run_once" : "skip");
  const current = s.temporal?.overlap_policy ?? s.overlap_policy ?? "";
  const [overlap, setOverlap] = useState(current);
  const act = useAction();
  const kind = s.kind;
  const errs = scheduleErrors(kind, kind === "interval" ? anchor : times, weekdays, tz);
  const build = (): SchedulePatch => {
    const body: SchedulePatch = { expected_version: s.version };
    const nextSpec = buildSpec(kind, times, weekdays, every, anchor);
    if (JSON.stringify(nextSpec) !== JSON.stringify(spec)) body.spec = nextSpec;
    if (tz.trim() !== s.timezone) body.timezone = tz.trim();
    if (missed !== (s.missed_policy ?? "skip")) body.missed_policy = missed;
    if (overlap && overlap !== current) body.overlap_policy = overlap;
    return body;
  };
  const changed = Object.keys(build()).length > 1;
  return (
    <form
      className="stack card card-pad"
      data-testid="sched-edit-form"
      onSubmit={(e) => {
        e.preventDefault();
        if (errs.length || !changed) return;
        void act.run(async () => {
          const r = await automationsApi.patchSchedule(tp, s.schedule_id, build());
          const next = r.next_run_at ?? null;
          onSaved(`Schedule saved. It starts by itself, next ${next ? formatUtc(next) : NOT_REPORTED}.`);
        });
      }}
    >
      <p className="small muted">
        Editing a {humanize(kind)} schedule ({describeSpec(kind, spec)}). The kind cannot change; archive it and add a new one instead.
      </p>
      <div className="form-grid">
        {kind !== "interval" ? (
          <div className="field">
            <label htmlFor={`${id}-t`}>Times (HH:MM, comma-separated)</label>
            <input id={`${id}-t`} className="input" data-testid="sched-edit-times" value={times} onChange={(e) => setTimes(e.target.value)} />
          </div>
        ) : (
          <>
            <div className="field">
              <label htmlFor={`${id}-e`}>Every</label>
              <select id={`${id}-e`} className="select" data-testid="sched-edit-every" value={every} onChange={(e) => setEvery(Number(e.target.value))}>
                {INTERVALS.map((m) => (
                  <option key={m} value={m}>
                    {m / 60} h
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor={`${id}-a`}>Anchor (HH:MM)</label>
              <input id={`${id}-a`} className="input" data-testid="sched-edit-anchor" value={anchor} onChange={(e) => setAnchor(e.target.value)} />
            </div>
          </>
        )}
        <div className="field">
          <label htmlFor={`${id}-tz`}>Timezone (IANA)</label>
          <input id={`${id}-tz`} className="input" data-testid="sched-edit-tz" value={tz} maxLength={64} onChange={(e) => setTz(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`${id}-m`}>Missed run policy</label>
          <select id={`${id}-m`} className="select" data-testid="sched-edit-missed" value={missed} onChange={(e) => setMissed(e.target.value as typeof missed)}>
            <option value="skip">Skip missed slots</option>
            <option value="run_once">Run the latest missed slot once</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-o`}>Overlap policy</label>
          <select id={`${id}-o`} className="select" data-testid="sched-edit-overlap" value={overlap} onChange={(e) => setOverlap(e.target.value)}>
            {!current ? <option value="">Not reported (keep)</option> : null}
            {current && !OVERLAP_POLICIES.some(([k]) => k === current) ? <option value={current}>{humanize(current)}</option> : null}
            {OVERLAP_POLICIES.map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </select>
        </div>
        {kind === "weekly" ? (
          <fieldset className="field span-2" style={{ border: 0, padding: 0 }}>
            <legend className="field-label">Weekdays</legend>
            <div className="chip-row">
              {WEEKDAYS.map((d, i) => (
                <label key={d} className="check-row">
                  <input type="checkbox" data-testid={`sched-edit-day-${i}`} checked={weekdays.includes(i)} onChange={(e) => setWeekdays(e.target.checked ? [...weekdays, i].sort() : weekdays.filter((x) => x !== i))} /> {d}
                </label>
              ))}
            </div>
          </fieldset>
        ) : null}
      </div>
      {errs.length ? (
        <ul className="muted small" data-testid="sched-edit-errors">
          {errs.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      ) : null}
      <div className="btn-row">
        <button type="submit" className="btn btn-primary" data-testid="sched-edit-save" disabled={act.busy || errs.length > 0 || !changed}>
          {act.busy ? "Saving…" : "Save schedule"}
        </button>
        {!changed ? <span className="small muted">No changes yet.</span> : null}
      </div>
      <p className="small muted">Saved with expected version {s.version}: if someone changed the schedule first, the backend refuses with VERSION_CONFLICT and nothing changes.</p>
      {act.error ? <ActionError error={act.error} testId="sched-edit-error" /> : null}
    </form>
  );
}
