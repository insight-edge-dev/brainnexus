/**
 * Mission 38 lane D connected pages against the hermetic fixture backend (project "connected-fixtures"):
 * Automation Studio completion (settings, account picker, Temporal schedule panel + PATCH, run detail with stage
 * polling and recovery, version diff, editor edge deletion and keyboard) and the multi-client dashboards (Super Admin
 * client list, client profile, Team, Media, Notifications, Audit, Analytics, account suspend/resume). Every action
 * must reach the BFF with the documented method, path and body; refusal codes are surfaced; role-gated controls are
 * disabled with a reason; nothing leaves loopback. Fixtures are synthetic; none of this is backend evidence.
 */
import { expect, test, type Page } from "@playwright/test";
import { CTX_ADMIN, CTX_EDITOR, CTX_VIEWER, VALID, account, automation, client, err, installM37, posts, summary } from "./fixtures/m37-backend";
import { ANALYTICS, UNREAD, m38Gets, member, notification, runDetail, runRow, scheduleDetail, scheduleRow, stage } from "./fixtures/m38-backend";

/** Mission 43: the editor draws on the shared canvas; its nodes and connections are focusable elements with these ids. */
const flowNode = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`);
const flowEdge = (page: Page, from: string, to: string) => page.locator(`.react-flow__edge[data-id="${from}>${to}"]`);

test.describe("Automation Studio: settings and accounts", () => {
  test("settings card: new fields save as a new draft version; mock-only providers; mandatory approval locked", async ({ page }) => {
    const log = await installM37(page, m38Gets(CTX_EDITOR), (c) => (c.method === "POST" && c.path === "automations/fx-auto-1/versions" ? { status: 201, body: automation({ latest_version: 3 }) } : undefined));
    await page.goto("/automations/fx-auto-1");
    await expect(page.getByTestId("settings-summary")).toContainText("WhatsApp text");
    await expect(page.getByTestId("settings-summary-instructions")).toHaveText("not set");
    await expect(page.getByTestId("settings-providers")).toContainText("simulated: paid work is switched off");
    await page.getByTestId("settings-edit").click();
    await expect(page.getByTestId("settings-providers").getByRole("link", { name: "provider selection" })).toHaveAttribute("href", "/platform/provider-selection");
    await page.getByTestId("settings-instructions").fill("Explain one savings idea in plain words.");
    await expect(page.getByTestId("settings-language").locator("option")).toHaveText(["The language of the brand", "English", "Hindi"]); // a wrong one cannot be typed
    await page.getByTestId("settings-topic").fill("ab");
    await expect(page.getByTestId("settings-errors")).toContainText("Topic hint");
    await expect(page.getByTestId("settings-save")).toBeDisabled();
    await page.getByTestId("settings-topic").fill("");
    await page.getByTestId("settings-language").selectOption("hi");
    await expect(page.getByTestId("settings-creative")).toContainText("None is approved yet");
    await page.getByTestId("settings-audience").fill("first-time savers");
    await page.getByTestId("settings-provider-script").selectOption("openai");
    await expect(page.getByTestId("settings-provider-effective")).toHaveAttribute("data-real", "true");
    await expect(page.getByTestId("settings-provider-effective")).toContainText("simulated: paid work is switched off");
    await expect(page.getByTestId("settings-stage-content")).toBeChecked();
    await expect(page.getByTestId("settings-stage-content")).toBeDisabled();
    await page.getByTestId("settings-stage-compliance").check();
    await page.getByTestId("settings-monthly").fill("0.0001");
    await expect(page.getByTestId("settings-errors")).toContainText("cannot be below the budget per run");
    await page.getByTestId("settings-monthly").fill("0.2");
    // Account picker: the disabled-scope Instagram account and the WhatsApp/YouTube mismatch are explained, not offered.
    const picker = page.getByTestId("settings-accounts");
    await expect(picker.locator('[data-account="fx-acc-ig"]')).toHaveAttribute("data-eligible", "false");
    await expect(picker.locator('[data-account="fx-acc-ig"] input')).toBeDisabled();
    await expect(picker.locator('[data-account="fx-acc-yt"]')).toContainText("whatsapp_text content cannot go to youtube");
    await picker.locator('[data-account="fx-acc-wa"] input').check();
    await page.getByTestId("settings-save").click();
    await expect(page.getByTestId("settings-done")).toContainText("draft v3");
    const body = posts(log.calls, "automations/fx-auto-1/versions")[0].body as { expected_latest_version: number; definition: { settings: Record<string, unknown>; nodes: unknown[] } };
    expect(body.expected_latest_version).toBe(2);
    expect(body.definition.nodes).toHaveLength(7);
    expect(body.definition.settings).toEqual({
      content_format: "whatsapp_text",
      budget_microcredits: 20000,
      content_instructions: "Explain one savings idea in plain words.",
      language: "hi",
      audience: "first-time savers",
      provider_preferences: { script: "openai" },
      approval_requirements: { stages: ["content", "compliance"] },
      monthly_budget_microcredits: 200000,
      account_ids: ["fx-acc-wa"],
    });
  });

  test("settings: a client viewer cannot edit (reason shown)", async ({ page }) => {
    await installM37(page, m38Gets(CTX_VIEWER));
    await page.goto("/automations/fx-auto-1");
    await expect(page.getByTestId("settings-edit")).toBeDisabled();
    await expect(page.getByTestId("settings-role-note")).toContainText("You have: Read-only");
  });

  test("settings: VERSION_CONFLICT on save is surfaced and nothing is assumed saved", async ({ page }) => {
    await installM37(page, m38Gets(CTX_EDITOR), (c) => (c.path === "automations/fx-auto-1/versions" ? err(409, "VERSION_CONFLICT", "a newer version exists") : undefined));
    await page.goto("/automations/fx-auto-1");
    await page.getByTestId("settings-edit").click();
    await page.getByTestId("settings-audience").fill("retirees");
    await page.getByTestId("settings-save").click();
    await expect(page.getByTestId("settings-error")).toHaveAttribute("data-code", "VERSION_CONFLICT");
    await expect(page.getByTestId("settings-form")).toBeVisible();
  });

  test("create: template + eligible accounts only; account_ids in the POST body", async ({ page }) => {
    const log = await installM37(page, m38Gets(CTX_EDITOR), (c) => (c.method === "POST" && c.path === "automations" ? { status: 201, body: automation() } : undefined));
    await page.goto("/automations");
    await page.getByTestId("auto-create-open").click();
    await page.getByTestId("auto-template").first().click();
    const picker = page.getByTestId("auto-create-accounts");
    await expect(picker.locator('[data-account="fx-acc-ig"] input')).toBeDisabled();
    await expect(picker.locator('[data-account="fx-acc-ig"]')).toContainText("disabled");
    await picker.locator('[data-account="fx-acc-wa"] input').check();
    await page.getByTestId("auto-name").fill("Weekly tips");
    await page.getByTestId("auto-create-submit").click();
    await page.waitForURL("**/automations/fx-auto-1");
    expect(posts(log.calls, "automations")[0].body).toEqual({ brand_id: "fx-brand-a", name: "Weekly tips", template_id: "whatsapp_educational", settings: { account_ids: ["fx-acc-wa"] } });
  });
});

test.describe("Automation Studio: Temporal schedules", () => {
  test("schedule panel shows automatic (Temporal) state and next fires; PATCH sends only changes + expected_version", async ({ page }) => {
    let patches = 0;
    const gets = m38Gets(CTX_EDITOR);
    const own = gets["automations/fx-auto-1"] as Record<string, unknown>;
    let status = "active";
    const log = await installM37(page, gets, (c) => {
      if (c.method === "GET" && c.path === "automations/fx-auto-1") return { body: { ...own, status } };
      if (c.method === "PATCH" && c.path === "automations/schedules/fx-sched-1") {
        patches += 1;
        return patches === 1 ? err(409, "VERSION_CONFLICT", "schedule changed since it was read") : { body: scheduleRow({ version: 1, spec: { times: ["08:00", "19:30"] } }) };
      }
      return undefined;
    });
    await page.goto("/automations/fx-auto-1");
    await expect(page.getByTestId("sched-row").first()).toContainText("starts by itself");
    await expect(page.getByTestId("sched-waits")).toHaveCount(0);
    await page.getByTestId("sched-details").click();
    await expect(page.getByTestId("sched-automatic")).toHaveText("starts by itself");
    await expect(page.getByTestId("temporal-state")).toHaveAttribute("data-state", "active");
    await expect(page.getByTestId("sched-next-time")).toHaveCount(3);
    await expect(page.getByTestId("sched-recent-run")).toHaveAttribute("href", "/automations/fx-auto-1/runs/fx-run-sched");
    await expect(page.getByTestId("sched-detail")).toContainText("starts late by at most 15 min");
    await page.getByTestId("sched-edit").click();
    await expect(page.getByTestId("sched-edit-save")).toBeDisabled(); // nothing changed yet
    await page.getByTestId("sched-edit-times").fill("8:00");
    await expect(page.getByTestId("sched-edit-errors")).toContainText("HH:MM");
    await page.getByTestId("sched-edit-times").fill("08:00, 19:30");
    await page.getByTestId("sched-edit-missed").selectOption("run_once");
    await page.getByTestId("sched-edit-save").click();
    await expect(page.getByTestId("sched-edit-error")).toHaveAttribute("data-code", "VERSION_CONFLICT");
    await expect(page.getByTestId("sched-edit-error")).toContainText("Reload");
    await page.getByTestId("sched-edit-save").click();
    await expect(page.getByTestId("sched-edit-done")).toContainText("It starts by itself");
    const bodies = posts(log.calls, "automations/schedules/fx-sched-1", "PATCH").map((c) => c.body);
    expect(bodies).toHaveLength(2);
    expect(bodies[0]).toEqual({ expected_version: 0, spec: { times: ["08:00", "19:30"] }, missed_policy: "run_once" });
    // Nothing on this page starts a run: no POST to runs or tick happened.
    expect(log.calls.filter((c) => c.method === "POST" && /runs|tick/.test(c.path))).toEqual([]);
    // the automation itself is paused: its schedule is kept but starts nothing, and the page says so
    status = "paused";
    await page.reload();
    await expect(page.getByTestId("sched-waits").first()).toHaveText("waits: the automation is paused");
    await expect(page.getByTestId("sched-row").first()).not.toContainText("starts by itself");
  });

  test("absent or unreported Temporal state is said plainly, never shown as active", async ({ page }) => {
    await installM37(page, { ...m38Gets(CTX_EDITOR), "automations/schedules/fx-sched-1": scheduleDetail({}, { state: "absent", next_action_times: [], recent_actions: null, catchup_window_s: null }) });
    await page.goto("/automations/fx-auto-1");
    await page.getByTestId("sched-details").click();
    await expect(page.getByTestId("temporal-state")).toHaveAttribute("data-state", "absent");
    await expect(page.getByTestId("sched-temporal-absent")).toBeVisible();
    await expect(page.getByTestId("sched-detail")).toContainText("starts late by at most not reported");
    await expect(page.getByTestId("sched-detail")).toContainText("None scheduled.");
  });

  test("after a missed run the page shows the real next time, which one was missed and why it is not made up", async ({ page }) => {
    const why = "Nothing was started and there is no record of a try. It is not made up.";
    const gets = m38Gets(CTX_EDITOR);
    const detail = gets["automations/fx-auto-1"] as Record<string, unknown>;
    const late = scheduleRow({ next_run_at: "2026-12-23T03:30:00.000Z", missed: { at: "2026-12-22T03:30:00.000Z", recorded: false, why } });
    await installM37(page, { ...gets, "automations/fx-auto-1": { ...detail, schedules: [late, scheduleRow({ schedule_id: "fx-sched-2", missed: null })] } });
    await page.goto("/automations/fx-auto-1");
    const first = page.locator('[data-testid="sched-row"][data-schedule="fx-sched-1"]');
    await expect(first).toContainText("next 23 Dec 2026, 03:30 UTC");
    await expect(first.getByTestId("sched-missed")).toContainText("The last one was missed. It was due 22 Dec 2026, 03:30 UTC.");
    await expect(first.getByTestId("sched-missed")).toContainText(why);
    await expect(page.locator('[data-testid="sched-row"][data-schedule="fx-sched-2"]').getByTestId("sched-missed")).toHaveCount(0);
  });

  test("no temporal block at all → 'not reported'", async ({ page }) => {
    await installM37(page, { ...m38Gets(CTX_EDITOR), "automations/schedules/fx-sched-1": scheduleDetail({}, null) });
    await page.goto("/automations/fx-auto-1");
    await page.getByTestId("sched-details").click();
    await expect(page.getByTestId("temporal-state")).toHaveAttribute("data-state", "not_reported");
    await expect(page.getByTestId("sched-temporal-missing")).toBeVisible();
  });
});

test.describe("Automation Studio: runs", () => {
  test("run history is filtered by automation_id and links to the run detail", async ({ page }) => {
    const log = await installM37(page, m38Gets(CTX_EDITOR));
    await page.goto("/automations/fx-auto-1");
    await expect(page.getByTestId("run-row")).toHaveCount(2);
    expect(log.calls.some((c) => c.method === "GET" && c.path === "automations/runs" && new URLSearchParams(c.search).get("automation_id") === "fx-auto-1")).toBe(true);
    await page.locator('[data-run="fx-run-failed"]').getByTestId("run-link").click();
    await page.waitForURL("**/automations/fx-auto-1/runs/fx-run-failed");
    await expect(page.getByTestId("run-detail")).toHaveAttribute("data-status", "failed");
  });

  test("run detail polls while running and stops when the run settles", async ({ page }) => {
    let n = 0;
    const log = await installM37(page, m38Gets(CTX_EDITOR), (c) => {
      if (c.method === "GET" && c.path === "automations/runs/fx-run-live") {
        n += 1;
        if (n === 1) return { body: runDetail("fx-run-live", "running", [stage("research", "running"), stage("script", "pending"), stage("qa", "pending")]) };
        if (n === 2) return { body: runDetail("fx-run-live", "running", [stage("research", "succeeded"), stage("script", "running"), stage("qa", "pending")]) };
        return { body: runDetail("fx-run-live", "awaiting_approval", [stage("research", "succeeded"), stage("script", "succeeded"), stage("qa", "succeeded"), stage("approval", "awaiting_approval"), stage("scheduling", "skipped")], { finished_at: "2026-12-21T10:07:30.000Z", detail: { plan: { topics_passed_over: [{ topic: "Proofing baskets well", planned: "Proofing baskets" }] } } }) };
      }
      return undefined;
    });
    await page.goto("/automations/fx-auto-1/runs/fx-run-live");
    await expect(page.getByTestId("run-detail")).toHaveAttribute("data-polling", "true");
    await expect(page.getByTestId("run-polling")).toBeVisible();
    await expect(page.locator('[data-testid="run-stage"][data-stage="research"]')).toHaveAttribute("data-status", "running");
    await expect(page.locator('[data-testid="run-stage"][data-stage="script"]')).toHaveAttribute("data-status", "running", { timeout: 6000 });
    await expect(page.getByTestId("run-detail")).toHaveAttribute("data-status", "awaiting_approval", { timeout: 6000 });
    await expect(page.getByTestId("run-detail")).toHaveAttribute("data-polling", "false");
    await expect(page.getByTestId("run-stage-progress-text")).toHaveText("3 of 4 done · 1 waiting · 1 left out"); // what waits or was left out is not done
    await expect(page.getByTestId("run-production-id")).toContainText("fx-prod-run-1");
    await expect(page.getByTestId("run-passed-over")).toHaveText("Passed over: “Proofing baskets well”, because “Proofing baskets” is already planned on this channel.");
    const settled = n;
    await page.waitForTimeout(3500);
    expect(n).toBe(settled); // no polling after the run settled
    expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
  });

  test("run detail: stage failure explained; retry and cancel reach the backend; RETRY_EXHAUSTED surfaced", async ({ page }) => {
    let retries = 0;
    const log = await installM37(page, m38Gets(CTX_EDITOR), (c) => {
      if (c.path === "automations/runs/fx-run-failed/retry") {
        retries += 1;
        return retries === 1 ? err(409, "RETRY_EXHAUSTED", "three attempts used") : { body: runRow("fx-run-failed", "queued", { attempt: 2 }) };
      }
      return undefined;
    });
    await page.goto("/automations/fx-auto-1/runs/fx-run-failed");
    await expect(page.getByTestId("run-detail-failure")).toHaveAttribute("data-code", "CLIENT_SPEND_LIMIT_EXCEEDED");
    await expect(page.getByTestId("run-detail-failure")).toContainText("Failed at stage Script");
    await expect(page.locator('[data-testid="run-stage"][data-stage="script"] [data-testid="run-stage-error"]')).toHaveAttribute("data-code", "CLIENT_SPEND_LIMIT_EXCEEDED");
    await expect(page.getByTestId("run-stage-explanation")).toContainText("monthly limit");
    await expect(page.getByTestId("run-detail-cancel")).toHaveCount(0); // failed runs cannot be cancelled
    await page.getByTestId("run-detail-retry").click();
    await expect(page.getByTestId("run-detail-error")).toHaveAttribute("data-code", "RETRY_EXHAUSTED");
    await expect(page.getByTestId("run-detail-error")).toContainText("escalate to a human");
    await page.getByTestId("run-detail-retry").click();
    await expect(page.getByTestId("run-detail-done")).toContainText("attempt 2");
    expect(posts(log.calls, "automations/runs/fx-run-failed/retry")).toHaveLength(2);
  });

  test("run detail: a person carries one run on by hand, with a reason, and the page says who has it", async ({ page }) => {
    let mine = false;
    const own = { own_hands: { by: "fx-editor", reason: "the ending needs me", from: "awaiting_approval", at: "2026-12-21T10:09:00.000Z" } };
    const log = await installM37(page, m38Gets(CTX_EDITOR), (c) => {
      if (c.method === "GET" && c.path === "automations/runs/fx-run-wait")
        return { body: mine ? runDetail("fx-run-wait", "held", [stage("qa", "succeeded")], { error_code: "TAKEOVER_FENCED", detail: own }) : runDetail("fx-run-wait", "awaiting_approval", [stage("qa", "succeeded")]) };
      if (c.path === "automations/runs/fx-run-wait/take-over") {
        mine = true;
        return { body: { run_id: "fx-run-wait", status: "held", approval_withdrawn: true, message: "The run stopped here; the piece is yours." } };
      }
      return undefined;
    });
    await page.goto("/automations/fx-auto-1/runs/fx-run-wait");
    await page.getByTestId("run-take-over").click();
    await expect(page.getByTestId("run-take-over-dialog-submit")).toBeDisabled();
    await page.getByTestId("run-take-over-dialog-reason").fill("the ending needs me");
    await page.getByTestId("run-take-over-dialog-submit").click();
    await expect(page.getByTestId("run-own-hands")).toContainText("fx-editor carries this run on by hand");
    await expect(page.getByTestId("run-detail-failure")).toHaveCount(0); // it is no failure
    await expect(page.getByTestId("run-take-over")).toHaveCount(0);
    await expect(page.getByTestId("run-detail-retry")).toBeEnabled(); // handing back
    expect(posts(log.calls, "automations/runs/fx-run-wait/take-over")[0].body).toEqual({ reason: "the ending needs me" });
  });

  test("run detail: cancel needs a reason; viewer controls disabled with the role reason", async ({ page }) => {
    const gets = { ...m38Gets(CTX_EDITOR), "automations/runs/fx-run-held": runDetail("fx-run-held", "held", [stage("qa", "succeeded")]) };
    const log = await installM37(page, gets, (c) => (c.path === "automations/runs/fx-run-held/cancel" ? { body: runRow("fx-run-held", "cancelled") } : undefined));
    await page.goto("/automations/fx-auto-1/runs/fx-run-held");
    await page.getByTestId("run-detail-cancel").click();
    await expect(page.getByTestId("run-detail-cancel-dialog-submit")).toBeDisabled();
    await page.getByTestId("run-detail-cancel-dialog-reason").fill("duplicate topic");
    await page.getByTestId("run-detail-cancel-dialog-submit").click();
    await expect.poll(() => posts(log.calls, "automations/runs/fx-run-held/cancel").length).toBe(1);
    expect(posts(log.calls, "automations/runs/fx-run-held/cancel")[0].body).toEqual({ reason: "duplicate topic" });

    await installM37(page, { ...m38Gets(CTX_VIEWER), "automations/runs/fx-run-held": runDetail("fx-run-held", "held", []) });
    await page.goto("/automations/fx-auto-1/runs/fx-run-held");
    await expect(page.getByTestId("run-detail-cancel")).toBeDisabled();
    await expect(page.getByTestId("run-detail-retry")).toBeDisabled();
    await expect(page.getByTestId("run-detail-role-note")).toContainText("You have: Read-only");
  });

  test("run detail: stages missing → 'not reported'; unknown run → backend error shown", async ({ page }) => {
    await installM37(page, { ...m38Gets(CTX_EDITOR), "automations/runs/fx-run-x": runDetail("fx-run-x", "succeeded", null, { production_run_id: null, actual_cost_microcredits: null }) });
    await page.goto("/automations/fx-auto-1/runs/fx-run-x");
    await expect(page.getByTestId("run-stages-missing")).toContainText("not reported");
    await expect(page.getByTestId("run-production-id")).toHaveText("not reported");
    await expect(page.getByTestId("run-cost")).toContainText("used not reported");
    await page.goto("/automations/fx-auto-1/runs/fx-run-gone");
    // Mission 39 lane G (deliberate change): a 404 is the backend answering "no such record", not a connection
    // failure, so it now renders the "not found" state (no Retry) instead of `connection-error`, mirroring 403.
    await expect(page.getByTestId("not-found")).toBeVisible();
    await expect(page.getByTestId("connection-error")).toHaveCount(0);
  });
});

test.describe("Automation Studio: version diff", () => {
  test("compares two versions: nodes, connections, config and settings changes", async ({ page }) => {
    const log = await installM37(page, m38Gets(CTX_EDITOR));
    await page.goto("/automations/fx-auto-1");
    await expect(page.getByTestId("ver-history-row")).toHaveCount(2);
    await expect(page.getByTestId("ver-diff-from")).toHaveValue("1");
    await expect(page.getByTestId("ver-diff-to")).toHaveValue("2");
    await page.getByTestId("ver-diff-compare").click();
    await expect(page.getByTestId("ver-diff-nodes-added")).toContainText("research_1");
    await expect(page.getByTestId("ver-diff-nodes-changed")).toContainText("script_generation_2: config.tone");
    await expect(page.getByTestId("ver-diff-edges-added")).toContainText("manual_trigger_0 → research_1");
    await expect(page.getByTestId("ver-diff-edges-removed")).toContainText("manual_trigger_0 → script_generation_2");
    await expect(page.getByTestId("ver-diff-settings")).toContainText("budget_microcredits: 10000 → 20000");
    // Mission 43: the backend compares (its own test proves the comparison); the page names both versions.
    expect(log.calls.filter((c) => c.path === "automations/fx-auto-1/compare").map((c) => c.search.replace(/^\?/, ""))).toEqual([expect.stringMatching(/base=1&other=2$/)]);
  });

  test("without a compare route the diff says so and compares nothing", async ({ page }) => {
    const gets = m38Gets(CTX_EDITOR);
    delete gets["automations/fx-auto-1/compare"];
    await installM37(page, gets);
    await page.goto("/automations/fx-auto-1");
    await page.getByTestId("ver-diff-compare").click();
    await expect(page.getByTestId("ver-diff-unavailable")).toContainText("GET /sandbox/v1/automations/{automation_id}/compare");
    await expect(page.getByTestId("ver-diff")).toHaveCount(0);
  });
});

test.describe("workflow editor (Mission 38)", () => {
  test("edges are removed on the canvas; keyboard deletes, connects and cancels; issues link to nodes", async ({ page }) => {
    const log = await installM37(page, m38Gets(CTX_EDITOR), (c) => {
      if (c.path === "automations/validate") {
        const d = (c.body as { definition: { edges: { from: string; to: string }[] } }).definition;
        const broken = !d.edges.some((e) => e.from === "research_1" && e.to === "script_generation_2");
        return { body: broken ? { ...VALID, valid: false, issues: [{ code: "UNREACHABLE_NODE", message: "script generation has no input", node: "script_generation_2" }, { code: "CONTROL_BYPASSED", message: "a path skips quality assurance", node: null }] } : VALID };
      }
      if (c.path === "automations/fx-auto-1/versions") return { status: 201, body: automation({ latest_version: 3 }) };
      return undefined;
    });
    await page.goto("/automations/fx-auto-1/editor");
    await expect(page.locator(".react-flow__edge")).toHaveCount(6);
    await flowEdge(page, "research_1", "script_generation_2").click({ force: true });
    await page.getByTestId("flow-disconnect").click();
    await expect(page.locator(".react-flow__edge")).toHaveCount(5);
    await expect(page.getByTestId("editor-message")).toContainText("Removed the connection from “Research (approved sources)” to “Script generation”.");
    // Every validation issue is listed; a node issue selects its node.
    await expect(page.getByTestId("editor-issue")).toHaveCount(2);
    await expect(page.locator('[data-testid="editor-issue"][data-code="CONTROL_BYPASSED"]')).toContainText("(whole workflow)");
    await page.getByTestId("editor-issue-node").click();
    await expect(page.getByTestId("node-panel")).toHaveAttribute("data-node", "script_generation_2");
    // Keyboard: C on research starts a connection, Enter on script completes it.
    await flowNode(page, "research_1").focus();
    await page.keyboard.press("c");
    await expect(page.getByTestId("editor-link-cancel")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("editor-link-cancel")).toHaveCount(0);
    await page.keyboard.press("c");
    await flowNode(page, "script_generation_2").focus();
    await page.keyboard.press("Enter");
    await expect(page.locator(".react-flow__edge")).toHaveCount(6);
    await expect(page.getByTestId("editor-validation")).toHaveAttribute("data-state", "valid");
    // Delete on a mandatory control is refused; on the trigger-fed research node it removes the node and its edges.
    await flowNode(page, "quality_assurance_4").focus();
    await page.keyboard.press("Delete");
    await expect(page.getByTestId("editor-message")).toContainText("mandatory control");
    await expect(page.getByTestId("flow-node")).toHaveCount(7);
    await flowNode(page, "research_1").focus();
    await page.keyboard.press("Delete");
    await expect(page.getByTestId("flow-node")).toHaveCount(6);
    await expect(page.locator(".react-flow__edge")).toHaveCount(4);
    // The settings panel (no node selected after the delete) carries the Mission 38 fields.
    await expect(page.getByTestId("set-instructions")).toBeVisible();
    await expect(page.getByTestId("set-provider-effective")).toContainText("simulated: paid work is switched off");
    await page.getByTestId("editor-save").click();
    await expect(page.getByTestId("editor-save-done")).toContainText("draft v3");
    const save = posts(log.calls, "automations/fx-auto-1/versions")[0].body as { definition: { nodes: { id: string }[]; edges: { from: string; to: string }[] } };
    expect(save.definition.nodes.some((n) => n.id === "research_1")).toBe(false);
    expect(save.definition.edges.some((e) => e.from === "research_1" || e.to === "research_1")).toBe(false);
    // The editor never executes: no run, tick or approval request.
    expect(log.calls.filter((c) => c.method === "POST" && /runs|tick|approve/.test(c.path))).toEqual([]);
  });
});

test.describe("Super Admin and client management (Mission 38)", () => {
  test("/platform lists clients under the KPIs, even from a narrowed admin-only list", async ({ page }) => {
    const narrow = { items: [{ tenant_id: "fx-client-n", status: "active" }, { tenant_id: "fx-client-m", name: "fx-client-m", status: "suspended", plan_id: null, counts: { brands: 2 } }], total: 2, limit: 10, offset: 0 };
    const log = await installM37(page, { ...m38Gets(CTX_ADMIN), "platform/clients": narrow });
    await page.goto("/platform");
    await expect(page.getByTestId("kpi-clients-total")).toContainText("3");
    const rows = page.getByTestId("ov-client-row");
    await expect(rows).toHaveCount(2);
    await expect(rows.nth(0)).toContainText("fx-client-n");
    await expect(rows.nth(0).getByTestId("ov-client-plan")).toHaveText("not reported");
    await expect(rows.nth(0).getByTestId("ov-client-brands")).toHaveText("not reported");
    await expect(rows.nth(1).getByTestId("ov-client-plan")).toHaveText("no plan");
    await expect(rows.nth(1).getByTestId("ov-client-brands")).toHaveText("2");
    expect(log.calls.some((c) => c.path === "platform/clients" && c.search.includes("limit=10"))).toBe(true);
    await page.goto("/platform/clients");
    await expect(page.getByTestId("client-row")).toHaveCount(2);
    await expect(page.locator('[data-tenant="fx-client-n"] [data-testid="client-plan"]')).toHaveText("not reported");
    await expect(page.locator('[data-tenant="fx-client-n"]')).not.toContainText(/\b0\b/);
  });

  test("client profile: PATCH display name with expected_version; VERSION_CONFLICT explained", async ({ page }) => {
    let n = 0;
    const log = await installM37(page, m38Gets(CTX_ADMIN), (c) => {
      if (c.method === "PATCH" && c.path === "clients/fx-client-a") {
        n += 1;
        return n === 1 ? err(409, "VERSION_CONFLICT", "client changed") : { body: { ...client(), display_name: "Fixture Client A2", version: 4 } };
      }
      return undefined;
    });
    await page.goto("/platform/clients/fx-client-a");
    await expect(page.getByTestId("profile-save")).toBeDisabled();
    await page.getByTestId("profile-name").fill("Fixture Client A2");
    await page.getByTestId("profile-save").click();
    await expect(page.getByTestId("profile-error")).toHaveAttribute("data-code", "VERSION_CONFLICT");
    await page.getByTestId("profile-save").click();
    await expect(page.getByTestId("profile-done")).toContainText("version 4");
    expect(posts(log.calls, "clients/fx-client-a", "PATCH")[0].body).toEqual({ expected_version: 3, display_name: "Fixture Client A2" }); // the plan has its own form (Mission 45)
    await expect(page.locator("main")).not.toContainText(/₹|USD|INR/);
  });

  test("suspension and reactivation carry a reason and the record version", async ({ page }) => {
    const log = await installM37(page, { ...m38Gets(CTX_ADMIN), "clients/fx-client-a": client("suspended", 7) }, (c) => (c.path === "platform/clients/fx-client-a/status" ? { body: client("active", 8) } : undefined));
    await page.goto("/platform/clients/fx-client-a");
    await page.getByTestId("lifecycle-active").click();
    await page.getByTestId("lifecycle-dialog-reason").fill("review complete");
    await page.getByTestId("lifecycle-dialog-submit").click();
    await expect.poll(() => posts(log.calls, "platform/clients/fx-client-a/status").length).toBe(1);
    expect(posts(log.calls, "platform/clients/fx-client-a/status")[0].body).toEqual({ status: "active", reason: "review complete", expected_version: 7 });
  });
});

test.describe("client workspace (Mission 38 tabs)", () => {
  test("team: list, add (ROLE_NOT_ALLOWED explained), edit roles with expected_version, LAST_ADMIN on disable", async ({ page }) => {
    let adds = 0;
    const log = await installM37(page, m38Gets(CTX_EDITOR), (c) => {
      if (c.method === "POST" && c.path === "clients/fx-client-a/team") {
        adds += 1;
        return adds === 1 ? err(422, "ROLE_NOT_ALLOWED", "role not grantable") : { status: 201, body: member("fx-new", ["brand_editor"]) };
      }
      if (c.method === "PATCH" && c.path === "clients/fx-client-a/team/fx-writer") return { body: member("fx-writer", ["brand_editor", "publisher"], { version: 5, brand_id: "fx-brand-a" }) };
      if (c.method === "PATCH" && c.path === "clients/fx-client-a/team/fx-editor") return err(409, "LAST_ADMIN", "the last tenant_admin cannot be disabled");
      return undefined;
    });
    await page.goto("/workspace?tab=team");
    await expect(page.getByTestId("ws-tab-team")).toHaveAttribute("aria-selected", "true");
    await expect(page.getByTestId("team-row")).toHaveCount(3);
    await expect(page.locator('[data-actor="fx-old"]')).toHaveAttribute("data-status", "disabled");
    await expect(page.locator('[data-actor="fx-writer"]')).toContainText("fx-brand-a");
    // add
    await page.getByTestId("team-actor").fill("fx-new");
    await page.getByTestId("team-name").fill("Fixture New");
    await expect(page.getByTestId("team-errors")).toContainText("Roles");
    await page.getByTestId("team-role-brand_editor").check();
    await page.getByTestId("team-add").click();
    await expect(page.getByTestId("team-action-error")).toHaveAttribute("data-code", "ROLE_NOT_ALLOWED");
    await expect(page.getByTestId("team-action-error")).toContainText("cannot be granted");
    await page.getByTestId("team-add").click();
    await expect(page.getByTestId("team-action-done")).toContainText("fx-new");
    expect(posts(log.calls, "clients/fx-client-a/team")[1].body).toEqual({ actor_id: "fx-new", display_name: "Fixture New", roles: ["brand_editor"], brand_id: null });
    // edit roles
    await page.locator('[data-actor="fx-writer"]').getByTestId("team-edit").click();
    await page.getByTestId("team-edit-form").getByTestId("team-role-publisher").check();
    await page.getByTestId("team-save").click();
    await expect(page.getByTestId("team-action-done")).toContainText("version 5");
    expect(posts(log.calls, "clients/fx-client-a/team/fx-writer", "PATCH")[0].body).toEqual({ expected_version: 4, roles: ["brand_editor", "publisher"] });
    // disable the last admin
    await page.locator('[data-actor="fx-editor"]').getByTestId("team-disable").click();
    await page.getByTestId("confirm-submit").click();
    await expect(page.getByTestId("team-action-error")).toHaveAttribute("data-code", "LAST_ADMIN");
    await expect(page.getByTestId("team-action-error")).toContainText("last active administrator");
    expect(posts(log.calls, "clients/fx-client-a/team/fx-editor", "PATCH")[0].body).toEqual({ status: "disabled", expected_version: 1 });
  });

  test("team: a client viewer sees the list with every write control disabled and the reason", async ({ page }) => {
    await installM37(page, m38Gets(CTX_VIEWER));
    await page.goto("/workspace?tab=team");
    await expect(page.getByTestId("team-row")).toHaveCount(3);
    await expect(page.getByTestId("team-edit").first()).toBeDisabled();
    await expect(page.getByTestId("team-disable").first()).toBeDisabled();
    await expect(page.getByTestId("team-add")).toBeDisabled();
    await expect(page.getByTestId("team-role-note")).toContainText("needs this role: Administrator or Platform administrator");
  });

  test("team: 403 from the backend is 'not permitted', never an empty list", async ({ page }) => {
    await installM37(page, m38Gets(CTX_EDITOR), (c) => (c.path === "clients/fx-client-a/team" && c.method === "GET" ? err(403, "CLIENT_ADMIN_REQUIRED", "tenant_admin required") : undefined));
    await page.goto("/workspace?tab=team");
    await expect(page.getByTestId("team-state")).toHaveAttribute("data-state", "FORBIDDEN");
    await expect(page.getByTestId("team-empty")).toHaveCount(0);
  });

  test("media library: grid with same-origin previews; kind and brand filters reach the backend", async ({ page }) => {
    const log = await installM37(page, m38Gets(CTX_EDITOR), (c) => {
      if (c.path.startsWith("creative/assets/")) return { body: {} };
      return undefined;
    });
    await page.goto("/workspace");
    await page.getByTestId("ws-tab-media").click();
    await expect(page.getByTestId("media-tile")).toHaveCount(2);
    await expect(page.getByTestId("media-img")).toHaveAttribute("src", /^\/api\/sandbox\/creative\/assets\/1{64}\/preview\?brand_id=fx-brand-a&tenant_id=fx-client-a$/);
    await expect(page.locator('[data-kind="video"]')).toContainText("3.0 MB");
    await expect(page.locator('[data-kind="image"]')).toContainText("test data");
    await page.getByTestId("media-kind").selectOption("video");
    await expect.poll(() => log.calls.some((c) => c.path === "clients/fx-client-a/media" && new URLSearchParams(c.search).get("kind") === "video")).toBe(true);
    await page.getByTestId("media-brand").selectOption("fx-brand-b");
    await expect.poll(() => log.calls.some((c) => c.path === "clients/fx-client-a/media" && new URLSearchParams(c.search).get("brand_id") === "fx-brand-b")).toBe(true);
    expect(log.external).toEqual([]);
  });

  test("notifications: unread badge, mark read, unread-only filter", async ({ page }) => {
    let reads = 0;
    const log = await installM37(page, m38Gets(CTX_EDITOR), (c) => {
      if (c.method === "GET" && c.path === "clients/fx-client-a/notifications" && new URLSearchParams(c.search).get("unread") === "true") return { body: reads ? { ...UNREAD, total: 2 } : UNREAD };
      if (c.method === "POST" && c.path === "clients/fx-client-a/notifications/fx-ntf-1/read") {
        reads += 1;
        return { body: notification("fx-ntf-1", true) };
      }
      return undefined;
    });
    await page.goto("/workspace");
    await expect(page.getByTestId("ntf-unread-badge")).toHaveText("3");
    await page.getByTestId("ws-tab-notifications").click();
    await expect(page.getByTestId("ntf-row")).toHaveCount(2);
    await expect(page.locator('[data-testid="ntf-row"][data-unread="true"]')).toHaveCount(1);
    await page.getByTestId("ntf-read").click();
    await expect(page.getByTestId("ntf-unread-badge")).toHaveText("2");
    expect(posts(log.calls, "clients/fx-client-a/notifications/fx-ntf-1/read")).toHaveLength(1);
    await page.getByTestId("ntf-unread-only").check();
    await expect(page.getByTestId("ntf-row")).toHaveCount(1);
  });

  test("audit history: rows and the action filter", async ({ page }) => {
    const log = await installM37(page, m38Gets(CTX_EDITOR));
    await page.goto("/workspace?tab=audit");
    await expect(page.getByTestId("audit-history-row")).toHaveCount(2);
    await expect(page.getByTestId("audit-table")).toContainText("automation.version.approved");
    await page.getByTestId("audit-action").fill("account.created");
    await page.getByTestId("audit-apply").click();
    await expect.poll(() => log.calls.some((c) => c.path === "clients/fx-client-a/audit" && new URLSearchParams(c.search).get("action") === "account.created")).toBe(true);
    expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
  });

  test("analytics: reported numbers shown, nulls are 'not reported' (never 0), month filter", async ({ page }) => {
    const log = await installM37(page, m38Gets(CTX_EDITOR));
    await page.goto("/workspace?tab=analytics");
    await expect(page.getByTestId("an-kpi-runs")).toContainText("5");
    await expect(page.getByTestId("an-kpi-packages")).toContainText("not reported");
    await expect(page.getByTestId("an-fx-brand-a-real")).toHaveText("0");
    await expect(page.getByTestId("an-fx-brand-b-runs")).toHaveText("not reported");
    await expect(page.getByTestId("an-fx-brand-b-packages")).toHaveText("not reported");
    await expect(page.getByTestId("an-fx-brand-b-real")).toHaveText("not reported");
    await page.getByTestId("analytics-month").fill("2026-13");
    await expect(page.getByTestId("analytics-apply")).toBeDisabled();
    await page.getByTestId("analytics-month").fill("2026-11");
    await page.getByTestId("analytics-apply").click();
    await expect.poll(() => log.calls.some((c) => c.path === "clients/fx-client-a/analytics" && c.search === "?month=2026-11")).toBe(true);
    expect(ANALYTICS.brands[1].content_packages).toBeNull();
  });

  test("accounts: switching off and resuming carry a reason and the record version", async ({ page }) => {
    const log = await installM37(page, m38Gets(CTX_EDITOR), (c) => {
      if (c.path === "accounts/fx-acc-wa/status") return { body: account("fx-acc-wa", "whatsapp", "disabled", "ENABLED_PLANNING", 2) };
      return undefined;
    });
    await page.goto("/workspace?tab=accounts");
    await expect(page.getByTestId("acc-row")).toHaveCount(3);
    // The scope-disabled Instagram account cannot be resumed (its platform stays disabled).
    await expect(page.locator('[data-account="fx-acc-ig"]').getByTestId("acc-resume")).toBeDisabled();
    await page.locator('[data-account="fx-acc-wa"]').getByTestId("acc-suspend").click();
    await page.getByTestId("acc-transition-dialog-reason").fill("pausing this channel");
    await page.getByTestId("acc-transition-dialog-submit").click();
    await expect(page.getByTestId("acc-status-done")).toContainText("Account fx-acc-wa is now: switched off.");
    expect(posts(log.calls, "accounts/fx-acc-wa/status")[0].body).toEqual({ status: "disabled", reason: "pausing this channel", expected_version: 1 });
  });

  test("brand switching re-scopes the media request; other clients are never offered", async ({ page }) => {
    const log = await installM37(page, { ...m38Gets(CTX_EDITOR), "platform/clients": { items: [summary(9)], total: 1, limit: 100, offset: 0 } });
    await page.goto("/workspace?tab=media");
    await expect(page.getByTestId("scope-bar-tenant")).toHaveCount(0);
    await page.getByTestId("scope-bar-brand").selectOption("fx-brand-b");
    await expect.poll(() => log.calls.some((c) => c.path === "clients/fx-client-a/media" && new URLSearchParams(c.search).get("brand_id") === "fx-brand-b")).toBe(true);
    expect(log.calls.some((c) => c.path.startsWith("clients/fx-client-9"))).toBe(false);
  });
});
