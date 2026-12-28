/**
 * Mission 46: the Content Studio in words. A client reads what happened and who did it, never the codes of programs; the draft says
 * that it is a stand-in and nothing more; and the form is there while the list of orders is slow or fails. Fixture backend.
 */
import { expect, test, type Page } from "@playwright/test";
import { adaptText, claimText, STAND_IN, stateText, stepText, stoppedText, whoText } from "../src/lib/studio-words";
import { usable } from "./fixtures/a11y";
import { m41Gets } from "./fixtures/m41-backend";
import { CTX_ADMIN, CTX_EDITOR, installM37, m37Gets, posts } from "./fixtures/m37-backend";

const T = "2026-12-10T09:00:00.000Z";
const CODES = /\b[AWC]\d{2,3}\b|central[-_]brain|sandbox|\b[A-Z]{3,}_[A-Z_]+\b|\bPOST\b|\bGET\b|backend/;
const PROFESSIONAL = /professional|publish-ready|high quality|ready to publish/i;
const RID = "aaaaaaaa-1111-4222-8333-444444444444";
const LINE = {
  request_id: RID, status: "APPROVAL_PENDING", brand_id: "fx-brand-1", property_id: null, platform: "whatsapp", channel_id: "fx-brand-1-whatsapp-1",
  subject: "Five habits for saving", format: "text_post", engine: "central_brain", approval_id: "fx-approval-0001", created_at: T, synthetic: true,
};
const FULL = {
  request_id: RID, workflow_id: "central-brain-0001", correlation_id: "fx-corr-1", status: "APPROVAL_PENDING", brand_id: "fx-brand-1", property_id: null, platform: "whatsapp",
  channel_id: "fx-brand-1-whatsapp-1", brief: "Topic: Five habits for saving", format: "text_post", engine: "central_brain", brain_execution_id: "bbbbbbbb-1111-4222-8333-444444444444",
  spec_workflow_id: "W12", created_at: T, draft: "Fixture words put together.", assets: [], receipt: null, media: null, synthetic: true,
  steps: [
    { step: "editorial_brief", agent_role: "A10 Content Strategist", status: "COMPLETED", started_at: T, finished_at: T },
    { step: "generate_draft", agent_role: "A13 Copywriter", status: "DRAFT", started_at: T, finished_at: T },
    { step: "claims_and_compliance", agent_role: "A42 Compliance Reviewer", status: "NEEDS_REVIEW", error_code: "POLICY_HOLD", started_at: T, finished_at: T },
    { step: "request_approval", agent_role: "central_brain", status: "COMPLETED" },
    { step: "publish", agent_role: "A29 Publisher", status: "BLOCKED_BY_POLICY" },
  ],
  claim_check: { status: "HOLD_FOR_HUMAN_APPROVAL", note: "C034 held by POLICY_HOLD", regulated_property: true, claims: [{ status: "SUPPORTED_INTERNAL_ONLY" }, { status: "NO_MATERIAL_CLAIM" }] },
  approval: { approval_id: "fx-approval-0001", status: "PENDING", asset_hash: "b".repeat(64) },
  metrics: { units_reserved: 12 }, optimization_proposal: { summary: "A28 C036 for whatsapp", rounds: [{}, {}], synthetic: true },
};
const orders = (items: unknown[], total = items.length) => ({ items, total, next_cursor: null, synthetic: true });
const gets = (admin = false) => ({ ...(admin ? m37Gets(CTX_ADMIN) : m41Gets("editor")), context: admin ? CTX_ADMIN : CTX_EDITOR, "creative/video/presenter/jobs": { items: [], publish: "BLOCKED" }, "content-requests": orders([LINE], 312), [`content-requests/${RID}`]: FULL });

async function open(page: Page, admin = false) {
  const log = await installM37(page, gets(admin));
  await page.goto("/studio");
  await expect(page.getByTestId("generate-button")).toBeVisible();
  return log;
}

