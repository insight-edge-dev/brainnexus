/** Mission 48: Telegram channels and Facebook Pages in the dashboard. Fixture backend: what the pages say and send; the rules are tested in the backend. */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { CTX_EDITOR, account, installM37, posts, type Call } from "./fixtures/m37-backend";
import { job, m39Gets } from "./fixtures/m39-backend";

const T = "2026-12-31T10:00:00.000Z";
const KEY = "7000000001:fx-made-up-key-of-a-bot-for-tests-000";
const STATE = "fxstate0123456789abcdef";
const SHA = "a".repeat(64);
const REVIEW = "Meta must have approved the app (App Review and Business Verification) before people without a role in the app can connect their Pages.";
const ctx = { ...(CTX_EDITOR as object), roles: ["publisher"] };

const connection = (platform: "telegram" | "facebook", over = {}) => ({
  connection_id: "fx-conn-1", account_id: `fx-${platform}`, brand_id: "fx-brand-a", platform, external_id: platform === "telegram" ? "-1001234567890" : "100000000000001", title: "Fixture channel", username: null,
  operator_id: "7000000001", operator_name: "fixture_bot", status: "connected", granted: ["can_post_messages"], token_expires_at: null, data_access_expires_at: null, synthetic: false, transport: "real",
  live_enabled: false, connected_by: "fx-editor", connected_at: T, last_checked_at: T, last_health_code: "CONNECTED", revoked_by: null, revoked_at: null, version: 1, updated_at: T, token_stored: true, ...over,
});
const health = (platform: "telegram" | "facebook", over = {}) => ({
  account_id: `fx-${platform}`, brand_id: "fx-brand-a", platform, account_status: "draft", connection: null, healthy: false, readiness: "NOT_CONNECTED", live_enabled: false,
  blockers: [{ code: "NOT_CONNECTED", detail: "no channel is connected to this account yet" }], transport: "real", synthetic: false, can_connect: true, ...over,
});
const GETS = (over: Record<string, unknown> = {}) => ({
  ...m39Gets(ctx),
  "whatsapp/readiness": { ...(m39Gets(ctx)["whatsapp/readiness"] as object), platform_terms: "Unofficial programs break the terms of WhatsApp." },
  accounts: { items: [account("fx-acc-yt", "youtube", "draft", "ENABLED_PLANNING"), account("fx-telegram", "telegram", "draft", "ENABLED_PLANNING"), account("fx-facebook", "facebook", "draft", "ENABLED_PLANNING")], total: 3, limit: 100, offset: 0 },
  "telegram/accounts/fx-telegram/health": health("telegram"),
  "facebook/accounts/fx-facebook/health": health("facebook", { blockers: [{ code: "HELD_OUTSIDE", detail: "an app at Meta is missing: a Super Admin enters its App ID and App secret under Keys" }, { code: "META_REVIEW_NEEDED", detail: REVIEW }] }),
  "telegram/accounts/fx-telegram/figures": { account_id: "fx-telegram", platform: "telegram", items: [] },
  ...over,
});
const kept = async (page: Page) => page.evaluate(() => JSON.stringify({ l: { ...window.localStorage }, s: { ...window.sessionStorage }, c: document.cookie, u: window.location.href }));

test("a channel without a confirmed connection is never called connected; what is missing is said", async ({ page }) => {
  const log = await installM37(page, GETS({ "telegram/accounts/fx-telegram/health": health("telegram", { can_connect: false }) }));
  await page.goto("/workspace?tab=connections");
  const tg = page.getByTestId("telegram-connections");
  await expect(tg.getByTestId("telegram-readiness")).toHaveText("Not connected");
  await expect(tg.getByTestId("telegram-missing")).toContainText("No channel is connected to this account yet.");
  await expect(tg.getByTestId("telegram-shut")).toHaveText("Connecting Telegram is switched off on this server.");
  for (const b of ["connect", "check", "revoke"]) await expect(tg.getByTestId(`telegram-${b}`)).toBeDisabled();
  const fb = page.getByTestId("facebook-connections");
  await expect(fb.getByTestId("facebook-readiness")).toHaveText("Not connected");
  await expect(fb.getByTestId("facebook-missing")).toContainText("An app at Meta is missing");
  await expect(fb.getByTestId("facebook-missing")).toContainText("Business Verification");
  await expect(page.getByTestId("yt-connections").getByTestId("yt-account")).toHaveCount(1);
  await usable(page, "the channel connections");
  expect(log.external).toEqual([]);
});

