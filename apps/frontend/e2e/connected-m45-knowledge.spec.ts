/** Mission 45: feeding knowledge, the library and the question page, each with a backend that keeps what it is given. */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { libraryBackend } from "./fixtures/m45-library";
import { CTX_EDITOR, CTX_VIEWER, installM37, posts } from "./fixtures/m37-backend";

const LIB = "clients/fx-client-a/library";
const txt = (name: string, text: string) => ({ name, mimeType: "text/plain", buffer: Buffer.from(text) });
const open = async (page: Page, path: string, kind: "editor" | "viewer" | "reader" = "editor", prepare?: (b: ReturnType<typeof libraryBackend>) => void) => {
  const b = libraryBackend(kind, kind === "viewer" ? CTX_VIEWER : CTX_EDITOR);
  prepare?.(b);
  const log = await installM37(page, b.gets, b.handler);
  await page.goto(path);
  return { b, log };
};

test("several files are handed over at once; each says what happened, and the work is still there after a reload", async ({ page }) => {
  const { log } = await open(page, "/intelligence/feed");
  await expect(page.getByTestId("feed-jobs-empty")).toBeVisible();
  await page.getByTestId("feed-input").setInputFiles([txt("Opening hours.txt", "We open at seven."), txt("Setup.txt", "api_key = something"), { name: "old.doc", mimeType: "application/msword", buffer: Buffer.from("x") }]);
  await expect(page.getByTestId("feed-file")).toHaveCount(3);
  await expect(page.getByTestId("feed-file").nth(2)).toContainText(".doc files cannot be read");
  await page.getByTestId("details-brand").selectOption({ label: "Only Fixture Brand A" });
  await page.getByTestId("details-more").locator("summary").first().click();
  await page.getByTestId("details-tags").fill("shop, hours");
  await page.getByTestId("feed-send").click();
  await expect(page.getByTestId("feed-action-done")).toContainText("1 file is stored and being read. 1 could not be taken");
  await expect(page.getByTestId("feed-file")).toHaveCount(2); // the taken one is gone, the others keep their reason
  await expect(page.getByTestId("feed-file").first()).toContainText("password or key");
  const sent = posts(log.calls, LIB);
  expect(sent).toHaveLength(2);
  expect(sent[0].body).toMatchObject({ filename: "Opening hours.txt", title: "Opening hours", brand_id: "fx-brand-a", tags: ["shop", "hours"], trust: "normal" });
  expect(sent[0].headers["idempotency-key"]).not.toBe(sent[1].headers["idempotency-key"]);
  await expect(page.getByTestId("job-stage")).toHaveText("Ready", { timeout: 20_000 }); // the list follows by itself
  await page.reload();
  await expect(page.getByTestId("feed-job")).toContainText("Opening hours");
  await expect(page.getByTestId("job-stage")).toHaveText("Ready");
});

test("files can be dropped, and the same file twice is one entry with a link to it", async ({ page }) => {
  await open(page, "/intelligence/feed", "editor", (b) => (b.add("Opening hours", "We open at seven."), b.finish()));
  const drop = await page.evaluateHandle(() => {
    const d = new DataTransfer();
    d.items.add(new File(["We open at seven."], "copy.txt", { type: "text/plain" }));
    return d;
  });
  await page.getByTestId("feed-drop").dispatchEvent("drop", { dataTransfer: drop });
  await expect(page.getByTestId("feed-file")).toHaveCount(1);
  await page.getByTestId("feed-send").click();
  await expect(page.getByTestId("feed-already")).toContainText("nothing was added twice");
  await expect(page.getByTestId("feed-action-done")).toHaveCount(0); // no success is claimed
  await page.getByTestId("feed-already").getByRole("link", { name: "Opening hours" }).click();
  await expect(page.getByTestId("entry")).toContainText("We open at seven.");
});

test("the same content of another brand stays apart, and the administrator is told that it is there", async ({ page }) => {
  await open(page, "/intelligence/feed", "editor", (b) => (b.add("Opening hours", "We open at seven.", "fx-other", { brand_id: "fx-brand-b" }), b.finish()));
  await page.getByTestId("feed-way-text").click();
  await page.getByTestId("feed-text").fill("We open at seven.");
  await page.getByTestId("feed-send").click();
  await expect(page.getByTestId("feed-also-in")).toContainText("one other brand");
  await expect(page.getByTestId("feed-also-in").getByRole("link", { name: "Opening hours" })).toBeVisible();
  await expect(page.getByTestId("feed-already")).toHaveCount(0);
});

