/**
 * The presenter clips of a brand (Mission 46): the wording of every state, links only to stored files, and the list in the Content
 * Studio for the people who may use it. A clip is ordered with a piece, so the page has no order form. Fixture backend.
 */
import { expect, test, type Page } from "@playwright/test";
import type { PresenterJob } from "../src/contracts/generated";
import { clipView, costText, jobLinks } from "../src/lib/presenter-client";
import { usable } from "./fixtures/a11y";
import { m41Gets, portalMe } from "./fixtures/m41-backend";
import { CTX_ADMIN, CTX_EDITOR, installM37, m37Gets, posts, summary, type Handler } from "./fixtures/m37-backend";

const SHA = "ab".repeat(32);

test("every state has its own words and none invents success", () => {
  const base = { synthetic: true, failure_code: null, hold_reason: null, cancel_requested_at: null };
  expect(clipView({ ...base, state: "COMPLETED" }).detail).toContain("practice clip");
  expect(clipView({ ...base, synthetic: false, state: "COMPLETED" }).detail).toContain("not published by itself");
  expect(clipView({ ...base, state: "HELD", hold_reason: "AVATAR_CONSENT_MISSING: no consent" })).toMatchObject({ label: "Held", detail: "Nothing was sent. Avatar consent missing: no consent.", cancellable: true, rights: true });
  expect(clipView({ ...base, state: "REFUSED", failure_code: "BUDGET_REACHED" })).toMatchObject({ label: "Not sent", cancellable: true, rights: false });
  expect(clipView({ ...base, state: "UNCERTAIN", failure_code: "RENDERER_UNAVAILABLE" }).detail).toContain("never ordered a second time");
  expect(clipView({ ...base, state: "SUBMITTED" })).toMatchObject({ cancellable: true, terminal: false });
  expect(clipView({ ...base, state: "SUBMITTED", cancel_requested_at: "2026-12-21T00:00:00Z" })).toMatchObject({ cancellable: false });
  expect(clipView({ ...base, state: "PROCESSING", cancel_requested_at: "2026-12-21T00:00:00Z" }).detail).toContain("may still finish it, and then it counts");
  for (const s of ["FAILED", "CANCELLED", "COMPLETED"] as const) expect(clipView({ ...base, state: s })).toMatchObject({ terminal: true, cancellable: false });
  expect(clipView({ ...base, state: "PREPARED" })).toMatchObject({ terminal: false, cancellable: false });
});

test("a price is a bound, and a practice price says that nothing was spent", () => {
  expect(costText(60, true)).toContain("test credits (simulated; no spend)");
  expect(costText(3_000_000, false)).toBe("at most $3.00");
});

test("jobLinks exist only for stored hashes and use the same-origin proxy", () => {
  expect(jobLinks("brand-a1", { asset_sha256: null, thumbnail_sha256: null, captions_sha256: null })).toEqual({ preview: null, download: null, thumbnail: null, captions: null });
  const l = jobLinks("brand-a1", { asset_sha256: SHA, thumbnail_sha256: SHA, captions_sha256: "not-a-sha" });
  expect(l.preview).toBe(`/api/sandbox/creative/assets/${SHA}/preview?brand_id=brand-a1`);
  expect(l.download).toBe(`/api/sandbox/creative/assets/${SHA}/download?brand_id=brand-a1`);
  expect(l.captions).toBeNull();
});

test("offline demo Studio shows no presenter clips and makes no backend call", async ({ page }) => {
  const calls: string[] = [];
  await page.route("**/api/sandbox/**", (route) => {
    calls.push(route.request().url());
    return route.abort();
  });
  await page.goto("/studio");
  await expect(page.getByTestId("studio-offline")).toBeVisible();
  await expect(page.getByTestId("presenter-clips")).toHaveCount(0);
  expect(calls).toEqual([]);
});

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
