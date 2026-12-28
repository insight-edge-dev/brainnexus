/**
 * Mission 43: a Super Admin opens a client's brand pages read-only, the media library, and content requests, against the
 * hermetic fixture backend (project "connected-fixtures"). Fixtures are synthetic and repeat the backend's own answers
 * (core/client_read.py, media_library_router.py, content_requests_router.py). None of this is backend evidence.
 */
import { expect, test, type Page } from "@playwright/test";
import { bytesText, tierText } from "../src/lib/media-library-client";
import { clientReadHref, clientReadOf, withClient } from "../src/lib/client-read";
import { opaqueFor } from "../src/lib/sandbox-client";
import { validateWire } from "../src/contracts/validate";
import { CTX_ADMIN, CTX_EDITOR, T, client, err, installM37, m37Gets, posts, summary, type Call, type Handler } from "./fixtures/m37-backend";
import { CID, m41Gets } from "./fixtures/m41-backend";

const q = (c: Call) => new URLSearchParams(c.search);
const OPERATOR = { ...client(), tenant_id: "platform-operator", name: "platform-operator", display_name: "Fixture Operator", brands: [] };
const EMPTY = { items: [], next_cursor: null, synthetic: true };
const adminGets = (over: Record<string, unknown> = {}) => ({
  ...m41Gets("admin"),
  brands: EMPTY,
  "platform/clients": { items: [{ ...summary(1), tenant_id: "fx-client-a", display_name: "Fixture Client A" }], total: 1, limit: 100, offset: 0 },
  "clients/platform-operator": OPERATOR,
  ...over,
});
const READ = "tenant=fx-client-a&brand=fx-brand-a";

