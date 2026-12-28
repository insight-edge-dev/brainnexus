/**
 * Mission 46: the list of presenter clips in the Content Studio, for the people who may use it. A clip is ordered with a piece, so the
 * page has no order form. Fixture backend, real portals.
 */
import { expect, test, type Page } from "@playwright/test";
import type { PresenterJob } from "../src/contracts/generated";
import { usable } from "./fixtures/a11y";
import { m41Gets, portalMe } from "./fixtures/m41-backend";
import { CTX_ADMIN, CTX_EDITOR, installM37, m37Gets, posts, summary, type Handler } from "./fixtures/m37-backend";

const SHA = "ab".repeat(32);
const T = "2026-12-27T09:00:00.000Z";
const BR = "fx-brand-1";
const JOBS = "creative/video/presenter/jobs";
const clip = (over: Partial<PresenterJob>): PresenterJob => ({
  job_id: "aaaaaaaa-1111-4222-8333-000000000001", state: "HELD", provider_id: "presenter", attempt: 1, task_id: "fx", bound_seconds: 20, warnings: [], rights_status: "UNKNOWN", publish_status: "BLOCKED",
  status_reads: 0, synthetic: false, created_at: T, updated_at: T, avatar_id: "fx-look", voice_id: "fx-voice", script_chars: 80, hold_reason: "AVATAR_CONSENT_MISSING: no consent", ...over,
});
const DONE = clip({ job_id: "aaaaaaaa-1111-4222-8333-000000000002", state: "COMPLETED", hold_reason: null, asset_sha256: SHA, captions_sha256: SHA, synthetic: true, cost_bound_microcredits: null });
const NO_ORDERS = { items: [], total: 0, next_cursor: null, synthetic: true };

async function studio(page: Page, who: "editor" | "admin", items: PresenterJob[], handler?: Handler) {
  const ctx = { editor: CTX_EDITOR, admin: CTX_ADMIN }[who];
  const gets = { ...(who === "admin" ? m37Gets(CTX_ADMIN) : m41Gets(who)), context: ctx, "portal/me": portalMe(who), brands: { items: [{ brand_id: BR, tenant_id: who === "admin" ? "fx-client-1" : "fx-client-a", name: "Fixture Brand" }], next_cursor: null, synthetic: true }, channels: { items: [], next_cursor: null, synthetic: true }, "content-requests": NO_ORDERS, [JOBS]: { items, publish: "BLOCKED" } };
  if (who === "admin") Object.assign(gets, { "platform/clients": { items: [{ ...summary(1), tenant_id: "fx-client-1", name: "fx-client-1" }], total: 1, limit: 100, offset: 0 } });
  const log = await installM37(page, gets, handler);
  await page.goto(who === "admin" ? `/studio?tenant=fx-client-1&brand=${BR}` : "/studio");
  await expect(page.getByTestId("presenter-clips")).toBeVisible();
  return log;
}

for (const width of [1440, 390]) {
  test(`with the real portals the client's editor reads the clips and gives one up (${width})`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    let given = false;
    const log = await studio(page, "editor", [clip({}), DONE], (c) => {
      if (c.path === JOBS && given) return { body: { items: [clip({ state: "CANCELLED", hold_reason: null }), DONE], publish: "BLOCKED" } };
      if (c.method !== "POST" || !c.path.endsWith("/cancel")) return undefined;
      given = true;
      return { body: { job: clip({ state: "CANCELLED" }), effect: "CANCELLED_NOT_SENT", billing: "NONE" } };
    });
    const clips = page.getByTestId("presenter-clip");
    await expect(clips).toHaveCount(2);
    await expect(clips.first()).toContainText("Avatar consent missing");
    await expect(clips.first().getByTestId("presenter-clip-rights")).toHaveAttribute("href", "/avatar-studio/rights");
    await expect(clips.last().getByTestId("presenter-clip-download")).toBeVisible();
    await expect(clips.last().getByTestId("presenter-clip-captions")).toBeVisible();
    await expect(clips.last().getByTestId("presenter-clip-cancel")).toHaveCount(0);
    await expect(page.getByTestId("presenter-clip-cost")).toHaveCount(0);
    await usable(page, "/studio");
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
    await clips.first().getByTestId("presenter-clip-cancel").click();
    await expect(page.getByTestId("presenter-clip-action-done")).toContainText("it costs nothing");
    await expect(clips.first()).toHaveAttribute("data-state", "CANCELLED");
    expect(log.calls.filter((c) => c.method === "POST").map((c) => c.path)).toEqual([`${JOBS}/aaaaaaaa-1111-4222-8333-000000000001/cancel`]);
  });

  test(`with the real portals a Super Admin reads the clips of the client and changes nothing (${width})`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const log = await studio(page, "admin", [clip({ cost_bound_microcredits: 1_000_000 })]);
    await expect(page.getByTestId("presenter-clip-cost")).toContainText("at most $1.00");
    await expect(page.getByTestId("presenter-clip-cancel")).toBeDisabled();
    await expect(page.getByTestId("presenter-clip-block")).toHaveText("An editor or a publisher of the client can give it up.");
    expect(log.calls.find((c) => c.path === JOBS)?.search).toContain("tenant_id=fx-client-1");
    expect(posts(log.calls, JOBS)).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
  });
}

test("without a clip the list says when one appears and where a piece with a presenter is planned", async ({ page }) => {
  await studio(page, "editor", []);
  await expect(page.getByTestId("presenter-clips-empty")).toContainText("when a piece with a presenter orders it");
  await expect(page.getByTestId("presenter-clips").getByRole("link", { name: "Plan a piece with a presenter" })).toHaveAttribute("href", "/avatar-studio/plan");
});
