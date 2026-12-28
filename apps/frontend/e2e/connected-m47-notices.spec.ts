/**
 * Mission 47 (beyond RC4; sandbox, pre-T00) against the hermetic fixture backend: the notices that must stand on a piece, both languages side
 * by side; a named person approves, a new version is a draft. What the backend decides is proved by test_m47_compliance_notices.
 */
import { expect, test } from "@playwright/test";
import { CTX_ADMIN, installM37, m37Gets, posts } from "./fixtures/m37-backend";

const EN = "a".repeat(64), HI = "b".repeat(64), ID = "11111111-1111-4111-8111-111111111111", PATH = "platform/notices";
const said = { event_id: ID, decision: "approved", person_name: "Example Reviewer", qualification_stated: "Example qualification", reason: "Both say the same.", valid_until: "2027-12-28T09:00:00.000Z", role: "platform_admin", decided_at: "2026-12-28T09:00:00.000Z" };
const version = (key: string, text: string, over: Record<string, unknown> = {}) => ({ version: 1, text, notice_sha256: key, state: "draft", origin: "built_in", for_brand: null, written_by: null, written_at: null, decision: null, ...over });

test("compliance notices: read both languages, approve with name, qualification and reason, withdraw, and write a draft", async ({ page }) => {
  let on = false;
  const list = () => ({
    categories: [{ category: "general", name: "Every other subject", sides: [
      { language: "en", language_name: "English", in_force: null, missing: "the notice is a draft; a named person has to approve it", versions: [version(EN, "For general information and education only.")] },
      { language: "hi", language_name: "Hindi", in_force: on ? HI : null, missing: on ? null : "the notice is a draft; a named person has to approve it", versions: [version(HI, "केवल सामान्य जानकारी और शिक्षा के लिए।", on ? { state: "in_force", decision: said } : {})] },
    ] }], missing: on ? 1 : 2, languages: [["en", "English"], ["hi", "Hindi"], ["mr", "Marathi"], ["ta", "Tamil"]].map(([language, name]) => ({ language, name })), max_days: 730, longest: 200, tenant_id: null, brand_id: null,
  });
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => {
    if (c.method === "POST" && c.path === `${PATH}/${HI}/decision`) return (on = (c.body as { decision: string }).decision === "approved"), { status: 201, body: list() };
    if (c.path === PATH) return { status: c.method === "POST" ? 201 : 200, body: list() };
    return undefined;
  });
  await page.goto("/platform/notices");
  await expect(page.getByTestId("notices-count")).toHaveText("2 notices are not in force");
  await expect(page.locator('[data-language="en"]')).toContainText("For general information and education only.");
  const hi = page.locator(`[data-key="${HI}"]`);
  await expect(hi.locator('[lang="hi"]')).toHaveText("केवल सामान्य जानकारी और शिक्षा के लिए।");
  await hi.getByTestId("notice-approve").click();
  await expect(page.getByTestId("notice-dialog")).toContainText("For general information and education only.");
  await page.getByTestId("notice-dialog-reason").fill("Both sentences say the same.");
  await page.getByTestId("notice-name").fill("Example Reviewer");
  await expect(page.getByTestId("notice-dialog-submit")).toBeDisabled();
  await page.getByTestId("notice-qualification").fill("Example qualification");
  await page.getByTestId("notice-days").fill("800");
  await expect(page.getByTestId("notice-dialog-submit")).toBeDisabled();
  await page.getByTestId("notice-days").fill("180");
  await page.getByTestId("notice-dialog-submit").click();
  await expect(page.getByTestId("notice-done")).toContainText("in force now");
  await expect(hi).toHaveAttribute("data-state", "in_force");
  await expect(hi.getByTestId("notice-decision")).toContainText("Qualification as stated, not checked: Example qualification");
  await hi.getByTestId("notice-withdraw").click();
  await expect(page.getByTestId("notice-days")).toHaveCount(0);
  await page.getByTestId("notice-dialog-reason").fill("The text will be changed.");
  await page.getByTestId("notice-name").fill("Example Reviewer");
  await page.getByTestId("notice-qualification").fill("Example qualification");
  await page.getByTestId("notice-dialog-submit").click();
  await expect(page.getByTestId("notice-done")).toContainText("Withdrawn");
  const base = { tenant_id: null, brand_id: null, person_name: "Example Reviewer", qualification: "Example qualification" };
  expect(posts(log.calls, `${PATH}/${HI}/decision`).map((c) => c.body)).toEqual([
    { ...base, decision: "approved", reason: "Both sentences say the same.", days: 180, after: null },
    { ...base, decision: "withdrawn", reason: "The text will be changed.", days: null, after: ID },
  ]);
  await page.locator('[data-language="en"]').getByTestId("notice-write").click();
  await page.getByTestId("notice-text").fill("For general learning only.");
  await page.getByTestId("notice-new-reason").fill("Shorter than before.");
  await page.getByTestId("notice-new-submit").click();
  await expect(page.getByTestId("notice-done")).toContainText("Another person has to approve it");
  expect(posts(log.calls, PATH).map((c) => c.body)).toEqual([{ tenant_id: null, brand_id: null, category: "general", language: "en", text: "For general learning only.", reason: "Shorter than before." }]);
  await page.getByTestId("notice-other-language").click();
  await expect(page.getByTestId("notice-language").locator("option")).toHaveText(["Marathi", "Tamil"]);
  await page.getByTestId("notice-language").selectOption("ta");
  await page.getByTestId("notice-text").fill("பொதுத் தகவலுக்கு மட்டும்.");
  await page.getByTestId("notice-new-reason").fill("For a Tamil channel.");
  await page.getByTestId("notice-new-submit").click();
  await expect(page.getByTestId("notice-new")).toHaveCount(0);
  expect(posts(log.calls, PATH).at(-1)?.body).toMatchObject({ category: "general", language: "ta", reason: "For a Tamil channel." });
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
  }
});

