/**
 * Mission 45: rating finished pieces blind (/creative/ratings). The page shows a piece without its score, sends the answers
 * once and then shows the next one. Fixture backend; the rules are tested in test_m45_ratings.py.
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { CTX_EDITOR, installM37, m37Gets, posts, type Call, type Reply } from "./fixtures/m37-backend";

const NEXT = "creative/ratings/next";
const SUMMARY = "creative/ratings/summary";
const SHOTS = process.env.BN_E2E_SHOTS;
const QUESTIONS = { start: "Does the first moment make you want to go on?", clear: "Do you understand it at once?" };
const piece = (over: Record<string, unknown> = {}) => ({
  report_id: "qc-0123456789abcdef", format_key: "educational_graphic", platform: "instagram", language: "en", headline: "Fixture piece", synthetic: true,
  assets: [{ role: "final", asset_sha256: "d".repeat(64), mime_type: "image/png", width: 1080, height: 1350, unit_id: "u01" }], ...over,
});
const next = (p: unknown, left = 2, may_rate = true) => ({ left, piece: p, questions: QUESTIONS, may_rate });
const summary = (over: Record<string, unknown> = {}) => ({ groups: [], notes: [], answers: 0, enough: 10, questions: QUESTIONS, synthetic: true, ...over });
const GROUP = {
  format_key: "educational_graphic", platform: "instagram", language: "en", answers: 3, people: 3.4, questions: { start: 3, clear: 3.8 }, would_publish: 0.33, promise_broken: 1,
  machine_passed_people_refused: 2, machine_held_people_accepted: 0, weakest: "start", proposed_pass_mark: null,
};

async function open(page: Page, first: unknown, sum: unknown, answer: (c: Call) => Reply = () => undefined) {
  const log = await installM37(page, { ...m37Gets(CTX_EDITOR), [NEXT]: first as Record<string, unknown>, [SUMMARY]: sum as Record<string, unknown> }, answer);
  await page.goto("/creative/ratings");
  await expect(page.getByTestId("rating-summary")).toBeVisible();
  return log;
}

test("a piece with several pictures is seen whole, one picture at a time", async ({ page }) => {
  const pictures = ["a", "b", "c"].map((x, i) => ({ role: "final", asset_sha256: x.repeat(64), mime_type: "image/png", width: 1080, height: 1350, unit_id: `u0${i + 1}` }));
  await page.setViewportSize({ width: 1440, height: 900 });
  await open(page, next(piece({ assets: pictures })), summary());
  const box = page.getByTestId("rating-piece").getByRole("group", { name: "The piece" });
  await expect(page.getByTestId("rating-part")).toHaveText("1 of 3");
  await expect(page.getByTestId("rating-before")).toBeDisabled();
  await page.getByTestId("rating-next").click();
  await page.getByTestId("rating-next").click();
  await expect(page.getByTestId("rating-part")).toHaveText("3 of 3");
  await expect(page.getByTestId("rating-next")).toBeDisabled();
  expect(await box.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(0);
  await usable(page, "/creative/ratings with several pictures");
});

test("a piece is rated without its score, once, and the next one follows", async ({ page }) => {
  let done = false;
  let refuse = true;
  const log = await open(page, next(piece()), summary(), (c) => {
    if (c.method === "GET" && c.path === NEXT) return { body: done ? next(null, 0) : next(piece()) };
    if (c.method === "GET" && c.path === SUMMARY) return { body: done ? summary({ groups: [GROUP], answers: 3, notes: [{ report_id: "qc-0123456789abcdef", headline: "Fixture piece", note: "larger words", publish: false, at: "2026-12-27T01:00:00.000Z" }] }) : summary() };
    if (c.method === "POST" && c.path === "creative/ratings") {
      if (refuse) return { status: 409, body: { error_code: "ALREADY_RATED", message: "you have rated this piece already: the first answer counts" } };
      done = true;
      return { status: 201, body: { stored: true, effect: "NONE" } };
    }
    return undefined;
  });
  const form = page.getByTestId("rating-form");
  const send = page.getByTestId("rating-send");
  await expect(page.getByTestId("rating-piece")).not.toContainText(/score|passed|\/100/i);
  await expect(page.getByTestId("rating-summary")).toContainText("Nobody has rated a piece of this brand yet.");
  await expect(send).toBeDisabled();
  await expect(form).toContainText("4 answers are missing.");
  await form.getByRole("group", { name: QUESTIONS.start }).getByLabel("3").check();
  await form.getByRole("group", { name: QUESTIONS.clear }).getByLabel("5, fully").check();
  await form.getByRole("group", { name: /title and cover promise/ }).getByLabel("Partly").check();
  await expect(form).toContainText("1 answer is missing.");
  await form.getByRole("group", { name: /publish it like this/ }).getByLabel("No", { exact: true }).check();
  await form.getByLabel(/What should be different/).fill(" larger words ");
  await send.click();
  await expect(form).toContainText("Not stored: ");
  refuse = false;
  await send.click();
  await expect(page.getByText("Your answers are stored.")).toBeVisible();
  await expect(page.getByText("Nothing left to rate")).toBeVisible();
  expect(posts(log.calls, "creative/ratings")[1].body).toEqual({
    brand_id: "fx-brand-1", report_id: "qc-0123456789abcdef", answers: { start: 3, clear: 5 }, promise: "partly", publish: false, note: "larger words",
  });
  await expect(page.getByTestId("rating-summary")).toContainText("33 %");
  await expect(page.getByTestId("rating-summary")).toContainText("not enough answers");
  await expect(page.getByTestId("rating-summary")).toContainText("larger words");
  expect(log.external).toEqual([]);
});

test("who may not rate only looks; the page keeps to the width of a phone", async ({ page }) => {
  await open(page, next(piece({ assets: [1, 2, 3].map((n) => ({ role: "final", asset_sha256: String(n).repeat(64), mime_type: "image/png", width: 1080, height: 1080, unit_id: `u0${n}` })) }), 2, false), summary({ groups: [GROUP], answers: 3 }));
  await expect(page.getByTestId("rating-form")).toHaveCount(0);
  await expect(page.getByTestId("rating-piece")).toContainText("Rating needs a role in the team of this client.");
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${width}: scrolls sideways`).toBeLessThanOrEqual(1);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/ratings-${width}.png`, fullPage: true });
  }
  await usable(page, "ratings");
});
