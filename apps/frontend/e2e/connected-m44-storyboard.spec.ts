/** Mission 44: the storyboard under a piece's video, and the background style of a new piece. Everything here is synthetic. */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { installM37, posts } from "./fixtures/m37-backend";
import { CID, detail, m41Gets, serveMedia } from "./fixtures/m41-backend";
import { STORYBOARD, videoDetail } from "./fixtures/storyboard";

/** A 22 second test pattern that says SYNTHETIC, answered in byte ranges like the backend does (a player seeks with them). */
const CLIP = readFileSync(join(__dirname, "fixtures", "synthetic-22s.webm"));
const BOARD = `content/items/${CID}/storyboard`;

async function open(page: Page, over: Record<string, unknown> = {}) {
  const log = await installM37(page, m41Gets("editor", { [`content/items/${CID}`]: videoDetail(), [BOARD]: STORYBOARD, ...over }));
  await page.route("**/api/sandbox/content/items/*/media/**", (r) => {
    const from = Number(/bytes=(\d+)-/.exec(r.request().headers().range ?? "")?.[1] ?? 0);
    return r.fulfill({ status: 206, contentType: "video/webm", body: CLIP.subarray(from), headers: { "accept-ranges": "bytes", "content-range": `bytes ${from}-${CLIP.length - 1}/${CLIP.length}` } });
  });
  await page.goto(`/content/${CID}`);
  return log;
}

test("the storyboard: the direction, every scene in words, and what does not fit with its reason", async ({ page }, info) => {
  const log = await open(page);
  const board = page.getByTestId("storyboard");
  await expect(board).toContainText("Presenter on screen 12 of 22 seconds");
  await expect(page.getByTestId("storyboard-fit")).toHaveText("Picture does not fit the topic in 1 of 4 scenes");
  await expect(page.getByTestId("storyboard-direction")).toContainText("How much should one trade be allowed to cost you?");
  await expect(page.getByTestId("storyboard-never")).toContainText("Warehouses and vans");
  const scenes = page.getByTestId("storyboard-scene");
  await expect(scenes).toHaveCount(4);
  await expect(scenes.nth(1)).toContainText("Drawn diagram: an account bar with one small part marked");
  await expect(scenes.nth(1)).toContainText("3 seconds on screen, half body, right");
  await expect(scenes.nth(1)).toContainText("Fades in from the scene before");
  await expect(scenes.nth(2)).toHaveAttribute("data-fits", "false");
  await expect(scenes.nth(2).getByTestId("storyboard-relevance")).toContainText("Picture does not fit the topic");
  await expect(scenes.nth(2)).toContainText("A warehouse has nothing to do with trading · The picture is not shown");
  await page.screenshot({ path: info.outputPath("storyboard-desktop.png"), fullPage: true });
  await board.screenshot({ path: info.outputPath("panel-desktop.png") });
  await page.setViewportSize({ width: 390, height: 844 });
  await board.screenshot({ path: info.outputPath("panel-phone.png") });
  const [badge, card] = [await page.getByTestId("storyboard-fit").boundingBox(), await board.boundingBox()];
  expect((badge?.x ?? 0) + (badge?.width ?? 0)).toBeLessThanOrEqual((card?.x ?? 0) + (card?.width ?? 0));
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  expect(log.external).toEqual([]);
});

test("choosing a scene moves the player to its start, and the row on screen is marked", async ({ page }) => {
  await open(page);
  const at = () => page.getByTestId("content-preview-video").evaluate((v: HTMLVideoElement) => v.currentTime);
  await page.getByTestId("storyboard-seek").nth(2).click();
  await expect.poll(at).toBeCloseTo(11.8, 1);
  await expect(page.getByTestId("storyboard-scene").nth(2)).toHaveAttribute("aria-current", "true");
  await expect(page.getByTestId("content-preview-video")).toBeInViewport();
  await page.getByTestId("storyboard-seek").nth(0).click();
  await expect.poll(at).toBe(0);
  await expect(page.getByTestId("storyboard-scene").nth(2)).not.toHaveAttribute("aria-current", "true");
});

test("an older video says one plain sentence; slides say nothing", async ({ page }) => {
  await open(page, { [BOARD]: { ...STORYBOARD, storyboard: null } });
  await expect(page.getByTestId("storyboard-none")).toHaveText("This piece was made before storyboards were kept.");
  await expect(page.getByTestId("storyboard")).toHaveCount(0);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  const log = await installM37(page, m41Gets("editor", { [`content/items/${CID}`]: detail(), [BOARD]: { ...STORYBOARD, storyboard: null } }));
  await serveMedia(page);
  await page.goto(`/content/${CID}`);
  await expect(page.getByTestId("content-preview")).toBeVisible();
  await expect.poll(() => log.calls.filter((c) => c.path === BOARD).length).toBeGreaterThan(0);
  await expect(page.getByTestId("storyboard-state")).toHaveCount(0);
  await expect(page.getByTestId("storyboard-none")).toHaveCount(0);
});

test("the design check speaks in sentences under Quality", async ({ page }, info) => {
  await open(page);
  await page.getByTestId("content-tab-quality").click();
  const f = page.getByTestId("content-quality-findings");
  await expect(f).toContainText("Must be solved");
  await expect(f).toContainText("Scene 3 shows a warehouse. The topic is trading.");
  await expect(f).not.toContainText("V-RELEVANT");
  await f.screenshot({ path: info.outputPath("findings.png") });
});

test("background style: automatic sends nothing, a choice travels with the new piece", async ({ page }) => {
  const log = await open(page);
  await page.goto("/production");
  await page.getByTestId("production-topic").fill("Position size for beginners");
  await expect(page.getByTestId("production-background")).toHaveValue("auto");
  await page.getByTestId("production-submit").click();
  await page.getByTestId("production-background").selectOption("category_place");
  await expect(page.getByTestId("production-submit")).toBeEnabled();
  await page.getByTestId("production-submit").click();
  await expect.poll(() => posts(log.calls, "production/runs").map((c) => (c.body as { design?: unknown }).design ?? null)).toEqual([null, { background: "category_place" }]);
});
