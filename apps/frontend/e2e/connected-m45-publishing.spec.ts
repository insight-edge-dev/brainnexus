/**
 * Mission 45: a YouTube video planned from an approved piece, its release by hand, several WhatsApp pictures in one order, and
 * the words for where a publication stands. Fixture backend: these tests show what the pages say and send; the rules are tested
 * in the backend. Every page is also checked at a phone's width.
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { baseFixtures } from "./fixtures/connected-backend";
import { CTX_APPROVER, CTX_EDITOR, installM37, m37Gets, posts, type Call } from "./fixtures/m37-backend";
import { job, m39Gets } from "./fixtures/m39-backend";
import { CID, SLIDE1, SLIDE2, detail, m41Gets, serveMedia } from "./fixtures/m41-backend";

const ID = "11111111-2222-4333-8444-555555555555";
const REL = "66666666-7777-4888-8999-000000000000";
const T = "2026-12-26T09:00:00.000Z";
const SHOTS = process.env.BN_E2E_SHOTS; // a folder: keep pictures of the pages for a look by a person
const WAITING = { key: "WAITING_FOR_RELEASE", label: "Waiting for release", text: "The piece is approved. People still have to release it. Nothing is published." };
const PLANNED = { key: "PLANNED", label: "Planned", text: "A time is planned. Nothing is published, and a release by hand is needed first." };
const TEST_ONLY = { key: "TEST_ONLY", label: "Test run, not published", text: "This job goes to a stand-in. Nothing reaches a platform." };

const file = (role: string, over: Record<string, unknown> = {}) => ({ role, name: `${role}.mp4`, sha256: SLIDE1, bytes: 12_400_000, mime: "video/mp4", width: 1080, height: 1920, seconds: 42, in_library: true, ...over });
const SHEET = {
  asset_sha256: "a".repeat(64), content_sha256: "b".repeat(64), channel_id: "UCfixture000000000000001", channel_name: "Fixture channel", title: "Three budgeting rules (fixture)",
  description: "Fixture description.\n\nMade with AI.", format: "short_video", files: [file("video"), file("cover", { name: "cover.png", mime: "image/png", seconds: null, sha256: SLIDE2 })],
  settings: [{ label: "Visibility", value: "Private" }, { label: "Made for kids", value: "No" }, { label: "Altered or synthetic content", value: "Yes" }, { label: "Paid promotion", value: "No" }],
};
const PREVIEW = { ...SHEET, account_id: "fx-acc-yt", approval_id: "fx-approval-c1", planned_at: null, warnings: ["The cover comes from another piece."] };
const CHOICES = { language: "en", captions: [], covers: [{ sha256: SLIDE2, title: "Fixture cover", width: 1280, height: 720, of_this_piece: false }] };
const CHANNEL = { account_id: "fx-acc-yt", brand_id: "fx-brand-a", display_name: "Fixture channel", handle: "@fixture", platform: "youtube", property_id: null, status: "draft", version: 1 };

const approved = (approver_kind: string, over: Record<string, unknown> = {}) => {
  const d = detail(over);
  return { ...d, approval: { ...(d.approval as Record<string, unknown>), approver_kind, decision: "GO", approver_id: "fx-approver" } };
};
const accounts = (...items: unknown[]) => ({ items, total: items.length, limit: 50, offset: 0 });

/** No sideways scrolling at any of the widths we look at, and a picture of each when a folder is given. */
async function allWidths(page: Page, name: string, testId: string) {
  for (const width of [1920, 1440, 1366, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await page.getByTestId(testId).scrollIntoViewIfNeeded();
    const box = await page.getByTestId(testId).evaluate((e) => ({ own: e.scrollWidth - e.clientWidth, page: document.documentElement.scrollWidth - window.innerWidth }));
    expect(box.own, `${name}: wider than its own box`).toBeLessThanOrEqual(1);
    expect(box.page, `${name}: the page scrolls sideways`).toBeLessThanOrEqual(1);
    if (SHOTS) await page.getByTestId(testId).screenshot({ path: `${SHOTS}/${name}-${width}.png` });
  }
  await usable(page, name);
}

async function openPiece(page: Page, item: unknown, handler?: (c: Call) => { body: unknown; status?: number } | undefined) {
  const log = await installM37(page, m41Gets("editor", { [`content/items/${CID}`]: item, accounts: accounts(CHANNEL), "youtube/pieces/fx-approval-c1/choices": CHOICES }), handler);
  await serveMedia(page);
  await page.goto(`/content/${CID}`);
  return log;
}
const answer = async (page: Page) => {
  for (const x of ["kids-no", "synthetic-yes", "paid-no"]) await page.getByTestId(`content-yt-${x}`).check();
};

test("YouTube: three answers, a preview of exactly what would be sent, then the plan with its fingerprint", async ({ page }) => {
  const log = await openPiece(page, approved("HUMAN_PUBLICATION"), (c) =>
    c.path === "youtube/jobs/preview" ? { body: PREVIEW } : c.path === "youtube/jobs/from-approval" ? { body: job(ID, "PENDING", { content: SHEET, progress: PLANNED }) } : undefined,
  );
  const go = page.getByTestId("content-yt-preview-go");
  await expect(go).toBeDisabled(); // nothing is assumed: every question needs an answer
  await answer(page);
  await page.getByTestId("content-yt-cover").check();
  await go.click();
  await expect(page.getByTestId("yt-sheet-title")).toHaveText(SHEET.title);
  await expect(page.getByTestId("yt-sheet-description")).toHaveText(SHEET.description);
  await expect(page.getByTestId("content-yt-preview")).toContainText("The cover comes from another piece.");
  await expect(page.getByTestId("yt-sheet")).toContainText("Private");
  await allWidths(page, "plan-youtube", "content-yt-plan");

  await page.getByTestId("content-yt-paid-yes").check(); // a changed answer: the old preview is gone, and so is the button
  await expect(page.getByTestId("content-yt-plan-go")).toHaveCount(0);
  await page.getByTestId("content-yt-paid-no").check();
  await go.click();
  await page.getByTestId("content-yt-plan-go").click();
  await expect(page.getByText("Planned exactly as shown. Nothing was uploaded.")).toBeVisible();
  const decided = {
    approval_id: "fx-approval-c1", account_id: "fx-acc-yt", self_declared_made_for_kids: false, contains_synthetic_media: true, paid_promotion: false, thumbnail_sha256: SLIDE2, captions_sha256: null, not_before: null,
  };
  expect(posts(log.calls, "youtube/jobs/preview").map((c) => c.body)).toEqual([decided, decided]);
  expect(posts(log.calls, "youtube/jobs/from-approval").map((c) => c.body)).toEqual([{ ...decided, content_sha256: PREVIEW.content_sha256 }]);
});

test("YouTube: a refusal is said in words and nothing is planned", async ({ page }) => {
  const log = await openPiece(page, approved("HUMAN_PUBLICATION"), (c) =>
    c.path === "youtube/jobs/preview" ? { status: 409, body: { error_code: "NOT_ONE_FILE", message: "This piece has several files. One YouTube video is one file.", retryable: false } } : undefined,
  );
  await answer(page);
  await page.getByTestId("content-yt-preview-go").click();
  await expect(page.getByTestId("content-yt-plan").getByText(/One YouTube video is one file/).first()).toBeVisible();
  await expect(page.getByTestId("content-yt-plan-go")).toHaveCount(0);
  expect(posts(log.calls, "youtube/jobs/from-approval")).toHaveLength(0);
});

test("YouTube: a piece approved for the rehearsal only cannot be planned", async ({ page }) => {
  await openPiece(page, approved("SANDBOX_SYNTHETIC"));
  await expect(page.getByTestId("content-yt-rehearsal")).toContainText("approved for the rehearsal only");
  await expect(page.getByTestId("content-yt-plan")).toHaveCount(0);
});

// ---- release by hand ------------------------------------------------------------------------------------------------
const YT_JOB = job(ID, "HELD", { format: "short_video", last_code: "WAITS_FOR_RELEASE", attempts: 0, progress: WAITING, content: { title: SHEET.title, privacy_status: "private", media_sha256: SLIDE1 } });
const YT_PACK = { ...SHEET, job_id: ID, approval_id: "fx-ap", channel_url: null, may_post: false, test_material: true, notes: ["DO NOT UPLOAD. This package is for checking only."], steps: ["Compare the video.", "Do not upload."] };
const STATUS = { open: false, reasons: [{ code: "NOT_DEPLOYED", message: "This is a development or test installation." }], release: null, roles: { review: "release_reviewer", go: "release_human", place: "publisher" } };
const placed = {
  release_id: REL, job_id: ID, brand_id: "fx-brand-a", account_id: "fx-acc-yt", approval_id: "fx-ap", asset_sha256: SHEET.asset_sha256, content_sha256: SHEET.content_sha256, channel_url: "https://www.youtube.com/channel/UCfixture000000000000001",
  environment: "staging", state: "PLACED", outcome: null, requested_by: "fx-a", reviewed_by: "fx-b", go_by: "fx-c", placed_by: "fx-editor", placement_url: null, expires_at: T, created_at: T, updated_at: T, decisions: [],
};

async function openJob(page: Page, j: Record<string, unknown>, over: Record<string, unknown>, handler?: (c: Call) => { body: unknown; status?: number } | undefined, ctx: Parameters<typeof m39Gets>[0] = CTX_EDITOR) {
  const log = await installM37(page, { ...m39Gets(ctx), "publishing/jobs": { items: [j] }, [`publishing/jobs/${ID}`]: j, [`publishing/jobs/${ID}/history`]: { items: [] }, ...over }, handler);
  await page.goto("/workspace?tab=publishing");
  await page.locator(`[data-testid=pub-row][data-job="${ID}"]`).getByTestId("pub-open").click();
  return log;
}

test("YouTube release, closed: the package can be checked, and there is no way to a real upload", async ({ page }) => {
  await openJob(page, YT_JOB, { [`youtube/jobs/${ID}/package`]: YT_PACK, [`youtube/jobs/${ID}/release`]: STATUS });
  await expect(page.getByTestId("publication-progress").first()).toHaveText("Waiting for release");
  await expect(page.getByTestId("yt-package")).toContainText("DO NOT UPLOAD.");
  await expect(page.getByTestId("yt-package-download")).toHaveAttribute("href", `/api/sandbox/youtube/jobs/${ID}/package/download`);
  await expect(page.getByTestId("wa-release-closed")).toContainText("Real uploads are closed here.");
  await expect(page.getByTestId("wa-release-next")).toHaveCount(0);
  await allWidths(page, "youtube-package", "yt-package");
});

test("YouTube release, open: the link counts only with the statement that the video is private", async ({ page }) => {
  const log = await openJob(page, YT_JOB, { [`youtube/jobs/${ID}/package`]: { ...YT_PACK, may_post: true, notes: [] }, [`youtube/jobs/${ID}/release`]: { ...STATUS, open: true, reasons: [], release: placed } }, (c) =>
    c.path === `youtube/releases/${REL}/receipt` ? { body: { ...placed, state: "CLOSED", outcome: "PUBLISHED" } } : undefined,
  );
  await page.getByTestId("wa-release-link").fill("https://youtu.be/fxvideo0001");
  await page.getByTestId("wa-release-at").fill("2026-12-26T10:00");
  await page.getByTestId("wa-release-reason").fill("seen in Studio");
  await expect(page.getByTestId("wa-release-next")).toBeDisabled();
  await page.getByTestId("wa-release-private").check();
  await allWidths(page, "youtube-release", "wa-release");
  await page.getByTestId("wa-release-next").click();
  await expect.poll(() => posts(log.calls, `youtube/releases/${REL}/receipt`).length).toBe(1);
  expect(posts(log.calls, `youtube/releases/${REL}/receipt`)[0].body).toMatchObject({ placement_url: "https://youtu.be/fxvideo0001", visibility: "private", asset_sha256: placed.asset_sha256, note: "seen in Studio" });
});

// ---- a private upload that a person made public -----------------------------------------------------------------------
const UPLOADED = job(ID, "PUBLISHED", {
  format: "short_video", attempts: 1, synthetic: false, platform_ref: "fxvideo0001", receipt: { synthetic: false, privacy_status: "private", video_id: "fxvideo0001" }, content: { title: SHEET.title, privacy_status: "private", media_sha256: SLIDE1 },
  progress: { key: "UPLOADED_PRIVATE", label: "Uploaded by hand, private", text: "A person uploaded it as a private video. The public cannot see it." },
});
const publicEntry = (author_id: string, status: string, over: Record<string, unknown> = {}) => ({
  entry_id: REL, registry: "made_public", subject_key: ID, action: "RECORD", value: { url: "https://www.youtube.com/watch?v=fxvideo0001", public_at: T }, note: null, author_id, author_role: "publisher", synthetic: false,
  entry_sha256: "a".repeat(64), created_at: T, review: null, current: true, status, published: false,
  may_decide: status === "PENDING_REVIEW" && author_id !== "fx-editor", why_not: status !== "PENDING_REVIEW" ? "NOT_OPEN" : author_id === "fx-editor" ? "OWN_WORK" : null, ...over,
});
const uploadGets = (items: unknown[]) => ({ [`youtube/jobs/${ID}/package`]: YT_PACK, [`youtube/jobs/${ID}/release`]: STATUS, "registries/made_public/entries": { items, next_cursor: null } });

test("made public: a person records the public link and the time, and it waits for another person", async ({ page }) => {
  let items: unknown[] = [];
  const log = await openJob(page, UPLOADED, uploadGets([]), (c) => {
    if (c.path !== "registries/made_public/entries") return undefined;
    if (c.method === "POST") {
      items = [publicEntry("fx-editor", "PENDING_REVIEW")];
      return { status: 201, body: items[0] };
    }
    return { body: { items, next_cursor: null } };
  });
  const box = page.getByTestId("made-public");
  await expect(box).toContainText("Nothing is sent to YouTube.");
  await expect(page.getByTestId("made-public-go")).toBeDisabled();
  await page.getByTestId("made-public-url").fill("https://studio.youtube.com/video/fxvideo0001/edit");
  await page.getByTestId("made-public-at").fill("2026-12-26T14:30");
  await expect(page.getByTestId("made-public-url-bad")).toBeVisible(); // only people of the channel can open that page
  await expect(page.getByTestId("made-public-go")).toBeDisabled();
  await page.getByTestId("made-public-url").fill("https://youtu.be/fxvideo0001");
  await allWidths(page, "made-public", "made-public");
  await page.getByTestId("made-public-go").click();
  await expect(page.getByTestId("made-public-done")).toContainText("Another person has to confirm it.");
  await expect(box).toHaveAttribute("data-status", "PENDING_REVIEW");
  await expect(page.getByTestId("made-public-confirm")).toBeDisabled(); // never the one who recorded it
  await expect(page.getByTestId("made-public-review-note")).toContainText("another approver");
  const sent = posts(log.calls, "registries/made_public/entries")[0].body as { subject_key: string; action: string; value: { url: string; public_at: string } };
  expect(sent).toMatchObject({ subject_key: ID, action: "RECORD", brand_id: "fx-brand-a", value: { url: "https://youtu.be/fxvideo0001" } });
  expect(sent.value.public_at).toMatch(/^2026-12-26T\d{2}:\d{2}:00\.000Z$/);
});

test("made public: another person confirms it; it can be taken back at once", async ({ page }) => {
  let entry = publicEntry("fx-somebody", "PENDING_REVIEW");
  const log = await openJob(page, UPLOADED, uploadGets([]), (c) => {
    if (!c.path.startsWith("registries/made_public/entries")) return undefined;
    if (c.path.endsWith("/review")) entry = publicEntry("fx-somebody", "ACTIVE", { review: { decision: "APPROVED", reviewer_id: "fx-approver", reviewed_at: T } });
    else if (c.method === "POST") entry = publicEntry("fx-approver", "REVOCATION", { action: "REVOKE", value: {} });
    return { status: c.method === "POST" ? 201 : 200, body: c.method === "POST" ? entry : { items: [entry], next_cursor: null } };
  }, CTX_APPROVER);
  await expect(page.getByTestId("made-public-entry").getByRole("link")).toHaveAttribute("href", "https://www.youtube.com/watch?v=fxvideo0001");
  await allWidths(page, "made-public-confirm", "made-public");
  await page.getByTestId("made-public-confirm").click();
  await expect(page.getByTestId("made-public-done")).toContainText("Confirmed. The video counts as published.");
  await expect(page.getByTestId("made-public-entry")).toContainText("recorded by fx-somebody · confirmed by fx-approver");
  expect(posts(log.calls, `registries/made_public/entries/${REL}/review`)[0].body).toMatchObject({ decision: "approve", brand_id: "fx-brand-a" });
  await page.getByTestId("made-public-undo").click();
  await expect(page.getByTestId("made-public-done")).toContainText("private again");
  await expect(page.getByTestId("made-public-form")).toBeVisible();
  expect(posts(log.calls, "registries/made_public/entries")[0].body).toMatchObject({ action: "REVOKE", subject_key: ID, value: {} });
});

test("a practice upload has no such record", async ({ page }) => {
  await openJob(page, job(ID, "PUBLISHED", { format: "short_video", progress: TEST_ONLY, content: { media_sha256: SLIDE1 } }), uploadGets([]));
  await expect(page.getByTestId("pub-state-text")).toContainText("stand-in");
  await expect(page.getByTestId("made-public")).toHaveCount(0);
});

test("WhatsApp: several pictures are listed in the order in which they are posted", async ({ page }) => {
  const j = job(ID, "HELD", { platform: "whatsapp", account_id: "fx-acc-wa", format: "whatsapp_channel_update", progress: WAITING });
  const pic = (n: number) => ({ name: `picture-${n}.png`, sha256: String(n).repeat(64), bytes: 300_000, mime: "image/png", width: 1080, height: 1080, seconds: null, in_library: true });
  const pack = {
    job_id: ID, approval_id: "fx-ap", asset_sha256: "a".repeat(64), content_sha256: "b".repeat(64), text_sha256: "c".repeat(64), channel_name: "Fixture channel", channel_url: null, characters: 24, text: "Fixture text of the update.",
    file: null, files: [pic(1), pic(2), pic(3)], poll_question: null, poll_options: [], may_post: false, test_material: true, notes: ["DO NOT POST. This package is for checking only."], steps: ["Compare.", "Do not post."],
  };
  await openJob(page, j, { [`whatsapp/jobs/${ID}/package`]: pack, [`whatsapp/jobs/${ID}/release`]: STATUS });
  const files = page.getByTestId("wa-package-files");
  await expect(files).toContainText("3 pictures, to be posted in this order:");
  await expect(files.getByRole("listitem")).toHaveCount(3);
  await expect(files.getByRole("listitem").nth(1)).toContainText("picture-2.png");
});

test("WhatsApp: an update that says nearly the same as an earlier one waits for a person who sees both", async ({ page }) => {
  const j = job(ID, "HELD", { platform: "whatsapp", account_id: "fx-acc-wa", format: "whatsapp_channel_update", last_code: "SAYS_NEARLY_THE_SAME", progress: WAITING });
  const alike = {
    text: "Three simple rules help you to plan your monthly budget.", confirmed: null as unknown,
    posts: [{ job_id: REL, text: "Three simple rules that help you plan the monthly budget.", went_out_at: T, sure: true, share: 0.9 }],
  };
  let status: Record<string, unknown> = { ...STATUS, alike };
  const log = await openJob(page, j, {}, (c) => {
    if (c.path === `whatsapp/jobs/${ID}/release`) return { body: status };
    if (c.method !== "POST" || c.path !== `whatsapp/jobs/${ID}/alike`) return undefined;
    const said = { ...alike, confirmed: { by: "fx-editor", at: T, reason: "asked for again" } };
    status = { ...STATUS, alike: said };
    return { body: said };
  });
  const box = page.getByTestId("near-repeat");
  await expect(box).toHaveAttribute("data-held", "true");
  await expect(box).toContainText("It waits until a person has looked at both.");
  await expect(box).toContainText(alike.text);
  await expect(page.getByTestId("near-repeat-earlier")).toContainText(alike.posts[0].text);
  await expect(page.getByTestId("near-repeat-go")).toBeDisabled(); // no reason yet
  await allWidths(page, "near-repeat", "near-repeat");
  await page.getByTestId("near-repeat-reason").fill("asked for again");
  await page.getByTestId("near-repeat-go").click();
  await expect(box).toHaveAttribute("data-held", "false");
  await expect(box).toContainText("fx-editor looked at both");
  expect(posts(log.calls, `whatsapp/jobs/${ID}/alike`)[0].body).toEqual({ like: [REL], reason: "asked for again" });
});

// ---- the words ------------------------------------------------------------------------------------------------------
test("item page: a test run and its figures never look like a publication", async ({ page }) => {
  const d = approved("HUMAN_PUBLICATION", { publication_progress: TEST_ONLY });
  await openPiece(page, {
    ...d,
    publication: { ...(d.publication as Record<string, unknown>), synthetic_deliveries: 1, jobs: [{ attempts: 1, job_id: ID, last_code: null, planned_for: null, platform: "youtube", progress: TEST_ONLY, state: "PUBLISHED", synthetic: true, updated_at: T }] },
    performance: { ...(d.performance as Record<string, unknown>), figures: [{ job_id: ID, video_id: "fxvideo0001", platform: "youtube", source: "analytics_api", period_start: "2026-12-01", period_end: "2026-12-07", synthetic: true, fetched_at: "2026-12-09T08:00:00.000Z", state: "old", metrics: [{ metric: "views", value: 120 }, { metric: "likes", value: null }] }] },
  });
  await expect(page.getByTestId("content-publication-job")).toContainText("Test run, not published");
  await expect(page.getByTestId("content-publication-job")).not.toContainText(/published on/i);
  const figures = page.getByTestId("content-figures");
  await expect(figures).toContainText("practice figures, not real");
  await expect(figures).toContainText("old figures of 2026-12-09: fetch them again");
  await expect(figures.getByRole("listitem").nth(0)).toContainText("120");
  await expect(figures.getByRole("listitem").nth(1)).toContainText("not reported"); // absent is not zero
});

test("calendar: a planned publication is called planned or waiting, never published", async ({ page }) => {
  const at = `${new Date().toISOString().slice(0, 10)}T15:00:00.000Z`;
  const jobs = [job("fx-job-1", "PENDING", { not_before: at, progress: PLANNED }), job(ID, "HELD", { not_before: at, progress: WAITING })];
  await installM37(page, { ...m37Gets(CTX_EDITOR), brands: baseFixtures().brands, "publishing/jobs": { items: jobs } }, (c) => {
    if (c.method !== "GET" || !c.path.startsWith("calendar/")) return undefined;
    if (c.path === "calendar/active-times") return { body: { items: [] } };
    if (c.path === "calendar/entries") return { body: { items: [], counts: {}, next_cursor: null, synthetic: true } };
    return { body: { items: [{ channel_id: "fx-ch", brand_id: "fx-brand-1", platform: "whatsapp", label: "Fixture channel", posts_per_day: 1, timezone: "UTC", slots: ["09:00"], min_gap_minutes: 60, active: true, version: 1, updated_at: T, synthetic: true }], synthetic: true } };
  });
  await page.goto("/calendar");
  const rows = page.getByTestId("calendar-publication");
  await expect(rows).toHaveCount(2);
  await expect(page.getByTestId("calendar-publications")).toContainText("Nothing goes out by itself");
  expect(await rows.getByTestId("publication-progress").allTextContents()).toEqual(["Planned", "Waiting for release"]);
  await allWidths(page, "calendar-publications", "calendar-publications");
});

test("a new WhatsApp update can be words only: no picture and no background is asked for", async ({ page }) => {
  const log = await openPiece(page, detail());
  await page.goto("/production");
  await page.getByTestId("production-topic").fill("Position size for beginners");
  await page.getByTestId("production-text-only").check();
  await expect(page.getByTestId("production-background")).toHaveCount(0);
  await allWidths(page, "production-words-only", "production-start");
  await page.getByTestId("production-submit").click();
  await expect.poll(() => posts(log.calls, "production/runs").length).toBe(1);
  await expect(page.getByTestId("production-submit")).toBeEnabled();
  await page.getByLabel("Pipeline", { exact: true }).selectOption("static"); // the other formats always have a picture
  await expect(page.getByTestId("production-text-only")).toHaveCount(0);
  await page.getByTestId("production-submit").click();
  await expect.poll(() => posts(log.calls, "production/runs").map((c) => (c.body as { text_only?: boolean }).text_only ?? null)).toEqual([true, null]);
});
