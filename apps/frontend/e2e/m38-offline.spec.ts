/**
 * Mission 38 lane D offline checks (chromium project, Offline Demo Mode server): the new routes and workspace tabs
 * say they need Connected Sandbox Mode, show no sample data and make no multi-client request; plus unit checks of the
 * pure helpers (version diff, settings checks, account eligibility, schedule spec, run polling rule). The helpers
 * mirror backend rules; the backend stays authoritative.
 */
import { expect, test } from "@playwright/test";
import { diffDefinitions, diffIsEmpty, edgeMidpoint, NODE_H, NODE_W } from "../src/lib/automation-graph";
import { accountIneligible, cleanSettings, effectiveProvider, eligiblePlatformsFor, prefersReal, settingsErrors } from "../src/lib/automation-settings";
import { ERROR_TEXT, isRunMoving as isMoving, monthValid, qs, type AccountRow, type DefSettings, type Definition } from "../src/lib/multiclient-client";
import { ROLE_REQUIREMENTS, roleBlock } from "../src/lib/roles";
import { buildSpec, scheduleErrors } from "../src/lib/schedule-form";
import { account, DEFINITION } from "./fixtures/m37-backend";
import { V1_DEFINITION, runDetail, stage } from "./fixtures/m38-backend";

const PAGES = [
  "/automations/fx-auto-1/runs/fx-run-1",
  "/workspace?tab=team",
  "/workspace?tab=media",
  "/workspace?tab=notifications",
  "/workspace?tab=audit",
  "/workspace?tab=analytics",
];

test.describe("M38 pages offline", () => {
  for (const path of PAGES) {
    test(`${path}: needs Connected Sandbox Mode, no multi-client request`, async ({ page }) => {
      const hits: string[] = [];
      await page.route("**/api/sandbox/**", (route) => {
        hits.push(new URL(route.request().url()).pathname);
        return route.abort();
      });
      await page.goto(path);
      await expect(page.getByTestId("offline-demo-indicator")).toBeVisible();
      await expect(page.getByTestId("connected-only")).toBeVisible();
      await page.waitForLoadState("networkidle");
      expect(hits.filter((h) => /\/api\/sandbox\/(platform|clients|accounts|knowledge|automations|creative)/.test(h))).toEqual([]);
      await expect(page.getByTestId("run-detail")).toHaveCount(0);
      await expect(page.getByTestId("team-row")).toHaveCount(0);
      await expect(page.getByTestId("media-tile")).toHaveCount(0);
    });
  }
});

