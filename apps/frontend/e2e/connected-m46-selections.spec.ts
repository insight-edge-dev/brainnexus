/**
 * Mission 46: what a client would like to have, chosen on the page, taken out as a file and read in as a draft, against the hermetic fixture
 * backend. What the backend calculates, refuses and stores is proved by test_m45_client_selections and test_m46_selection_files.
 */
import { expect, test } from "@playwright/test";
import type { ClientSelectionView } from "../src/contracts/generated";
import { err, installM37, posts } from "./fixtures/m37-backend";
import { m41Gets } from "./fixtures/m41-backend";
import { COSTS, selections } from "./fixtures/selections";

const T = "2026-12-26T09:00:00.000Z";
const SEL = "client-studio/selections";

test("a selection is a draft that another person decides about", async ({ page }) => {
  await installM37(page, m41Gets("editor", { [SEL]: selections() }));
  await page.goto("/client-studio");
  await expect(page.getByTestId("selection-badge")).toBeVisible();
  await expect(page.getByTestId("selection")).toContainText("everything is off");
  await expect(page.getByTestId("selection-accept")).toBeDisabled();
  await expect(page.getByTestId("selection-blocked")).toHaveText("Another person decides about it.");
});

test("a choice is calculated and saved as a file, and a changed choice needs a new one", async ({ page }) => {
  const file = { filename: "selection-fx.json", text: '{"fixture":true}', costs: COSTS };
  const log = await installM37(page, m41Gets("editor", { [SEL]: { ...selections(), items: [] } }), (c) => (c.path === `${SEL}/file` ? { body: file } : undefined));
  await page.goto("/client-studio");
  await page.getByTestId("selection-extra-more").fill("2");
  await page.getByTestId("selection-add-line").click();
  await expect(page.getByTestId("selection-make")).toBeDisabled(); // an amount is missing
  await page.getByTestId("selection-pieces-0").fill("10");
  await page.getByTestId("selection-add-line").click();
  await page.getByTestId("selection-line").nth(1).getByLabel("Brand").selectOption({ label: "New brand 1" });
  await page.getByTestId("selection-line").nth(1).getByLabel("Kind of content").selectOption("shorts");
  await page.getByTestId("selection-pieces-1").fill("1001");
  await expect(page.getByTestId("selection-amounts")).toBeVisible();
  await page.getByTestId("selection-pieces-1").fill("2");
  await page.getByTestId("selection-make").click();
  await expect(page.getByTestId("selection-total")).toHaveText("₹1,200.00");
  expect(posts(log.calls, `${SEL}/file`)[0].body).toEqual({
    plan: "fx-plan", pay_every: "month", extras: [{ extra: "more", count: 2 }],
    brands: [{ brand: "fx-brand-a", pieces: [{ channel: "whatsapp", format: "static", pieces_per_month: 10 }] }, { brand: null, pieces: [{ channel: "youtube", format: "shorts", pieces_per_month: 2 }] }],
  });
  const [got] = await Promise.all([page.waitForEvent("download"), page.getByTestId("selection-save").click()]);
  expect(got.suggestedFilename()).toBe("selection-fx.json");
  await page.getByTestId("selection-pieces-0").fill("11");
  await expect(page.getByTestId("selection-made")).toHaveCount(0);
});

test("a file is read in, a difference is said, and the costs of today are accepted", async ({ page }) => {
  let now: ClientSelectionView = { ...selections(), items: [] };
  const said = "The file says ₹1,000.00. With the prices stored today it is ₹1,200.00: ₹200.00 more.";
  const log = await installM37(page, m41Gets("editor", {}), (c) => {
    if (c.path === SEL && c.method === "POST") return { body: (now = selections({ difference: [said], review_blocked: null, costs_now: { total_paisa: 130_000, missing: [] } })) };
    if (c.path === `${SEL}/fx-selection/decision`) return { body: (now = selections({ state: "accepted", review_blocked: null, costs_now: null, review_note: "Fits well.", reviewed_at: T })) };
    return c.path === SEL ? { body: now } : undefined;
  });
  await page.goto("/client-studio");
  await expect(page.getByTestId("selection-empty")).toBeVisible();
  await page.getByTestId("selection-file").setInputFiles({ name: "s.json", mimeType: "application/json", buffer: Buffer.from('{"fixture":true}') });
  await page.getByTestId("selection-import").click();
  await expect(page.getByTestId("selection-difference")).toContainText(said);
  await expect(page.getByTestId("selection-now")).toContainText("With the prices of today it costs ₹1,300.00.");
  expect(posts(log.calls, SEL)[0].body).toEqual({ text: '{"fixture":true}' });
  await page.getByTestId("selection-accept").click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("₹1,300.00 before tax");
  await dialog.getByRole("textbox").fill("Fits well.");
  await dialog.getByRole("button", { name: "Accept" }).click();
  await expect(page.getByTestId("selection-badge")).toHaveText("Accepted as a plan");
  expect(posts(log.calls, `${SEL}/fx-selection/decision`)[0].body).toEqual({ accept: true, note: "Fits well.", seen_total_paisa: 130_000 });
});

test("without a price nothing is accepted, and a refused file says why", async ({ page }) => {
  const bare = selections({ review_blocked: null, costs: { ...COSTS, total_paisa: null, missing: ["The plan has no price that a second person approved."] }, costs_now: { total_paisa: null, missing: ["The plan has no price that a second person approved."] } });
  await installM37(page, m41Gets("editor", { [SEL]: bare }), (c) =>
    c.path === SEL && c.method === "POST" ? err(403, "OTHER_CLIENT", "This file belongs to another client. It cannot be read in here.") : undefined);
  await page.goto("/client-studio");
  await expect(page.getByTestId("selection-total")).toHaveText("cannot be calculated");
  await expect(page.getByTestId("selection-accept")).toBeDisabled();
  await expect(page.getByTestId("selection-reject")).toBeEnabled();
  await page.getByTestId("selection-file").setInputFiles({ name: "s.json", mimeType: "application/json", buffer: Buffer.from("{}") });
  await page.getByTestId("selection-import").click();
  await expect(page.getByTestId("studio-selections")).toContainText("This file belongs to another client.");
});