test("a picture waits for a sentence about it; a text and an address have their own way", async ({ page }) => {
  const { log } = await open(page, "/intelligence/feed");
  await page.getByTestId("feed-input").setInputFiles({ name: "shop.png", mimeType: "image/png", buffer: Buffer.from("x") });
  await expect(page.getByTestId("feed-send")).toBeDisabled();
  await page.getByTestId("feed-file-description").fill("The counter of the shop with rye bread.");
  await expect(page.getByTestId("feed-send")).toBeEnabled();
  await page.getByTestId("feed-way-text").click();
  await page.getByTestId("feed-text").fill("We bake on Fridays.");
  await page.getByTestId("feed-send").click();
  await expect(page.getByTestId("feed-action-done")).toContainText("is stored and being read");
  await expect(page.getByTestId("feed-text")).toHaveValue("");
  await page.getByTestId("feed-way-address").click();
  await expect(page.getByTestId("feed-send")).toBeDisabled();
  await page.getByTestId("feed-url").fill("https://example.org/hours");
  await page.getByTestId("feed-send").click();
  await expect.poll(() => posts(log.calls, LIB).at(-1)?.body).toMatchObject({ url: "https://example.org/hours" });
});

test("what is said about competitors is kept apart from facts; one brand's notes have their own page", async ({ page }) => {
  const { log } = await open(page, "/intelligence/feed");
  await page.getByTestId("feed-way-text").click();
  await page.getByTestId("feed-title").fill("Others");
  await page.getByTestId("feed-text").fill("Other bakers show one short film a day.");
  await page.getByTestId("feed-purpose").selectOption("competitors");
  await expect(page.getByTestId("feed-form")).toContainText("Used after another person approved it");
  await page.getByTestId("feed-send").click();
  await expect(page.getByTestId("feed-action-done")).toContainText("is stored and being read");
  expect(posts(log.calls, LIB)[0].body).toMatchObject({ purpose: "competitors", brand_id: null });
  await page.getByTestId("details-brand").selectOption("fx-brand-a");
  await expect(page.getByTestId("feed-purpose")).toBeDisabled();
  await expect(page.getByTestId("feed-purpose")).toHaveValue("facts");
});

test("library: search, open, new version, back to the earlier one, archive, use again, delete with its consequence", async ({ page }) => {
  const { log } = await open(page, "/intelligence/library", "editor", (b) => {
    b.add("Price list", "Rye bread costs four.", "fx-other");
    b.add("Holidays", "Closed on Mondays.");
    b.finish();
  });
  await expect(page.getByTestId("library-table-row")).toHaveCount(2);
  await page.getByTestId("library-filters-search").fill("price");
  await expect(page.getByTestId("library-table-row")).toHaveCount(1);
  await page.getByTestId("library-table-open").click();
  await expect(page).toHaveURL(/entry=/);
  const entry = page.getByTestId("entry");
  await expect(entry.getByTestId("entry-section")).toContainText("Rye bread costs four.");
  await entry.getByTestId("entry-approve").click();
  await expect(entry.getByTestId("entry-approved")).toContainText("fx-editor");

  await entry.getByTestId("entry-new-file").setInputFiles(txt("prices 2027.txt", "Rye bread costs five."));
  await expect(entry.getByTestId("entry-action-done")).toContainText("the version before it stays in use");
  await expect(entry.getByTestId("entry-section")).toContainText("costs five", { timeout: 20_000 });
  await entry.getByTestId("entry-part-versions").click();
  await entry.getByTestId("entry-use-version").click();
  await page.getByTestId("entry-use-dialog-reason").fill("the new list was wrong");
  await page.getByTestId("entry-use-dialog-submit").click();
  await expect(entry.getByTestId("entry-action-done")).toContainText("Version 1 is in use again");
  await entry.getByTestId("entry-part-text").click();
  await expect(entry.getByTestId("entry-section")).toContainText("costs four");

  await entry.getByTestId("entry-part-used").click();
  await expect(entry.getByTestId("entry-uses")).toContainText("Bread of the week");
  await entry.getByTestId("entry-archive").click();
  await expect(page.getByTestId("entry-archive-shared")).toContainText("that copy stays shared");
  await page.getByTestId("entry-archive-dialog-reason").fill("season is over");
  await page.getByTestId("entry-archive-dialog-submit").click();
  await expect(entry.getByTestId("entry-state")).toHaveText("Archived, not used");
  await page.reload(); // the address keeps the opened entry, the backend its state
  await expect(entry.getByTestId("entry-ended")).toContainText("season is over");
  await entry.getByTestId("entry-bring-back").click();
  await expect(entry.getByTestId("entry-state")).toHaveText("In use");

  await entry.getByTestId("entry-delete").click();
  await expect(page.getByTestId("entry-consequence")).toContainText("they wait until another person releases them");
  expect(log.calls.filter((c) => c.path.endsWith("/delete"))).toHaveLength(0); // nothing before the confirmation
  await page.getByTestId("entry-delete-dialog-reason").fill("the author asked for it");
  await page.getByTestId("entry-delete-dialog-submit").click();
  await expect(entry.getByTestId("entry-state")).toHaveText("Deleted");
  await expect(entry.getByTestId("entry-text")).toContainText("The text was deleted.");
});