test.describe("a Super Admin reads a client's pages", () => {
  const COVERED = /^(brands|channels)$|^(creative|media|platforms(?!\/switches)|analytics|cockpit)\//;

  for (const path of ["/media", "/platforms", "/analytics", "/cockpit"]) {
    test(`${path}: every request names the client and the brand, and nothing on the page can change a record`, async ({ page }) => {
      const log = await installM37(page, { ...m37Gets(CTX_ADMIN), ...adminGets(), brands: { ...EMPTY, items: [{ brand_id: "fx-brand-a", tenant_id: "fx-client-a", name: "Fixture Brand A", voice_summary: null, memory_item_count: 0, synthetic: true }] } });
      await page.goto(`${path}?${READ}`);
      const s = page.getByTestId("client-read");
      await expect(s).toContainText("Read-only");
      await expect(s).toHaveAttribute("data-tenant", "fx-client-a");
      await expect(page.getByTestId("scope-required")).toHaveCount(0);
      await expect.poll(() => log.calls.filter((c) => COVERED.test(c.path)).length).toBeGreaterThan(0);
      for (const c of log.calls.filter((x) => COVERED.test(x.path))) {
        expect([c.method, c.path, q(c).get("tenant_id"), q(c).get("brand_id")]).toEqual(["GET", c.path, "fx-client-a", "fx-brand-a"]);
      }
      // the principal, the platform lists and the switches of the installation are the administrator's own
      for (const c of log.calls.filter((x) => x.path === "context" || x.path === "platforms/switches" || x.path.startsWith("platform/"))) expect(q(c).get("tenant_id")).toBeNull();
      await expect(page.locator("main form button[type=submit]:enabled")).toHaveCount(0);
    });
  }

  test("the selection on /media opens that brand", async ({ page }) => {
    await installM37(page, adminGets(), (c) => (c.path.startsWith("creative/") && !q(c).get("brand_id") ? err(422, "BRAND_REQUIRED", "x") : undefined));
    await page.goto("/media");
    await page.getByTestId("client-read-bar-tenant").selectOption("fx-client-a");
    await page.getByTestId("client-read-bar-brand").selectOption("fx-brand-b");
    await expect(page).toHaveURL(/\/media\?tenant=fx-client-a&brand=fx-brand-b$/);
    await expect(page.getByTestId("client-read")).toHaveAttribute("data-brand", "fx-brand-b");
  });

  test("anybody else is refused by the backend, and the page says so", async ({ page }) => {
    await installM37(page, m37Gets(CTX_EDITOR), (c) => (q(c).get("tenant_id") === "fx-client-z" ? err(403, "SCOPE_DENIED", "tenant is outside the authenticated scope") : undefined));
    await page.goto("/media?tenant=fx-client-z&brand=fx-brand-z");
    await expect(page.getByTestId("access-denied").first()).toContainText("SCOPE_DENIED");
    await expect(page.getByTestId("connection-error")).toHaveCount(0);
  });

  test("the address is used on the pages about one brand only, and a malformed one is ignored", () => {
    const at = (s: string) => new URLSearchParams(s);
    expect(clientReadOf("/media", at(READ))).toEqual({ tenant_id: "fx-client-a", brand_id: "fx-brand-a" });
    expect(clientReadOf("/content", at(READ))).toBeNull();
    expect(clientReadOf("/media", at("tenant=fx-client-a"))).toBeNull();
    expect(clientReadOf("/media", at("tenant=a%2Fb&brand=c"))).toBeNull();
    const scope = { tenant_id: "a", brand_id: "b" };
    expect(clientReadHref("/media", scope)).toBe("/media?tenant=a&brand=b");
    expect(withClient("creative/assets?limit=5", scope)).toBe("creative/assets?limit=5&tenant_id=a&brand_id=b");
    expect(withClient("creative/assets?brand_id=other", scope)).toBe("creative/assets?brand_id=b&tenant_id=a");
    for (const p of ["conversions?start=2026-12-01", "next-steps", "channel-growth", "result-origins", "playlists", "platforms/channels"]) expect(withClient(p, scope)).toContain("tenant_id=a&brand_id=b");
    for (const p of ["context", "platform/clients", "platforms/switches", "platforms/switches?client=a", "mediation/x", "next-steps-of-others", "webhooks/conversions"]) expect(withClient(p, scope)).toBe(p);
    expect(withClient("creative/assets", null)).toBe("creative/assets");
  });

  test("a map whose keys are data can be shown in the two places that send one, and nowhere else (Mission 47)", () => {
    const rules = { items: [{ category_names: { "29733426-2ff1-4ce8-ac76-6f9a91d5c9d5": "Forex" } }] };
    const site = { page_schema: { $defs: { Claim: { maxLength: 3 } } }, receipt_schema: { additionalProperties: false } };
    for (const [answer, path] of [[rules, "publishing/policies?brand_id=b"], [site, "publishing/website-contract?brand_id=b"]] as const) {
      expect(validateWire(answer, "$", opaqueFor(path)).ok).toBe(true);
      expect(validateWire(answer, "$", opaqueFor("publishing/anything")).ok).toBe(false);
    }
  });
});