test("the key of a bot is sent once, never kept, and the channel counts after Telegram confirmed it", async ({ page }) => {
  let now = health("telegram");
  let refuse = true;
  const log = await installM37(page, GETS(), (c: Call) => {
    if (c.path === "telegram/accounts/fx-telegram/health") return { body: now };
    if (c.path !== "telegram/accounts/fx-telegram/connect") return undefined;
    if (refuse) return { status: 422, body: { error_code: "RIGHT_MISSING", message: "the bot may not post in this channel: make it an administrator with the right to post messages", correlation_id: "fx-1", retryable: false } };
    now = health("telegram", { connection: connection("telegram"), healthy: true, readiness: "CONNECTED_PUBLISHING_OFF", blockers: [{ code: "LIVE_PUBLISHING_OFF", detail: "posting to Telegram by the application is switched off on this installation" }] });
    return { status: 201, body: connection("telegram") };
  });
  await page.goto("/workspace?tab=connections");
  const tg = page.getByTestId("telegram-connections");
  await tg.getByTestId("telegram-connect").click();
  await expect(tg.getByTestId("telegram-key")).toHaveAttribute("type", "password");
  const send = async () => {
    await tg.getByTestId("telegram-key").fill(KEY);
    await tg.getByTestId("telegram-channel").fill("@fixture_channel");
    await tg.getByTestId("telegram-submit").click();
  };
  await send();
  await expect(tg.getByTestId("telegram-form-error")).toContainText("the bot may not post in this channel");
  await expect(tg.getByTestId("telegram-key")).toHaveValue("");
  await expect(tg.getByTestId("telegram-readiness")).toHaveText("Not connected");
  refuse = false;
  await send();
  await expect(tg.getByTestId("telegram-readiness")).toHaveText("Connected, posting is switched off");
  await expect(tg.getByTestId("telegram-facts")).toContainText("Fixture channel");
  await expect(tg.getByTestId("telegram-missing")).toContainText("Posting to Telegram by the application is switched off");
  expect(posts(log.calls, "telegram/accounts/fx-telegram/connect").map((c) => c.body)).toEqual([{ bot_token: KEY, channel: "@fixture_channel" }, { bot_token: KEY, channel: "@fixture_channel" }]);
  expect(await kept(page)).not.toContain(KEY);
  expect(await page.content()).not.toContain(KEY);
});

const START = (over = {}) => ({ session_id: "fx-session-1", account_id: "fx-facebook", purpose: "connect", state: STATE, scopes: ["pages_manage_posts"], redirect_uri: "http://127.0.0.1/oauth/facebook/callback", expires_at: T, authorization_url: "https://www.facebook.com/v27.0/dialog/oauth?client_id=1", transport: "mock", synthetic: true, ...over });

