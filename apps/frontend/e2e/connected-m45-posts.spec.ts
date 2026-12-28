/**
 * Mission 45: posts of their own (overview of a week, question to the audience) and the language guides of a brand. Fixture backend:
 * what is really public, approved and allowed is proved by test_m45_own_posts and test_m45_language_guides.
 */
import { expect, test, type Page } from "@playwright/test";
import type { Broadcast, BroadcastsView, OwnPost, OwnPostsView } from "../src/contracts/generated";
import { usable } from "./fixtures/a11y";
import { CTX_APPROVER, CTX_EDITOR, client, err, installM37, m37Gets, posts, summary } from "./fixtures/m37-backend";
import { m41Gets, portalMe } from "./fixtures/m41-backend";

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
const live = (o: Partial<BroadcastsView> = {}): BroadcastsView => ({
  brand_id: "fx-brand-a", plans: [], can_change: true, can_check: true, why_not: null,
  recordings: [{ content_id: ONE, title: "Set the limit first", seconds: 240, blocked: null }, { content_id: TWO, title: "Look every week", seconds: 200, blocked: "A correction is open for it." }], ...o,
});
const plan = (o: Partial<Broadcast> = {}): Broadcast => ({
  plan_id: "00000000-0000-4000-8000-0000000000bb", revision: 1, sha256: H, state: "draft", holds: false, title: "Ask us about risk", purpose: "Questions of the month.", starts_at: "2027-01-15T12:30:00.000Z",
  place: "Studio, first floor", language: "en", moderator: "Ravi", rules: "Answer questions about the topic. Remove insults.", notice: "For education only.", replacement: { content_id: ONE, title: "Set the limit first" },
  segments: [{ title: "Welcome", minutes: 5, from_minute: 0, speaker: "Asha", card: "Say hello and what this is about.", source: null }, { title: "The habit", minutes: 10, from_minute: 5, speaker: "Asha", card: "The spread was 3 points.", source: "Report of the desk" }],
  minutes: 15, problems: [], last_step: "content", note: null, changed_by: "fx-editor", changed_at: T, can_decide: false, why_not_prepared: "You wrote a part of it. Another person says that it is prepared.",
  checks: [{ key: "sound", label: "A test recording with the microphones of the broadcast can be understood well", done: false, by: null, at: null, note: null }, { key: "network", label: "The connection was measured at the place, and there is a second way", done: true, by: "fx-editor", at: T, note: "Measured twice." }], ...o,
});
const NONE = { "content/posts/broadcasts": live() };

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
  const log = await installM37(page, m41Gets("editor", NONE), (c) => {
    if (c.path === "content/posts" && c.method === "GET") return { body: now };
    if (c.path === "content/posts/overview") return { body: (now = view({ posts: [post()] })) };
    if (c.path === `content/posts/${NV}/ask`) return { body: (now = view({ posts: [post({ approval: { approval_id: "fx-a", approver_id: null, asset_hash: H, content_version: 1, decision: "PENDING", for_publication: false, requested_by: "fx-editor", why_not: "OWN_WORK", why_not_publish: "OWN_WORK" } })] })) };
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
  await expect(page.getByTestId("native-approve")).toBeDisabled(); // the author: said before a click, not after a refusal
  await expect(page.getByTestId("native-approve")).toHaveAccessibleDescription(/another approver decides/);
  await expect(page.getByTestId("native-reject")).toBeDisabled();
  await expect(page.getByTestId("native-withdraw")).toBeEnabled();
  await sizes(page, "overview");
  expect(log.external).toEqual([]);
});