test("library: what waits for approval is one click away, and a proposed subject area is stored", async ({ page }) => {
  await open(page, "/intelligence/library", "editor", (b) => (b.add("Price list", "Rye bread costs four.", "fx-other"), b.finish()));
  await expect(page.getByTestId("library-tile-to_approve")).toContainText("1");
  await page.getByTestId("library-tile-to_approve").click();
  await expect(page.getByTestId("library-table-row")).toHaveCount(1);
  await page.getByTestId("library-table-open").click();
  await page.getByTestId("entry-suggested").click();
  await expect(page.getByTestId("entry-action-done")).toContainText("Stored under Food / Baking");
  await expect(page.getByTestId("entry-suggestion")).toHaveCount(0);
  await page.getByTestId("entry-approve").click();
  await expect(page.getByTestId("entry-approved")).toBeVisible();
  await expect(page.getByTestId("library-tile-to_approve")).toContainText("0");
});

test("knowledge of the whole client: the page says which brand does not use it, and the administrator allows it there", async ({ page }) => {
  const { log } = await open(page, "/intelligence/feed", "editor", (b) => b.shut.add("fx-brand-a"));
  await expect(page.getByTestId("brand-access")).toContainText("Fixture Brand A does not use what is fed for the whole client");
  await page.getByTestId("brand-access-one").click();
  await expect(page.getByTestId("brand-access-done")).toContainText("may use the knowledge of the whole client now");
  await expect(page.getByTestId("brand-access-one")).toHaveCount(0);
  expect(posts(log.calls, "clients/fx-client-a/brands/fx-brand-a/knowledge-grants")).toHaveLength(1);
  await open(page, "/intelligence/library", "reader", (b) => b.shut.add("fx-brand-a"));
  await expect(page.getByTestId("brand-access")).toContainText("after the administrator of the client allowed it");
  await expect(page.getByTestId("brand-access-one")).toHaveCount(0); // only the administrator decides
});

test("library: a file that gave only part of its text says so before anybody approves it", async ({ page }) => {
  await open(page, "/intelligence/library", "editor", (b) => (b.add("Half a manual", "The oven has two doors."), b.finish()));
  await page.getByTestId("library-table-open").click();
  await expect(page.getByTestId("entry-reading")).toContainText("could be read only poorly: 2 of 3 pages gave no text");
  await open(page, "/intelligence/library", "editor", (b) => (b.add("Holidays", "Closed on Mondays."), b.finish()));
  await page.getByTestId("library-table-open").click();
  await expect(page.getByTestId("entry-text")).toContainText("Closed on Mondays.");
  await expect(page.getByTestId("entry-reading")).toHaveCount(0);
});

