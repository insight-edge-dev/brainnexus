/**
 * Mission 45 (C059): the page where playlists of published videos are kept, proposed and approved. Fixture backend that keeps what is sent: these
 * tests show what the page says and sends; what is active and who may approve is decided and tested in the backend (tests/test_m45_playlists.py).
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { baseFixtures } from "./fixtures/connected-backend";
import { CTX_ADMIN, CTX_APPROVER, CTX_EDITOR, CTX_VIEWER, installM37, m37Gets, posts } from "./fixtures/m37-backend";
import { tabsFor } from "../src/lib/joined";
import { findPortalNav, portalNav } from "../src/lib/portal";

const SHOTS = process.env.BN_E2E_SHOTS;
const T = "2026-12-20T09:00:00.000Z";
const job = (n: number) => `${n}`.repeat(8) + "-2222-4333-8444-555555555555";
const video = (n: number, over: Record<string, unknown> = {}) => ({ job_id: job(n), account_id: "fx-yt", title: `Fixture video ${n} about position size`, practice: false, active: true, why_not: null, content_id: `pr-fixture-${n}`, link: `https://www.youtube.com/watch?v=fixture${n}`, ...over });
const GONE = video(3, { active: false, link: null, why_not: "Taken down. A person saw that it is gone." });
const VIDEOS = [video(1), video(2), GONE, video(4, { practice: true, link: null }), video(5, { practice: true, link: null }), video(6, { account_id: "fx-yt-2" })];
const list = (over: Record<string, unknown> = {}) => ({ key: "list-one", entry_id: "e-1", status: "ACTIVE", author_id: "fx-somebody", created_at: T, decided_by: "fx-approver", title: "Position size for beginners", about: "Three short lessons about how much to risk.", account_id: "fx-yt", videos: [video(1), video(2), GONE], practice: false, active_videos: 2, in_force: true, ...over });
const VIEW = (over: Record<string, unknown> = {}) => ({
  brand_id: "fx-brand-1", accounts: [{ account_id: "fx-yt", name: "Fixture channel with a rather long name" }, { account_id: "fx-yt-2", name: "Second channel" }], videos: VIDEOS, playlists: [list()], smallest: 2, largest: 50,
  suggestions: [{ account_id: "fx-yt", practice: false, title: "Position size", why: "Both are about position, size.", videos: [job(1), job(2)] }], ...over,
});
const ENTRY = (over: object = {}) => ({
  entry_id: "e-2", registry: "playlist", subject_key: "list-one", action: "RECORD", note: null, author_id: "fx-editor", author_role: "publisher", synthetic: false, entry_sha256: "a".repeat(64), created_at: T, current: true, status: "PENDING_REVIEW",
  published: false, review: null, value: {}, ...over,
});

/** Keeps what the page sends, as the backend would answer it. */
async function open(page: Page, ctx: Parameters<typeof m37Gets>[0] = CTX_EDITOR, first: Record<string, unknown> = VIEW(), refuse?: { status: number; body: unknown }, path = "/content/playlists") {
  let view = first;
  const log = await installM37(page, { ...m37Gets(ctx), brands: baseFixtures().brands }, (c) => {
    if (c.path === "playlists" && c.method === "GET") return { body: view };
    if (c.method !== "POST" || !c.path.startsWith("registries/playlist/")) return undefined;
    if (refuse) return refuse;
    const lists = view.playlists as ReturnType<typeof list>[];
    if (c.path.endsWith("/review")) {
      view = { ...view, playlists: lists.map((p) => (c.path.includes(p.entry_id) ? { ...p, status: "ACTIVE", in_force: true, decided_by: "fx-approver" } : p)) };
      return { status: 201, body: ENTRY({ status: "ACTIVE", review: { decision: "APPROVED", reviewer_id: "fx-approver", reviewed_at: T } }) };
    }
    const b = c.body as { subject_key: string; action: string; value: { title: string; about: string; account_id: string; videos: string[] } };
    const rest = lists.filter((p) => p.key !== b.subject_key);
    const videos = b.action === "RECORD" ? b.value.videos.map((j) => VIDEOS.find((v) => v.job_id === j)!) : [];
    view = { ...view, playlists: b.action === "RECORD" ? [list({ ...b.value, key: b.subject_key, entry_id: "e-2", author_id: "fx-editor", may_decide: false, why_not: "OWN_WORK", status: "PENDING_REVIEW", in_force: false, decided_by: null, videos, active_videos: videos.length, practice: videos[0].practice }), ...rest] : rest };
    return { status: 201, body: ENTRY({ subject_key: b.subject_key, action: b.action, value: b.value, status: b.action === "RECORD" ? "PENDING_REVIEW" : "REVOCATION" }) };
  });
  await page.goto(path);
  return log;
}
const lists = (page: Page) => page.getByTestId("playlist");