test("a person signs in at Facebook and chooses exactly one Page; nothing of it stays in the browser", async ({ page }) => {
  const log = await installM37(page, GETS(), (c: Call) => {
    if (c.method !== "POST") return undefined;
    if (c.path === "facebook/accounts/fx-facebook/oauth/start") return { status: 201, body: START() };
    if (c.path === "facebook/oauth/practice-consent") return { body: { code: "fxpracticecode", state: STATE, synthetic: true } };
    if (c.path === "facebook/oauth/callback")
      return { body: { session_id: "fx-session-1", account_id: "fx-facebook", choose_until: T, synthetic: true, pages: [{ page_id: "100000000000001", name: "Fixture Page", may_post: true }, { page_id: "100000000000002", name: "Only reading", may_post: false }] } };
    if (c.path === "facebook/oauth/fx-session-1/choose") return { body: connection("facebook", { title: "Fixture Page", synthetic: true, transport: "mock" }) };
    return undefined;
  });
  await page.goto("/workspace?tab=connections");
  await page.getByTestId("facebook-connect").click();
  await page.getByTestId("facebook-start").click();
  await page.getByTestId("facebook-practice-go").click();
  await expect(page).toHaveURL(/\/oauth\/facebook\/callback$/); // the code and the state are gone from the address
  await expect(page.getByTestId("fb-page").nth(1)).toBeDisabled();
  await expect(page.getByTestId("fb-choose-go")).toBeDisabled();
  await usable(page, "the choice of the Page");
  await page.getByTestId("fb-page").first().check();
  await page.getByTestId("fb-choose-go").click();
  await expect(page.getByTestId("fb-cb-done")).toContainText("Connected: Fixture Page");
  await expect(page.getByTestId("fb-cb-done")).toContainText("practice connection");
  expect((posts(log.calls, "facebook/accounts/fx-facebook/oauth/start")[0].body as { redirect_uri: string }).redirect_uri).toMatch(/\/oauth\/facebook\/callback$/);
  expect(posts(log.calls, "facebook/oauth/callback").map((c) => c.body)).toEqual([{ state: STATE, code: "fxpracticecode" }]);
  expect(posts(log.calls, "facebook/oauth/fx-session-1/choose")[0].body).toEqual({ page_id: "100000000000001" });
  const left = await kept(page);
  for (const x of [STATE, "fxpracticecode"]) expect(left).not.toContain(x);
  expect(log.external).toEqual([]);
});

test("the browser goes to no other address than the sign-in of Facebook, and a declined sign-in connects nothing", async ({ page }) => {
  const log = await installM37(page, GETS(), (c: Call) => {
    if (c.path === "facebook/accounts/fx-facebook/oauth/start") return { status: 201, body: START({ synthetic: false, transport: "real", authorization_url: "https://www.facebook.com.example.test/v27.0/dialog/oauth" }) };
    if (c.path === "facebook/oauth/callback") return { status: 400, body: { error_code: "OAUTH_DENIED", message: "the access was not given at Facebook", correlation_id: "fx-2", retryable: false } };
    return undefined;
  });
  await page.goto("/workspace?tab=connections");
  await page.getByTestId("facebook-connect").click();
  await page.getByTestId("facebook-start").click();
  await expect(page.getByTestId("facebook-form-error")).toContainText("not one of Facebook");
  expect(log.external).toEqual([]);
  await page.goto(`/oauth/facebook/callback?error=access_denied&error_reason=user_denied&state=${STATE}`);
  await expect(page.getByTestId("fb-callback")).toContainText("Nothing was connected");
  await expect(page.getByTestId("fb-choose")).toHaveCount(0);
  await page.goto("/oauth/facebook/callback");
  await expect(page.getByTestId("fb-callback")).toContainText("Nothing was sent");
  expect(posts(log.calls, "facebook/oauth/callback").map((c) => c.body)).toEqual([{ state: STATE, error: "access_denied" }]);
});

const progress = { key: "WAITING_FOR_RELEASE", label: "Waiting for release", text: "The piece is approved. People still have to release it. Nothing is published." };
const shown = (platform: string, id: string) => ({
  job_id: id, account_name: "Fixture", platform, format: "static_post", text: "Exactly these words", characters: 19, media_type: "image", files: [{ sha256: SHA, mime_type: "image/png", file_size_bytes: 1200000, width: 1080, height: 1080, duration_seconds: null }],
  paid_promotion: false, visibility: "public", contains_synthetic_media: null, account_id: `fx-${platform}`, channel: { external_id: "-1001234567890", title: "Fixture channel", username: null, status: "connected", synthetic: false }, asset_sha256: SHA, content_sha256: "b".repeat(64), planned_at: null,
});
const stand = { open: false, reasons: [{ code: "SWITCHED_OFF", message: "The manual release is switched off." }], release: null, alike: null, roles: { review: "release_reviewer", go: "release_approver", place: "publisher" } };