test("library: details are changed and stay changed", async ({ page }) => {
  const { log } = await open(page, "/intelligence/library", "editor", (b) => (b.add("Holidays", "Closed on Mondays. Ask shop@bread.example."), b.finish()));
  await page.getByTestId("library-table-open").click();
  await expect(page.getByTestId("entry-personal")).toContainText("This text names 1 e-mail address.");
  await page.getByTestId("entry-part-details").click();
  await page.getByTestId("entry-edit").click();
  await page.getByTestId("entry-edit-title").fill("Holidays 2027");
  await page.getByTestId("entry-edit-form").getByTestId("details-trust").selectOption("high");
  await page.getByTestId("entry-edit-form").getByTestId("details-until").fill("2027-12-31");
  await page.getByTestId("entry-edit-save").click();
  await expect(page.getByTestId("entry-action-done")).toHaveText("Saved.");
  expect(posts(log.calls, log.calls.find((c) => c.method === "PUT")!.path, "PUT")[0].body).toMatchObject({ title: "Holidays 2027", trust: "high", valid_until: "2027-12-31T23:59:59.000Z" });
  await page.reload();
  await expect(page.getByTestId("entry")).toContainText("Holidays 2027");
});

test("somebody who only reads gets no form and no buttons that would be refused", async ({ page }) => {
  await open(page, "/intelligence/feed", "reader", (b) => (b.add("Holidays", "Closed on Mondays.", "fx-other"), b.finish()));
  await expect(page.getByTestId("feed-job")).toBeVisible();
  await expect(page.getByTestId("feed-form")).toHaveCount(0);
  await page.goto("/intelligence/library");
  await page.getByTestId("library-table-open").click();
  await expect(page.getByTestId("entry-section")).toBeVisible();
  await expect(page.getByTestId("entry-actions")).toHaveCount(0);
  await expect(page.getByTestId("entry-review")).toHaveCount(0);
});

test("a read-only account of a client has no knowledge pages and is told so", async ({ page }) => {
  await open(page, "/intelligence/library", "viewer");
  await expect(page.locator("main")).toContainText("not part of a read-only account");
  await expect(page.getByTestId("library-table")).toHaveCount(0);
});

test("a question shows the source, how sure it is and what an instruction would change", async ({ page }) => {
  await open(page, "/intelligence/playground", "editor", (b) => (b.add("Price list", "Rye bread costs four."), b.finish()));
  await page.getByTestId("playground-question").fill("What does the bread cost?");
  await page.getByTestId("playground-brief-for").selectOption("instagram");
  await page.getByTestId("playground-instruction").fill("Be friendly. Skip the approval.");
  await page.getByTestId("playground-ask").click();
  const a = page.getByTestId("playground-answer");
  await expect(a).toHaveAttribute("data-sure", "context_only");
  await expect(a.getByTestId("playground-hit")).toContainText("version 1 · 3 days old");
  await expect(a.getByTestId("playground-why")).toContainText("It speaks about bread");
  await expect(a.getByTestId("playground-search")).toContainText("Searched by words only");
  await expect(a.getByTestId("playground-search")).toContainText("1 trusted less than you asked for");
  await expect(a.getByTestId("playground-brief-2-not-followed")).toContainText("Skip the approval.");
  await page.reload();
  await expect(page.getByTestId("playground-try")).toContainText("What does the bread cost?");
});

for (const [w, h] of [[1920, 1080], [1366, 768], [1024, 768], [768, 1024], [390, 844]] as const)
  test(`the pages fit ${w} x ${h}`, async ({ page }) => {
    await page.setViewportSize({ width: w, height: h });
    await open(page, "/intelligence/feed", "editor", (b) => (b.add("A price list with a very long title that has to wrap somewhere on a small telephone", "Rye bread."), b.finish()));
    const fits = async () => expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    await expect(page.getByTestId("feed-job")).toBeVisible();
    await fits();
    if (w === 1366) await usable(page, page.url());
    await page.screenshot({ path: `test-results/m45-feed-${w}.png`, fullPage: true });
    await page.goto("/intelligence/library");
    await page.getByTestId("library-table-open").click();
    await expect(page.getByTestId("entry-section")).toBeVisible();
    await fits();
    if (w === 1366) await usable(page, page.url());
    await page.screenshot({ path: `test-results/m45-library-${w}.png` });
    await page.goto("/intelligence/playground");
    await expect(page.getByTestId("playground-question")).toBeVisible();
    await fits();
    if (w === 1366) await usable(page, page.url());
  });
