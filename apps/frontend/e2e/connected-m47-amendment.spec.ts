/**
 * Mission 47 (PROPOSED ADR-0080; beyond RC4): people accept a change of the specification on the page AI Governance Center. Hermetic fixture backend with
 * invented people: nothing is accepted. The rules themselves are proved by test_m47_amendments_db.
 */
import { createHash } from "node:crypto";
import { expect, test } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { amendment, decision, part } from "./fixtures/amendment";
import { CTX_ADMIN, err, installM37, m37Gets, type Call } from "./fixtures/m37-backend";

const FILE = { name: "read.html", mimeType: "text/html", buffer: Buffer.from("an invented file") };
const SHA = createHash("sha256").update(FILE.buffer).digest("hex");
const CTX_L06 = { actor_id: "fx-independent", roles: ["release_reviewer"], scopes: [{ tenant_id: "platform-operator", brand_id: null, property_id: null }], synthetic: true };
const T = "2026-12-28T10:00:00.000Z";
const posts = (calls: Call[], end: string) => calls.filter((c) => c.method === "POST" && c.path === `platform/amendments/${end}`).map((c) => c.body);

test("the founder answers every part about one file, confirms the evidence once and withdraws a part", async ({ page }) => {
  let now = amendment({ may_decide: true });
  const open = (over = {}) => amendment({ may_decide: true, may_confirm_evidence: true, may_withdraw: true, decision: decision(SHA), parts: [1, 2, 3, 4, 5, 6].map((n) => part(n, { answer: n === 4, missing: n === 4 ? ["the review of the integration lead"] : ["the founder said no: the specification stays as it is"] })), ...over });
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => {
    if (c.path === "platform/amendments") return { body: now };
    if (c.path === "platform/amendments/decision") return (now = open()), { status: 201, body: now };
    if (c.path === "platform/amendments/evidence") return (now = open({ parts: [part(4, { answer: true, in_force: true, since: T, missing: [], evidence_confirmed_by: "Fay Founder", evidence_confirmed_at: T })] })), { status: 201, body: now };
    if (c.path === "platform/amendments/withdrawal") return (now = open({ parts: [part(4, { answer: true, missing: ["withdrawn: it needs a new decision"] })] })), { status: 201, body: now };
    return undefined;
  });
  await page.goto("/platform/ai-governance");
  await expect(page.getByTestId("amendment-count")).toHaveText("Nothing in force");
  await expect(page.getByTestId("amendment-none")).toBeVisible();
  await expect(page.getByTestId("amendment-part-4").getByTestId("amendment-money")).toContainText("until part 6 is in force as well");
  await page.getByTestId("amendment-decide").click();
  await page.getByTestId("amendment-file").setInputFiles(FILE);
  await expect(page.getByTestId("amendment-form")).toContainText(SHA);
  await page.getByTestId("amendment-l00").fill("fx-lead");
  await page.getByTestId("amendment-l06").fill("fx-independent");
  await page.getByTestId("amendment-name").fill("Fay Founder");
  await page.getByTestId("amendment-accept").check();
  for (const n of [1, 2, 3, 5, 6]) await page.getByTestId(`answer-${n}-no`).check();
  await expect(page.getByTestId("amendment-submit")).toBeDisabled(); // part 4 is not answered
  await page.getByTestId("answer-4-yes").check();
  await usable(page, "the decision of the founder");
  await page.getByTestId("amendment-submit").click();
  await expect(page.getByTestId("amendment-L06")).toContainText("the review is missing");
  await expect(page.getByTestId("amendment-count")).toHaveText("Nothing in force"); // one person opens nothing
  expect(posts(log.calls, "decision")).toEqual([{ document_sha256: SHA, answers: [1, 2, 3, 4, 5, 6].map((n) => ({ part: n, accepted: n === 4 })), l00_actor: "fx-lead", l06_actor: "fx-independent", person_name: "Fay Founder", accept: true }]);

  await expect(page.getByTestId("amendment-part-4")).toContainText("open, it is not recorded yet");
  await page.getByTestId("evidence-4").click();
  await expect(page.getByTestId("evidence-name")).toHaveValue("Fay Founder"); // typed once on this page
  await expect(page.getByTestId("evidence-form").getByRole("textbox")).toHaveCount(2); // only the letter and the name
  await page.getByTestId("evidence-accept").check();
  await expect(page.getByTestId("evidence-submit")).toBeDisabled();
  await page.getByTestId("evidence-place-OUTSIDE_THING").fill("letter of 28 December");
  await usable(page, "the evidence of a part");
  await page.getByTestId("evidence-submit").click();
  expect(posts(log.calls, "evidence")).toEqual([{ part: 4, seen: "e".repeat(64), added: [{ item: "OUTSIDE_THING", reference: "letter of 28 December" }], person_name: "Fay Founder", accept: true }]);
  await expect(page.getByTestId("amendment-part-4")).toContainText("In force since");
  await usable(page, "a part in force");
  await page.getByTestId("amendment-end-4").click();
  await page.getByTestId("amendment-end-reason").fill("we stop this");
  await page.getByTestId("amendment-end-submit").click();
  await expect(page.getByTestId("amendment-part-4")).toContainText("withdrawn: it needs a new decision");
  expect(posts(log.calls, "withdrawal")).toEqual([{ part: 4, reason: "we stop this", person_name: "Fay Founder" }]);
});

test("the independent person reviews the same file; another file and a refusal are said in words", async ({ page }) => {
  let refuse = true;
  const now = amendment({ decision: decision(SHA), may_review: ["L06"], may_confirm_evidence: true, may_withdraw: true });
  const log = await installM37(page, m37Gets(CTX_L06), (c) => {
    if (c.path === "platform/amendments") return { body: now };
    if (c.path !== "platform/amendments/review") return undefined;
    if (refuse) return (refuse = false), err(409, "AMENDMENT_NOT_INDEPENDENT", "no");
    return { status: 201, body: now };
  });
  await page.goto("/platform/ai-governance");
  await expect(page.getByTestId("amendment-decide")).toHaveCount(0);
  await expect(page.getByTestId("review-L00")).toHaveCount(0);
  await page.getByTestId("review-L06-file").setInputFiles({ ...FILE, buffer: Buffer.from("another file") });
  await expect(page.getByTestId("review-L06")).toContainText("This is another file than the one the founder decided about.");
  await page.getByTestId("review-L06-ACCEPTED").check();
  await page.getByTestId("review-L06-remarks").fill("read completely");
  await page.getByTestId("review-L06-name").fill("Ina Independent");
  await page.getByTestId("review-L06-accept").check();
  await expect(page.getByTestId("review-L06-submit")).toBeDisabled();
  await page.getByTestId("review-L06-file").setInputFiles(FILE);
  await usable(page, "the review of the independent person");
  await page.getByTestId("review-L06-submit").click();
  await expect(page.getByTestId("review-L06-error")).toContainText("The independent review needs another person");
  await page.getByTestId("review-L06-submit").click();
  await expect(page.getByTestId("review-L06-done")).toBeVisible();
  expect(posts(log.calls, "review")[1]).toEqual({ role: "L06", decision_seq: 7, decision_sha256: "d".repeat(64), document_sha256: SHA, result: "ACCEPTED", remarks: "read completely", person_name: "Ina Independent", accept: true });
});