test.describe("M38 helpers", () => {
  test("version diff: nodes, config keys, connections and settings; positions are not changes", () => {
    const v2 = DEFINITION as unknown as Definition;
    const v1 = V1_DEFINITION as unknown as Definition;
    const d = diffDefinitions(v1, v2);
    expect(d.nodesAdded).toEqual(["research_1"]);
    expect(d.nodesRemoved).toEqual([]);
    expect(d.nodesChanged).toEqual([{ id: "script_generation_2", keys: ["config.tone"] }]);
    expect(d.edgesAdded).toEqual(["manual_trigger_0 → research_1", "research_1 → script_generation_2"]);
    expect(d.edgesRemoved).toEqual(["manual_trigger_0 → script_generation_2"]);
    expect(d.settingsChanged).toEqual([{ key: "budget_microcredits", from: 10000, to: 20000 }]);
    const moved = { ...v2, nodes: v2.nodes.map((n) => ({ ...n, position: { x: 1, y: 2 } })) };
    expect(diffIsEmpty(diffDefinitions(v2, moved))).toBe(true);
    expect(edgeMidpoint({ x: 0, y: 0 }, { x: 220, y: 100 })).toEqual({ x: (NODE_W + 220) / 2, y: 50 + NODE_H / 2 });
  });

  test("settings checks: language, lengths, budgets, mandatory approval, accounts", () => {
    const base: DefSettings = { content_format: "whatsapp_text", budget_microcredits: 20000 };
    expect(settingsErrors(base)).toEqual([]);
    expect(settingsErrors({ ...base, language: "EN" }).join()).toMatch(/Language/);
    expect(settingsErrors({ ...base, language: "en-IN" })).toEqual([]);
    expect(settingsErrors({ ...base, content_instructions: "x".repeat(2001) }).join()).toMatch(/2000/);
    expect(settingsErrors({ ...base, budget_microcredits: 1.5 }).join()).toMatch(/Per-run budget/);
    expect(settingsErrors({ ...base, budget_microcredits: NaN }).join()).toMatch(/Per-run budget/);
    expect(settingsErrors({ ...base, monthly_budget_microcredits: 100 }).join()).toMatch(/below the per-run budget/);
    expect(settingsErrors(base, { spendLimit: 10000 }).join()).toMatch(/spending limit/);
    expect(settingsErrors({ ...base, approval_requirements: { stages: ["final"] } }).join()).toMatch(/mandatory/);
    // Mission 39 lane G: the bound now mirrors the backend (ApprovalRequirements.min_approvers le=3; it said 5).
    expect(settingsErrors({ ...base, approval_requirements: { stages: ["content"], min_approvers: 0 } }).join()).toMatch(/1 to 3/);
    expect(settingsErrors({ ...base, approval_requirements: { stages: ["content"], min_approvers: 4 } }).join()).toMatch(/1 to 3/);
    expect(settingsErrors({ ...base, approval_requirements: { stages: ["content", "publish"] } }).join()).toMatch(/unknown stage/);
    expect(cleanSettings({ ...base, audience: "", language: undefined, provider_preferences: {}, topic_hint: null })).toEqual(base);
  });

  test("providers always compile to mock while paid execution is OFF", () => {
    expect(effectiveProvider("openai")).toBe("mock");
    expect(effectiveProvider("heygen")).toBe("mock");
    expect(prefersReal({ script: "openai" })).toBe(true);
    expect(prefersReal({ script: "mock", presenter: "mock" })).toBe(false);
    expect(prefersReal(null)).toBe(false);
  });

  test("account eligibility: brand, status, platform scope and format", () => {
    const yt = account("fx-acc-yt", "youtube", "draft", "ENABLED_PLANNING") as unknown as AccountRow;
    const ig = account("fx-acc-ig", "instagram", "disabled", "DISABLED_BY_SCOPE") as unknown as AccountRow;
    const wa = account("fx-acc-wa", "whatsapp", "connected_synthetic", "ENABLED_PLANNING") as unknown as AccountRow;
    expect(eligiblePlatformsFor("whatsapp_image")).toEqual(["whatsapp"]);
    expect(eligiblePlatformsFor("static_graphic")).toBeNull();
    expect(accountIneligible(wa, "fx-brand-a", "whatsapp_text")).toBeNull();
    expect(accountIneligible(yt, "fx-brand-a", "whatsapp_text")).toMatch(/cannot go to youtube/);
    expect(accountIneligible(yt, "fx-brand-a", "carousel")).toBeNull();
    expect(accountIneligible(ig, "fx-brand-a", "carousel")).toMatch(/disabled/);
    expect(accountIneligible({ ...wa, platform_state: "DISABLED_BY_SCOPE", status: "draft" }, "fx-brand-a", null)).toMatch(/client scope/);
    expect(accountIneligible(wa, "fx-brand-b", null)).toMatch(/another brand/);
  });

  test("schedule spec building and checks", () => {
    expect(buildSpec("daily", "09:00, 18:30", [], 0, "")).toEqual({ times: ["09:00", "18:30"] });
    expect(buildSpec("weekly", "09:00", [1, 3], 0, "")).toEqual({ times: ["09:00"], weekdays: [1, 3] });
    expect(buildSpec("interval", "", [], 240, "06:00")).toEqual({ every_minutes: 240, anchor: "06:00" });
    expect(scheduleErrors("daily", "9:00", [], "UTC").join()).toMatch(/HH:MM/);
    expect(scheduleErrors("weekly", "09:00", [], "UTC").join()).toMatch(/Weekdays/);
    expect(scheduleErrors("daily", "09:00", [], " ").join()).toMatch(/Timezone/);
  });

  test("run polling rule, refusal hints, roles and query strings", () => {
    expect(isMoving(runDetail("r", "running", []) as never)).toBe(true);
    expect(isMoving(runDetail("r", "queued", null) as never)).toBe(true);
    expect(isMoving(runDetail("r", "awaiting_approval", [stage("qa", "succeeded")]) as never)).toBe(false);
    expect(isMoving(runDetail("r", "held", [stage("qa", "running")]) as never)).toBe(true);
    expect(isMoving(null)).toBe(false);
    for (const code of ["LAST_ADMIN", "ROLE_NOT_ALLOWED", "VERSION_CONFLICT", "RETRY_EXHAUSTED", "APPROVAL_BELOW_MANDATORY"]) expect(ERROR_TEXT[code], code).toBeTruthy();
    expect(roleBlock(["brand_editor"], ROLE_REQUIREMENTS.teamAdmin)).toMatch(/tenant_admin or platform_admin/);
    expect(roleBlock(["tenant_admin"], ROLE_REQUIREMENTS.teamAdmin)).toBeNull();
    expect(qs({ unread: "true", limit: 1, offset: 0 })).toBe("?unread=true&limit=1&offset=0");
    expect(monthValid("2026-12")).toBe(true);
    expect(monthValid("2026-13")).toBe(false);
    expect(monthValid("")).toBe(true);
  });
});
