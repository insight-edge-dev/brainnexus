/**
 * Mission 40 lane PB connected pages against the hermetic fixture backend (project "connected-fixtures"): the run
 * detail (approval link, "started N min late", duration, the scheduler fire with attempts, queueing delay and earlier
 * TENANT_BUSY attempts), schedule fires and the DB/Temporal sync badge, the budget preflight card, the manual takeover
 * card, the publication approval policy note, cascade pause causes with "keep paused", keyboard edge deletion with
 * validation feedback, and unknown ids rendered as "not found". Response shapes follow the backend wire models
 * (RunDetailOut, ScheduleStateOut, BudgetOut, TakeoverOut). Fixtures are synthetic; none of this is backend evidence.
 */
import { expect, test, type Page } from "@playwright/test";
import { CTX_APPROVER, CTX_EDITOR, CTX_VIEWER, VALID, automation, err, installM37, posts, run } from "./fixtures/m37-backend";
import { fireRow, m38Gets, runDetail, scheduleDetail, scheduleRow, stage } from "./fixtures/m38-backend";

/** Mission 43: the editor draws on the shared canvas; its nodes and connections are focusable elements with these ids. */
const flowEdge = (page: Page, from: string, to: string) => page.locator(`.react-flow__edge[data-id="${from}>${to}"]`);

const SLOT = "2026-12-21T03:30:00.000Z";
const BUSY = "another scheduled fire of this client was running; this fire waits and retries (fairness: one running fire per client)";

function check(scope: string, fits: boolean, over: Record<string, unknown> = {}) {
  const code = { brand: "BRAND_BUDGET_EXCEEDED", client: "CLIENT_SPEND_LIMIT_EXCEEDED", automation: "AUTOMATION_MONTHLY_BUDGET_EXCEEDED", account: "ACCOUNT_BUDGET_EXCEEDED" }[scope] ?? "AUTOMATION_DAILY_RUN_LIMIT";
  return { scope, ref: scope === "brand" ? "fx-brand-a" : scope === "account" ? "fx-acc-wa" : scope === "client" ? "fx-client-a" : "fx-auto-1", code, limit: 10000, reserved: fits ? 4000 : 9000, ceiling: 2000, remaining: fits ? 6000 : 1000, fits, ...over };
}
function budget(checks: unknown[], over: Record<string, unknown> = {}) {
  return { automation_id: "fx-auto-1", version: 2, basis: "approved", ceiling_microcredits: 2000, checks, fits: true, refusal_code: null, reservation: "Each run reserves its ceiling before execution; the reservation is released or settled when it finishes.", synthetic: true, ...over };
}
const TAKEOVER_OFF = { tenant_id: "fx-client-a", brand_id: "fx-brand-a", active: false, fence: 3, version: 4, reason: null, taken_at: null, taken_by: null, released_at: null, released_by: null, runs_held: null, approvals_revoked: null };

function pbGets(ctx: unknown, over: Record<string, unknown> = {}): Record<string, unknown> {
  return { ...m38Gets(ctx), "automations/fx-auto-1/budget": budget([check("brand", true)]), "automations/takeovers/fx-brand-a": TAKEOVER_OFF, ...over };
}

