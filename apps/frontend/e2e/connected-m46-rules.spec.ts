/**
 * Mission 46 (G46-01): the official rules of the platforms on the policy page. Fixture backend: these tests show what the page says and
 * sends; what counts is decided and tested in the backend (test_m46_platform_rules).
 */
import { createHash } from "node:crypto";
import { expect, test } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { baseFixtures } from "./fixtures/connected-backend";
import { CTX_APPROVER, CTX_EDITOR, installM37, m37Gets, posts } from "./fixtures/m37-backend";

const T = "2026-12-27T17:30:00.000Z";
const SHOTS = process.env.BN_E2E_SHOTS;
const WHY = "nobody has recorded and approved what the official rules of this platform ask for, so nothing goes out for real";
const SEEN = { platform: "whatsapp", topic: "content", source_url: "https://www.whatsapp.com/legal/channels-guidelines", looked_on: "2026-12-27", sha256: "5".repeat(64), read: "the whole page", follows: "Every update suits all ages (fixture sentence).", looked_by: "Claude (AI)", reviewed_by: null };
const item = (platform: string, label: string, topic: string, over: object = {}) => ({
  platform, platform_label: label, in_use: platform === "whatsapp", topic, topic_label: topic === "content" ? "What may be posted" : "How posts may be made and sent", subject_key: `${platform}:${topic}`,
  hosts: ["www.whatsapp.com"], seen: { ...SEEN, platform, topic }, record: null, hold: "PLATFORM_RULES_UNKNOWN", why: WHY, ...over,
});
const record = (status: string, over: object = {}) => ({ entry_id: "11111111-2222-4333-8444-555555555555", status, value: { source_url: SEEN.source_url, looked_on: "2026-12-27", until: "2027-03-27", sha256: "6".repeat(64), follows: "What a person wrote (fixture)." }, recorded_by: "fx-editor", recorded_at: T, reviewed_by: status === "ACTIVE" ? "fx-approver" : null, reviewed_at: status === "ACTIVE" ? T : null, ...over });
const RULES = {
  brand_id: "fx-brand-1", max_days: 90,
  items: [
    item("x", "X", "content", { seen: { ...SEEN, platform: "x", looked_on: null, sha256: null, follows: null, read: "nothing: the page refused an automatic look" } }),
    item("whatsapp", "WhatsApp Channels", "content", { record: record("ACTIVE"), hold: null, why: null }),
    item("whatsapp", "WhatsApp Channels", "tools"),
  ],
};
const gets = (ctx: unknown, rules: unknown = RULES) => ({ ...m37Gets(ctx), brands: baseFixtures().brands, policy: { brand_id: "fx-brand-1", current: null, versions: [], disabled_platforms: [] }, "registries/consent/entries": { items: [], next_cursor: null }, "platform-rules": rules });

test("a person writes down what follows from the rules, starting with what our AI saw or with a saved page", async ({ page }) => {
  const log = await installM37(page, gets(CTX_EDITOR), (c) => (c.method === "POST" && c.path === "registries/platform_rules/entries" ? { status: 201, body: {} } : undefined));
  await page.goto("/policy");
  const box = page.getByTestId("platform-rules");
  await box.locator("> summary").click();
  await expect(box.getByTestId("rules-platform").first()).toHaveAttribute("data-platform", "whatsapp"); // what is in use stands first
  const known = box.locator('[data-subject="whatsapp:content"]'), open = box.locator('[data-subject="whatsapp:tools"]'), unread = box.locator('[data-subject="x:content"]');
  await expect(known).toContainText("Counts until 2027-03-27");
  await expect(known.getByTestId("rules-record")).toContainText("Approved by fx-approver");
  await expect(open).toContainText("Not known");
  await open.getByTestId("rules-seen").locator("summary").click();
  await expect(open.getByTestId("rules-seen")).toContainText("No person has checked it, so it does not count.");
  await expect(unread.getByTestId("rules-seen").locator("summary")).toHaveText("Our AI could not read this page"); // and no day is named
  await unread.getByTestId("rules-edit").click();
  await expect(unread.getByTestId("rules-take")).toHaveCount(0);

  await open.getByTestId("rules-edit").click();
  await expect(open.getByTestId("rules-save")).toBeDisabled();
  await open.getByTestId("rules-take").click();
  await expect(open.getByTestId("rules-on")).toHaveValue("2026-12-27");
  const page2 = Buffer.from("<html>the page as the person saved it</html>");
  await open.getByTestId("rules-file").setInputFiles({ name: "rules.html", mimeType: "text/html", buffer: page2 });
  const sha = createHash("sha256").update(page2).digest("hex");
  await expect(open).toContainText(`Fingerprint: ${sha.slice(0, 12)}`);
  await open.getByTestId("rules-follows").fill("A person posts by hand; nothing is sent by itself.");
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `rules at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await box.screenshot({ path: `${SHOTS}/platform-rules-${width}.png` });
  }
  await usable(page, "the official rules of the platforms");
  await open.getByTestId("rules-save").click();
  await expect(open.getByTestId("rules-form")).toHaveCount(0);
  await known.getByTestId("rules-revoke").click();
  await expect.poll(() => posts(log.calls, "registries/platform_rules/entries").length).toBe(2);
  expect(posts(log.calls, "registries/platform_rules/entries").map((x) => x.body)).toMatchObject([
    { subject_key: "whatsapp:tools", action: "RECORD", brand_id: "fx-brand-1", value: { source_url: SEEN.source_url, looked_on: "2026-12-27", sha256: sha, follows: "A person posts by hand; nothing is sent by itself." } },
    { subject_key: "whatsapp:content", action: "REVOKE", value: {} },
  ]);
  expect(JSON.stringify(log.calls.map((c) => c.body ?? null))).not.toContain("as the person saved it"); // the page itself stays on the computer
});

test("another person approves the look, and what is too old says so", async ({ page }) => {
  const waiting = { ...RULES, items: [item("whatsapp", "WhatsApp Channels", "content", { record: record("PENDING_REVIEW", { may_decide: true, why_not: null }) }), item("whatsapp", "WhatsApp Channels", "tools", { record: record("ACTIVE"), hold: "PLATFORM_RULES_TOO_OLD", why: "too old" })] };
  const log = await installM37(page, gets(CTX_APPROVER, waiting), (c) => (c.method === "POST" && c.path.startsWith("registries/platform_rules/") ? { status: 201, body: {} } : undefined));
  await page.goto("/policy");
  await page.getByTestId("platform-rules").locator("> summary").click();
  await expect(page.locator('[data-subject="whatsapp:tools"]')).toContainText("Too old");
  const row = page.locator('[data-subject="whatsapp:content"]');
  await expect(row).toContainText("Waits for another person");
  await expect(row.getByTestId("rules-record")).toContainText("Nobody has checked it yet.");
  await row.getByTestId("rules-approve").click();
  await expect.poll(() => posts(log.calls, "registries/platform_rules/entries/11111111-2222-4333-8444-555555555555/review").length).toBe(1);
  expect(posts(log.calls, "registries/platform_rules/entries/11111111-2222-4333-8444-555555555555/review")[0].body).toMatchObject({ decision: "approve" });
});
