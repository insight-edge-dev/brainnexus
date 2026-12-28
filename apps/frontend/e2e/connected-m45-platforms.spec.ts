/** Mission 45: the platforms page asks in form fields, never in code; what it sends is what the platform endpoints take. */
import { expect, test } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { CTX_ADMIN, CTX_EDITOR, CTX_VIEWER, err, installM37, m37Gets, posts } from "./fixtures/m37-backend";
import { m41Gets, portalMe } from "./fixtures/m41-backend";
import { baseFixtures } from "./fixtures/connected-backend";
import type { WebsiteContractView } from "../src/contracts/generated";

const channel = (id: string, platform: "youtube" | "whatsapp", name: string) => ({
  channel_id: id, configured: true, credential_refs: [], display_name: name, label: name, live_enabled: false, manual_daily_capacity: null, oauth_redirect_uri: null, oauth_scopes: [],
  platform, property_id: null, publishing_method: platform === "youtube" ? "API_PREPARED_DISABLED" : "MANUAL_ADMIN", synthetic: true, timezone: "Asia/Kolkata", updated_at: null, updated_by: null, version: 1,
});
const none = { coverage: "NONE", reason: "nothing authorized", synthetic: false };
const GETS = (ctx: unknown) => ({
  ...m37Gets(ctx as Parameters<typeof m37Gets>[0]),
  brands: { items: [{ brand_id: "fx-brand-a", name: "Fixture Brand A" }], next_cursor: null, synthetic: true },
  "platforms/channels": { items: [channel("fx-ch-yt", "youtube", "Garden films"), channel("fx-ch-wa", "whatsapp", "Garden news")] },
  "platforms/format-limits": { items: [] },
  "platforms/readiness": { items: [], production: "HOLD", live_publishing_enabled: false },
  "platforms/health": { items: [] },
  "platforms/work-orders": { items: [] },
  "platforms/imports": { items: [] },
  "platforms/native/youtube/analytics": { ...none, platform: "youtube", metrics: [] },
  "platforms/native/whatsapp/analytics": { ...none, platform: "whatsapp", metrics: [] },
  "platforms/native/youtube/feedback": { ...none, platform: "youtube", items: [] },
  "platforms/native/whatsapp/feedback": { ...none, platform: "whatsapp", items: [] },
});
const open = async (page: import("@playwright/test").Page) => {
  await page.goto("/platforms");
  await page.getByText("Technical state, format limits, manual delivery and figures entered by hand").click();
};

test("a delivery by hand: a channel from the list, the words in fields", async ({ page }) => {
  const log = await installM37(page, GETS(CTX_EDITOR), (c) => (c.method === "POST" && c.path === "platforms/work-orders" ? err(409, "KILL_SWITCH", "a kill switch stops this platform") : undefined));
  await open(page);
  const card = page.getByTestId("platform-work-orders-card");
  await expect(card.getByTestId("work-order-create")).toBeDisabled();
  await card.getByTestId("work-order-channel").selectOption({ label: "Garden films · YouTube" });
  await card.getByTestId("work-order-post-title").fill("Pruning roses");
  await card.getByTestId("work-order-post-text").fill("In three steps.");
  await card.getByTestId("work-order-sha").fill("a".repeat(64));
  await card.getByTestId("work-order-create").click();
  await expect(card).toContainText("a kill switch stops this platform"); // a refusal is shown, never a success
  await expect(card).not.toContainText("Prepared ");
  expect(posts(log.calls, "platforms/work-orders")[0].body).toMatchObject({
    channel_id: "fx-ch-yt",
    asset_sha256: "a".repeat(64),
    content: { format: "short_video", title: "Pruning roses", description: "In three steps.", tags: [], privacy_status: "private" },
  });
  await expect(page.getByRole("button", { name: /dispatch/i })).toHaveCount(0);
});