// ---- media library ---------------------------------------------------------------------------------------------------
const SHA = "a".repeat(64);
const SHA2 = "b".repeat(64);
const asset = (over: Record<string, unknown> = {}) => ({
  asset_id: `fx-asset-${String(over.sha256 ?? SHA).slice(0, 4)}`, asset_role: "final_video", brand_id: "fx-brand-a", byte_size: 2_621_440, created_at: T, duration_ms: 6000, expired_by_date: false,
  expires_at: "2027-01-20T10:00:00.000Z", final_deliverable: true, height: 1920, in_use: false, in_use_reason: null, kind: "document", label: "Fixture final file", license_status: "OWNED", mime_type: "text/plain",
  on_hold: false, registered_by: "fx-editor", retention_days: 30, rights_status: "CLEARED", sha256: SHA, source: "GENERATED", state: "ACTIVE", synthetic: true, tier: "WORKING", upload: null, width: 1080, content: null, made_for: null, ...over,
});
const detail = (over: Record<string, unknown> = {}) => ({
  ...asset(), history: [{ event_id: "fx-ev-1", event: "REGISTERED", from_state: null, to_state: "ACTIVE", actor_id: "fx-editor", reason: null, created_at: T }], holds: [], made_from: [], made_from_unregistered: [], made_into: [],
  provenance: {}, rights: { expires_at: null, reasons: [], status: "CLEARED", uses: ["organic_social"] }, storage_object: null, used_by: [], properties: [{ property_id: "fx-p1", name: "Fixture page" }, { property_id: "fx-p2", name: "Fixture channel" }],
  versions: [{ asset_role: "final_video", created_at: T, current: true, production_run_id: "fx-run", sha256: SHA, version: 2 }, { asset_role: "final_video", created_at: T, current: false, production_run_id: "fx-run", sha256: SHA2, version: 1 }], ...over,
});
const upload = (over: Record<string, unknown> = {}) => ({
  asset_role: "final_video", attempts: 1, brand_id: "fx-brand-a", created_at: T, last_code: "STORE_TIMEOUT", reason: "FINAL_DELIVERABLE", requested_by: "fx-editor", retryable: true, sha256: SHA, source_ref: "fx", state: "FAILED", stored_at: null, task_id: "fx-task-1", updated_at: T, ...over,
});
const size = (files: number, bytes: number | null) => ({ files, bytes });
const libraryGets = () => {
  const row = { brand_id: "fx-brand-a", brand_name: "Fixture Brand A", by_kind: [{ kind: "video", files: 2, bytes: null }], by_state: [], managed: size(1, 1024), managed_usage: null, on_hold: 1, unnamed: 2, total: size(3, null), uploads_failed: 1, uploads_open: 0, working: size(2, null) };
  return {
    "media/library": { items: [asset(), asset({ sha256: SHA2, label: "carousel u04_1x1 1080x1080", asset_role: "slide", content: { content_id: "pr-fx", title: "Fixture topic", production_run_id: "fx-run" }, on_hold: true, in_use: true, in_use_reason: "approved content", tier: "MANAGED" })], total: 2, limit: 24, offset: 0 },
    "media/library/usage": { brands: [row], managed: size(1, 1024), tenant_id: "fx-client-a", total: size(3, null), working: size(2, null) },
    "media/library/store": { backend: "local", codes: [], free_bytes: null, managed_provider: null, managed_state: "NOT_SELECTED", managed_uploads: "NOT_SELECTED", provider_contacted: false, working_state: "AVAILABLE" },
    "media/library/duplicates": { brands_compared: 2, extra_bytes: 2048, limit: 24, offset: 0, total: 1, items: [{ byte_size: 2048, extra_bytes: 2048, kind: "image", sha256: SHA2, copies: [{ asset_id: "x", brand_id: "fx-brand-a", brand_name: "Fixture Brand A", label: "one", created_at: T, state: "ACTIVE", tier: "WORKING" }, { asset_id: "y", brand_id: "fx-brand-b", brand_name: "Fixture Brand B", label: "two", created_at: T, state: "ACTIVE", tier: "WORKING" }] }] },
    "media/library/uploads": { items: [upload()], total: 1, limit: 24, offset: 0 },
    "media/library/reconcile": { files: 3, managed_not_checked: 1, missing_files: [{ label: "gone", sha256: SHA2 }], missing_files_total: 1, records: 3, repairs_made: 0, unregistered_files: [], unregistered_files_total: 0 },
    [`media/library/assets/${SHA}`]: detail(),
  };
};
async function noOutage(page: Page) {
  await expect(page.getByTestId("connection-error")).toHaveCount(0);
}