test.describe("Automation Studio: execution history (Mission 40 PB)", () => {
  test("scheduled run detail: approval link, started N min late, duration, the fire's attempts and earlier TENANT_BUSY attempts", async ({ page }) => {
    const fire = {
      ...fireRow({ attempts: 3 }),
      timing: { nominal_slot: SLOT, activity_scheduled_at: "2026-12-21T03:33:58.000Z", activity_started_at: "2026-12-21T03:34:00.000Z", queue_delay_s: 240, attempt: 3 },
      history: [
        { outcome: "queued", reason: "TENANT_BUSY_RETRY", at: "2026-12-21T03:30:02.000Z", explanation: BUSY },
        { outcome: "queued", reason: "TENANT_BUSY_RETRY", at: "2026-12-21T03:31:02.000Z", explanation: BUSY },
      ],
    };
    const detail = runDetail("fx-run-sched", "awaiting_approval", [stage("research", "succeeded"), stage("script", "succeeded"), stage("qa", "succeeded")], {
      trigger: "schedule",
      scheduled_for: SLOT,
      started_at: "2026-12-21T03:34:00.000Z",
      finished_at: "2026-12-21T03:35:35.000Z",
      waiting_for: { stage: "approval", approval_id: "fx-approval-000000000123" },
      fire,
      timing: { scheduled_for: SLOT, started_at: "2026-12-21T03:34:00.000Z", finished_at: "2026-12-21T03:35:35.000Z", start_delay_s: 240, duration_s: 95 },
    });
    const log = await installM37(page, pbGets(CTX_EDITOR, { "automations/runs/fx-run-sched": detail }));
    await page.goto("/automations/fx-auto-1/runs/fx-run-sched");
    await expect(page.getByTestId("run-detail")).toHaveAttribute("data-status", "awaiting_approval");
    await expect(page.getByTestId("run-late")).toContainText("started 4 min late");
    await expect(page.getByTestId("run-late")).toHaveAttribute("data-delay", "240");
    await expect(page.getByTestId("run-duration")).toHaveText("95 s");
    await expect(page.getByTestId("run-approval")).toContainText("A second person decides");
    await expect(page.getByTestId("run-approval-link")).toHaveAttribute("href", "/approvals/fx-approval-000000000123");
    await expect(page.getByTestId("run-fire")).toHaveAttribute("data-outcome", "executed");
    await expect(page.getByTestId("run-fire-attempts")).toHaveText("3");
    await expect(page.getByTestId("run-fire-delay")).toHaveText("4 min after the planned time (attempt 3)");
    await expect(page.getByTestId("run-fire-history-row")).toHaveCount(2);
    await expect(page.getByTestId("run-fire-history-row").first()).toHaveAttribute("data-reason", "TENANT_BUSY_RETRY");
    await expect(page.getByTestId("run-fire-history")).toContainText("one running fire per client");
    await expect(page.getByTestId("run-stage-progress-text")).toHaveText("3 of 3 done");
    expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
  });

  test("a run refused by the brand budget: failure code and reason; no production run means stages and timing are not reported", async ({ page }) => {
    const detail = runDetail("fx-run-budget", "failed", [], {
      error_code: "BRAND_BUDGET_EXCEEDED",
      production_run_id: null,
      failure: { error_code: "BRAND_BUDGET_EXCEEDED", explanation: "the brand's monthly budget would be exceeded", message: null },
      timing: { scheduled_for: null, started_at: null, finished_at: "2026-12-21T10:00:01.000Z", start_delay_s: null, duration_s: null },
    });
    await installM37(page, pbGets(CTX_EDITOR, { "automations/runs/fx-run-budget": detail }));
    await page.goto("/automations/fx-auto-1/runs/fx-run-budget");
    await expect(page.getByTestId("run-detail-failure")).toHaveAttribute("data-code", "BRAND_BUDGET_EXCEEDED");
    await expect(page.getByTestId("run-detail-failure")).toContainText("brand's monthly budget");
    await expect(page.getByTestId("run-stages-missing")).toContainText("not reported");
    await expect(page.getByTestId("run-duration")).toHaveText("not reported");
    await expect(page.getByTestId("run-slot")).toContainText("not scheduled (manual or test run)");
    await expect(page.getByTestId("run-late")).toHaveCount(0); // lateness is only for scheduled runs
    await expect(page.getByTestId("run-approval")).toContainText("No approval was asked for");
    await expect(page.getByTestId("run-fire")).toHaveCount(0);
    await expect(page.getByTestId("run-cost")).toContainText("used not reported");
  });

  test("run history: scheduled runs say how late they started; missing timing is 'not reported', never on time", async ({ page }) => {
    const late = { ...run("fx-run-late", "awaiting_approval"), trigger: "schedule", scheduled_for: SLOT, timing: { scheduled_for: SLOT, started_at: "2026-12-21T03:40:00.000Z", finished_at: null, start_delay_s: 600, duration_s: null } };
    const unknown = { ...run("fx-run-unk", "queued"), trigger: "schedule", scheduled_for: SLOT, timing: null };
    const log = await installM37(page, pbGets(CTX_EDITOR, { "automations/runs": { items: [late, unknown, run("fx-run-manual", "succeeded")], total: 3, limit: 100, offset: 0 } }));
    await page.goto("/automations/fx-auto-1");
    await expect(page.getByTestId("run-row")).toHaveCount(3);
    await expect(page.locator('[data-run="fx-run-late"]').getByTestId("run-late")).toContainText("started 10 min late");
    await expect(page.locator('[data-run="fx-run-unk"]').getByTestId("run-late")).toContainText("not reported");
    await expect(page.locator('[data-run="fx-run-manual"]').getByTestId("run-late")).toHaveCount(0);
    expect(log.calls.some((c) => c.method === "GET" && c.path === "automations/runs" && new URLSearchParams(c.search).get("automation_id") === "fx-auto-1")).toBe(true);
  });
});

