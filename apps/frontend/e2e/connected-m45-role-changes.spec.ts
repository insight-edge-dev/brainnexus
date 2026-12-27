/** Mission 45 (TR07-05): retire a role or give its work to another one. Fixture backend; the rules are proved by test_m45_role_changes. */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { err, installM37, posts, type Handler } from "./fixtures/m37-backend";
import { m41Gets } from "./fixtures/m41-backend";
import * as w from "./fixtures/work";

const SHOTS = process.env.BN_E2E_SHOTS;
const ROLES = [{ role_id: "A56", name: "Fixture Checker", retired: false }, { role_id: "A57", name: "Second Fixture Checker", retired: false }, { role_id: "A58", name: "Old Fixture Role", retired: true }];
const STEPS = { kind: "steps", count: 7, text: "steps of workflows are done by this role", which: ["Text post, step 2", "Text post, step 4", "Short video, step 1", "Short video, step 3", "Carousel, step 2", "Carousel, step 5", "Article, step 1"], moved_by: "release" };
const RUNS = { kind: "runs", count: 2, text: "runs that began still need this role", which: ["fx-client-a"], moved_by: "here" };
const change = (over: Record<string, unknown> = {}) => ({ change_id: "fx-change-1", role_id: "A56", role: "Fixture Checker", successor_id: "A57", successor: "Second Fixture Checker", state: "held", still_needed: [STEPS, RUNS], reason: "Two roles do the same check", asked_by: "fx-second-admin", asked_by_me: false, asked_at: w.WT, confirmed_because: null, confirmed_by: null, confirmed_at: null, ended_because: null, ended_by: null, ended_at: null, ...over });
const board = (changes: unknown[] = [], looked_at: unknown = null) => ({ roles: ROLES, changes, looked_at });
const URL_ = "platform/role-changes";
async function open(page: Page, kind: Parameters<typeof m41Gets>[0], first: unknown, handler?: Handler) {
  const log = await installM37(page, m41Gets(kind, { brands: { items: [] }, [URL_]: first }), handler);
  await page.goto("/factory");
  return log;
}

test("a role with work waits, and the list says what depends on it and what moves it", async ({ page }) => {
  await open(page, "admin", board([change()]));
  const row = page.getByTestId("role-change");
  await expect(row).toContainText("Fixture Checker: its work goes to Second Fixture Checker");
  await expect(row).toContainText("Waits: work still depends on it");
  await expect(row).toContainText("7 steps of workflows are done by this role: Text post, step 2");
  await expect(row).toContainText("and 2 more");
  await expect(row).toContainText("Runs that began are finished first.");
  await expect(page.getByTestId("role-confirm")).toHaveCount(0); // held: nobody is offered the confirmation
  for (const [width, height] of [[1440, 900], [768, 1024], [390, 844]] as const) {
    await page.setViewportSize({ width, height });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/role-changes-${width}.png`, fullPage: true });
  }
  await usable(page, "role-changes");
});

test("the check is shown before anybody asks, and asking changes nothing by itself", async ({ page }) => {
  let asked = false;
  const log = await open(page, "admin", board(), (c) => {
    if (c.path !== URL_) return undefined;
    if (c.method === "POST") return (asked = true), { status: 201, body: board([change()]) };
    const role = new URLSearchParams(c.search).get("role_id");
    return { body: board(asked ? [change()] : [], role ? { role_id: role, successor_id: null, still_needed: [STEPS] } : null) };
  });
  await expect(page.getByTestId("role-changes-empty")).toBeVisible();
  await page.getByTestId("role-ask").click();
  await expect(page.getByTestId("role-pick").locator("option")).toHaveText(["Choose a role", "Fixture Checker", "Second Fixture Checker"]); // not a retired one
  await page.getByTestId("role-ask-dialog-reason").fill("Two roles do the same check");
  await expect(page.getByTestId("role-ask-dialog-submit")).toBeDisabled();
  await page.getByTestId("role-pick").selectOption("A56");
  await expect(page.getByTestId("role-look-needs")).toContainText("7 steps of workflows");
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/role-ask-${page.viewportSize()?.width}.png` });
  await page.getByTestId("role-pick-successor").selectOption("A57");
  await page.getByTestId("role-ask-dialog-submit").click();
  await expect(page.getByTestId("role-changes")).toContainText("Nothing changes before a second administrator confirms it");
  expect(posts(log.calls, URL_)[0].body).toEqual({ role_id: "A56", successor_id: "A57", reason: "Two roles do the same check" });
});

test("another administrator confirms when nothing depends on it; a late refusal is shown; it is put back with a reason", async ({ page }) => {
  let state = "ready";
  let late = true;
  const now = () => board([change({ state, still_needed: [], ...(state === "retired" ? { confirmed_by: "fx-admin", confirmed_at: w.WT, confirmed_because: "The work was moved" } : {}), ...(state === "put_back" ? { ended_by: "fx-admin", ended_at: w.WT, ended_because: "It made more mistakes" } : {}) })]);
  const log = await open(page, "admin", now(), (c) => {
    if (c.path === URL_) return { body: now() };
    if (c.path !== `${URL_}/fx-change-1/events`) return undefined;
    if (late) return (late = false), err(409, "ROLE_STILL_NEEDED", "work still depends on this role; it is held until that was moved");
    state = (c.body as { event: string }).event === "confirmed" ? "retired" : "put_back";
    return { status: 201, body: now() };
  });
  await page.getByTestId("role-confirm").click();
  await page.getByTestId("role-end-dialog-reason").fill("The work was moved");
  await page.getByTestId("role-end-dialog-submit").click();
  await expect(page.getByTestId("role-end-dialog").getByRole("alert")).toContainText("it is held until that was moved");
  await page.getByTestId("role-end-dialog-submit").click();
  await expect(page.getByTestId("role-change")).toHaveAttribute("data-state", "retired");
  await page.getByTestId("role-put-back").click();
  await page.getByTestId("role-end-dialog-reason").fill("It made more mistakes");
  await page.getByTestId("role-end-dialog-submit").click();
  await expect(page.getByTestId("role-change")).toHaveAttribute("data-state", "put_back");
  await expect(page.getByTestId("role-change")).toContainText("Put back by fx-admin");
  expect(posts(log.calls, `${URL_}/fx-change-1/events`).map((c) => (c.body as { event: string }).event)).toEqual(["confirmed", "confirmed", "put_back"]);
});

test("the person who asked cannot confirm it, and nobody else sees the card", async ({ page }) => {
  await open(page, "admin", board([change({ state: "ready", still_needed: [], asked_by_me: true })]));
  await expect(page.getByTestId("role-change")).toContainText("Another administrator confirms it.");
  await expect(page.getByTestId("role-confirm")).toHaveCount(0);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await open(page, "editor", board([change()]));
  await expect(page.getByTestId("places")).toBeVisible();
  await expect(page.getByTestId("role-changes")).toHaveCount(0);
});
