/**
 * Mission 46: an account belongs to a property of its brand, or nothing can be published from it. The page says so, offers the
 * brand's own properties when an account is added and when it is changed, and chooses nothing by itself. Synthetic.
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { CTX_EDITOR, CTX_VIEWER, account, installM37, m37Gets, posts, type Call, type Reply } from "./fixtures/m37-backend";

const NOTE = "Nothing can be published from this account until it belongs to a place.";
const place = (id: string, name: string, status = "active") => ({ property_id: id, tenant_id: "fx-client-a", brand_id: "fx-brand-a", brand_name: "Fixture Brand A", name, slug: id, status, version: 1 });
const PLACES = [place("fx-p1", "Main site"), place("fx-p2", "Second page", "draft"), place("fx-p3", "Old page", "archived")];
const CTX = { ...CTX_EDITOR, roles: ["publisher", "brand_editor"] };

async function open(page: Page, items = PLACES, ctx: unknown = CTX, reply?: (c: Call) => Reply | undefined) {
  const log = await installM37(page, {
    ...m37Gets(ctx),
    "clients/fx-client-a/properties": { items, total: items.length },
    accounts: { items: [{ ...account("fx-acc-yt", "youtube", "draft", "ENABLED_PLANNING"), property_id: "fx-p1" }, { ...account("fx-acc-wa", "whatsapp", "draft", "ENABLED_PLANNING", 4), property_id: null }], total: 2, limit: 25, offset: 0 },
  }, reply);
  await page.goto("/workspace?tab=accounts");
  await expect(page.getByTestId("acc-row")).toHaveCount(2);
  return log;
}
async function look(page: Page, name: string) {
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
    if (true) {
      const b = (await page.screenshot({ type: "jpeg", quality: 45, fullPage: true })).toString("base64");
      for (let i = 0; i < b.length; i += 3000) console.log(`PIC ${name}-${width} ${i / 3000} ${b.slice(i, i + 3000)}`);
    }
    if (process.env.BN_E2E_SHOTS) await page.screenshot({ path: `${process.env.BN_E2E_SHOTS}/${name}-${width}.png`, fullPage: true });
  }
  await usable(page, name);
}
const row = (page: Page, id: string) => page.locator(`[data-account="${id}"]`);

test("the row shows the property, or that nothing can be published and the way to the field", async ({ page }) => {
  const log = await open(page, PLACES, CTX, (c) => (c.method === "PATCH" ? { body: { ...account("fx-acc-wa", "whatsapp", "draft", "ENABLED_PLANNING", 5), property_id: "fx-p2" } } : undefined));
  await expect(row(page, "fx-acc-yt").getByTestId("acc-property")).toHaveText("Property: Main site");
  await expect(row(page, "fx-acc-yt").getByTestId("acc-no-property")).toHaveCount(0);
  await expect(row(page, "fx-acc-wa").getByTestId("acc-no-property")).toContainText(NOTE);
  await row(page, "fx-acc-wa").getByTestId("acc-choose-property").click();
  const field = page.getByTestId("acc-edit-prop");
  await expect(field).toBeFocused();
  await expect(field).toHaveValue(""); // nothing is chosen for the person
  await expect(field.locator("option")).toHaveText(["Not chosen", "Main site", "Second page (not active yet)"]); // the archived one is not offered
  await expect(page.getByTestId("acc-edit-prop-hint")).toHaveText(NOTE);
  await look(page, "account-edit");
  await field.selectOption("fx-p2");
  await expect(page.getByTestId("acc-edit-prop-hint")).toHaveText("");
  await page.getByTestId("acc-edit-save").click();
  await expect(page.getByTestId("acc-status-done")).toContainText("saved (version 5)");
  expect(log.calls.filter((c) => c.method === "PATCH").map((c) => [c.path, c.body])).toEqual([["accounts/fx-acc-wa", { expected_version: 4, property_id: "fx-p2" }]]);
});

test("a refusal because something still waits is told in plain words, and another change does not touch the property", async ({ page }) => {
  let refuse = true;
  const log = await open(page, PLACES, CTX, (c) => {
    if (c.method !== "PATCH") return undefined;
    return refuse ? { status: 409, body: { error_code: "PUBLICATION_WAITS", message: "a publication of this account still waits", correlation_id: "fx" } } : { body: account("fx-acc-yt", "youtube", "draft", "ENABLED_PLANNING", 2) };
  });
  await row(page, "fx-acc-yt").getByTestId("acc-edit").click();
  await expect(page.getByTestId("acc-edit-prop")).toHaveValue("fx-p1");
  await page.getByTestId("acc-edit-prop").selectOption("fx-p2");
  await page.getByTestId("acc-edit-save").click();
  await expect(page.getByTestId("acc-edit-error")).toContainText("Finish or cancel it under Publishing first.");
  refuse = false;
  await page.getByTestId("acc-edit-prop").selectOption("fx-p1");
  await page.getByTestId("acc-edit-name").fill("Renamed");
  await page.getByTestId("acc-edit-save").click();
  await expect(page.getByTestId("acc-editor")).toHaveCount(0);
  expect(log.calls.filter((c) => c.method === "PATCH").at(-1)!.body).toEqual({ expected_version: 1, display_name: "Renamed" });
});

test("a new account: the choice goes along, and without a choice the form says what follows", async ({ page }) => {
  const log = await open(page, PLACES, CTX, (c) => (c.method === "POST" && c.path === "accounts" ? { status: 201, body: account("fx-acc-new", "youtube", "draft", "ENABLED_PLANNING") } : undefined));
  const send = async (handle: string) => {
    await page.getByTestId("acc-platform").selectOption("youtube");
    await page.getByTestId("acc-handle").fill(handle);
    await page.getByTestId("acc-name").fill("New channel");
    await page.getByTestId("acc-submit").click();
  };
  await expect(page.getByTestId("acc-prop")).toHaveValue("");
  await expect(page.getByTestId("acc-prop-hint")).toHaveText(NOTE);
  await look(page, "account-add");
  await page.getByTestId("acc-prop").selectOption("fx-p1");
  await send("@one");
  await expect.poll(() => posts(log.calls, "accounts").length).toBe(1);
  await expect(page.getByTestId("acc-prop")).toHaveValue(""); // the next account is a new decision
  await send("@two");
  await expect.poll(() => posts(log.calls, "accounts").length).toBe(2);
  const [one, two] = posts(log.calls, "accounts").map((c) => c.body as Record<string, unknown>);
  expect(one).toMatchObject({ handle: "@one", property_id: "fx-p1" });
  expect(two).not.toHaveProperty("property_id");
});

test("a brand without a property leads to where one is added", async ({ page }) => {
  await open(page, []);
  await expect(page.getByTestId("acc-prop-hint")).toContainText("This brand has no property yet.");
  await look(page, "account-none");
  await page.getByTestId("acc-prop-add").click();
  await expect(page).toHaveURL(/tab=properties/);
  await expect(page.getByTestId("ws-tab-properties")).toHaveAttribute("aria-selected", "true");
});

test("a person who may only look reads the note and gets no button", async ({ page }) => {
  await open(page, PLACES, CTX_VIEWER);
  await expect(row(page, "fx-acc-wa").getByTestId("acc-no-property")).toContainText(NOTE);
  await expect(page.getByTestId("acc-choose-property")).toHaveCount(0);
});