test.describe("Automation Studio: schedule fires and sync (Mission 40 PB)", () => {
  test("fire history shows outcomes, fairness deferrals, retries and queueing delay; recent Temporal actions link to their runs", async ({ page }) => {
    const fires = [
      fireRow({ fire_id: "fx-fire-3", slot: "2026-12-21T09:30:00.000Z", outcome: "skipped", reason: "DEFERRED_TENANT_BUSY", explanation: "another scheduled fire of this client kept running through every retry; this slot was deferred and nothing ran (recorded, never dropped silently)", run_id: null, run_status: null, workflow_id: "bn-fire-fx-sched-1-20261221T0930", attempts: 8, detail: { tenant_busy: { attempt: 8, max_attempts: 8, retry_in_s: null }, timing: { nominal_slot: "2026-12-21T09:30:00.000Z", queue_delay_s: 1800, attempt: 8 } } }),
      fireRow({ fire_id: "fx-fire-2", slot: "2026-12-21T06:30:00.000Z", outcome: "queued", reason: "TENANT_BUSY_RETRY", explanation: BUSY, run_id: null, run_status: null, workflow_id: "bn-fire-fx-sched-1-20261221T0630", attempts: 2, detail: { tenant_busy: { attempt: 2, max_attempts: 8, retry_in_s: 60 }, timing: { nominal_slot: "2026-12-21T06:30:00.000Z", queue_delay_s: 32, attempt: 2 } } }),
      fireRow(),
    ];
    await installM37(page, pbGets(CTX_EDITOR, { "automations/schedules/fx-sched-1": scheduleDetail({}, {}, fires) }));
    await page.goto("/automations/fx-auto-1");
    await page.getByTestId("sched-details").click();
    await expect(page.getByTestId("temporal-state")).toHaveAttribute("data-state", "active"); // the backend says "present"
    await expect(page.getByTestId("sched-in-sync")).toHaveAttribute("data-in-sync", "true");
    await expect(page.getByTestId("sched-recent-run")).toHaveAttribute("href", "/automations/fx-auto-1/runs/fx-run-sched");
    const rows = page.getByTestId("sched-fire");
    await expect(rows).toHaveCount(3);
    await expect(rows.nth(0)).toHaveAttribute("data-outcome", "skipped");
    await expect(rows.nth(0)).toHaveAttribute("data-reason", "DEFERRED_TENANT_BUSY");
    await expect(rows.nth(0)).toContainText("deferred and nothing ran");
    await expect(rows.nth(0).getByTestId("sched-fire-delay")).toContainText("started 30 min after the planned time");
    await expect(rows.nth(1)).toContainText("retry in 60 s (attempt 2 of 8)");
    await expect(rows.nth(2).getByTestId("sched-fire-run")).toHaveAttribute("href", "/automations/fx-auto-1/runs/fx-run-sched");
  });

  test("drift between the database and Temporal is said plainly; no fires yet is not an error", async ({ page }) => {
    await installM37(page, pbGets(CTX_EDITOR, { "automations/schedules/fx-sched-1": scheduleDetail({}, { state: "paused" }, [], false) }));
    await page.goto("/automations/fx-auto-1");
    await page.getByTestId("sched-details").click();
    await expect(page.getByTestId("temporal-state")).toHaveAttribute("data-state", "paused");
    await expect(page.getByTestId("sched-in-sync")).toHaveAttribute("data-in-sync", "false");
    await expect(page.getByTestId("sched-in-sync")).toContainText("being updated");
    await expect(page.getByTestId("sched-fires-empty")).toBeVisible();
  });

  test("an unknown schedule is 'not found' (no retry), not a connection error", async ({ page }) => {
    await installM37(page, pbGets(CTX_EDITOR, { "automations/schedules/fx-sched-1": undefined }), (c) =>
      c.method === "GET" && c.path === "automations/schedules/fx-sched-1" ? err(404, "SCHEDULE_NOT_FOUND", "schedule not found") : undefined,
    );
    await page.goto("/automations/fx-auto-1");
    await page.getByTestId("sched-details").click();
    await expect(page.getByTestId("sched-detail-not-found")).toHaveAttribute("data-code", "SCHEDULE_NOT_FOUND");
    await expect(page.getByTestId("sched-detail-not-found").getByRole("button")).toHaveCount(0);
    await expect(page.getByTestId("sched-detail-error")).toHaveCount(0);
  });

  test("cascade pause cause is explained; 'keep paused' turns it into a human pause with the record version", async ({ page }) => {
    const a = automation({
      status: "active",
      approved_version: 2,
      schedules: [scheduleRow({ status: "paused", status_reason: "CASCADE:BRAND_PAUSED", next_run_at: null, version: 2 }), scheduleRow({ schedule_id: "fx-sched-2", status: "paused", status_reason: null, next_run_at: null, version: 1 })],
    });
    const log = await installM37(page, pbGets(CTX_EDITOR, { "automations/fx-auto-1": a }), (c) =>
      c.method === "POST" && c.path === "automations/schedules/fx-sched-1/status" ? { body: scheduleRow({ status: "paused", status_reason: null, next_run_at: null, version: 3 }) } : undefined,
    );
    await page.goto("/automations/fx-auto-1");
    const cascade = page.locator('[data-testid="sched-row"][data-schedule="fx-sched-1"]');
    const human = page.locator('[data-testid="sched-row"][data-schedule="fx-sched-2"]');
    await expect(cascade.getByTestId("sched-cause")).toHaveAttribute("data-reason", "CASCADE:BRAND_PAUSED");
    await expect(cascade.getByTestId("sched-cause")).toContainText("the brand is paused; it resumes by itself when every cause clears");
    await expect(human.getByTestId("sched-cause")).toContainText("Paused by a person");
    await expect(human.getByTestId("sched-keep-paused")).toHaveCount(0);
    await cascade.getByTestId("sched-keep-paused").click();
    await expect.poll(() => posts(log.calls, "automations/schedules/fx-sched-1/status").length).toBe(1);
    expect(posts(log.calls, "automations/schedules/fx-sched-1/status")[0].body).toEqual({ status: "paused", expected_version: 2 });
  });
});

