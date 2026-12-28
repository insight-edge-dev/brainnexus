/**
 * Mission 47 (PROPOSED ADR-0085): the keys of the providers on the page Providers. A key goes in once and is on no page afterwards, a new one says
 * that it is not used before its check, a withdrawn one says that nothing is ordered. Fixture backend and invented keys: the rules themselves
 * are tested in apps/backend.
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { CTX_ADMIN, err, installM37, m37Gets, posts } from "./fixtures/m37-backend";
import { CATALOGUE } from "./fixtures/studio";

const T = "2026-12-28T09:00:00.000Z";
const KEY = "invented-key-of-this-test-9f3a";
const V = (version: number, last4: string, label: string | null = null) => ({ version, last4, label, by: "fx-admin", at: T });
const CHECK = (o: object = {}) => ({ ok: true, code: "OK", at: T, can: ["texts", "pictures"], plan: null, missing_models: [], ...o });
const FIELD = (name: string, label: string, o: object = {}) => ({ name, label, secret: true, required: true, hint: "", ...o });
const ITEM = (o: object = {}) => ({ provider_id: "openai", name: "OpenAI", app: false, what: "key", can_ask: true, fields: [FIELD("OPENAI_API_KEY", "Key")], source: "file", state: "not_checked", file_has_key: true, in_use: null, check: null, waiting: null, waiting_check: null, open_since: null, no_answer: false, may_check: true, may_revoke: true, may_use_file: false, history: [], ...o });
const GOOGLE = (o: object = {}) => ITEM({ provider_id: "google", name: "Google and YouTube", app: true, what: "app", state: "no_key", file_has_key: false, may_check: false, fields: [
  FIELD("GOOGLE_PROJECT_ID", "Project ID", { secret: false }), FIELD("GOOGLE_CLIENT_ID", "Client ID", { secret: false }), FIELD("GOOGLE_CLIENT_SECRET", "Client secret"), FIELD("YOUTUBE_API_KEY", "API key", { required: false })], ...o });
const LIST = (items: object[], o: object = {}) => ({ can_store: true, worker_running: true, items, not_yet: [{ provider_id: "whatsapp", name: "WhatsApp", text: "There is no integration that uses a key yet." }], ...o });
const IN_USE = ITEM({ source: "page", state: "works", in_use: V(1, "1a2b"), check: CHECK({ missing_models: ["fixture-model"] }), may_use_file: true });

async function open(page: Page, first: object, on: Record<string, () => object> = {}) {
  let now = first;
  const log = await installM37(page, { ...m37Gets(CTX_ADMIN), "studio/catalogue": CATALOGUE }, (c) => {
    if (c.path === "provider-keys") return { body: now };
    const next = c.path.startsWith("provider-keys/") ? on[c.path.slice("provider-keys/".length)] : undefined;
    if (next) return { status: 201, body: (now = next()) };
    return c.path.startsWith("guardian/") ? err(503, "NOT_IN_THIS_TEST", "not part of this test") : undefined;
  });
  await page.goto("/platform/guardian/providers");
  await expect(page.getByTestId("guardian-keys")).toBeVisible();
  return { log, set: (x: object) => (now = x) };
}

test("a new key goes in once, waits for its check and shows only its last four characters", async ({ page }) => {
  const waiting = ITEM({ ...IN_USE, waiting: V(2, "9f3a"), open_since: T });
  const x = await open(page, LIST([IN_USE]), { openai: () => LIST([waiting]) });
  const row = page.getByTestId("provider-key");
  await expect(row).toContainText("Key ending in 1a2b");
  await expect(row).toContainText("Can make: texts, pictures.");
  await expect(row).toContainText("does not reach these models of the price list: fixture-model");
  await expect(page.getByTestId("guardian-keys")).toContainText("Another key changes no budget");
  await row.getByTestId("key-set").click();
  await expect(page.getByTestId("key-save")).toBeDisabled();
  await expect(page.getByTestId("key-value")).toHaveAttribute("type", "password");
  await page.getByTestId("key-value").fill(` ${KEY} `);
  await page.getByTestId("key-save").click();
  await expect(page.getByTestId("key-waiting")).toContainText("New key ending in 9f3a: being checked.");
  await expect(page.getByTestId("key-waiting")).toContainText("Until it passes, the key from before is used.");
  expect(posts(x.log.calls, "provider-keys/openai").map((c) => c.body)).toEqual([{ values: { OPENAI_API_KEY: KEY } }]);
  expect(await page.content()).not.toContain(KEY);
  await expect(row.getByTestId("key-check")).toBeDisabled();
  x.set(LIST([ITEM({ ...IN_USE, waiting: V(2, "9f3a"), waiting_check: CHECK({ ok: false, code: "KEY_REJECTED", can: [] }) })])); // the page follows by itself
  await expect(page.getByTestId("key-waiting")).toContainText("OpenAI refuses this key.", { timeout: 15_000 });
  await expect(row.getByTestId("state")).toHaveText("Works");
});

test("a withdrawn key says that nothing is ordered; the file counts again only after a person says so", async ({ page }) => {
  const closed = ITEM({ source: "closed", state: "closed", may_check: false, may_revoke: false, may_use_file: true });
  const x = await open(page, LIST([IN_USE]), { "openai/revoke": () => LIST([closed]), "openai/use-file": () => LIST([ITEM()]) });
  await page.getByTestId("key-revoke").click();
  await expect(page.getByTestId("key-revoke-dialog")).toContainText("The key of the server file is not used in its place.");
  await page.getByTestId("key-revoke-dialog-reason").fill("Fixture reason");
  await page.getByTestId("key-revoke-dialog-submit").click();
  await expect(page.getByTestId("provider-key").getByTestId("state")).toHaveText("Withdrawn");
  await expect(page.getByTestId("key-now")).toContainText("Nothing is ordered with OpenAI");
  await expect(page.getByTestId("key-check")).toHaveCount(0);
  await page.getByTestId("key-file").click();
  await page.getByTestId("key-file-dialog-reason").fill("Fixture reason");
  await page.getByTestId("key-file-dialog-submit").click();
  await expect(page.getByTestId("key-now")).toContainText("Key of the server file.");
  expect(posts(x.log.calls, "provider-keys/openai/revoke").map((c) => c.body)).toEqual([{ reason: "Fixture reason" }]);
});

test("the platform's own app at Google has its own form, counts at once and says when nobody checked it", async ({ page }) => {
  const stored = GOOGLE({ can_ask: false, source: "page", state: "not_checked", in_use: V(1, "9f3a", "fixture-project"), may_use_file: true });
  const x = await open(page, LIST([GOOGLE({ can_ask: false })]), { google: () => LIST([stored]) });
  const row = page.getByTestId("provider-key");
  await expect(row.getByTestId("app-off")).toContainText("Connecting accounts is switched off on this server.");
  await row.getByTestId("key-set").click();
  const dialog = page.getByTestId("key-dialog");
  await expect(dialog).toContainText("It is stored without a check");
  await page.getByTestId("key-value-GOOGLE_PROJECT_ID").fill("fixture-project");
  await page.getByTestId("key-value-GOOGLE_CLIENT_ID").fill("fixture-client");
  await expect(page.getByTestId("key-save")).toBeDisabled();
  await expect(page.getByTestId("key-value-GOOGLE_CLIENT_SECRET")).toHaveAttribute("type", "password");
  await page.getByTestId("key-value-GOOGLE_CLIENT_SECRET").fill(KEY);
  await page.getByTestId("key-save").click();
  await expect(page.getByTestId("key-now")).toContainText("App fixture-project, secret ending in 9f3a");
  await expect(page.getByTestId("key-now")).toContainText("Nobody has checked it.");
  await expect(row.getByTestId("state")).toHaveText("Not checked");
  expect(posts(x.log.calls, "provider-keys/google").map((c) => c.body)).toEqual([{ values: { GOOGLE_PROJECT_ID: "fixture-project", GOOGLE_CLIENT_ID: "fixture-client", GOOGLE_CLIENT_SECRET: KEY } }]);
  expect(await page.content()).not.toContain(KEY);
});

test("the account at Cloudinary is entered as a whole, asked first and says what withdrawing means", async ({ page }) => {
  const CLOUD = (o: object = {}) => ITEM({ provider_id: "cloudinary", name: "Cloudinary", app: true, what: "keys", state: "no_key", file_has_key: false, may_check: false, may_revoke: false, fields: [
    FIELD("CLOUDINARY_CLOUD_NAME", "Cloud name", { secret: false }), FIELD("CLOUDINARY_API_KEY", "API key", { secret: false, hint: "Digits only" }), FIELD("CLOUDINARY_API_SECRET", "API secret")], ...o });
  const stored = CLOUD({ source: "page", state: "works", in_use: V(1, "9f3a", "fixture-cloud"), check: CHECK({ can: [] }), may_check: true, may_revoke: true, may_use_file: true });
  const gone = CLOUD({ source: "closed", state: "closed", may_use_file: true });
  const x = await open(page, LIST([CLOUD()]), { cloudinary: () => LIST([stored]), "cloudinary/revoke": () => LIST([gone]) });
  const row = page.getByTestId("provider-key");
  await expect(row.getByTestId("key-now")).toHaveText("No keys here and none in the settings file of the server.");
  await expect(row.getByTestId("app-off")).toHaveCount(0);
  await expect(row.getByTestId("key-set")).toHaveText("Enter the keys…");
  await row.getByTestId("key-set").click();
  await expect(page.getByTestId("key-dialog")).toContainText("Cloudinary is asked first whether it knows the account; that costs nothing.");
  await page.getByTestId("key-value-CLOUDINARY_CLOUD_NAME").fill("fixture-cloud");
  await page.getByTestId("key-value-CLOUDINARY_API_KEY").fill("000000000000000");
  await expect(page.getByTestId("key-save")).toBeDisabled();
  await expect(page.getByTestId("key-value-CLOUDINARY_API_SECRET")).toHaveAttribute("type", "password");
  await page.getByTestId("key-value-CLOUDINARY_API_SECRET").fill(KEY);
  await page.getByTestId("key-save").click();
  await expect(row.getByTestId("key-now")).toContainText("Keys of the account fixture-cloud, secret ending in 9f3a");
  await expect(row.getByTestId("state")).toHaveText("Works");
  expect(posts(x.log.calls, "provider-keys/cloudinary").map((c) => c.body)).toEqual([{ values: { CLOUDINARY_CLOUD_NAME: "fixture-cloud", CLOUDINARY_API_KEY: "000000000000000", CLOUDINARY_API_SECRET: KEY } }]);
  expect(await page.content()).not.toContain(KEY);
  await row.getByTestId("key-revoke").click();
  await expect(page.getByTestId("key-revoke-dialog")).toContainText("this server has every one of them too");
  await page.getByTestId("key-revoke-dialog-reason").fill("Fixture reason");
  await page.getByTestId("key-revoke-dialog-submit").click();
  await expect(row.getByTestId("key-now")).toContainText("Nothing more is stored at Cloudinary");
});

test("nothing pretends: no box, no worker, no answer and providers that are not supported yet", async ({ page }) => {
  await open(page, LIST([ITEM()], { can_store: false }));
  await expect(page.getByTestId("keys-no-box")).toBeVisible();
  await expect(page.getByTestId("key-set")).toHaveCount(0);
  await expect(page.getByTestId("keys-not-yet")).toContainText("WhatsApp");
  await expect(page.getByTestId("keys-not-yet").locator("input, button")).toHaveCount(0);
  await open(page, LIST([ITEM({ state: "no_key", file_has_key: false, waiting: V(1, "9f3a"), open_since: T, no_answer: true })], { worker_running: false }));
  await expect(page.getByTestId("keys-no-worker")).toBeVisible();
  await expect(page.getByTestId("key-no-answer")).toContainText("Nobody has answered the check yet.");
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
  }
  await usable(page, "/platform/guardian/providers");
});
