/**
 * Mission 45: posts of their own (overview of a week, question to the audience) and the language guides of a brand. Fixture backend:
 * what is really public, approved and allowed is proved by test_m45_own_posts and test_m45_language_guides.
 */
import { expect, test, type Page } from "@playwright/test";
import type { OwnPost, OwnPostsView } from "../src/contracts/generated";
import { usable } from "./fixtures/a11y";
import { CTX_EDITOR, client, err, installM37, m37Gets, posts } from "./fixtures/m37-backend";
import { m41Gets } from "./fixtures/m41-backend";

const T = "2026-12-26T09:00:00.000Z";
const H = "a".repeat(64);
const [ONE, TWO, OLD] = ["1", "2", "3"].map((n) => `pr-00000000-0000-4000-8000-00000000000${n}`);
const NV = "nv-00000000-0000-4000-8000-0000000000aa";
const SHOTS = process.env.BN_E2E_SHOTS;

const post = (o: Partial<OwnPost> = {}): OwnPost => ({
  approval: null, body: { title: null, description: null, text: "*This week*\n\n• *Set the limit first*\nWrite it down.\nhttps://example.test/1", tags: [], poll_question: null, poll_options: [] },
  changed_after_approval: false, closing: null, day: null, news: [], content_id: NV, created_at: T, created_by: "fx-editor", fields: ["text"], files: {}, format: "roundup", intro: null, label: "WhatsApp weekly overview", language: "en", link: null,
  checks: [{ key: "delivery", label: "Delivery", state: "open", reasons: ["Open the 1 link(s) once: does each show the right piece?"] }],
  pages: [],
  entries: [{ content_id: ONE, title: "Set the limit first", line: "Write it down.", link: "https://example.test/1", kind: "week", by_person: false }],
  native_id: NV, note: "A person posts it by hand.", passport_sha256: H, platform: "whatsapp", poll_ends_on: null, poll_multiple: false, purpose: null, revision: 1, settings_from: "platform", week: "2026-12-21", withdrawn: false, ...o,
});
const piece = (content_id: string, title: string, day: string, o = {}) => ({ content_id, title, day, line: `${title}, in one sentence.`, link: `https://example.test/${title.length}`, platform: "youtube", language: "en", blocked: null, ...o });
const view = (o: Partial<OwnPostsView> = {}): OwnPostsView => ({
  brand_id: "fx-brand-a", can_change: true, why_not: null, languages: [{ key: "en", label: "English" }, { key: "hi", label: "Hindi" }], posts: [],
  pieces: [piece(ONE, "Set the limit first", "2026-12-23"), piece(TWO, "Look every week", "2026-12-22", { blocked: "A correction is open for it." }), piece(OLD, "The basics", "2026-11-03")],
  poll_places: [{ platform: "whatsapp", label: "WhatsApp Channels", available: true, reason: null, several: true, rules: { question: 150, answer: 80, least: 2, most: 12 } }, { platform: "youtube", label: "YouTube", available: true, reason: null, several: false, rules: { question: 150, answer: 65, least: 2, most: 4 } }, { platform: "x", label: "X", available: false, reason: "Not here.", several: false, rules: null }],
  pages: [{ url: "https://example.test/start", purpose: "First steps", languages: null }, { url: "https://example.test/hindi", purpose: "Hindi only", languages: ["hi"] }], most_pages: 3, news: [], today: "2026-12-27",
  ...o,
});