test("the kept lists: what counts, and which video was left out and why", async ({ page }) => {
  await open(page);
  await expect(lists(page)).toHaveAttribute("data-force", "true");
  await expect(lists(page)).toContainText("approved");
  await expect(lists(page)).toContainText("2 of 3 videos active");
  await expect(page.getByTestId("playlist-video").nth(2)).toContainText("left out: Taken down. A person saw that it is gone.");
  await expect(page.getByTestId("playlist-video").nth(2).getByRole("link", { name: /YouTube/ })).toHaveCount(0);
  await expect(page.getByTestId("playlist-video").first().getByRole("link", { name: "Fixture video 1 about position size", exact: true })).toHaveAttribute("href", "/content/pr-fixture-1");
  await expect(page.getByTestId("playlists")).toContainText("Nothing is made or changed at YouTube");
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/playlists-1366.png`, fullPage: true });
});

test("a list is written from a proposal, put in order, saved for the second person, and is there after a reload", async ({ page }) => {
  const log = await open(page, CTX_EDITOR, VIEW({ playlists: [] }));
  await expect(page.getByTestId("playlists-empty")).toBeVisible();
  await page.getByTestId("playlist-use").click();
  await expect(page.getByTestId("playlist-title")).toHaveValue("Position size");
  await expect(page.getByTestId("playlist-save")).toBeDisabled();
  await expect(page.getByTestId("playlist-missing")).toHaveText("Say in a sentence what the videos are about.");
  await page.getByTestId("playlist-about").fill("Two short lessons about how much to risk.");
  await page.getByRole("button", { name: "Move Fixture video 2 about position size up" }).click();
  await page.getByTestId("playlist-save").click();
  await expect(page.getByTestId("playlist-form")).toHaveCount(0);
  await expect(lists(page)).toContainText("waits for another person");
  const sent = posts(log.calls, "registries/playlist/entries")[0].body as { subject_key: string };
  expect(sent).toMatchObject({ action: "RECORD", brand_id: "fx-brand-1", value: { title: "Position size", about: "Two short lessons about how much to risk.", account_id: "fx-yt", videos: [job(2), job(1)] } });
  expect(sent.subject_key).toMatch(/^list-[0-9a-f]{8}$/);
  await page.reload();
  await expect(lists(page)).toHaveAttribute("data-status", "PENDING_REVIEW");
  await expect(page.getByTestId("playlist-approve")).toBeDisabled(); // the own list
  await expect(page.getByTestId("playlist-review-note")).toContainText("another approver");
});

test("only active videos of the channel can be chosen, practice and real ones never together", async ({ page }) => {
  await open(page);
  await page.getByTestId("playlist-new").click();
  await expect(page.getByTestId("playlist-pick")).toHaveCount(4); // not the one that was taken down, not the one of the other channel
  const pick = (n: number) => page.locator(`[data-testid=playlist-pick][data-job="${job(n)}"]`);
  await pick(4).check();
  await expect(pick(1)).toBeDisabled();
  await expect(pick(5)).toBeEnabled();
  await pick(4).uncheck();
  await pick(1).check();
  await expect(pick(4)).toBeDisabled();
  await page.getByTestId("playlist-channel").selectOption("fx-yt-2");
  await expect(page.getByTestId("playlist-pick")).toHaveCount(1);
  await expect(page.getByTestId("playlist-pick")).not.toBeChecked();
});

test("another person approves it; a refusal of the backend is shown and nothing counts", async ({ page }) => {
  const waiting = VIEW({ playlists: [list({ may_decide: true, status: "PENDING_REVIEW", in_force: false, decided_by: null, entry_id: "e-9" })] });
  await open(page, CTX_APPROVER, waiting, { status: 409, body: { error_code: "VIDEO_NOT_ACTIVE", message: "\"Fixture video 2\" is not active", retryable: false, correlation_id: "c", synthetic: true } });
  await page.getByTestId("playlist-approve").click();
  await expect(page.getByTestId("playlist-review-error")).toContainText("is not active");
  await expect(lists(page)).toHaveAttribute("data-force", "false");
});

test("approved by another person, the list counts, also after a reload", async ({ page }) => {
  const log = await open(page, CTX_APPROVER, VIEW({ playlists: [list({ may_decide: true, status: "PENDING_REVIEW", in_force: false, decided_by: null, entry_id: "e-9" })] }));
  await page.getByTestId("playlist-approve").click();
  await expect(lists(page)).toHaveAttribute("data-force", "true");
  expect(posts(log.calls, "registries/playlist/entries/e-9/review")[0].body).toMatchObject({ decision: "approve" });
  await page.reload();
  await expect(lists(page)).toContainText("approved");
});

test("a change names what is not active any more, and a list is removed only after a question", async ({ page }) => {
  const log = await open(page);
  await page.getByTestId("playlist-edit").click();
  await expect(page.getByTestId("playlist-gone")).toContainText("Fixture video 3");
  await page.getByRole("button", { name: "Cancel" }).click();
  await page.getByTestId("playlist-remove").click();
  await page.getByTestId("confirm-dialog").getByRole("button", { name: "Cancel" }).click();
  expect(posts(log.calls, "registries/playlist/entries")).toHaveLength(0);
  await page.getByTestId("playlist-remove").click();
  await page.getByTestId("confirm-dialog").getByRole("button", { name: "Remove" }).click();
  await expect(page.getByTestId("playlist-done")).toContainText("removed here");
  await expect(lists(page)).toHaveCount(0);
  expect(posts(log.calls, "registries/playlist/entries")[0].body).toMatchObject({ subject_key: "list-one", action: "REVOKE" });
});

test("too few videos, a failed answer and a role that may only look say so", async ({ page }) => {
  await open(page, CTX_EDITOR, VIEW({ videos: [video(1)], playlists: [], suggestions: [] }));
  await expect(page.getByTestId("playlists-few")).toContainText("at least 2 published videos that are still active. This brand has 1.");
  await expect(page.getByTestId("playlist-new")).toBeDisabled();
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await open(page, { ...CTX_EDITOR, roles: ["sandbox_approver"] });
  await expect(page.getByTestId("playlists-role")).toBeVisible();
  for (const id of ["playlist-new", "playlist-edit", "playlist-remove", "playlist-use"]) await expect(page.getByTestId(id)).toHaveCount(0);
});

test("an administrator reads one client's lists and changes nothing", async ({ page }) => {
  const log = await open(page, CTX_ADMIN, VIEW(), undefined, "/content/playlists?tenant=fx-client-a&brand=fx-brand-a");
  await expect(lists(page)).toBeVisible();
  for (const id of ["playlist-new", "playlist-edit", "playlist-remove", "playlist-use"]) await expect(page.getByTestId(id)).toHaveCount(0);
  const asked = log.calls.filter((c) => c.path === "playlists").map((c) => new URLSearchParams(c.search).get("tenant_id"));
  expect(new Set(asked)).toEqual(new Set(["fx-client-a"]));
});

test("it stands with the other pages about content, for a team and an administrator", () => {
  for (const kind of ["client", "super_admin"] as const) {
    expect(findPortalNav(kind, "/content/playlists")?.entry.label).toBeTruthy();
    expect(tabsFor(portalNav(kind), "/content/playlists")?.pages.map((p) => p.href)).toContain("/content/playlists");
  }
  expect(tabsFor(portalNav("client_viewer"), "/content")?.pages.map((p) => p.href)).not.toContain("/content/playlists");
  expect(CTX_VIEWER.roles).toEqual(["client_viewer"]);
});

test("the page and its form work at every width and with the keyboard", async ({ page }) => {
  await open(page);
  await expect(lists(page)).toBeVisible();
  await usable(page, "playlists");
  await page.getByTestId("playlist-edit").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("playlist-form")).toBeVisible();
  await usable(page, "playlist form");
  if (SHOTS) {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: `${SHOTS}/playlists-form-390.png`, fullPage: true });
  }
});