test("figures by hand: an empty number is sent as not reported; comments have their own fields", async ({ page }) => {
  const log = await installM37(page, GETS(CTX_EDITOR), (c) =>
    c.method === "POST" && c.path === "platforms/imports" ? { body: { import_id: "fx-i1", channel_id: "fx-ch-wa", platform: "whatsapp", kind: "analytics", period_start: "2026-12-01", period_end: "2026-12-07", rows: [], row_count: 2, removed_pii: 0, content_sha256: "b".repeat(64), recorded_by: "fx-editor", synthetic: true, created_at: "2026-12-08T00:00:00.000Z" } } : undefined,
  );
  await open(page);
  const card = page.getByTestId("platform-imports-card");
  await card.getByTestId("platform-import-channel").selectOption("fx-ch-wa");
  await card.getByLabel("First day").fill("2026-12-01");
  await card.getByLabel("Last day").fill("2026-12-07");
  await card.getByTestId("figure-name").fill("followers");
  await card.getByTestId("figure-value").fill("120");
  await expect(card.getByTestId("platform-import-create")).toBeDisabled(); // what it counts is still missing
  await card.getByTestId("figure-definition").fill("followers at the end of the day");
  await card.getByTestId("platform-import-add").click();
  await card.getByTestId("figure-name").nth(1).fill("reach");
  await card.getByTestId("figure-definition").nth(1).fill("people reached");
  await card.getByTestId("platform-import-create").click();
  await expect(card).toContainText("Recorded 2 row(s)");
  expect(posts(log.calls, "platforms/imports")[0].body).toMatchObject({
    channel_id: "fx-ch-wa",
    period_start: "2026-12-01",
    period_end: "2026-12-07",
    rows: [
      { metric: "followers", value: 120, definition: "followers at the end of the day" },
      { metric: "reach", value: null, definition: "people reached" },
    ],
  });
  await card.getByTestId("platform-import-kind").selectOption("feedback");
  await expect(card.getByTestId("comment-text")).toBeVisible();
  await expect(card.getByTestId("figure-name")).toHaveCount(0);
});

test("the checks read words; YouTube is connected in one place; a viewer changes nothing", async ({ page }) => {
  const log = await installM37(page, GETS(CTX_VIEWER), (c) =>
    c.path === "platforms/validate/youtube"
      ? { body: { platform: "youtube", verdict: "INVALID", issues: [{ code: "TITLE_TOO_LONG", field: "title", severity: "error", message: "the title is too long", source_url: null }] } }
      : c.path === "platforms/quota-check"
        ? { body: { ok: true, code: "OK", days: [{ day: "2026-12-22", units: 50, uploads: 1, fits: true }], quota_source: "DOCUMENTED_DEFAULT", source_url: "https://example.invalid/quota" } }
        : undefined,
  );
  await open(page);
  await expect(page.getByTestId("platform-connect-youtube")).toHaveAttribute("href", "/workspace?tab=connections");
  const card = page.getByTestId("platform-format-card");
  await expect(card.getByTestId("platform-validate")).toBeDisabled();
  await card.getByTestId("platform-validate-post-title").fill("Pruning roses");
  await card.getByTestId("platform-validate").click();
  await expect(card.getByTestId("platform-validate-result")).toContainText("Not allowed on this platform. Title: the title is too long");
  await card.getByTestId("platform-quota-day").fill("2026-12-22");
  await card.getByTestId("platform-quota-captions").fill("0");
  await card.getByTestId("platform-quota").click();
  await expect(card.getByTestId("platform-quota-result")).toContainText("1 upload(s) and 50 further units fit");
  expect((posts(log.calls, "platforms/quota-check")[0].body as { operations: unknown[] }).operations).toHaveLength(2);
  await expect(page.getByTestId("work-order-create")).toBeDisabled();
  await expect(page.getByTestId("platform-import-create")).toBeDisabled();
  for (const width of [1920, 1366, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${width}px scrolls sideways`).toBeLessThanOrEqual(1);
  }
  await usable(page, "platforms");
});

test("a client's editor finds on the channel page where each step is done, and no practice form", async ({ page }) => {
  await installM37(page, m41Gets("editor"));
  await page.goto("/platforms");
  const tasks = page.getByTestId("channel-tasks");
  const where = { account: "/workspace?tab=accounts", times: "/calendar", deliver: "/content?status=approved", deliveries: "/workspace?tab=publishing", figures: "/analytics" };
  for (const [key, href] of Object.entries(where)) await expect(tasks.getByTestId(`channel-task-${key}`)).toHaveAttribute("href", href);
  await expect(tasks.getByTestId("channel-task-comments")).toContainText("Real comments of readers cannot be entered yet");
  await expect(page.getByTestId("platform-ops")).toHaveCount(0);
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${width}px scrolls sideways`).toBeLessThanOrEqual(1);
  }
  await usable(page, "channels of a client");
  for (const key of ["accounts", "publishing"]) { // the section behind the link opens for this account
    await page.goto("/platforms");
    await page.getByTestId(key === "accounts" ? "channel-task-account" : "channel-task-deliveries").click();
    await expect(page.getByTestId(`ws-tab-${key}`)).toHaveAttribute("aria-selected", "true");
  }
});

