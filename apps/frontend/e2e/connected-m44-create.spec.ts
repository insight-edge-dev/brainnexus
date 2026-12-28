/** Mission 44: the piece that is picked is the piece that starts, and one path leads there from the brand. Fixtures are synthetic. */
import { expect, test, type Page } from "@playwright/test";
import { CTX_EDITOR, CTX_VIEWER, installM37, m37Gets, posts } from "./fixtures/m37-backend";
import { ESTIMATE, PROPOSAL, studioGets } from "./fixtures/studio";
import { PIECES } from "../src/lib/create-content";

const RUN = "0b0f7d4e-58a8-4a59-9c5e-2f6b2c1f9a10";
const install = (page: Page, ctx: Parameters<typeof m37Gets>[0] = CTX_EDITOR) =>
  installM37(page, { ...m37Gets(ctx), ...studioGets() }, (c) => {
    if (c.path === "studio/recommend") return { body: PROPOSAL };
    if (c.path === "studio/estimate") return { body: ESTIMATE };
    if (c.method === "POST" && c.path === "studio/selections") return { body: { selection_id: "5d1c9a10-58a8-4a59-9c5e-2f6b2c1f9a10" } };
    if (c.method === "POST" && c.path === "production/runs") return { body: { run_id: RUN } };
    return undefined;
  });
type Body = { pipeline: string; topic: string; design: { format: string; background?: string }; studio: { presenter?: boolean } };

test("every kind of piece starts as itself, with the presenter it needs", async ({ page }) => {
  const log = await install(page);
  await page.goto("/avatar-studio/plan");
  for (const p of PIECES.filter((x) => x.ask)) {
    await page.getByTestId("plan-format").selectOption(p.v);
    await page.getByTestId("plan-work").click();
    await expect(page.getByTestId("plan-piece")).toHaveText(p.t);
    await page.getByTestId("plan-topic").fill(`Topic for ${p.v}`);
    const n = posts(log.calls, "production/runs").length;
    await page.getByTestId("plan-start").click();
    await expect.poll(() => posts(log.calls, "production/runs").length).toBe(n + 1);
    await expect(page.getByTestId("plan-open-run")).toBeVisible();
    const b = posts(log.calls, "production/runs")[n].body as Body;
    expect([b.pipeline, b.design, b.studio.presenter]).toEqual([p.pipeline, { format: p.design }, p.presenter]);
  }
});

test("an article is words only: topic, language and purpose, no people, no picture and no day", async ({ page }) => {
  const log = await install(page);
  await page.goto("/workspace");
  await page.getByTestId("create-topic").fill("Forex for beginners");
  await page.getByTestId("create-format").selectOption("article");
  await page.getByTestId("create-continue").click();
  await expect(page.getByTestId("words-note")).toContainText("switched off");
  for (const gone of ["plan-presenter", "plan-background", "plan-work"]) await expect(page.getByTestId(gone)).toHaveCount(0);
  await expect(page.getByTestId("words-topic")).toHaveValue("Forex for beginners");
  await page.getByTestId("plan-language").selectOption("hi");
  await page.getByTestId("words-purpose").fill("For readers who know the basics");
  await page.getByTestId("words-start").click();
  await expect(page.getByTestId("words-open-item")).toHaveAttribute("href", `/content/pr-${RUN}`);
  await expect(page.getByTestId("words-open-item")).toHaveText("Read and approve it");
  await expect(page.getByTestId("real-look")).toBeEnabled();
  expect(posts(log.calls, "production/runs").map((c) => c.body)).toEqual([
    { brand_id: expect.any(String), pipeline: "article", topic: "Forex for beginners", language: "hi", text_only: true, other_purpose: "For readers who know the basics", ai_mode: "mock" }]);
  // back to a piece with pictures: the choice of people is asked again
  await page.getByTestId("plan-format").selectOption("carousel");
  await expect(page.getByTestId("words-piece")).toHaveCount(0);
  await expect(page.getByTestId("plan-work")).toBeEnabled();
  expect(log.external).toEqual([]);
});

test("Plan: the background style travels with the format; automatic is not sent", async ({ page }) => {
  const log = await install(page);
  await page.goto("/avatar-studio/plan");
  await expect(page.getByTestId("plan-background")).toHaveValue("auto");
  await page.getByTestId("plan-background").selectOption("studio");
  await page.getByTestId("plan-format").selectOption("hybrid_short");
  await expect(page.getByTestId("plan-presenter")).toHaveValue("yes");
  await expect(page.getByTestId("plan-presenter")).toBeDisabled();
  await page.getByTestId("plan-work").click();
  await page.getByTestId("plan-topic").fill("Position size for beginners");
  await page.getByTestId("plan-start").click();
  await expect.poll(() => posts(log.calls, "production/runs").map((c) => (c.body as Body).design)).toEqual([{ format: "hybrid_short", background: "studio" }]);
});

test("a change after the cost was shown does not start silently as something else", async ({ page }) => {
  const log = await install(page);
  await page.goto("/avatar-studio/plan");
  await page.getByTestId("plan-format").selectOption("carousel");
  await page.getByTestId("plan-work").click();
  await expect(page.getByTestId("plan-piece")).toHaveText("Carousel");
  await page.getByTestId("plan-format").selectOption("youtube_thumbnail");
  await expect(page.getByText("work it out again to use the change")).toBeVisible();
  await expect(page.getByTestId("plan-start")).toBeDisabled();
  expect(posts(log.calls, "production/runs")).toEqual([]);
});

test("from the brand to the piece: topic and format are carried, and the piece's own page is one press away", async ({ page }, info) => {
  const log = await install(page);
  await page.goto("/workspace");
  const card = page.getByTestId("create-content");
  await expect(page.getByTestId("create-continue")).toBeDisabled();
  await card.screenshot({ path: info.outputPath("create.png") });
  await page.getByTestId("create-topic").fill("Position size for beginners");
  await page.getByTestId("create-format").selectOption("youtube_thumbnail");
  await page.getByTestId("create-continue").click();
  await expect(page).toHaveURL(/\/avatar-studio\/plan\?make=youtube_thumbnail&topic=/);
  await expect(page.getByTestId("plan-format")).toHaveValue("youtube_thumbnail");
  await page.getByTestId("plan-work").click();
  await expect(page.getByTestId("plan-topic")).toHaveValue("Position size for beginners");
  await page.getByTestId("plan-start").click();
  await expect(page.getByTestId("plan-open-item")).toHaveAttribute("href", `/content/pr-${RUN}`);
  expect((posts(log.calls, "production/runs")[0].body as Body)).toMatchObject({ pipeline: "static", topic: "Position size for beginners", design: { format: "youtube_thumbnail" } });
  expect(log.external).toEqual([]);
});

test("a viewer is offered no way to start a piece", async ({ page }) => {
  await install(page, CTX_VIEWER);
  await page.goto("/workspace");
  await expect(page.getByTestId("ws-tab-overview")).toBeVisible();
  await expect(page.getByTestId("create-content")).toHaveCount(0);
});