test("a client opens an order and reads words, never codes, and is told that it is a stand-in", async ({ page }) => {
  await open(page);
  await expect(page.getByTestId("studio-orders-count")).toHaveText("The newest 1 of 312");
  await page.getByRole("button", { name: /Five habits for saving/ }).click();
  const result = page.getByTestId("studio-result");
  await expect(result.getByTestId("studio-stand-in")).toHaveText(STAND_IN);
  await expect(result.getByTestId("studio-steps")).toContainText("Check statements and rules");
  await expect(result.getByTestId("studio-steps")).toContainText("Compliance Reviewer");
  await expect(result.getByTestId("studio-steps")).toContainText("a rule stopped it");
  await expect(result.getByTestId("studio-claims")).toContainText("1 statement in the draft");
  await expect(result).toContainText("Fitted to WhatsApp in 2 rounds");
  await expect(page.getByTestId("studio-support")).toHaveCount(0);
  const said = await page.locator("main").innerText();
  expect(said).not.toMatch(CODES);
  expect(said).not.toMatch(PROFESSIONAL);
  for (const hint of await page.locator("main [title]").evaluateAll((all) => all.map((e) => e.getAttribute("title") ?? ""))) expect(hint).not.toMatch(CODES);
  await usable(page, "/studio");
});

test("a Super Admin finds the numbers under details for support", async ({ page }) => {
  await open(page, true);
  await page.getByRole("button", { name: /Five habits for saving/ }).click();
  await page.getByTestId("studio-support").locator("summary").click();
  await expect(page.getByTestId("studio-support")).toContainText(RID);
  await expect(page.getByTestId("studio-support")).toContainText("W12");
});

test("the form works while the list of orders is slow, and when it fails", async ({ page }) => {
  await installM37(page, gets(), (c) => (c.method === "POST" && c.path === "content-requests" ? { status: 202, body: { request_id: RID, workflow_id: "w", status: "APPROVAL_PENDING", synthetic: true } } : undefined));
  let answer: (() => void) | null = null;
  await page.route(/\/api\/sandbox\/content-requests\?/, async (route) => {
    await new Promise<void>((go) => (answer = go));
    await route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ error_code: "UNAVAILABLE", message: "not now", correlation_id: "fx", retryable: true, details: null }) });
  });
  await page.goto("/studio");
  await page.getByLabel("Content topic").fill("Five habits for saving");
  await expect(page.getByTestId("generate-button")).toBeEnabled();
  await expect.poll(() => answer !== null).toBe(true);
  answer!();
  await expect(page.getByTestId("studio-orders")).toHaveAttribute("data-state", "ERROR");
  await expect(page.getByTestId("generate-button")).toBeEnabled();
});

test("ordering sends one request and shows the result", async ({ page }) => {
  const log = await installM37(page, gets(), (c) => (c.method === "POST" && c.path === "content-requests" ? { status: 202, body: { request_id: RID, workflow_id: "w", status: "APPROVAL_PENDING", synthetic: true } } : undefined));
  await page.goto("/studio");
  await page.getByLabel("Content topic").fill("Five habits for saving");
  await page.getByTestId("generate-button").click();
  await expect(page.getByTestId("studio-draft")).toHaveText("Fixture words put together.");
  expect(posts(log.calls, "content-requests")).toHaveLength(1);
});

test("the approvals read the text of an order when it is opened", async ({ page }) => {
  const log = await installM37(page, gets());
  await page.goto("/approvals");
  await expect(page.getByTestId("approval-title").first()).toBeVisible();
  expect(log.calls.filter((c) => c.path === `content-requests/${RID}`)).toHaveLength(0);
  await page.getByTestId("approval-title").first().click();
  await expect(page.getByTestId("approval-draft")).toHaveText("Fixture words put together.");
});

test("the words of a record", () => {
  expect(whoText("A42 Compliance Reviewer")).toBe("Compliance Reviewer");
  expect(whoText("central_brain")).toBe("The system");
  expect(stateText("BLOCKED_BY_POLICY")).toBe("Not done here");
  expect(stoppedText("SOMETHING_NEW")).toBe("it did not work");
  expect(claimText({ status: "BLOCKED", claims: [{ status: "UNSUPPORTED" }] })).toContain("not allowed");
  expect(claimText({ status: "HOLD", claims: [] })).toContain("nothing that would need a proof");
  expect(adaptText(undefined, "whatsapp")).toBeNull();
  for (const s of ["SOME_NEW_STATE", "HOLD_FOR_HUMAN_APPROVAL", "PENDING"]) expect(stateText(s)).not.toMatch(/_|^[A-Z]{3,}$/);
  expect(stepText("a_new_step")).not.toContain("_");
  expect(STAND_IN).not.toMatch(PROFESSIONAL);
});
