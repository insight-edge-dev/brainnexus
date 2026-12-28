/**
 * Mission 47 (PROPOSED): the rules of a channel, a standing permission with one confirmation, and the hand-over of a finished WhatsApp update.
 * Fixture backend: these tests show what the pages say and send; the rules themselves are tested in the backend.
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { CTX_EDITOR, installM37, posts, type Call } from "./fixtures/m37-backend";
import { m39Gets, WA_READINESS } from "./fixtures/m39-backend";

const T = "2026-12-28T09:00:00.000Z";
const AP = "22222222-2222-4333-8444-555555555555";
const JOB = "33333333-2222-4333-8444-555555555555";
const REL = "44444444-2222-4333-8444-555555555555";
const CH = "https://whatsapp.com/channel/fxchannel";
const RELEASER = { ...CTX_EDITOR, actor_id: "fx-owner", roles: ["tenant_admin", "release_human"] };
const POLICY = {
  account_id: "fx-acc-yt", account_name: "Fixture channel", brand_id: "fx-brand-a", platform: "youtube", timezone: "Asia/Kolkata", version: 0, state: "none", rules: { max_attempts: 5 }, category_names: {},
  brand_category: "Education", reason: null, set_by: null, set_at: null, limits: [{ format: "short_video", per_day: 2, weekly_target: null }], min_gap_minutes: 60, quiet_from: null, quiet_to: null, open_corrections: 0, publishes: true,
};
const ACTIVE = { ...POLICY, version: 1, state: "active", rules: { languages: ["hi"], days: [1, 2], min_score: 80, max_attempts: 3 }, set_by: "fx-owner", set_at: T, reason: "start" };
const STATEMENT = "I allow ordinary pieces of this channel within these limits.";
const UPLOADS = {
  account_id: "fx-acc-yt", platform: "youtube", stage: "closed", switched_on: false, category: "Education", policy_version: 0, statement: STATEMENT, formats: ["short_video", "long_video"], visibilities: ["private", "unlisted", "public"], without_a_person: false, authorizations: [], uploads: [],
  missing: [{ code: "SWITCHED_OFF", what: "Uploads by the application are switched off on this server.", who: "the person who runs the server" }],
};
const PACK = { job_id: JOB, account_id: "fx-acc-wa", may_post: true, test_material: false, notes: [], steps: ["Post it once."], text: "Fixture update.", files: [], asset_sha256: "a".repeat(64), content_sha256: "b".repeat(64), channel_url: CH };
const PLACED = {
  release_id: REL, job_id: JOB, brand_id: "fx-brand-a", account_id: "fx-acc-wa", approval_id: AP, asset_sha256: "a".repeat(64), content_sha256: "b".repeat(64), channel_url: CH, environment: "staging", state: "PLACED", outcome: null,
  requested_by: "fx-editor", reviewed_by: null, go_by: null, placed_by: "fx-editor", placement_url: null, expires_at: T, created_at: T, updated_at: T, decisions: [], platform: "whatsapp",
};

async function open(page: Page, tab: string, ctx: Parameters<typeof m39Gets>[0], over: Record<string, unknown>, handler?: (c: Call) => { body: unknown; status?: number } | undefined) {
  const log = await installM37(page, { ...m39Gets(ctx), "whatsapp/readiness": { ...WA_READINESS, platform_terms: "WhatsApp Channels have no official way in for programs." }, ...over }, handler);
  await page.goto(`/workspace?tab=${tab}`);
  return log;
}
const fits = async (page: Page, testId: string) => {
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), "the page scrolls sideways").toBeLessThanOrEqual(1);
  }
  await usable(page, testId);
};

test("a channel without rules says so, says what is missing and who gives it, and its rules are saved as chosen", async ({ page }) => {
  const log = await open(page, "connections", RELEASER, { "publishing/policies": { items: [POLICY] }, "publishing/channels/fx-acc-yt/uploads": UPLOADS }, (c) =>
    c.method === "PUT" && c.path === "publishing/policies/fx-acc-yt" ? { body: ACTIVE } : undefined);
  const row = page.getByTestId("channel-policy");
  await expect(row.getByTestId("policy-state")).toHaveText("No rules yet");
  await expect(row.getByTestId("yt-uploads-missing")).toContainText("Uploads by the application are switched off on this server. Who can give it: the person who runs the server.");
  await expect(row.getByTestId("yt-permit-form")).toHaveCount(0);
  await row.getByTestId("policy-form").locator("summary").click();
  await expect(row.getByTestId("policy-save")).toBeDisabled();
  await row.getByTestId("policy-hi").check();
  await row.getByTestId("policy-day-2").check();
  await row.getByTestId("policy-day-1").check();
  await row.getByTestId("policy-from_time").fill("09:00");
  await row.getByTestId("policy-reason").fill("start");
  await expect(row.getByTestId("policy-save")).toBeDisabled(); // a beginning without an end
  await row.getByTestId("policy-to_time").fill("18:00");
  await row.getByTestId("policy-min_score").fill("80");
  await fits(page, "channel-policies");
  await row.getByTestId("policy-save").click();
  await expect.poll(() => log.calls.filter((c) => c.method === "PUT").map((c) => c.body)).toEqual([
    { languages: ["hi"], days: [1, 2], from_time: "09:00", to_time: "18:00", min_score: 80, max_attempts: 5, expected_version: 0, reason: "start" }]);
});

test("a standing permission is one form and one confirmation; the end and the number in all can stay empty", async ({ page }) => {
  const log = await open(page, "connections", RELEASER, { "publishing/policies": { items: [ACTIVE] }, "publishing/channels/fx-acc-yt/uploads": { ...UPLOADS, stage: "open", switched_on: true, missing: [], policy_version: 1 } }, (c) =>
    c.method === "POST" && c.path === "publishing/channels/fx-acc-yt/permissions" ? { status: 201, body: {} } : undefined);
  await expect(page.getByTestId("policy-said")).toContainText("Allowed: Hindi; every category; Mon, Tue; at any hour; at least 80 points; at most 3 tries.");
  const form = page.getByTestId("yt-permit-form");
  await form.locator("summary").click();
  await expect(form).toContainText("Every piece still needs the approval of a person.");
  await form.getByTestId("yt-permit-per_day").fill("2");
  await form.getByTestId("yt-permit-reason").fill("ordinary videos");
  await expect(form.getByTestId("yt-permit-give")).toBeDisabled(); // nothing is confirmed for the person
  await expect(form.getByTestId("yt-permit-agree")).not.toBeChecked();
  await form.getByText(STATEMENT).click();
  await form.getByTestId("yt-permit-give").click();
  await expect.poll(() => posts(log.calls, "publishing/channels/fx-acc-yt/permissions").map((c) => c.body)).toEqual([
    { format: "short_video", visibility: "private", per_day: 2, in_all: null, expires_at: null, automation_id: null, reason: "ordinary videos", confirmed: true }]);
});

test("the emergency stop of a channel asks for a reason and is there for every person with a part in releases", async ({ page }) => {
  const log = await open(page, "connections", CTX_EDITOR, { "publishing/policies": { items: [ACTIVE] }, "publishing/channels/fx-acc-yt/uploads": UPLOADS }, (c) =>
    c.method === "POST" && c.path === "publishing/policies/fx-acc-yt/stop" ? { body: { ...ACTIVE, version: 2, state: "paused" } } : undefined);
  await page.getByTestId("policy-stop").click();
  const dialog = page.getByTestId("policy-stop-dialog");
  await expect(dialog).toContainText("also what already has a GO");
  await dialog.getByRole("textbox").fill("wrong video");
  await dialog.getByRole("button", { name: "Stop it" }).click();
  await expect.poll(() => posts(log.calls, "publishing/policies/fx-acc-yt/stop").map((c) => c.body)).toEqual([{ reason: "wrong video" }]);
});

test("WhatsApp: take a finished update over, post it, give its link: nothing else is asked", async ({ page }) => {
  const items = [
    { approval_id: AP, account_id: "fx-acc-wa", account_name: "Fixture updates", title: "Three budgeting rules", planned: "2026-12-28 10:00", ready: true, why: null },
    { approval_id: REL, account_id: "fx-acc-wa", account_name: "Fixture updates", title: "Loans explained", planned: null, ready: false, why: "A person has to approve this piece first." }];
  const log = await open(page, "publishing", CTX_EDITOR, { "publishing/hand-overs": { items }, [`whatsapp/jobs/${JOB}/package`]: PACK }, (c) =>
    c.method !== "POST" ? undefined : c.path === "publishing/hand-overs" ? { status: 201, body: PLACED } : c.path === `whatsapp/releases/${REL}/receipt` ? { body: { ...PLACED, state: "CLOSED", outcome: "PUBLISHED" } } : undefined);
  await expect(page.getByTestId("hand-over")).toHaveCount(2);
  await expect(page.locator('[data-testid=hand-over][data-ready="false"]')).toContainText("A person has to approve this piece first.");
  await expect(page.getByTestId("hand-over-take")).toHaveCount(1);
  await page.getByTestId("hand-over-take").click();
  await expect(page.getByTestId("hand-over-mine")).toContainText("Fixture update.");
  await expect(page.getByTestId("hand-over-posted")).toBeDisabled();
  await page.getByTestId("hand-over-link").fill(`${CH}/101`);
  await fits(page, "hand-overs");
  await page.getByTestId("hand-over-posted").click();
  await expect.poll(() => posts(log.calls, `whatsapp/releases/${REL}/receipt`).map((c) => c.body)).toEqual([{ placement_url: `${CH}/101`, asset_sha256: PLACED.asset_sha256 }]);
  expect(posts(log.calls, "publishing/hand-overs").map((c) => c.body)).toEqual([{ approval_id: AP, account_id: "fx-acc-wa" }]);
});