test.describe("media library", () => {
  test("on a phone each stored file is a card with named values and nothing is cut", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await installM37(page, { ...m37Gets(), ...libraryGets() });
    await page.goto("/media/library");
    const row = page.locator(`[data-sha="${SHA2}"]`);
    await expect(row).toContainText("Legal hold");
    for (const name of ["Stored in", "Size", "Rights", "Retention", "State"]) await expect(row.locator(`td[data-label="${name}"]`)).toBeVisible();
    const table = page.getByTestId("library-table");
    expect(await table.evaluate((t) => t.parentElement!.scrollWidth - t.parentElement!.clientWidth)).toBeLessThanOrEqual(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  });

  test("files, usage, duplicates, uploads and the record comparison; an unknown size is not zero", async ({ page }) => {
    const log = await installM37(page, { ...m37Gets(), ...libraryGets() });
    await page.goto("/media/library");
    await expect(page.getByTestId("library-row")).toHaveCount(2);
    await expect(page.getByTestId("library-total")).toContainText("not reported");
    await expect(page.locator(`[data-sha="${SHA2}"]`)).toContainText("Legal hold");
    await expect(page.locator(`[data-sha="${SHA2}"]`)).toContainText("In use: approved content");
    await expect(page.getByTestId("library-store")).toContainText("not selected");
    // a produced file is named by what it is and the content it was made for, not by its technical name
    await expect(page.locator(`[data-sha="${SHA2}"]`)).toContainText("Slide 4 (1:1) · Fixture topic");
    await expect(page.locator(`[data-sha="${SHA2}"]`)).not.toContainText("u04_1x1");
    expect(q(log.calls.find((c) => c.path === "media/library")!).get("sort")).toBe("finished");
    await page.getByTestId("library-filter-tier").selectOption("MANAGED");
    await page.getByTestId("library-filter-held").check();
    await expect.poll(() => log.calls.filter((c) => c.path === "media/library").map((c) => `${q(c).get("tier")}/${q(c).get("held")}`).at(-1)).toBe("MANAGED/true");
    await page.getByTestId("library-tab-usage").click();
    await expect(page.getByTestId("library-brand-usage")).toContainText("Fixture Brand A");
    await page.getByTestId("library-tab-duplicates").click();
    await expect(page.getByTestId("library-duplicates")).toContainText("Fixture Brand B: two");
    await page.getByTestId("library-tab-uploads").click();
    await expect(page.getByTestId("library-uploads")).toContainText("STORE_TIMEOUT");
    await page.getByTestId("library-reconcile").click();
    await expect(page.getByTestId("library-reconcile-result")).toContainText("1 recorded file(s) are missing on disk");
    await noOutage(page);
    // a member's requests never name a client: the backend pins it
    expect(log.calls.filter((c) => c.path.startsWith("media/library") && q(c).has("tenant_id"))).toEqual([]);
  });

  test("a file says for which page or channel and for whom it was made; a person names an unnamed one", async ({ page }) => {
    let made: Record<string, unknown> | null = null;
    const handler: Handler = (c) => {
      if (c.path === `media/library/assets/${SHA}` && c.method === "GET") return { body: detail({ made_for: made }) };
      if (c.path !== `media/library/assets/${SHA}/made-for`) return undefined;
      made = { property_id: "fx-p2", property_name: "Fixture channel", property_kind: "adjacent", audience: "People with their first job", basis: "person", named_by: "fx-editor", named_at: T };
      return { body: detail({ made_for: made }) };
    };
    const log = await installM37(page, { ...m37Gets(), ...libraryGets() }, handler);
    await page.goto("/media/library");
    await expect(page.locator(`[data-sha="${SHA}"]`)).toContainText("Page or channel not named");
    await page.getByTestId("library-filter-unnamed").check();
    await expect.poll(() => q(log.calls.filter((c) => c.path === "media/library").at(-1)!).get("unnamed")).toBe("true");
    await page.getByTestId("library-open").first().click();
    await expect(page.getByTestId("library-detail-place")).toContainText("Page or channel not named");
    await expect(page.getByTestId("library-place-save")).toBeDisabled();
    await page.getByLabel("For which page or channel is it?").selectOption("Fixture channel");
    await page.getByTestId("library-place-save").click();
    await expect(page.getByTestId("library-detail-place")).toContainText("Fixture channel (neighbouring subject) (named by fx-editor)");
    await expect(page.getByTestId("library-detail-audience")).toContainText("People with their first job");
    expect(posts(log.calls, `media/library/assets/${SHA}/made-for`)[0].body).toEqual({ brand_id: "fx-brand-a", property_id: "fx-p2" });
    for (const width of [390, 1440]) {
      await page.setViewportSize({ width, height: 844 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
      if (process.env.BN_E2E_SHOTS) await page.screenshot({ path: `${process.env.BN_E2E_SHOTS}/library-file-${width}.png`, fullPage: true });
    }
  });

  test("versions, legal hold and delete use the backend; a refusal is shown with its reason", async ({ page }) => {
    let held = false;
    const handler: Handler = (c) => {
      if (c.path === `media/library/assets/${SHA}` && c.method === "GET") return { body: detail({ on_hold: held }) };
      if (c.path === `media/library/assets/${SHA}/hold`) {
        held = (c.body as { action: string }).action === "PLACE";
        return { body: detail({ on_hold: held }) };
      }
      if (c.path === `creative/assets/${SHA}/lifecycle`) return err(409, "ASSET_IN_USE", "current content uses this file");
      return undefined;
    };
    const log = await installM37(page, { ...m37Gets(), ...libraryGets() }, handler);
    await page.goto("/media/library");
    await page.getByTestId("library-open").first().click();
    await expect(page.getByTestId("library-version")).toHaveCount(2);
    await expect(page.getByTestId("library-detail-retention")).toContainText("30 days");
    await page.getByTestId("library-delete").click();
    await page.getByTestId("library-delete-dialog-reason").fill("no longer needed");
    await page.getByTestId("library-delete-dialog-submit").click();
    await expect(page.getByTestId("library-action-error")).toContainText("Current content uses this file");
    await page.getByTestId("library-hold").click();
    await page.getByTestId("library-hold-dialog-reason").fill("fixture dispute");
    await page.getByTestId("library-hold-dialog-submit").click();
    await expect(page.getByTestId("library-detail-hold")).toContainText("Yes");
    await expect(page.getByTestId("library-delete")).toHaveCount(0); // a held file offers no delete
    const sent = posts(log.calls, `media/library/assets/${SHA}/hold`);
    expect(sent.map((c) => c.body)).toEqual([{ brand_id: "fx-brand-a", action: "PLACE", reason: "fixture dispute" }]);
    expect(sent[0].headers["idempotency-key"]).toBeTruthy();
  });

  test("a file that could not be removed is not called removed, and can be removed again", async ({ page }) => {
    let tries = 0;
    const failed = { removed: false, actor_id: "fx-editor", why: "another program had it open", created_at: T };
    const TRIES: Record<number, object> = { 1: { removals: [failed], removed_at: null }, 2: { removals: [{ removed: true, actor_id: "fx-editor", why: null, created_at: "2026-12-28T09:30:00.000Z" }, failed], removed_at: "2026-12-28T09:30:00.000Z" } };
    const handler: Handler = (c) => {
      const now = detail(tries === 0 ? { state: "PURGE_PENDING" } : { state: "PURGED", file_left: tries === 1, ...TRIES[tries] });
      if (c.path === `media/library/assets/${SHA}` && c.method === "GET") return { body: now };
      if (c.path === `media/library/assets/${SHA}/purge`) return ++tries === 1 ? err(503, "FILE_NOT_REMOVED", "The file could not be removed; another program may have it open.") : { body: detail({ state: "PURGED", file_left: false }) };
      return undefined;
    };
    const log = await installM37(page, { ...m37Gets(), ...libraryGets() }, handler);
    await page.goto("/media/library");
    await page.getByTestId("library-open").first().click();
    const remove = async () => {
      await page.getByTestId("library-purge").click();
      await page.getByTestId("library-purge-dialog-reason").fill("client asked");
      await page.getByTestId("library-purge-confirm").fill(SHA.slice(0, 12));
      await page.getByTestId("library-purge-dialog-submit").click();
    };
    await remove();
    await expect(page.getByTestId("library-action-error")).toContainText("could not be removed");
    await expect(page.getByTestId("library-detail-state-label")).toContainText("Removal not finished: the file is still stored");
    await expect(page.getByTestId("library-purge")).toHaveText("Remove the file again");
    await expect(page.getByTestId("library-detail-removed")).toContainText("Not yet");
    await expect(page.getByTestId("library-removal")).toContainText("it stayed: another program had it open");
    await remove();
    await expect(page.getByTestId("library-detail-state-label")).toHaveText(/Purged$/);
    await expect(page.getByTestId("library-detail-removed")).toContainText("2026"); // the time of the try that removed it
    await expect(page.getByTestId("library-removal")).toHaveCount(2);
    await expect(page.getByTestId("library-purge")).toHaveCount(0);
    expect(posts(log.calls, `media/library/assets/${SHA}/purge`)).toHaveLength(2);
  });

  test("a Super Admin selects a client in place and gets no change control", async ({ page }) => {
    const log = await installM37(page, adminGets(libraryGets()));
    await page.goto("/media/library");
    await page.getByTestId("scope-required-bar-tenant").selectOption("fx-client-a");
    await expect(page.getByTestId("library-reading")).toBeVisible();
    await page.getByTestId("library-open").first().click();
    await expect(page.getByTestId("library-detail-hold")).toBeVisible();
    for (const id of ["library-hold", "library-delete", "library-reusable", "library-purge"]) await expect(page.getByTestId(id)).toHaveCount(0);
    await expect(page.getByTestId("library-download")).toHaveAttribute("href", `/api/sandbox/creative/assets/${SHA}/download?tenant_id=fx-client-a&brand_id=fx-brand-a`);
    const calls = log.calls.filter((c) => c.path.startsWith("media/library"));
    expect(calls.length).toBeGreaterThan(0);
    expect(calls.every((c) => c.method === "GET" && q(c).get("tenant_id") === "fx-client-a")).toBe(true);
  });

  test("an empty library and a failed one are different statements", async ({ page }) => {
    let down = true;
    await installM37(page, { ...m37Gets(), ...libraryGets() }, (c) => (c.path !== "media/library" ? undefined : down ? err(503, "BACKEND_UNREACHABLE", "sandbox backend unreachable") : { body: { items: [], total: 0, limit: 24, offset: 0 } }));
    await page.goto("/media/library");
    await expect(page.getByTestId("library-files-state")).toContainText("BACKEND_UNREACHABLE");
    await expect(page.getByTestId("library-empty")).toHaveCount(0);
    down = false;
    await page.reload();
    await expect(page.getByTestId("library-empty")).toContainText("No file stored yet");
  });

  test("sizes and places in words", () => {
    expect([null, 0, 1023, 1536, 5 * 1024 * 1024 * 1024].map(bytesText)).toEqual(["not reported", "0 B", "1023 B", "1.5 KB", "5.0 GB"]);
    expect(tierText({ tier: "WORKING", final_deliverable: true, upload: null })).toBe("Local (finished file)");
    expect(tierText({ tier: "WORKING", final_deliverable: true, upload: upload() as never })).toBe("Local, upload not complete");
  });
});

// ---- content requests ------------------------------------------------------------------------------------------------
const request = (over: Record<string, unknown> = {}) => ({
  brand_id: "fx-brand-a", brand_name: "Fixture Brand A", can_accept: true, can_cancel: false, can_decline: true, client_name: null, content_id: null, content_status: null, content_status_label: null, content_status_reason: null, from_signal: null,
  created_at: T, decided_at: null, decided_by: null, decision_note: null, details: "Fixture detail", format: "carousel", format_label: "Carousel", language: "hi-Latn", automation_run_id: null, request_id: "fx-req-1", requested_by: "fx-colleague", state: "SUBMITTED", tenant_id: "fx-client-a",
  topic: "Fixture topic", updated_at: T, wanted_by: null, ...over,
});
const listOf = (items: unknown[], can_submit = true) => ({ can_submit, can_accept_with_automation: true, items, limit: 20, offset: 0, total: items.length, state_counts: [{ state: "SUBMITTED", count: items.length }] });
const ACCEPTED = { state: "ACCEPTED", can_accept: false, can_decline: false, content_id: CID, content_status: "generating", content_status_label: "Generating", decided_by: "fx-editor", decided_at: T };

test.describe("content requests", () => {
  test("ask, then accept: the row links to the content and shows its status", async ({ page }) => {
    let rows = [request()];
    const log = await installM37(page, m41Gets("editor"), (c) => {
      if (c.path === "content/requests" && c.method === "GET") return { body: listOf(rows) };
      if (c.path === "content/requests") {
        rows = [request({ request_id: "fx-req-2", topic: "New fixture topic" }), ...rows];
        return { status: 201, body: rows[0] };
      }
      if (c.path === "content/requests/fx-req-1/accept") {
        rows = rows.map((r) => (r.request_id === "fx-req-1" ? request(ACCEPTED) : r));
        return { body: request(ACCEPTED) };
      }
      return undefined;
    });
    await page.goto("/content/requests");
    await expect(page.getByTestId("request-submit")).toBeDisabled();
    await page.getByTestId("request-topic").fill("New fixture topic");
    await page.getByTestId("request-format").selectOption("carousel");
    await page.getByTestId("request-language").selectOption({ label: "Hindi" });
    await page.getByTestId("request-submit").click();
    await expect(page.getByTestId("request-form-done")).toBeVisible();
    await expect(page.getByTestId("request-row")).toHaveCount(2);
    expect(posts(log.calls, "content/requests").map((c) => c.body)).toEqual([{ brand_id: "fx-brand-a", topic: "New fixture topic", details: null, format: "carousel", language: "hi", wanted_by: null }]);
    const row = page.locator('[data-request-id="fx-req-1"]');
    await row.getByTestId("request-accept").click();
    await expect(page.getByRole("dialog")).toContainText("cannot be made in Hinglish");
    await page.getByTestId("request-accept-with").selectOption("fx-auto-1");
    await page.getByTestId("confirm-submit").click();
    await expect(row.getByTestId("request-content")).toContainText("Generating");
    await expect(row.getByRole("link", { name: "Open the content" })).toHaveAttribute("href", `/content/${CID}`);
    await expect(row.getByTestId("request-accept")).toHaveCount(0);
    expect(posts(log.calls, "content/requests/fx-req-1/accept").map((c) => c.body)).toEqual([{ automation_id: "fx-auto-1" }]);
    expect(log.calls.filter((c) => c.path === "automations").map((c) => [q(c).get("brand_id"), q(c).get("status")])).toContainEqual(["fx-brand-a", "active"]);
  });

  test("an automation that is not for the own property cannot be chosen, and the page says who starts it", async ({ page }) => {
    const gets = m41Gets("editor");
    const autos = gets.automations as { items: Record<string, unknown>[] };
    const not_yours = "This belongs to the whole brand; somebody with access to the whole brand changes it.";
    await installM37(page, { ...gets, automations: { ...autos, items: autos.items.map((x) => ({ ...x, not_yours })) } }, (c) =>
      c.path === "content/requests" ? { body: listOf([request({ language: "en", format: "static" })]) } : undefined);
    await page.goto("/content/requests");
    await page.getByTestId("request-accept").click();
    await expect(page.getByTestId("request-accept-automations")).toContainText("started by somebody who works for the whole brand");
    await expect(page.getByTestId("request-accept-with").locator('option[value="fx-auto-1"]')).toBeDisabled();
    await expect(page.getByTestId("confirm-submit")).toBeEnabled(); // one single production stays possible
  });

  test("the answer to an acceptance is lost on its way: the page finds the started piece by itself", async ({ page }) => {
    let asked = 0;
    let rows = [request({ language: "en", format: "static" })];
    await installM37(page, m41Gets("editor"), (c) => {
      if (c.path === "content/requests") return { body: listOf(rows) };
      if (c.path === "content/requests/fx-req-1/accept") {
        asked += 1;
        return { status: 503, body: { error_code: "BACKEND_UNAVAILABLE", message: "The service behind this page does not answer.", correlation_id: "fx-corr", retryable: true, details: null } };
      }
      return undefined;
    });
    await page.goto("/content/requests");
    await page.getByTestId("request-accept").click();
    await page.getByTestId("confirm-submit").click();
    await expect(page.getByTestId("request-unanswered")).toContainText("it goes on");
    await expect(page.getByTestId("request-action-done")).toHaveCount(0); // nothing is called accepted that is not stored
    // still being made inside the request: the row names the piece already
    rows = [request({ language: "en", format: "static", starting: true, can_accept: false, content_id: CID, content_status: "generating", content_status_label: "Generating" })];
    await expect(page.getByRole("link", { name: "Open the content" })).toHaveAttribute("href", `/content/${CID}`, { timeout: 15_000 });
    await expect(page.getByTestId("request-starting")).toContainText("goes on without this page");
    await expect(page.getByTestId("request-accept")).toHaveCount(0);
    expect(asked).toBe(1);
  });

  test("a request made for real: the highest cost is shown, and only exactly that amount is confirmed", async ({ page }) => {
    let rows = [request({ language: "en", format: "static" })];
    const log = await installM37(page, m41Gets("editor"), (c) => {
      if (c.path === "content/requests") return { body: listOf(rows) };
      if (c.path === "content/requests/fx-req-1/offer")
        return { body: { possible: true, missing: [], format: "static", max_microcredits: 120_000, max_usd: "0.1200", by_provider: [{ provider_id: "openai", max_microcredits: 120_000, max_usd: "0.1200" }], code_needed: false, command: null } };
      if (c.path === "content/requests/fx-req-1/accept") return (rows = [request(ACCEPTED)]), { body: rows[0] };
      return undefined;
    });
    await page.goto("/content/requests");
    await expect(page.getByTestId("request-accept")).toHaveText("Accept (simulated, free)");
    await page.getByTestId("request-real").locator("summary").click();
    await page.getByTestId("real-look").click();
    await expect(page.getByTestId("real-most")).toHaveText("USD 0.1200");
    expect(posts(log.calls, "content/requests/fx-req-1/accept")).toHaveLength(0);
    await page.getByTestId("real-start").click();
    await page.getByTestId("real-confirm-yes").click();
    await expect(page.getByTestId("request-content")).toContainText("Generating");
    await expect(page.getByTestId("request-real")).toHaveCount(0);
    expect(posts(log.calls, "content/requests/fx-req-1/accept").map((c) => c.body)).toEqual([{ paid: { confirm: true, max_microcredits: 120_000 } }]);
  });

  test("a refused answer is shown, and a decline needs a reason", async ({ page }) => {
    const log = await installM37(page, m41Gets("editor"), (c) => {
      if (c.path === "content/requests") return { body: listOf([request()]) };
      if (c.path.endsWith("/decline")) return err(409, "REQUEST_ANSWERED", "the request was already answered");
      return undefined;
    });
    await page.goto("/content/requests");
    await expect(page.getByTestId("request-row")).toContainText("language: Hinglish");
    await page.getByTestId("request-decline").click();
    await expect(page.getByTestId("request-decline-dialog-submit")).toBeDisabled();
    await page.getByTestId("request-decline-dialog-reason").fill("not this month");
    await page.getByTestId("request-decline-dialog-submit").click();
    await expect(page.getByTestId("request-action-error")).toBeVisible();
    expect(posts(log.calls, "content/requests/fx-req-1/decline")).toHaveLength(1);
  });

  test("a viewer and a Super Admin read the list and get no form and no answer", async ({ page }) => {
    for (const kind of ["viewer", "admin"] as const) {
      await page.unrouteAll();
      const gets = kind === "admin" ? adminGets() : m41Gets("viewer");
      await installM37(page, { ...gets, "content/requests": listOf([request({ can_accept: false, can_decline: false, client_name: kind === "admin" ? "Fixture Client A" : null })], false) });
      await page.goto("/content/requests");
      await expect(page.getByTestId("request-row")).toContainText(kind === "admin" ? "Fixture Client A" : "Fixture Brand A");
      for (const id of ["request-form", "request-accept", "request-decline"]) await expect(page.getByTestId(id)).toHaveCount(0);
    }
  });
});

test("an unknown or malformed id is 'not found', not a connection problem", async ({ page }) => {
  await installM37(page, m41Gets("editor"), (c) => (/^(automations|content\/items|clients)\/.*(unknown|999)/.test(c.path) ? err(404, "NOT_FOUND", "no such record") : undefined));
  for (const path of ["/content/pr-99999999-58a8-4a59-9c5e-2f6b2c1f9a10", "/content/not%20an%20id", "/automations/unknown", "/automations/not%20an%20id", "/automations/fx-auto-1/runs/unknown"]) {
    await page.goto(path);
    await expect(page.getByTestId("not-found").first(), path).toBeVisible();
    await noOutage(page);
    await expect(page.getByTestId("request-rejected"), path).toHaveCount(0);
  }
});
