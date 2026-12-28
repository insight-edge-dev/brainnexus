/**
 * Mission 41 lane B (operator OP-12, PROPOSED beyond RC4): the Media Library storage card against the hermetic fixture
 * backend (project "connected-fixtures"). The Cloudinary backend, each registered asset's provider identity (public
 * id + version, never a URL) with its SYNTHETIC/REAL label, and usage where an unreported value reads "Not reported",
 * never zero. GET only, loopback only. Fixtures are synthetic; none of this is backend evidence.
 */
import { expect, test } from "@playwright/test";
import { baseFixtures, installBackend } from "./fixtures/connected-backend";
import { installM37 } from "./fixtures/m37-backend";
import { m41Gets } from "./fixtures/m41-backend";

const B = "fx-brand-1";
const TEN = "fx-tenant-1";
const T = "2026-12-24T09:00:00.000Z";
const EXP = "2027-01-23T09:00:00.000Z";
const SHA_SYN = "c".repeat(64);
const SHA_REAL = "d".repeat(64);
const SHA_LOCAL = "e".repeat(64);

function obj(sha: string, synthetic: boolean, over: Record<string, unknown> = {}) {
  return {
    provider: "cloudinary", public_id: `bn/sandbox/${TEN}/${B}/${sha}`, resource_type: "image", delivery_type: "authenticated", version: 1766566800,
    bytes: 2048, etag: null, format: "png", synthetic, ...over,
  };
}

function rec(sha: string, over: Record<string, unknown> = {}) {
  return {
    asset_id: `fx-asset-${sha.slice(0, 6)}`, sha256: sha, brand_id: B, backend: "cloudinary", storage_key: `image/authenticated/bn/sandbox/${TEN}/${B}/${sha}`,
    mime_type: "image/png", kind: "image", byte_size: 2048, width: 4, height: 4, duration_ms: null, label: "fixture hero", source: "manual_upload",
    license_status: "UNKNOWN", synthetic: false, provenance: {}, rights_status: "BLOCKED", retention_days: 30, expires_at: EXP, expired_by_date: false,
    state: "ACTIVE", registered_by: "fx-editor", registered_human: true, created_at: T, storage_object: null, ...over,
  };
}

const LIFECYCLE = {
  items: [
    rec(SHA_SYN, { storage_object: obj(SHA_SYN, true, { etag: "0123456789abcdef0123456789abcdef" }) }),
    rec(SHA_REAL, { storage_object: obj(SHA_REAL, false), state: "SOFT_DELETED" }),
    rec(SHA_LOCAL, { backend: "local", storage_key: `${TEN}/${B}/objects/ee/${SHA_LOCAL}` }),
  ],
  store_backend: "cloudinary",
  storage_usage: {
    provider: "cloudinary", uploads: 2, uploads_uncertain: 1, uploaded_bytes: 4096, deliveries: 3, delivered_bytes: null, client_urls_issued: 0, purges: 0,
    stored_objects: 2, stored_bytes: 4096, derived_operations: null, price: "PENDING_OWNER", billing_scope: "NON_BILLABLE",
  },
  synthetic: true,
};

test("connected /media: Cloudinary backend, provider identities with SYNTHETIC/REAL labels, unreported usage never zero", async ({ page }) => {
  const log = await installBackend(page, { ...baseFixtures(), "creative/lifecycle": LIFECYCLE });
  await page.goto("/media");
  const s = page.getByTestId("media-storage");
  await expect(s.getByTestId("media-storage-summary")).toHaveAttribute("data-backend", "cloudinary");
  await expect(s.getByTestId("media-storage-backend")).toHaveText("Cloudinary managed media store");
  await expect(s).toContainText("PostgreSQL stays authoritative for ownership, lifecycle and rights");
  await expect(s.getByTestId("media-storage-counts")).toHaveText("3 registered asset(s) listed · 2 with a provider object (1 test data, 1 real)");
  await expect(s.getByTestId("storage-object")).toHaveCount(2);
  const syn = s.locator('[data-testid="storage-object"][data-synthetic="true"]');
  await expect(syn).toContainText(`bn/sandbox/${TEN}/${B}/${SHA_SYN}`);
  await expect(syn.getByTestId("storage-object-label")).toHaveText("SYNTHETIC");
  const real = s.locator('[data-testid="storage-object"][data-synthetic="false"]');
  await expect(real.getByTestId("storage-object-label")).toHaveText("REAL");
  await expect(real).toContainText("SOFT_DELETED");
  const u = s.getByTestId("media-storage-usage");
  await expect(u).toHaveAttribute("data-state", "RECORDED");
  await expect(u).toContainText("2 settled · 1 uncertain outcome(s) (looked up before any retry) · 4,096 bytes");
  await expect(u).toContainText("3 · Not reported · 0 short-lived client URL(s) issued"); // delivered bytes were not reported
  await expect(u).toContainText("Pending owner · NON_BILLABLE");
  await expect(s).not.toContainText("http");
  expect(log.requests).toContain("GET /api/sandbox/creative/lifecycle");
  expect(log.requests.filter((r) => !r.startsWith("GET ")), "no mutating request on page load").toEqual([]);
  expect(log.external).toEqual([]);
});

test("connected /media: a client reads that the storage is managed, not which service it is", async ({ page }) => {
  const mine = { ...LIFECYCLE, store_backend: "managed", storage_usage: null, items: LIFECYCLE.items.map((a) => (a.backend === "local" ? a : { ...a, backend: "managed", storage_object: a.storage_object && { ...(a.storage_object as object), provider: "media storage" } })) };
  await installM37(page, { ...m41Gets("editor"), "creative/lifecycle": mine });
  await page.goto("/media");
  const s = page.getByTestId("media-storage");
  await expect(s.getByTestId("media-storage-backend")).toHaveText("Managed media storage");
  await expect(s.getByTestId("media-storage-usage")).toHaveText("No usage of the managed media storage recorded for this brand.");
  await expect(page.locator("main")).not.toContainText(/cloudinary|postgres/i);
});

test("connected /media: no storage register endpoint is shown as unavailable, never as an empty store", async ({ page }) => {
  await installBackend(page, baseFixtures());
  await page.goto("/media");
  const st = page.getByTestId("media-storage").getByTestId("media-storage-state");
  await expect(st).toHaveAttribute("data-state", "UNAVAILABLE");
  await expect(st).toContainText("GET /sandbox/v1/creative/lifecycle");
  await expect(page.getByTestId("media-storage-usage")).toHaveCount(0);
});

test("connected /media: a service without the program for film and sound says so in words, and what that means for new speech", async ({ page }) => {
  const caps = {
    capabilities: { status: "RENDERER_UNAVAILABLE", reason: "no FFmpeg: BN_FFMPEG_PATH unset", path_source: "none", policy: "any" },
    env: {}, owner_decision: "PENDING_OWNER", production_image_ffmpeg: "NOT_INCLUDED",
  };
  await installBackend(page, { ...baseFixtures(), "creative/renderer/capabilities": caps });
  await page.goto("/media");
  const said = page.getByTestId("media-renderer-caps");
  await expect(said).toContainText("not part of this service. That is intended.");
  await expect(said).toContainText("New speech that arrives here is stored, but its length is not measured");
  for (const raw of ["RENDERER_UNAVAILABLE", "BN_FFMPEG_PATH"]) await expect(said).not.toContainText(raw);
});
