/**
 * The presenter clips of a brand (Mission 46): the wording of every state, links only to stored files, and nothing in the offline
 * demonstration. The list itself is in connected-m46-presenter.spec.ts. No test talks to the backend.
 */
import { expect, test } from "@playwright/test";
import { clipView, costText, jobLinks } from "../src/lib/presenter-client";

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
