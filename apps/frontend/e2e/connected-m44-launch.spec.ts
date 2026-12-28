/**
 * Mission 44: the content package and the manual release of one WhatsApp job, against the fixture backend.
 * Closed: the operator sees why and has no button for a real post. Open (a server only): each step asks for its own role and
 * signs the hashes that the person saw. Fixtures are synthetic; the rules themselves are tested in the backend.
 */
import { expect, test, type Page } from "@playwright/test";
import { CTX_APPROVER, CTX_EDITOR, err, installM37, posts, type Call } from "./fixtures/m37-backend";
import { job, m39Gets } from "./fixtures/m39-backend";
import { CID, detail, m41Gets, serveMedia } from "./fixtures/m41-backend";

const ID = "11111111-2222-4333-8444-555555555555";
const REL = "66666666-7777-4888-8999-000000000000";
const CH = "https://whatsapp.com/channel/0029VaFixture00001";
const T = "2026-12-26T09:00:00.000Z";
const JOB = job(ID, "PENDING", { platform: "whatsapp", account_id: "fx-acc-wa", format: "whatsapp_channel_update" });
const PACK = {
  job_id: ID, approval_id: "fx-ap", asset_sha256: "a".repeat(64), content_sha256: "b".repeat(64), text_sha256: "c".repeat(64), channel_name: "Fixture channel", channel_url: null,
  characters: 24, text: "Fixture text of the update.", file: null, files: [], poll_question: null, poll_options: [], may_post: false, test_material: true,
  notes: ["DO NOT POST. This package is for checking only."], steps: ["Compare the text.", "Do not post."],
};
const CLOSED = { open: false, reasons: [{ code: "NOT_DEPLOYED", message: "This is a development or test installation." }], release: null, roles: { review: "release_reviewer", go: "release_human", place: "publisher" } };
const release = (state: string) => ({
  release_id: REL, job_id: ID, brand_id: "fx-brand-a", account_id: "fx-acc-wa", approval_id: "fx-ap", asset_sha256: PACK.asset_sha256, content_sha256: PACK.content_sha256, channel_url: CH,
  environment: "staging", state, outcome: null, requested_by: "fx-editor", reviewed_by: null, go_by: null, placed_by: null, placement_url: null, expires_at: T, created_at: T, updated_at: T,
  decisions: [{ kind: "REQUEST", actor_id: "fx-editor", reason: "first canary", created_at: T, evidence_ref: null, evidence_sha256: null }],
});

async function open(page: Page, ctx: Parameters<typeof m39Gets>[0], status: unknown, handler?: (c: Call) => { body: unknown } | undefined) {
  const log = await installM37(
    page,
    { ...m39Gets(ctx), "publishing/jobs": { items: [JOB] }, [`publishing/jobs/${ID}`]: JOB, [`publishing/jobs/${ID}/history`]: { items: [] }, [`whatsapp/jobs/${ID}/package`]: PACK, [`whatsapp/jobs/${ID}/release`]: status },
    handler,
  );
  await page.goto("/workspace?tab=publishing");
  await page.locator(`[data-testid=pub-row][data-job="${ID}"]`).getByTestId("pub-open").click();
  return log;
}

test("closed: the package says it is for checking only and there is no way to a real post", async ({ page }) => {
  await open(page, CTX_EDITOR, CLOSED);
  await expect(page.getByText("DO NOT POST. This package is for checking only.")).toBeVisible();
  await expect(page.getByTestId("wa-package-text")).toHaveText(PACK.text);
  await expect(page.getByTestId("wa-package-steps").getByRole("listitem")).toHaveCount(2);
  await expect(page.getByTestId("wa-package-download")).toHaveAttribute("href", `/api/sandbox/whatsapp/jobs/${ID}/package/download`);
  await expect(page.getByTestId("wa-release-closed")).toContainText("Real posting is closed here. This is a development or test installation.");
  await expect(page.getByTestId("wa-release-who")).toContainText("The team page cannot give these two roles today: the owner of the platform decides who holds them.");
  await expect(page.getByTestId("wa-release-next")).toHaveCount(0);
});