test.describe("Automation Studio: budget, takeover and approval policy (Mission 40 PB)", () => {
  test("budget preflight: every check with limit, reserved and remaining; a refusal names its code; none set is said plainly", async ({ page }) => {
    await installM37(page, pbGets(CTX_EDITOR, { "automations/fx-auto-1/budget": budget([check("account", true), check("brand", true), check("client", true)]) }));
    await page.goto("/automations/fx-auto-1");
    const card = page.getByTestId("auto-budget");
    await expect(card).toHaveAttribute("data-verdict", "fits");
    await expect(card.getByTestId("budget-check")).toHaveCount(3);
    await expect(card.locator('[data-testid="budget-check"][data-scope="brand"]')).toHaveAttribute("data-fits", "true");
    await expect(card.getByTestId("budget-ceiling")).toContainText("approved version v2");
    await expect(card.getByTestId("budget-refusal")).toHaveCount(0);

    await installM37(page, pbGets(CTX_EDITOR, { "automations/fx-auto-1/budget": budget([check("brand", false), check("client", true)], { fits: false, refusal_code: "BRAND_BUDGET_EXCEEDED" }) }));
    await page.goto("/automations/fx-auto-1");
    await expect(card).toHaveAttribute("data-verdict", "refused");
    await expect(card.getByTestId("budget-verdict")).toHaveText("next run would be refused");
    await expect(card.getByTestId("budget-refusal")).toHaveAttribute("data-code", "BRAND_BUDGET_EXCEEDED");
    await expect(card.getByTestId("budget-refusal")).toContainText("Nothing was run");
    await expect(card.locator('[data-testid="budget-check"][data-scope="brand"]')).toHaveAttribute("data-fits", "false");
    await expect(card.locator('[data-testid="budget-check"][data-scope="brand"] [data-code="BRAND_BUDGET_EXCEEDED"]')).toContainText("brand's monthly budget would be exceeded");

    await installM37(page, pbGets(CTX_EDITOR, { "automations/fx-auto-1/budget": budget([], { basis: "test", version: 2 }) }));
    await page.goto("/automations/fx-auto-1");
    await expect(card.getByTestId("budget-none")).toBeVisible();
    await expect(card.getByTestId("budget-ceiling")).toContainText("a test run");
  });

  test("brand monthly budget is set from the brand settings (no code or SQL); bad values are refused before saving", async ({ page }) => {
    const brand = { brand_id: "fx-brand-a", name: "Fixture Brand A", status: "active", settings: { language: "en", monthly_budget_microcredits: 250000 }, version: 2 };
    const log = await installM37(page, { ...m38Gets(CTX_EDITOR), "clients/fx-client-a/brands/fx-brand-a": brand }, (c) =>
      c.method === "PATCH" ? { body: { ...brand, settings: { language: "en", monthly_budget_microcredits: 500000 }, version: 3 } } : undefined,
    );
    await page.goto("/workspace");
    await page.getByTestId("ws-tab-brand").click();
    const field = page.getByTestId("brand-setting-monthly_budget_microcredits");
    await expect(field).toHaveValue("0.25");
    await field.fill("12x");
    await expect(page.getByTestId("brand-budget-error")).toContainText("an amount from 0 to 1,000,000,000 credits");
    await expect(page.getByTestId("brand-save")).toBeDisabled();
    await field.fill("0.5");
    await expect(page.getByTestId("brand-budget-error")).toHaveCount(0);
    await page.getByTestId("brand-save").click();
    await expect.poll(() => posts(log.calls, "clients/fx-client-a/brands/fx-brand-a", "PATCH").length).toBe(1);
    expect(posts(log.calls, "clients/fx-client-a/brands/fx-brand-a", "PATCH")[0].body).toEqual({ expected_version: 2, settings: { monthly_budget_microcredits: 500000 } });
  });

  test("budget preflight unavailable is an explained card state; the page still works", async ({ page }) => {
    await installM37(page, pbGets(CTX_EDITOR, { "automations/fx-auto-1/budget": undefined }), (c) =>
      c.path === "automations/fx-auto-1/budget" ? err(409, "NOT_VALIDATED", "no validated version to estimate") : undefined,
    );
    await page.goto("/automations/fx-auto-1");
    await expect(page.getByTestId("budget-error")).toHaveAttribute("data-code", "NOT_VALIDATED");
    await expect(page.getByTestId("auto-budget")).toHaveAttribute("data-verdict", "");
    await expect(page.getByTestId("connection-error")).toHaveCount(0);
    await expect(page.getByTestId("ver-row")).toHaveCount(2);
  });

  test("manual takeover: take needs a reason; hand back sends the fence; a viewer sees the role reason", async ({ page }) => {
    let state: Record<string, unknown> = TAKEOVER_OFF;
    const log = await installM37(page, pbGets(CTX_EDITOR), (c) => {
      if (c.method === "GET" && c.path === "automations/takeovers/fx-brand-a") return { body: state };
      if (c.method === "POST" && c.path === "automations/takeovers/fx-brand-a/take") {
        state = { ...TAKEOVER_OFF, active: true, fence: 4, version: 5, reason: (c.body as { reason: string }).reason, taken_at: SLOT, taken_by: "fx-editor", runs_held: ["fx-run-queued"], approvals_revoked: [] };
        return { body: state };
      }
      if (c.method === "POST" && c.path === "automations/takeovers/fx-brand-a/release") {
        state = { ...state, active: false, version: 6, released_at: SLOT, released_by: "fx-editor" };
        return { body: state };
      }
      return undefined;
    });
    await page.goto("/automations/fx-auto-1");
    const card = page.getByTestId("auto-takeover");
    await expect(card).toHaveAttribute("data-active", "false");
    await card.getByTestId("takeover-take").click();
    await expect(page.getByTestId("takeover-dialog-submit")).toBeDisabled();
    await page.getByTestId("takeover-dialog-reason").fill("client asked for a manual week");
    await page.getByTestId("takeover-dialog-submit").click();
    await expect(page.getByTestId("takeover-done")).toContainText("Waiting runs stopped: 1. Approval requests of automations withdrawn: 0");
    expect(posts(log.calls, "automations/takeovers/fx-brand-a/take")[0].body).toEqual({ reason: "client asked for a manual week" });
    await expect(card).toHaveAttribute("data-active", "true");
    await expect(card.getByTestId("takeover-state")).toHaveText("a human has control");
    await card.getByTestId("takeover-release").click();
    await expect.poll(() => posts(log.calls, "automations/takeovers/fx-brand-a/release").length).toBe(1);
    expect(posts(log.calls, "automations/takeovers/fx-brand-a/release")[0].body).toEqual({ expected_fence: 4 });
    await expect(card).toHaveAttribute("data-active", "false");

    await installM37(page, pbGets(CTX_VIEWER));
    await page.goto("/automations/fx-auto-1");
    await expect(page.getByTestId("takeover-take")).toBeDisabled();
    await expect(page.getByTestId("takeover-role-note")).toContainText("You have: Read-only");
  });

  test("the publication approval policy is shown: dual independent needs two different humans for every produced item", async ({ page }) => {
    await installM37(page, pbGets(CTX_APPROVER, { "automations/fx-auto-1": automation({ approval_policy: { policy: "dual_independent", source: "brand", required_signers: 2 } }) }));
    await page.goto("/automations/fx-auto-1");
    const note = page.getByTestId("auto-approval-policy");
    await expect(note).toHaveAttribute("data-policy", "dual_independent");
    await expect(note).toContainText("two different human approvers");
    await expect(note).toContainText("set on the brand");
    await page.locator('[data-testid="ver-row"][data-version="2"]').getByTestId("ver-approve").click();
    await expect(page.getByTestId("ver-dual-note")).toContainText("two different human approvers, neither the author");

    await installM37(page, pbGets(CTX_APPROVER));
    await page.goto("/automations/fx-auto-1");
    await expect(note).toHaveAttribute("data-policy", "");
    await expect(note).toContainText("not reported");
  });
});