test("media storage: connected once with limits, then stopped; nothing is asked for a single file", async ({ page }) => {
  let state: "new" | "on" | "stopped" = "new";
  const store = () => ({
    switched_on: true, keys_present: true, open: state === "on", problems: state === "on" ? [] : [{ code: "X", text: state === "new" ? "nobody switched the store on for this server yet" : "a person stopped new uploads" }],
    limits: state === "new" ? null : { max_uploads: 300, max_total_bytes: 20e9, max_file_bytes: 60e6, expires_at: null, created_at: "2026-12-28T09:00:00.000Z" }, uploads_used: 3, bytes_stored: 1.5e9,
  });
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => {
    if (!c.path.startsWith("platform/media-store")) return undefined;
    if (c.method === "POST") state = c.path.endsWith("/stop") ? "stopped" : "on";
    return { status: c.method === "POST" ? 201 : 200, body: store() };
  });
  await page.goto("/platform/media-store");
  await expect(page.getByTestId("media-store-problems")).toContainText("nobody switched the store on");
  await page.getByTestId("media-store-connect").click();
  await page.getByTestId("media-store-uploads").fill("300");
  await page.getByTestId("media-store-dialog-reason").fill("Keep the finished pieces.");
  await expect(page.getByTestId("media-store-dialog-submit")).toBeDisabled(); // the word about the plan is the person's own
  await page.getByTestId("media-store-free").check();
  await page.getByTestId("media-store-dialog-submit").click();
  await expect(page.getByTestId("media-store-open")).toHaveText("Connected");
  await expect(page.getByTestId("media-store-used")).toContainText("3 of 300 uploads and 1.50 GB of 20 GB");
  await page.getByTestId("media-store-stop").click();
  await page.getByTestId("media-store-stop-dialog-reason").fill("The plan will change.");
  await page.getByTestId("media-store-stop-dialog-submit").click();
  await expect(page.getByTestId("media-store-open")).toHaveText("Not in use");
  expect(posts(log.calls, "platform/media-store").map((c) => c.body)).toEqual([{ uploads: 300, total_gb: 20, file_mb: 60, plan_costs_nothing_extra: true, reason: "Keep the finished pieces." }]);
  expect(posts(log.calls, "platform/media-store/stop").map((c) => c.body)).toEqual([{ reason: "The plan will change." }]);
});