test("a post for Telegram is shown and released in the words of a post; a YouTube job keeps its own", async ({ page }) => {
  const tg = job("fx-job-tg", "RECONCILE_REQUIRED", { platform: "telegram", account_id: "fx-telegram", format: "static_post", progress, synthetic: false, last_code: "NEEDS_GO" });
  const yt = job("fx-job-yt", "HELD", { progress, content: { title: "Fixture short", privacy_status: "private", media_sha256: SHA }, last_code: "NEEDS_GO" });
  const missing = [{ code: "NEEDS_GO", what: "Nobody has released exactly this video yet.", who: "a publisher asks for it" }];
  const log = await installM37(page, GETS({
    "publishing/jobs": { items: [tg, yt] }, "publishing/jobs/fx-job-tg": tg, "publishing/jobs/fx-job-yt": yt, "publishing/jobs/fx-job-tg/history": { items: [] }, "publishing/jobs/fx-job-yt/history": { items: [] },
    "telegram/jobs/fx-job-tg/package": shown("telegram", "fx-job-tg"), "telegram/jobs/fx-job-tg/release": { ...stand, upload: { basis: null, ready: false, switched_on: true, missing } },
    "youtube/jobs/fx-job-yt/release": { ...stand, open: true, upload: { basis: null, ready: false, switched_on: true, missing } },
  }), (c: Call) => (c.path === "publishing/jobs/fx-job-tg/resolve" ? { body: { ...tg, state: "PUBLISHED" } } : c.path === "telegram/jobs/fx-job-tg/release" && c.method === "POST" ? { status: 409, body: { error_code: "TRIAL_WAITS", message: "wait", correlation_id: "fx-3", retryable: false } } : undefined));
  await page.goto("/workspace?tab=publishing");
  await page.locator('[data-job="fx-job-tg"]').getByTestId("pub-open").click();
  const d = page.getByTestId("pub-detail");
  await expect(d.getByTestId("channel-sheet-text")).toHaveText("Exactly these words");
  await expect(d.getByTestId("channel-sheet-seen")).toHaveText("Everybody, at once");
  await expect(d.getByTestId("channel-post-missing")).toContainText("Nobody has released exactly this post yet.");
  await expect(d.getByTestId("yt-release-way")).toHaveCount(0); // nobody posts there by hand from here
  await expect(d.getByTestId("wa-release-link")).toHaveCount(0);
  await expect(d.getByTestId("pub-last-code")).toContainText("Nobody has released exactly this post yet.");
  await d.getByTestId("wa-release-reason").fill("our first post");
  await d.getByTestId("wa-release-next").click();
  await expect.poll(() => posts(log.calls, "telegram/jobs/fx-job-tg/release").map((c) => c.body)).toEqual([{ channel_url: "", reason: "our first post", way: "application" }]);
  // an unknown result is settled with the link of the post
  await d.getByTestId("pub-resolve").click();
  const dialog = page.getByTestId("pub-resolve-dialog");
  await dialog.getByTestId("pub-resolve-yes").check();
  await dialog.getByTestId("pub-resolve-ref").fill("https://t.me/fixture_channel/7");
  await dialog.getByTestId("pub-resolve-dialog-reason").fill("I looked at the channel");
  await dialog.getByTestId("pub-resolve-dialog-submit").click();
  await expect.poll(() => posts(log.calls, "publishing/jobs/fx-job-tg/resolve").map((c) => c.body)).toEqual([{ published: true, platform_ref: "https://t.me/fixture_channel/7", reason: "I looked at the channel" }]);
  // YouTube: the same page as before
  await page.locator('[data-job="fx-job-yt"]').getByTestId("pub-open").click();
  await expect(d.getByTestId("yt-upload-missing")).toContainText("Nobody has released exactly this video yet.");
  await expect(d.getByTestId("yt-release-way")).toBeVisible();
  await expect(d.getByTestId("channel-package")).toHaveCount(0);
});