test.describe("workflow editor and unknown ids (Mission 40 PB)", () => {
  test("Delete or Backspace on a connection removes it, keeps focus on the canvas and reports the re-validation", async ({ page }) => {
    await installM37(page, pbGets(CTX_EDITOR), (c) => {
      if (c.path !== "automations/validate") return undefined;
      const d = (c.body as { definition: { edges: { from: string; to: string }[] } }).definition;
      const broken = !d.edges.some((e) => e.from === "research_1" && e.to === "script_generation_2");
      return { body: broken ? { ...VALID, valid: false, issues: [{ code: "UNREACHABLE_NODE", message: "script generation has no input", node: "script_generation_2" }, { code: "CONTROL_BYPASSED", message: "a path skips quality assurance", node: null }] } : VALID };
    });
    await page.goto("/automations/fx-auto-1/editor");
    await expect(page.locator(".react-flow__edge")).toHaveCount(6);
    await flowEdge(page, "human_approval_5", "scheduling_preparation_6").focus();
    await page.keyboard.press("Backspace");
    await expect(page.locator(".react-flow__edge")).toHaveCount(5);
    await expect(page.getByTestId("editor-canvas")).toBeFocused();
    await expect(page.getByTestId("editor-message")).toContainText("Removed the connection from “Independent human approval” to “Scheduling preparation”. The draft is still valid.");
    await flowEdge(page, "research_1", "script_generation_2").focus();
    await page.keyboard.press("Delete");
    await expect(page.locator(".react-flow__edge")).toHaveCount(4);
    await expect(page.getByTestId("editor-message")).toContainText("The draft now has 2 point(s) to fix before saving");
    await expect(page.getByTestId("editor-message")).toHaveAttribute("data-tone", "warn");
    await expect(page.getByTestId("editor-issue")).toHaveCount(2);
  });

  test("an unknown automation id is 'not found' on the detail and the editor, never a connection error", async ({ page }) => {
    await installM37(page, pbGets(CTX_EDITOR), (c) =>
      c.method === "GET" && c.path.startsWith("automations/fx-auto-gone") ? err(404, "NOT_FOUND", "automation not found") : undefined,
    );
    for (const path of ["/automations/fx-auto-gone", "/automations/fx-auto-gone/editor"]) {
      await page.goto(path);
      await expect(page.getByTestId("not-found")).toBeVisible();
      await expect(page.getByTestId("connection-error")).toHaveCount(0);
    }
  });
});
