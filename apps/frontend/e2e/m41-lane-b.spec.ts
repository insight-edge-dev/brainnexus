/**
 * Mission 41 lane B (operator OP-12, PROPOSED beyond RC4): the Media Library storage card offline, and the honest
 * mapping of the Cloudinary store's fail-closed refusal (503 CLOUDINARY_NOT_AUTHORIZED). No test talks to a backend:
 * every /api/sandbox and /api/auth request is aborted; the helper checks use an injected fetch.
 */
import { expect, test, type Page } from "@playwright/test";
import { probeDownload, storeGet } from "../src/lib/creative-client";

async function noBackend(page: Page): Promise<string[]> {
  const calls: string[] = [];
  for (const glob of ["**/api/sandbox/**", "**/api/auth/**"]) {
    await page.route(glob, (route) => {
      calls.push(route.request().url());
      return route.abort();
    });
  }
  return calls;
}

const respond = (status: number, body: unknown) =>
  (async () => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } })) as unknown as typeof fetch;

test("creative: 503 CLOUDINARY_NOT_AUTHORIZED reads as store-not-configured with the backend's codes, never as data", async () => {
  const body = {
    error_code: "CLOUDINARY_NOT_AUTHORIZED",
    message: "CLOUDINARY_NOT_AUTHORIZED: Cloudinary is not authorized: HUMAN_GO_MISSING",
    retryable: false,
    details: { codes: ["HUMAN_GO_MISSING"] },
  };
  expect(await storeGet("creative/assets?brand_id=b", "creative asset list", respond(503, body))).toEqual({ state: "STORE_NOT_CONFIGURED", message: body.message });
  expect(await probeDownload("b", "a".repeat(64), respond(503, body))).toEqual({ state: "STORE_NOT_CONFIGURED", message: body.message });
  // any other 503 is still an error (no silent fallback to "not configured")
  await expect(storeGet("creative/assets", "x", respond(503, { error_code: "BACKEND_UNAVAILABLE", message: "down" }))).rejects.toThrow("down");
  // a refusal of a single asset by its database state is an error the page shows, not a store state
  await expect(probeDownload("b", "a".repeat(64), respond(410, { error_code: "ASSET_NOT_ACTIVE", message: "asset lifecycle state SOFT_DELETED" }))).rejects.toThrow(
    "SOFT_DELETED",
  );
});

test("/media offline: the storage card says it needs the backend; no provider object, no backend call", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/media");
  await expect(page.locator("h1")).toHaveText("Media Tools");
  const s = page.getByTestId("media-storage");
  await expect(s.getByTestId("media-storage-state")).toHaveAttribute("data-state", "OFFLINE");
  await expect(s).toContainText("not part of the offline demonstration");
  await expect(s.getByTestId("storage-object")).toHaveCount(0);
  expect(calls).toEqual([]);
});
