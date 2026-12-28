/**
 * Mission 45 (PROPOSED ADR-0078; beyond RC4): two people open real AI content on a server, on the page Spending Approvals.
 * Hermetic fixture backend with invented people: nothing is opened and nothing is ordered. The rules themselves are proved by
 * test_m45_generation_activation_db.
 */
import { expect, test } from "@playwright/test";
import type { ActivationRecord } from "../src/contracts/generated";
import { usable } from "./fixtures/a11y";
import { activation } from "./fixtures/activation";
import { CTX_ADMIN, CTX_EDITOR, err, installM37, m37Gets, type Call } from "./fixtures/m37-backend";

const T = "2026-12-28T10:00:00.000Z";
const CTX_REVIEWER = { actor_id: "fx-reviewer", roles: ["financial_reviewer"], scopes: [{ tenant_id: "platform-operator", brand_id: null, property_id: null }], synthetic: true };
const posts = (calls: Call[], end: string) => calls.filter((c) => c.method === "POST" && c.path === `generation-activation/${end}`);
const record = (over: Partial<ActivationRecord> = {}): ActivationRecord => ({
  seq: 4, approved_by: "Olga Owner", approved_at: T, confirmed_by: null, confirmed_at: null, expires_at: "2027-03-27T10:00:00.000Z",
  openai_microcredits: 20_000_000, elevenlabs_microcredits: 10_000_000, heygen_microcredits: 0, total_microcredits: 25_000_000, ...over,
});
const nobody = { code: "ACTIVATION_MISSING", provider_id: null, detail: "nobody has opened real AI content on this server", who: "the Super Admin" };
const unconfirmed = { code: "ACTIVATION_NOT_CONFIRMED", provider_id: null, detail: "the approval waits for the reviewer", who: "the reviewer" };

test("a closed server says what is missing and who gives it; the Super Admin approves amounts and an end date in their name", async ({ page }) => {
  let now = activation({ missing: [nobody], may_approve: true });
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => {
    if (c.path === "generation-activation") return { body: now };
    if (c.path === "generation-activation/approve") return (now = activation({ missing: [unconfirmed], waiting: record(), may_approve: true, may_end: true })), { body: now };
    return undefined;
  });
  await page.goto("/spending");
  await expect(page.getByTestId("activation-state")).toHaveText("Closed");
  await expect(page.getByTestId("activation-missing")).toContainText("the Super Admin");
  await expect(page.getByTestId("review-form")).toHaveCount(0); // the one who approves never confirms
  await usable(page, "a closed server");
  await page.getByTestId("activation-open").click();
  const send = page.getByTestId("activation-approve");
  const form = page.getByTestId("activation-form");
  await page.getByTestId("activation-openai").fill("501");
  await page.getByTestId("activation-elevenlabs").fill("10");
  await page.getByTestId("activation-total").fill("600");
  await page.getByTestId("activation-name").fill("Olga Owner");
  await page.getByTestId("activation-accept").check();
  await expect(form).toContainText("At most USD 500.00 for one provider and USD 1500.00 for all together.");
  await expect(send).toBeDisabled();
  await page.getByTestId("activation-openai").fill("20");
  await page.getByTestId("activation-total").fill("15");
  await expect(form).toContainText("One provider cannot have more than all together.");
  await page.getByTestId("activation-total").fill("25");
  await page.getByTestId("activation-days").fill("3661");
  await expect(send).toBeDisabled();
  await page.getByTestId("activation-days").fill(""); // no end date: it counts until somebody ends it
  await page.getByTestId("activation-accept").uncheck();
  await expect(send).toBeDisabled();
  await page.getByTestId("activation-accept").check();
  await usable(page, "the approval of a server");
  await send.click();
  await expect(page.getByTestId("activation-waiting")).toContainText("Waiting for the reviewer. Olga Owner approved on");
  await expect(page.getByTestId("activation-waiting")).toContainText("OpenAI USD 20.00, ElevenLabs USD 10.00, HeyGen USD 0.00, all together USD 25.00");
  await expect(page.getByTestId("activation-state")).toHaveText("Closed"); // one person opens nothing
  expect(posts(log.calls, "approve").map((c) => c.body)).toEqual([
    { openai_microcredits: 20_000_000, elevenlabs_microcredits: 10_000_000, heygen_microcredits: 0, total_microcredits: 25_000_000, days: null, config_sha256: "a".repeat(64), full_name: "Olga Owner", accept: true },
  ]);
});