async function sizes(page: Page, name: string) {
  for (const [width, height] of [[1920, 1080], [1366, 768], [1024, 768], [768, 1024], [390, 844], [1440, 900]]) {
    await page.setViewportSize({ width, height });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${name} at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}-${width}.png`, fullPage: true });
  }
  await usable(page, name);
}

test("the overview of a week joins what is public; a piece with a correction cannot be chosen", async ({ page }) => {
  let now = view();
  const log = await installM37(page, m41Gets("editor", {}), (c) => {
    if (c.path === "content/posts" && c.method === "GET") return { body: now };
    if (c.path === "content/posts/overview") return { body: (now = view({ posts: [post()] })) };
    if (c.path === `content/posts/${NV}/ask`) return { body: (now = view({ posts: [post({ approval: { approval_id: "fx-a", approver_id: null, asset_hash: H, content_version: 1, decision: "PENDING", for_publication: false, requested_by: "fx-editor" } })] })) };
  });
  await page.goto("/content");
  await page.getByRole("link", { name: "Overviews and questions" }).first().click();
  await expect(page.getByTestId("own-empty")).toBeVisible();
  await page.getByTestId("own-new-overview").click();
  await expect(page.getByTestId("own-week")).toHaveValue("2026-12-21");
  await expect(page.getByRole("checkbox", { name: /Look every week/ })).toBeDisabled();
  await page.getByRole("checkbox", { name: /Set the limit first/ }).uncheck();
  await page.getByRole("checkbox", { name: /The basics/ }).check();
  await expect(page.getByTestId("own-overview-save")).toBeDisabled(); // an earlier piece alone is no overview of this week
  await page.getByRole("checkbox", { name: /Set the limit first/ }).check();
  await page.getByLabel("Line about The basics").fill("Start here.");
  await expect(page.getByTestId("own-page")).toHaveCount(1); // the page for Hindi texts is not offered for English pieces
  await page.getByRole("checkbox", { name: /First steps/ }).check();
  await sizes(page, "overview-form");
  await page.getByTestId("own-overview-save").click();
  await expect(page.getByTestId("own-links").getByRole("link")).toHaveAttribute("href", "https://example.test/1");
  expect(posts(log.calls, "content/posts/overview")[0].body).toEqual({
    brand_id: "fx-brand-a", week: "2026-12-21", intro: null, closing: null, pages: ["https://example.test/start"],
    picks: [{ content_id: ONE, line: "Set the limit first, in one sentence." }, { content_id: OLD, line: "Start here." }],
  });
  await page.getByTestId("native-ask").click();
  await expect(page.getByTestId("native-version")).toHaveAttribute("data-status", "Waits for approval");
  await page.getByTestId("native-approve").click();
  await expect(page.getByTestId("native-approve-dialog")).toContainText("does each show the right piece?");
  await page.keyboard.press("Escape");
  await sizes(page, "overview");
  expect(log.external).toEqual([]);
});

test("the news of a day is told word for word; a day without approved news makes nothing", async ({ page }) => {
  const news = (n: number, topic: string, o = {}) => ({ run_id: `00000000-0000-4000-8000-00000000000${n}`, signal_id: `s:${n}`, topic, claim: `${topic}, as it was approved.`, seen_by: ["town-page", "local-paper"], observed_at: T, expires_at: "2027-01-01T18:00:00.000Z", day: "2026-12-27", language: "en", why_not: null, personal: false, ...o });
  const all = [news(1, "A shared oven"), news(2, "The bread fair"), news(3, "The new mill", { why_not: "The update of 26 December 2026 told this already." })];
  let now = view({ news: all });
  const made = post({ format: "digest", label: "WhatsApp update of a day", week: null, entries: [], day: "2026-12-27", news: [all[0]], body: { title: null, description: null, text: "*News of 27 December 2026*\n\n• *A shared oven*\nA shared oven, as it was approved.\nSeen on 27 December 2026 at town-page, local-paper", tags: [], poll_question: null, poll_options: [] } });
  const log = await installM37(page, m41Gets("editor", {}), (c) => {
    if (c.path === "content/posts" && c.method === "GET") return { body: now };
    if (c.path === "content/posts/digest") return posts(log.calls, c.path).length === 1 ? err(409, "NEWS_NOT_APPROVED", "Only approved news of this day belongs into the update.") : { body: (now = view({ news: [{ ...all[0], why_not: "The update of 27 December 2026 told this already." }, all[1]], posts: [made] })) };
    if (c.path === `content/posts/digest/${NV}`) return { body: now };
  });
  await page.goto("/content/posts");
  await page.getByTestId("own-new-digest").click();
  await expect(page.getByRole("checkbox", { name: /The new mill/ })).toBeDisabled();
  await expect(page.getByTestId("own-digest-form")).toContainText("told this already");
  await page.getByTestId("own-day").selectOption("2026-12-26");
  await expect(page.getByTestId("own-no-news")).toContainText("nothing is made");
  await expect(page.getByTestId("own-digest-save")).toBeDisabled();
  await page.getByTestId("own-day").selectOption("2026-12-27");
  await page.getByRole("checkbox", { name: /The bread fair/ }).uncheck();
  await sizes(page, "digest-form");
  await page.getByTestId("own-digest-save").click();
  await expect(page.getByTestId("own-posts")).toContainText("Only approved news of this day"); // refused: what was chosen stays
  await expect(page.getByRole("checkbox", { name: /The bread fair/ })).not.toBeChecked();
  await page.getByTestId("own-digest-save").click();
  await expect(page.getByTestId("own-news")).toContainText("true until 1 Jan 2027, 18:00 UTC");
  expect(posts(log.calls, "content/posts/digest")[1].body).toEqual({ brand_id: "fx-brand-a", day: "2026-12-27", intro: null, closing: null, pages: [], picks: [{ run_id: all[0].run_id, signal_id: "s:1" }] });
  await sizes(page, "digest");
  await page.getByTestId("native-edit-open").click(); // what it tells itself may stay in the next revision
  await expect(page.getByRole("checkbox", { name: /A shared oven/ })).toBeChecked();
  await page.getByRole("checkbox", { name: /The bread fair/ }).check();
  await page.getByTestId("own-digest-save").click();
  await expect.poll(() => posts(log.calls, `content/posts/digest/${NV}`).length).toBe(1);
  expect(posts(log.calls, `content/posts/digest/${NV}`)[0].body).toMatchObject({ revision: 1, picks: [{ signal_id: "s:1" }, { signal_id: "s:2" }] });
});

test("a question that asks for something personal is refused in words, and nothing typed is lost", async ({ page }) => {
  let now = view({ pieces: [] });
  const q = post({ format: "poll", label: "WhatsApp poll", week: null, entries: [], purpose: "Topics of January.", poll_ends_on: "2027-01-05", fields: ["poll_question", "poll_options"], body: { title: null, description: null, text: null, tags: [], poll_question: "Which topic next?", poll_options: ["Size", "Spreads"] } });
  const log = await installM37(page, m41Gets("editor", {}), (c) => {
    if (c.path === "content/posts" && c.method === "GET") return { body: now };
    if (c.path === "content/posts/question")
      return posts(log.calls, c.path).length === 1 ? err(422, "DOES_NOT_FIT", "It asks for something personal (“your income”). Ask about topics, never about the person.") : { body: (now = view({ pieces: [], posts: [q] })) };
  });
  await page.goto("/content/posts");
  await page.getByTestId("own-new-overview").click();
  await expect(page.getByTestId("own-no-pieces")).toBeVisible();
  await page.getByTestId("own-new-question").click();
  await page.getByTestId("own-purpose").fill("Topics of January.");
  await page.getByTestId("own-question").fill("What is your income?");
  await expect(page.getByTestId("own-question-save")).toBeDisabled();
  await page.getByTestId("own-answers").fill("Size\nSpreads\n");
  await expect(page.getByTestId("own-question-places")).toContainText("Not made for X.");
  await page.getByTestId("own-where").selectOption("youtube"); // its own limits: four answers, and one choice
  await expect(page.getByRole("checkbox", { name: /several answers/ })).toHaveCount(0);
  await page.getByTestId("own-answers").fill("One\nTwo\nThree\nFour\nFive");
  await expect(page.getByTestId("own-question-save")).toBeDisabled();
  await expect(page.getByTestId("own-question-form")).toContainText("Give 2 to 4 answers.");
  await page.getByTestId("own-answers").fill("Size\nSpreads\n");
  await page.getByTestId("own-question-save").click();
  await expect(page.getByTestId("own-posts")).toContainText("never about the person");
  await page.getByTestId("own-question").fill("Which topic next?");
  await sizes(page, "question-form");
  await page.getByTestId("own-question-save").click();
  await expect(page.getByTestId("own-question-notes")).toContainText("the application cannot end it");
  expect(posts(log.calls, "content/posts/question")[1].body).toEqual({ brand_id: "fx-brand-a", platform: "youtube", question: "Which topic next?", answers: ["Size", "Spreads"], purpose: "Topics of January.", ends_on: null, multiple: false, language: "en" });
});

test("who may only read sees no button and the reason", async ({ page }) => {
  await installM37(page, m41Gets("viewer", { "content/posts": view({ can_change: false, why_not: "Client viewer accounts are read-only.", posts: [post()] }) }));
  await page.goto("/content/posts");
  await expect(page.getByTestId("own-why-not")).toContainText("read-only");
  await expect(page.getByTestId("own-new-overview")).toHaveCount(0);
  await expect(page.getByTestId("native-edit-open")).toHaveCount(0);
});

test("a language guide is kept with the version of the brand; one language and region has one guide", async ({ page }) => {
  const brand = { ...client().brands[0], settings: { language: "en", language_guides: [{ language: "hi", region: "India", address: "आप" }] } };
  const log = await installM37(page, { ...m37Gets(CTX_EDITOR), "clients/fx-client-a/brands/fx-brand-a": brand }, (c) => (c.method === "PATCH" ? { body: { ...brand, version: 3 } } : undefined));
  await page.goto("/workspace?tab=brand");
  await expect(page.getByTestId("language-guides-table-row")).toContainText("Hindi for India");
  await page.getByTestId("language-guide-add").click();
  await page.getByTestId("language-guide-dialog-language").selectOption("hi");
  await page.getByTestId("language-guide-dialog-region").fill("india");
  await page.getByTestId("language-guide-dialog-numbers").fill("1,00,000");
  await page.getByTestId("language-guide-dialog-submit").click();
  await expect(page.getByTestId("language-guide-dialog")).toContainText("a guide for this language and region already");
  await page.getByTestId("language-guide-dialog-region").fill("Nepal");
  await page.getByTestId("language-guide-dialog-submit").click();
  await expect(page.getByTestId("language-guide-dialog")).toBeHidden();
  expect(posts(log.calls, "clients/fx-client-a/brands/fx-brand-a", "PATCH")[0].body).toEqual({
    expected_version: 2, settings: { language_guides: [{ language: "hi", region: "India", address: "आप" }, { language: "hi", region: "Nepal", numbers: "1,00,000" }] },
  });
  await sizes(page, "language-guides");
});