test("another person than the author approves the overview; who wrote a part of it cannot", async ({ page }) => {
  const asked = { approval_id: "fx-a", approver_id: null, asset_hash: H, content_version: 1, decision: "PENDING", for_publication: false, requested_by: "fx-editor", why_not: null, why_not_publish: null };
  let now = view({ posts: [post({ approval: asked })] });
  const log = await installM37(page, m41Gets("approver", { ...NONE, context: CTX_APPROVER }), (c) => {
    if (c.path === "content/posts" && c.method === "GET") return { body: now };
    if (c.path === "approvals/fx-a/decision") return { body: ((now = view({ posts: [post({ approval: { ...asked, approver_id: "fx-approver", decision: "GO", for_publication: true, why_not: "CLOSED", why_not_publish: "CLOSED" } })] })), { approval_id: "fx-a", decision: "GO" }) };
  });
  await page.goto("/content/posts");
  await expect(page.getByTestId("native-blocked")).toHaveCount(0);
  await page.getByTestId("native-approve").click();
  const dialog = page.getByTestId("native-approve-dialog");
  await expect(dialog).toContainText("does each show the right piece?");
  await dialog.getByRole("checkbox").check();
  await dialog.getByRole("button", { name: "Approve for publication" }).click();
  await expect(page.getByTestId("native-version")).toHaveAttribute("data-status", "Approved for publication");
  expect(posts(log.calls, "approvals/fx-a/decision")[0].body).toMatchObject({ decision: "approve", for_publication: true, confirmed_checks: ["delivery"] });
  now = view({ posts: [post({ approval: { ...asked, why_not: "OWN_WORK", why_not_publish: "OWN_WORK" }, revision: 2 })] }); // only an earlier revision was theirs: the server says it
  await page.reload();
  await expect(page.getByTestId("native-blocked")).toContainText("another approver decides");
  await expect(page.getByTestId("native-approve")).toBeDisabled();
  await expect(page.getByTestId("native-reject")).toBeDisabled();
  now = view({ posts: [post({ approval: { ...asked, why_not: "OTHER_PROPERTY", why_not_publish: "OTHER_PROPERTY" } })] }); // limited to one property: read, not decided
  await page.reload();
  await expect(page.getByTestId("native-blocked")).toContainText("You work for one property, and this is not only about that property: somebody who works for the whole brand decides about it.");
  await expect(page.getByTestId("native-approve")).toBeDisabled();
  await expect(page.getByTestId("native-reject")).toBeDisabled();
  await sizes(page, "not-your-property");
  now = view({ posts: [post({ approval: { ...asked, why_not_publish: "NO_ACCOUNT" } })] }); // may decide, but nobody is signed in with an account of their own
  await page.reload();
  await expect(page.getByTestId("native-blocked")).toContainText("signed in with an account of their own. You can still refuse it.");
  await expect(page.getByTestId("native-approve")).toBeDisabled();
  await expect(page.getByTestId("native-reject")).toBeEnabled();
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
  const log = await installM37(page, m41Gets("editor", NONE), (c) => {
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

test("an empty page says what the news of a day needs, with the way to it for who may write", async ({ page }) => {
  const none = view({ pieces: [], news: [] });
  await installM37(page, m41Gets("editor", { ...NONE, "content/posts": none }));
  await page.goto("/content/posts");
  const why = page.getByTestId("own-empty-news");
  await expect(why).toContainText("The news of a day needs news of that day");
  await expect(why.getByRole("link", { name: "Research" })).toHaveAttribute("href", "/research");
  await expect(why.getByRole("link", { name: "Approvals" })).toHaveAttribute("href", "/approvals");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await installM37(page, m41Gets("viewer", { ...NONE, "content/posts": { ...none, can_change: false, why_not: "Client viewer accounts are read-only." } }));
  await page.goto("/content/posts");
  await expect(page.getByTestId("own-empty-news")).toContainText("The news of a day needs news of that day");
  await expect(page.getByTestId("own-empty-news").getByRole("link")).toHaveCount(0);
});

test("somebody limited to one property joins only its pieces; a question, the news of a day and a mixed overview say whose they are", async ({ page }) => {
  const why = "This overview joins pieces that do not belong to your property (fixture).";
  const brand = "A question and the news of a day belong to the whole brand (fixture).";
  const mixed = post({ not_yours: why });
  const pieces = [piece(ONE, "Set the limit first", "2026-12-23"), piece(TWO, "Look every week", "2026-12-22", { blocked: "It does not belong to your property." })];
  await installM37(page, m41Gets("editor", { ...NONE, "portal/me": { ...portalMe("editor"), property_id: "fx-prop-a" }, "content/posts": view({ brand_only: brand, posts: [mixed], pieces }) }));
  await page.goto("/content/posts");
  await expect(page.getByTestId("own-brand-only")).toHaveText(brand);
  await expect(page.getByTestId("own-new-question")).toBeDisabled();
  await expect(page.getByTestId("own-new-digest")).toBeDisabled();
  await expect(page.getByTestId("own-not-yours")).toHaveText(why);
  for (const id of ["native-edit-open", "native-ask", "native-withdraw"]) await expect(page.getByTestId(id), id).toHaveCount(0);
  await page.getByTestId("own-new-overview").click();
  await expect(page.getByRole("checkbox", { name: /Set the limit first/ })).toBeEnabled();
  await expect(page.getByRole("checkbox", { name: /Look every week/ })).toBeDisabled();
  await expect(page.getByTestId("own-overview-form")).toContainText("It does not belong to your property.");
  await sizes(page, "overview-of-one-property");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await installM37(page, m41Gets("admin", { ...NONE, "platform/clients": { items: [{ ...summary(1), tenant_id: "fx-client-a" }], total: 1, limit: 100, offset: 0 }, "content/posts": view({ can_change: false, why_not: "Only the client's own team changes it (fixture).", posts: [post()] }) }));
  await page.goto("/content/posts?tenant=fx-client-a&brand=fx-brand-a");
  await expect(page.getByTestId("own-why-not")).toContainText("own team");
  for (const id of ["own-brand-only", "own-not-yours", "native-edit-open"]) await expect(page.getByTestId(id), id).toHaveCount(0);
});

test("who may only read sees no button and the reason", async ({ page }) => {
  await installM37(page, m41Gets("viewer", { "content/posts/broadcasts": live({ plans: [plan({ why_not_prepared: "Client viewer accounts are read-only." })], can_change: false, can_check: false, why_not: "Client viewer accounts are read-only." }), "content/posts": view({ can_change: false, why_not: "Client viewer accounts are read-only.", posts: [post()] }) }));
  await page.goto("/content/posts");
  await expect(page.getByTestId("own-why-not")).toContainText("read-only");
  await expect(page.getByTestId("own-new-overview")).toHaveCount(0);
  await expect(page.getByTestId("native-edit-open")).toHaveCount(0);
  await expect(page.getByTestId("broadcast")).toContainText("Ask us about risk");
  await expect(page.getByTestId("broadcasts").getByRole("button")).toHaveCount(0);
});

test("a live broadcast is prepared here and started by a person: order, checks, and a second person", async ({ page }) => {
  let now = live();
  const at = `content/posts/broadcasts/${plan().plan_id}`;
  const log = await installM37(page, m41Gets("editor", { "content/posts": view({ pieces: [] }) }), (c) => {
    if (c.path === "content/posts/broadcasts" && c.method === "GET") return { body: now };
    if (c.path === "content/posts/broadcasts") return { body: (now = live({ plans: [plan({ problems: ["Choose a recording that can be shown when the broadcast fails."], replacement: null })] })) };
    if (c.path === at) return { body: (now = live({ plans: [plan({ revision: 2 })] })) };
    if (c.path === `${at}/check`) return { body: (now = live({ plans: [plan({ revision: 3, can_decide: true, why_not_prepared: null, checks: plan().checks.map((x) => ({ ...x, done: true, by: "fx-editor", at: T, note: "Heard it." })) })] })) };
    if (c.path === `${at}/decision`)
      return posts(log.calls, c.path).length === 1 ? err(409, "NOT_PREPARED", "Something is missing: The planned time is over.") : { body: (now = live({ plans: [plan({ revision: 4, state: "prepared", holds: true, last_step: "prepared", note: "Read all cards.", why_not_prepared: null })] })) };
  });
  await page.goto("/content/posts");
  await expect(page.getByTestId("broadcast-empty")).toBeVisible();
  await expect(page.getByTestId("broadcasts")).toContainText("cannot start a broadcast");
  await page.getByTestId("broadcast-new").click();
  await page.getByTestId("broadcast-title").fill("Ask us about risk");
  await page.getByTestId("broadcast-purpose").fill("Questions of the month.");
  await page.getByTestId("broadcast-start").fill("2027-01-15T18:00");
  await page.getByTestId("broadcast-place").fill("Studio, first floor");
  await expect(page.getByTestId("broadcast-save")).toBeDisabled();
  await page.getByTestId("broadcast-add-part").click();
  for (const [i, title, card] of [[1, "The habit", "Write the limit down."], [2, "Welcome", "Say hello."]] as const) {
    const g = page.getByRole("group", { name: `Part ${i}` });
    await g.getByLabel(`Part ${i}`, { exact: true }).fill(title);
    await g.getByLabel("Speaker").fill("Asha");
    await g.getByLabel("Cue card").fill(card);
  }
  await page.getByRole("button", { name: "Move up: part 2" }).click();
  await page.getByTestId("broadcast-moderator").fill("Ravi");
  await page.getByTestId("broadcast-rules").fill("Answer questions. Remove insults.");
  await expect(page.getByTestId("broadcast-replacement").locator("option", { hasText: "Look every week" })).toBeDisabled();
  await sizes(page, "broadcast-form");
  await page.getByTestId("broadcast-save").click();
  await expect(page.getByTestId("broadcast-problems")).toContainText("Choose a recording");
  const sent = posts(log.calls, "content/posts/broadcasts")[0].body as { segments: { title: string }[]; replacement: string | null; starts_at: string };
  expect(sent.segments.map((x) => x.title)).toEqual(["Welcome", "The habit"]);
  expect([sent.replacement, sent.starts_at.endsWith("Z")]).toEqual([null, true]);
  await page.getByTestId("broadcast-edit").click();
  await page.getByTestId("broadcast-replacement").selectOption(ONE);
  await page.getByTestId("broadcast-save").click();
  await expect(page.getByTestId("broadcast-problems")).toHaveCount(0);
  await expect(page.getByTestId("broadcast-prepared")).toBeDisabled();
  await expect(page.getByTestId("broadcast-why-not")).toContainText("Another person");
  await expect(page.getByTestId("broadcast-back")).toHaveCount(0);
  await page.getByRole("button", { name: /^Done: A test recording/ }).click();
  await expect(page.getByTestId("broadcast-seen-save")).toBeDisabled();
  await page.getByTestId("broadcast-seen").fill("Heard it on the phone, clear.");
  await page.getByTestId("broadcast-seen-save").click();
  await expect(page.getByTestId("broadcast")).toContainText("all done");
  expect(posts(log.calls, `${at}/check`)[0].body).toEqual({ brand_id: "fx-brand-a", revision: 2, key: "sound", done: true, note: "Heard it on the phone, clear." });
  await page.getByText("Order of the talk and cue cards").click();
  await expect(page.getByTestId("broadcast-order")).toContainText("from 0:05, 10 min, Asha");
  await sizes(page, "broadcast");
  await page.getByTestId("broadcast-prepared").click();
  await page.getByTestId("broadcast-dialog-reason").fill("Read all cards.");
  await page.getByTestId("broadcast-dialog-submit").click();
  await expect(page.getByTestId("broadcast-dialog")).toContainText("The planned time is over"); // refused: nothing is shown as prepared
  await expect(page.getByTestId("broadcast")).toHaveAttribute("data-status", "In preparation");
  await page.getByTestId("broadcast-dialog-submit").click();
  await expect(page.getByTestId("broadcast")).toHaveAttribute("data-status", "Prepared");
  await expect(page.getByTestId("broadcast-action-done")).toContainText("A person starts the broadcast");
  expect(log.external).toEqual([]);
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