test("a Super Admin who reads a client is told that the forms here are practice, and can store nothing", async ({ page }) => {
  const log = await installM37(page, { ...GETS(CTX_ADMIN), "portal/me": portalMe("admin") });
  await page.goto("/platforms?tenant=fx-client-a&brand=fx-brand-a");
  await expect(page.getByTestId("platform-practice-note")).toContainText("real publishing does not read them");
  await expect(page.getByTestId("platform-practice-note")).toContainText("Real comments cannot be entered yet");
  await page.getByText("Technical state, format limits, manual delivery and figures entered by hand").click();
  await expect(page.getByTestId("platform-config-save")).toHaveCount(2);
  for (const id of ["platform-config-save", "work-order-create", "platform-import-create"]) for (const b of await page.getByTestId(id).all()) await expect(b, id).toBeDisabled();
  const asked = log.calls.filter((c) => c.path.startsWith("platforms/channels"));
  expect(asked.length).toBeGreaterThan(0);
  for (const c of asked) expect(new URLSearchParams(c.search).get("tenant_id")).toBe("fx-client-a");
  expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${width}px scrolls sideways`).toBeLessThanOrEqual(1);
  }
});

const part = (...keys: string[]) => Object.fromEntries(keys.map((k) => [k, {}]));
const CONTRACT: WebsiteContractView = {
  contract: "1", format: "web_page", on: false, tried_with: "stand-in", synthetic: true,
  missing: [{ code: "SITE_NOT_NAMED", text: "the real website and who runs it" }, { code: "BUILDER_SOURCE_MISSING", text: "the program that builds it" }, { code: "SITE_KEY_MISSING", text: "the key it accepts pages with" }],
  page_schema: { $defs: { Claim: { additionalProperties: false, properties: { text: { maxLength: 300 } } } }, properties: { ...part("site", "path", "expected_version", "language", "search"), blocks: { items: { discriminator: { mapping: part("heading", "list", "paragraph", "picture", "quote") } } }, ...part("claims", "links", "needs") } },
  receipt_schema: { additionalProperties: false, properties: part("ref", "key", "digest", "version", "state", "address", "before_version", "before_digest", "at", "synthetic") },
};

test("the website: what is agreed with a builder, what is missing and which version, read only", async ({ page }) => {
  const channels = baseFixtures().channels as { items: Record<string, unknown>[] };
  const website = { ...channels.items[2], channel_id: "fx-brand-a-website", platform: "website", label: "Website", state: "PENDING_OWNER_DECISION" };
  const log = await installM37(page, { ...GETS(CTX_ADMIN), "portal/me": portalMe("admin"), channels: { ...channels, items: [...channels.items, website] }, "publishing/website-contract": CONTRACT });
  await page.goto("/platforms?tenant=fx-client-a&brand=fx-brand-a");
  const card = page.getByTestId("website-contract");
  await expect(card.getByTestId("website-contract-version")).toContainText("Version 1 of the agreement");
  await expect(card.getByTestId("website-contract-state")).toHaveText("Switched off");
  await expect(card.getByTestId("website-contract-missing").getByRole("listitem")).toHaveText(["the real website and who runs it", "the program that builds it", "the key it accepts pages with"]);
  await card.locator("summary").click();
  await expect(card.getByTestId("website-contract-page").getByRole("listitem")).toHaveCount(9);
  await expect(card.getByTestId("website-contract-page")).toContainText("headings, lists, paragraphs, pictures with a description, quotes");
  await expect(card.getByTestId("website-contract-builder")).toContainText("Put an earlier version back");
  await expect(card.getByTestId("website-contract-builder")).toContainText("the fingerprint of the page before");
  await expect(card.locator("button, input, textarea, select")).toHaveCount(0);
  expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${width}px scrolls sideways`).toBeLessThanOrEqual(1);
  }
  await usable(page, "website contract");
});
