/** Node-only unit tests for the Mission 40 lane PB display and wire rules (no browser page is opened). */
import { expect, test } from "@playwright/test";
import {
  ERROR_TEXT,
  pauseCauseText,
  runDetailFromWire,
  scheduleDetailFromWire,
  secondsText,
  startDelayText,
  type RunDetailWire,
  type ScheduleStateWire,
} from "../src/lib/multiclient-client";
import { NOT_REPORTED, countText, lengthText, sumReportedLengths } from "../src/lib/reported";

test("a total over items is never a partial sum: any unreported list makes it 'not reported'", () => {
  expect(sumReportedLengths([])).toBe(0); // no items: a reported 0
  expect(sumReportedLengths([[1], [2, 3], []])).toBe(3);
  expect(sumReportedLengths([[1], undefined])).toBeNull();
  expect(sumReportedLengths([null])).toBeNull();
  expect(countText(sumReportedLengths([[1], undefined]))).toBe(NOT_REPORTED);
  expect(lengthText(undefined)).toBe(NOT_REPORTED);
  expect(lengthText([])).toBe("0");
});

test("lateness and durations: unknown is 'not reported', never 'on time' or 0", () => {
  expect(startDelayText(null)).toBe(NOT_REPORTED);
  expect(startDelayText(undefined)).toBe(NOT_REPORTED);
  expect(startDelayText(Number.NaN)).toBe(NOT_REPORTED);
  expect(startDelayText(0)).toBe("started on time");
  expect(startDelayText(59)).toBe("started on time");
  expect(startDelayText(60)).toBe("started 1 min late");
  expect(startDelayText(600)).toBe("started 10 min late");
  expect(startDelayText(7200)).toBe("started 2 h late");
  expect(secondsText(null)).toBe(NOT_REPORTED);
  expect(secondsText(-1)).toBe(NOT_REPORTED);
  expect(secondsText(0.25)).toBe("250 ms");
  expect(secondsText(9.5)).toBe("9.5 s");
  expect(secondsText(95)).toBe("95 s");
  expect(secondsText(600)).toBe("10 min");
});

test("pause causes in plain words: cascades resume by themselves, escalations need a human", () => {
  expect(pauseCauseText(null)).toBeNull();
  expect(pauseCauseText("CASCADE:BRAND_PAUSED")).toContain("the brand is paused; it resumes by itself");
  expect(pauseCauseText("CASCADE:ACCOUNT_SUSPENDED")).toContain("the account is suspended");
  expect(pauseCauseText("CASCADE:YOUTUBE_REVOKED")).toContain("connection was revoked");
  expect(pauseCauseText("ESCALATED_CONSECUTIVE_FAILURES")).toContain("a human must resume it");
  for (const code of ["BRAND_BUDGET_EXCEEDED", "TENANT_BUSY_RETRY", "DEFERRED_TENANT_BUSY", "MISSED_SLOT", "TAKEOVER_ACTIVE", "DUPLICATE_APPROVER", "NOT_FOUND"]) expect(ERROR_TEXT[code], code).toBeTruthy();
});

test("run detail wire (RunDetailOut) is flattened; unreadable progress or no production run → stages not reported", () => {
  const base: RunDetailWire = {
    run: { run_id: "r1", automation_id: "a1", automation_version: 1, trigger: "schedule", status: "awaiting_approval", synthetic: true, attempt: 2, error_code: null } as RunDetailWire["run"],
    status: "awaiting_approval",
    production_run_id: "p1",
    stages: [{ stage: "qa", status: "succeeded" }],
    progress: { production_run_id: "p1", run_status: "AWAITING_APPROVAL", waiting_for: { stage: "approval", approval_id: "ap1" } },
    failure: null,
    fire: { outcome: "executed", attempts: 2, timing: { queue_delay_s: 61, attempt: 2 } },
    timing: { start_delay_s: 61, duration_s: 12 },
    synthetic: true,
    published: false,
  };
  const r = runDetailFromWire(base);
  expect(r.run_id).toBe("r1");
  expect(r.attempt).toBe(2);
  expect(r.stages).toHaveLength(1);
  expect(r.waiting_for?.approval_id).toBe("ap1");
  expect(r.fire?.attempts).toBe(2);
  expect(r.timing?.start_delay_s).toBe(61);
  expect(r.published).toBe(false);
  expect(runDetailFromWire({ ...base, progress: { ...base.progress, error: "KeyError" } }).stages).toBeNull();
  expect(runDetailFromWire({ ...base, production_run_id: null, stages: [] }).stages).toBeNull();
  expect(runDetailFromWire({ ...base, timing: null }).timing).toBeNull();
  expect(runDetailFromWire({ ...base, progress: null }).waiting_for).toBeNull();
});

test("schedule wire (ScheduleStateOut): 'present' is active, recent actions find their run by workflow id, absent stays absent", () => {
  const w: ScheduleStateWire = {
    schedule: { schedule_id: "s1", automation_id: "a1", kind: "daily", spec: { times: ["09:00"] }, timezone: "UTC", status: "active", next_run_at: null, production_enabled: false, version: 3 } as ScheduleStateWire["schedule"],
    temporal: { state: "present", next_action_times: [], recent_actions: [{ scheduled_at: "2026-12-21T03:30:00.000Z", started_at: null, workflow_id: "wf-1" }, { scheduled_at: null, started_at: null, workflow_id: "wf-x" }] },
    fires: [{ workflow_id: "wf-1", run_id: "run-1", outcome: "executed" }],
    in_sync: true,
    synthetic: true,
  };
  const s = scheduleDetailFromWire(w);
  expect(s.schedule_id).toBe("s1");
  expect(s.version).toBe(3);
  expect(s.temporal?.state).toBe("active");
  expect(s.temporal?.recent_actions?.map((x) => x.run_id)).toEqual(["run-1", null]);
  expect(s.fires).toHaveLength(1);
  expect(s.in_sync).toBe(true);
  expect(scheduleDetailFromWire({ ...w, temporal: { state: "absent" } }).temporal?.state).toBe("absent");
  expect(scheduleDetailFromWire({ ...w, temporal: { state: "absent" } }).temporal?.recent_actions).toBeNull();
  expect(scheduleDetailFromWire({ ...w, temporal: null }).temporal).toBeNull();
  expect(scheduleDetailFromWire({ ...w, fires: undefined, in_sync: undefined }).fires).toBeNull();
  expect(scheduleDetailFromWire({ ...w, in_sync: undefined }).in_sync).toBeNull();
});