test("open: the publisher asks for a release of one channel", async ({ page }) => {
  const log = await open(page, CTX_EDITOR, { ...CLOSED, open: true, reasons: [] }, (c) => (c.method === "POST" && c.path === `whatsapp/jobs/${ID}/release` ? { body: release("REQUESTED") } : undefined));
  await expect(page.getByTestId("wa-release-next")).toBeDisabled();
  await page.getByTestId("wa-release-link").fill(CH);
  await page.getByTestId("wa-release-reason").fill("first canary");
  await page.getByTestId("wa-release-next").click();
  await expect.poll(() => posts(log.calls, `whatsapp/jobs/${ID}/release`).length).toBe(1);
  expect(posts(log.calls, `whatsapp/jobs/${ID}/release`)[0].body).toEqual({ channel_url: CH, reason: "first canary", way: "by_hand" });
});

test("open: a person without the reviewer role reads the release but cannot sign it", async ({ page }) => {
  await open(page, CTX_APPROVER, { ...CLOSED, open: true, reasons: [], release: release("REQUESTED") });
  await expect(page.getByTestId("wa-release")).toContainText("Waiting for the independent reviewer.");
  await page.getByTestId("wa-release-reason").fill("checked");
  await expect(page.getByTestId("wa-release-next")).toBeDisabled();
  await expect(page.getByTestId("wa-release-role-note")).toContainText("needs this role: Release reviewer");
  await expect(page.getByTestId("wa-release-who")).toBeVisible();
});

const approved = (approver_kind: string) => {
  const d = detail();
  return { ...d, approval: { ...(d.approval as Record<string, unknown>), approver_kind, decision: "GO", approver_id: "fx-approver" } };
};
const channel = { account_id: "fx-acc-wa", brand_id: "fx-brand-a", display_name: "Fixture channel", handle: "@fixture", platform: "whatsapp", property_id: null, status: "draft", version: 1 };

test("item page: a piece approved for publication becomes a job for the chosen channel, and nothing is typed", async ({ page }) => {
  const log = await installM37(
    page,
    m41Gets("editor", { [`content/items/${CID}`]: approved("HUMAN_PUBLICATION"), accounts: { items: [channel, { ...channel, account_id: "fx-acc-wa2", display_name: "Second channel" }], total: 2, limit: 50, offset: 0 } }),
    (c) => (c.method === "POST" && c.path === "whatsapp/jobs/from-approval" ? { body: { job_id: ID, account_id: "fx-acc-wa", state: "PENDING", created: true } } : undefined),
  );
  await serveMedia(page);
  await page.goto(`/content/${CID}`);
  await expect(page.getByTestId("content-wa-plan-go")).toBeDisabled();
  await page.getByTestId("content-wa-channel").selectOption({ label: "Fixture channel" });
  await page.getByTestId("content-wa-plan-go").click();
  await expect(page.getByTestId("content-wa-plan-done")).toContainText("Nothing was posted.");
  expect(posts(log.calls, "whatsapp/jobs/from-approval").map((c) => c.body)).toEqual([{ approval_id: "fx-approval-c1", account_id: "fx-acc-wa" }]);
});

test("item page: a post about the whole brand waits for the property of its channel, and the page leads there", async ({ page }) => {
  await installM37(page, m41Gets("editor", { [`content/items/${CID}`]: approved("HUMAN_PUBLICATION"), accounts: { items: [channel], total: 1, limit: 50, offset: 0 } }), (c) =>
    c.method === "POST" && c.path === "whatsapp/jobs/from-approval" ? err(409, "PROPERTY_NOT_CHOSEN", "This channel is not given to exactly one property: choose it in the workspace under Accounts.") : undefined);
  await serveMedia(page);
  await page.goto(`/content/${CID}`);
  await expect(page.getByTestId("content-wa-assign")).toHaveCount(0);
  await page.getByTestId("content-wa-plan-go").click();
  await expect(page.getByTestId("content-wa-plan-error")).toContainText("not given to exactly one property");
  await expect(page.getByTestId("content-wa-assign")).toHaveAttribute("href", "/workspace?tab=accounts&brand=fx-brand-a");
});

test("item page: a piece approved for the rehearsal has no such button", async ({ page }) => {
  await installM37(page, m41Gets("editor", { [`content/items/${CID}`]: approved("SANDBOX_SYNTHETIC") }));
  await serveMedia(page);
  await page.goto(`/content/${CID}`);
  await expect(page.getByTestId("content-wa-rehearsal")).toContainText("approved for the rehearsal only");
  await expect(page.getByTestId("content-wa-plan")).toHaveCount(0);
});