test("the reviewer sees only this section, checks every point and confirms; a refusal is said in words", async ({ page }) => {
  let now = activation({ you: "reviewer", missing: [unconfirmed], waiting: record(), may_confirm: true, may_end: true });
  let refuse = true;
  const log = await installM37(page, m37Gets(CTX_REVIEWER), (c) => {
    if (c.path === "generation-activation") return { body: now };
    if (c.path !== "generation-activation/confirm") return undefined;
    if (refuse) return (refuse = false), err(409, "ACTIVATION_SAME_PERSON", "the same person");
    return (now = activation({ you: "reviewer", open: true, in_force: record({ confirmed_by: "Rita Reviewer", confirmed_at: T }), may_end: true })), { body: now };
  });
  await page.goto("/spending");
  await expect(page.getByRole("link", { name: /OpenAI: official price page/ })).toHaveAttribute("href", "https://openai.com/api/pricing/");
  for (const id of ["spending-closed", "budgets-empty", "budget-open", "activation-open", "reviewer-open"]) await expect(page.getByTestId(id)).toHaveCount(0);
  await usable(page, "the check of the reviewer");
  const send = page.getByTestId("review-submit");
  for (const id of ["prices", "ceilings", "clients"]) await page.getByTestId(`review-${id}`).check();
  await page.getByTestId("review-accept").check();
  await page.getByTestId("review-name").fill("Rita Reviewer");
  await expect(send).toBeDisabled(); // one point is open
  await page.getByTestId("review-stop").check();
  await send.click();
  await expect(page.getByTestId("activation")).toContainText("The person who approved cannot confirm it.");
  await expect(page.getByTestId("activation-state")).toHaveText("Closed");
  await send.click();
  await expect(page.getByTestId("activation-state")).toHaveText("Open");
  await expect(page.getByTestId("activation-in-force")).toContainText("Open until 27 Mar 2027, at most: OpenAI USD 20.00");
  await expect(page.getByTestId("activation-in-force")).toContainText("Approved by Olga Owner, confirmed by Rita Reviewer.");
  await expect(page.getByTestId("activation-accounts")).toContainText("The server reads them by itself");
  expect(posts(log.calls, "confirm")[1].body).toEqual({ approval_seq: 4, checks: ["prices", "ceilings", "clients", "stop"], full_name: "Rita Reviewer", accept: true });
  expect(log.calls.filter((c) => c.path.startsWith("client-spending"))).toEqual([]); // nothing of a client is asked for
});

test("while the server has not said that this is its reviewer, nothing of a client is shown or asked for", async ({ page }) => {
  const now = activation({ you: "reviewer", missing: [unconfirmed], waiting: record(), may_confirm: true, may_end: true });
  const log = await installM37(page, m37Gets(CTX_REVIEWER), (c) => (c.path === "generation-activation" ? { body: now } : undefined));
  let answer = () => {};
  const slow = new Promise<void>((r) => (answer = r));
  await page.route("**/api/sandbox/generation-activation", async (route) => (await slow, route.fallback()));
  await page.goto("/spending");
  await expect(page.getByText("Loading the spending approvals…")).toBeVisible();
  await page.waitForLoadState("load");
  await page.waitForTimeout(1500); // everything else has been answered long ago
  await expect(page.getByTestId("spending-scope")).toHaveCount(0);
  answer();
  await expect(page.getByTestId("review-submit")).toBeVisible();
  expect(log.calls.filter((c) => c.path.startsWith("client-spending"))).toEqual([]);
});

test("either of them ends it at once, with a reason", async ({ page }) => {
  let now = activation({ open: true, in_force: record({ confirmed_by: "Rita Reviewer", confirmed_at: T }), may_approve: true, may_end: true, accounts_read_at: T, accounts_fresh: true });
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => {
    if (c.path === "generation-activation") return { body: now };
    if (c.path === "generation-activation/end") return (now = activation({ missing: [nobody], may_approve: true, ended: { by: "fx-admin", at: T, reason: "the test is over" } })), { body: now };
    return undefined;
  });
  await page.goto("/spending");
  await expect(page.getByTestId("activation-open")).toHaveText("Change the limits or the end date");
  await page.getByTestId("activation-end").click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("textbox").fill("the test is over");
  await dialog.getByRole("button", { name: "End it now" }).click();
  await expect(page.getByTestId("activation-state")).toHaveText("Closed");
  await expect(page.getByTestId("activation-ended")).toContainText("the test is over");
  expect(posts(log.calls, "end").map((c) => c.body)).toEqual([{ reason: "the test is over" }]);
});

test("the Super Admin invites the reviewer into the platform's own organization, and the link is shown once", async ({ page }) => {
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => {
    if (c.path === "generation-activation") return { body: activation({ missing: [nobody], may_approve: true }) };
    if (c.path !== "clients/platform-operator/invitations" || c.method !== "POST") return undefined;
    return { status: 201, body: { account_ids: null, actor_id: "reviewer-rita.r", brand_id: null, created_at: T, created_by: "fx-admin", display_name: "Rita Reviewer", email_normalized: "rita.r@example.test", expires_at: T, failed_attempts: 0, invitation_id: "fx-inv", kind: "internal", roles: ["financial_reviewer"], status: "pending", subject_binding: null, tenant_id: "platform-operator", token: "fx-link-once", version: 1 } };
  });
  await page.goto("/spending");
  await page.getByTestId("reviewer-open").click();
  await page.getByTestId("reviewer-name").fill("Rita Reviewer");
  await page.getByTestId("reviewer-email").fill("Rita.R@example.test");
  await usable(page, "the invitation of the reviewer");
  await page.getByTestId("reviewer-submit").click();
  await expect(page.getByTestId("inv-token-once")).toBeVisible();
  expect(log.calls.find((c) => c.method === "POST")?.body).toEqual({ actor_id: "reviewer-rita.r", display_name: "Rita Reviewer", roles: ["financial_reviewer"], brand_id: null, email: "Rita.R@example.test" });
});

test("a development computer has no such section, and a client's person never asks for it", async ({ page }) => {
  await installM37(page, m37Gets(CTX_ADMIN));
  await page.goto("/spending");
  await expect(page.getByTestId("spending")).toBeVisible();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.getByTestId("activation")).toHaveCount(0);
  await expect(page.getByTestId("activation-error")).toHaveCount(0);
  await page.unrouteAll();
  const log = await installM37(page, m37Gets(CTX_EDITOR));
  await page.goto("/spending");
  await expect(page.getByTestId("spending")).toBeVisible();
  await expect.poll(() => log.calls.some((c) => c.path === "client-spending")).toBe(true);
  expect(log.calls.filter((c) => c.path.startsWith("generation-activation"))).toEqual([]);
});
