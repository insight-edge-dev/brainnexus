/**
 * Mission 45: the new tabs of a piece (passport, languages and Shorts), Google figures and Client Studio selections, against the
 * hermetic fixture backend. What the backend allows and stores is proved by test_m45_*.
 */
import { expect, test, type Page } from "@playwright/test";
import type { CorrectionList, DerivedVersion, DerivedView, NativeView, PassportView, SearchView } from "../src/contracts/generated";
import { usable } from "./fixtures/a11y";
import { CTX_EDITOR, installM37, posts } from "./fixtures/m37-backend";
import { CID, m41Gets, portalMe } from "./fixtures/m41-backend";
import { selections } from "./fixtures/selections";

const T = "2026-12-26T09:00:00.000Z";
const H = "a".repeat(64);
const SIZES = [[1920, 1080], [1440, 900], [1366, 768], [1024, 768], [768, 1024], [390, 844]] as const;

const translation = (o: Partial<DerivedVersion> = {}): DerivedVersion => ({
  body: { words: { title: "हिंदी शीर्षक", hook: "" }, terms: [], translator: "Fixture Person", subtitles: null }, content_id: CID, content_version: 1, created_at: T, decide_blocked: "Another person decides about it.",
  decided_at: null, decided_by: null, decision_note: null, derived_id: "fx-derived-1", kind: "translation", language: "hi", language_label: "Hindi", made_by: "fx-editor", outdated: false, piece_sha256: H,
  problems: ["First sentence is not translated."], request_id: null, revision: 1, state: "draft", ...o,
});
const short = (o: Partial<DerivedVersion> = {}): DerivedVersion =>
  translation({
    derived_id: "fx-derived-2", kind: "short", language: "en", language_label: "English", problems: [], decide_blocked: null,
    body: { points: [1], parts: [{ key: "hook", label: "First sentence", seconds: 3, text: "What first?" }, { key: "point_1", label: "One", seconds: 20, text: "Write it down." }], seconds: 23, most_seconds: 60 }, ...o,
  });
const derived = (o: Partial<DerivedView> = {}): DerivedView => ({
  can_change: true, content_id: CID, language: "en", languages: [{ key: "hi", label: "Hindi" }], lines: [{ key: "title", label: "Title", text: "Three steps" }, { key: "hook", label: "First sentence", text: "What first?" }],
  guides: [{ language: "hi", name: "Hindi for India", text: "how people are addressed: आप" }],
  sample: false, short_choices: [{ number: 1, heading: "One", seconds: 20 }, { number: 2, heading: "Two", seconds: 30 }], short_reason: null, shorts: [], translations: [], why_not: null, word_lists: { hi: [{ source: "steps", target: "कदम" }, { source: "margin", target: "मार्जिन" }] }, ...o,
});
const passport: PassportView = {
  approval: { approval_id: "fx-approval-c1", confirmed: [], decision: "GO", for_publication: true, passport_version: 1, state: "covers", stopped_by: null, voided_because: null },
  can_record: false, changed: [], checks: [{ key: "facts", label: "Facts", reasons: [], state: "pass" }],
  components: [
    { key: "words", label: "Words", present: true, sha256: H, summary: "Three steps", detail: {} },
    // the verdicts are counted under their own names, as the backend sends them for every piece with a checked statement
    { key: "claims", label: "Statements", present: true, sha256: H, summary: "1 backed by approved knowledge", detail: { verdicts: { SUPPORTED: 1 }, claims: [{ claim_id: "fx-claim", verdict: "SUPPORTED", sources: ["fx-source"] }] } },
  ], content_id: CID, finished: true, history: [], is_recorded: true, offers: [], passport_sha256: H,
  publications: ["exact", "other", "practice"].map((job_id) => ({ job_id, at: T, exact: job_id !== "other", has_receipt: true, platform: "youtube", platform_ref: "x", practice: job_id === "practice", state: "PUBLISHED" })),
  recorded_version: 1, why_not: null,
};
const figures: SearchView = {
  brand_id: "fx-brand-a", can_change: true, can_decide: true, countries: [{ key: "ind", label: "India" }], why_not: null,
  sources: [{
    connections: [], default_daily: 10, default_fresh_hours: 24, export: "Performance export", key: "search_console", label: "Search Console", needs: [{ what: "Access of the owner", who: "The owner of the site", ok: false }], note: null,
    rights: [{ key: "owner", label: "We own this site" }], subject: "site", unit: "pages", what: "How often own pages were found.",
  }],
};
const D = `content/items/${CID}/derived`;

async function open(page: Page, tab: RegExp, over: Record<string, unknown>, handler?: Parameters<typeof installM37>[2]) {
  const log = await installM37(page, m41Gets("editor", { [D]: derived(), [`content/items/${CID}/passport`]: passport, ...over }), handler);
  await page.goto(`/content/${CID}`);
  await page.getByRole("tab", { name: tab }).click();
  return log;
}

test("settings for the whole brand are not offered to somebody limited to one property", async ({ page }) => {
  const native = (property_id: string | null): NativeView => ({
    can_change: true, why_not: null, content_id: CID, property_id, versions: [], off: [],
    formats: [{ platform: "whatsapp", format: "text", label: "WhatsApp text", available: true, reason: null, note: null, settings: { max_title: null, max_text: null, points: "full", footer: null, tags: [] }, settings_from: "platform", limits: [] }],
  });
  const settings = async (limited: string | null, property: string | null) => {
    await page.unrouteAll({ behavior: "ignoreErrors" });
    const me = { "portal/me": { ...portalMe("editor"), property_id: limited }, context: { ...CTX_EDITOR, limited_to_property: limited } };
    const log = await installM37(page, m41Gets("editor", { ...me, [`content/items/${CID}/native`]: native(property) }), (c) => (c.path.endsWith("/native-settings") ? { body: native(property) } : undefined));
    await page.goto(`/content/${CID}?tab=platforms`);
    await page.getByTestId("native-settings").click();
    return log;
  };
  const whole = page.getByRole("checkbox", { name: /For the whole brand/ });
  const log = await settings("fx-prop-a", "fx-prop-a");
  await expect(page.getByTestId("native-settings-limit")).toContainText("for the place of this piece");
  await expect(whole).toHaveCount(0);
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `at ${width}`).toBeLessThanOrEqual(1);
  }
  await page.getByTestId("native-settings-save").click();
  await expect(page.getByTestId("native-settings-form")).toHaveCount(0);
  expect(posts(log.calls, `content/items/${CID}/native-settings`)[0].body).toMatchObject({ whole_brand: false });
  await settings("fx-prop-a", null); // a piece without a place: its settings are those of the brand
  await expect(page.getByTestId("native-settings-limit")).toContainText("belongs to the whole brand");
  await expect(page.getByTestId("native-settings-save")).toBeDisabled();
  await settings(null, "fx-prop-a");
  await expect(whole).toBeVisible();
  await expect(page.getByTestId("native-settings-limit")).toHaveCount(0);
});

test("an address can name the part of the page to open", async ({ page }) => {
  await installM37(page, m41Gets("editor", { [D]: derived() }));
  await page.goto(`/content/${CID}?tab=languages`);
  await expect(page.getByTestId("translations")).toBeVisible();
});

test("a translation is written line by line; what is missing is said, and the writer cannot accept it", async ({ page }) => {
  let now = derived();
  const log = await open(page, /Languages/, {}, (c) => {
    if (c.path === D && c.method === "GET") return { body: now };
    if (c.path === `${D}/translation`) return { body: (now = derived({ translations: [translation()] })) };
  });
  await expect(page.getByTestId("translation-none")).toBeVisible();
  await page.getByTestId("translation-edit").click();
  await expect(page.getByTestId("translation-known")).toBeVisible();
  await expect(page.getByTestId("translation-guide")).toContainText("Hindi for India");
  await expect(page.getByLabel("Word 1", { exact: true })).toHaveValue("steps");
  await expect(page.getByLabel("Word 2", { exact: true })).toHaveCount(0); // this piece does not use it
  await page.getByTestId("translation-title").fill("हिंदी शीर्षक");
  await expect(page.getByTestId("translation-save")).toBeDisabled(); // nobody is named yet
  await page.getByTestId("translation-translator").fill("Fixture Person");
  await page.getByTestId("translation-save").click();
  await expect(page.getByTestId("derived-problems")).toContainText("First sentence is not translated.");
  await expect(page.getByTestId("translation-accept")).toBeDisabled();
  await expect(page.getByTestId("derived-blocked")).toHaveText("Another person decides about it.");
  expect(posts(log.calls, `${D}/translation`)[0].body).toEqual({ language: "hi", translator: "Fixture Person", terms: [{ source: "steps", target: "कदम" }], words: { title: "हिंदी शीर्षक", hook: "" } });
  expect(log.external).toEqual([]);
});

test("an accepted translation gives its subtitles; an old one asks to be made again", async ({ page }) => {
  await open(page, /Languages/, { [D]: derived({ translations: [translation({ state: "accepted", problems: [], body: { ...translation().body, subtitles: "WEBVTT\n" } })] }) });
  await expect(page.getByTestId("translation-subtitles")).toHaveAttribute("download", "subtitles-hi.vtt");
  await expect(page.getByTestId("translation-accept")).toHaveCount(0);
  await page.unrouteAll();
  await open(page, /Languages/, { [D]: derived({ translations: [translation({ state: "accepted", outdated: true, problems: [] })] }) });
  await expect(page.getByTestId("translation")).toContainText("Make it again");
  await expect(page.getByTestId("translation-subtitles")).toHaveCount(0);
});

test("whole points make a Short; accepting it leads to one content request", async ({ page }) => {
  let now = derived();
  const log = await open(page, /Languages/, {}, (c) => {
    if (c.path === D && c.method === "GET") return { body: now };
    if (c.path === `${D}/short`) return { body: (now = derived({ shorts: [short()] })) };
    if (c.path === `${D}/fx-derived-2/decision`) return { body: (now = derived({ shorts: [short({ state: "accepted", request_id: "fx-request" })] })) };
  });
  await expect(page.getByTestId("short-save")).toBeDisabled();
  await page.getByTestId("short-point-1").check();
  await page.getByTestId("short-save").click();
  await expect(page.getByTestId("short-length")).toContainText("23 of at most 60 seconds");
  await page.getByTestId("short-accept").click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("textbox").fill("Good and short.");
  await dialog.getByRole("button", { name: "Accept" }).click();
  await expect(page.getByTestId("short-request")).toHaveAttribute("href", "/content/requests");
  expect(posts(log.calls, `${D}/short`)[0].body).toEqual({ points: [1] });
  expect(posts(log.calls, `${D}/fx-derived-2/decision`)[0].body).toEqual({ revision: 1, accept: true, note: "Good and short." });
});

test("a Short is cut out of this film, watched, accepted by another person and then used as an upright version", async ({ page }) => {
  const cut = {
    checks: [{ key: "frame", ok: true, text: "The picture is upright." }, { key: "captions", ok: true, text: "The captions stand in the free area." }],
    files: { video: H, srt: "b".repeat(64), vtt: "c".repeat(64), poster: "d".repeat(64) }, film_sha256: "e".repeat(64), synthetic: true, windows: [{ key: "point_1", start_ms: 3000, end_ms: 23000 }],
  };
  const made = (o: Partial<DerivedVersion> = {}) => short({ revision: 2, body: { ...short().body, seconds: 21, cut }, ...o });
  let now = derived({ shorts: [short()] });
  const log = await open(page, /Languages/, {}, (c) => {
    if (c.path === D && c.method === "GET") return { body: now };
    if (c.path === `${D}/fx-derived-2/cut`) return { body: (now = derived({ shorts: [made({ decide_blocked: "Another person decides about it." })] })) };
    if (c.path === `content/items/${CID}/native` && c.method === "POST") return { status: 409, body: { error_code: "NATIVE_NOT_POSSIBLE", message: "The film changed.", request_id: "fx" } };
  });
  await expect(page.getByTestId("short-film")).toHaveCount(0);
  await page.getByTestId("short-cut").click();
  const film = page.getByTestId("short-film");
  await expect(film.locator("video")).toHaveAttribute("src", new RegExp(H));
  await expect(film).toContainText("TEST FIXTURE");
  await expect(page.getByTestId("short-checks").getByRole("listitem")).toHaveText(["Checked: The picture is upright.", "Checked: The captions stand in the free area."]);
  await expect(page.getByTestId("short-length")).toContainText("21 seconds long");
  await expect(page.getByTestId("short-accept")).toBeDisabled(); // whoever cut it does not accept it
  await expect(page.getByTestId("short-native")).toHaveCount(0);
  await expect(page.getByTestId("short-cut")).toHaveCount(0);
  expect(posts(log.calls, `${D}/fx-derived-2/cut`)[0].body).toEqual({ revision: 1 });
  await usable(page, "a piece, a cut Short");
  now = derived({ shorts: [made({ state: "accepted" })] });
  await page.reload();
  await page.getByRole("tab", { name: /Languages/ }).click();
  await page.getByTestId("short-native").click();
  await expect(page.getByText("The film changed.")).toBeVisible(); // a refusal is no success
  expect(posts(log.calls, `content/items/${CID}/native`)[0].body).toEqual({ platform: "youtube", format: "short", language: null });
});

test("only the receipt of exactly the approved version counts as published", async ({ page }) => {
  await open(page, /Passport/, {});
  await expect(page.getByTestId("passport-checks")).toBeVisible();
  await page.getByTestId("passport-proof").locator("summary").click();
  await expect(page.getByTestId("passport-claim")).toContainText("supported (1 source)");
  const rows = page.getByTestId("passport-publications").getByRole("listitem");
  await expect(rows.nth(0)).toContainText("confirmed by the platform");
  await usable(page, "a piece, passport");
  await expect(rows.nth(1)).toContainText("another version than the approved one");
  await expect(rows.nth(1)).not.toContainText("confirmed");
  await expect(rows.nth(2)).toContainText("practice, not a publication");
});

test("one list shows every piece that needs a new approval, also after the correction is closed", async ({ page }) => {
  const held = (approval_id: string, state: "waiting" | "approved_again", native = false) => ({ approval_id, title: `Piece ${approval_id}`, content_id: CID, native, state });
  const one = (correction_id: string, state: "open" | "closed", waiting: ReturnType<typeof held>[]): CorrectionList["items"][number] => ({
    brand_id: "fx-brand-a", can_act: false, close_blocked: null, closed_at: null, closed_by: null, closed_note: null, content_id: CID, content_version: 1, correction_id, items: [], kind: "wrong_fact", kind_label: "A fact is wrong",
    open_items: 0, opened_at: T, opened_by: "fx-editor", property_id: null, remedy: "withdraw", state, waiting, what_is_right: null, what_is_wrong: "The share is wrong.", why_not: null,
    times: { public_places: 2, seen_changed: state === "closed" ? 2 : 1, minutes_public_after: state === "closed" ? 95 : null, minutes_until_closed: state === "closed" ? 130 : null },
  });
  const list: CorrectionList = { can_open: true, kinds: [], why_not: null, items: [one("fx-1", "open", [held("a", "waiting"), held("b", "waiting", true)]), one("fx-2", "closed", [held("a", "waiting"), held("c", "approved_again")])] };
  await installM37(page, m41Gets("editor", { "content/corrections": list }));
  await page.goto("/content/corrections");
  await expect(page.getByTestId("correction-times").nth(0)).toHaveText("What was not sent yet stopped at once. Seen gone or changed at 1 of 2 public places.");
  await expect(page.getByTestId("correction-times").nth(1)).toContainText("Gone or changed on every platform after 1 h 35 min. Closed after 2 h 10 min.");
  const all = page.getByTestId("held-pieces");
  await expect(all.getByTestId("held-piece")).toHaveCount(2); // the same piece once, the approved one not
  await expect(all.getByRole("link", { name: "Piece b" })).toHaveAttribute("href", `/content/${CID}?tab=platforms`);
});

test("Google is off, and the page says what is missing", async ({ page }) => {
  await installM37(page, m41Gets("editor", { "search-figures": figures }));
  await page.goto("/search-figures");
  await expect(page.getByTestId("search-direct")).toContainText("Asking Google: off");
  await expect(page.getByTestId("search-needs")).toContainText("Access of the owner");
  await expect(page.getByTestId("search-none")).toBeVisible();
});

for (const [width, height] of SIZES) {
  test(`the new pages fit ${width}x${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    const fits = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    await open(page, /Languages/, { "client-studio/selections": selections(), "search-figures": figures, [D]: derived({ translations: [translation()], shorts: [short()] }) });
    await expect(page.getByTestId("short")).toBeVisible();
    expect(await fits()).toBeLessThanOrEqual(0);
    if (width === SIZES[0][0]) await usable(page, "a piece, languages");
    for (const [path, id] of [["/client-studio", "selection"], ["/search-figures", "search-source"]]) {
      await page.goto(path);
      await expect(page.getByTestId(id)).toBeVisible();
      expect(await fits(), path).toBeLessThanOrEqual(0);
      if (width === SIZES[0][0]) await usable(page, path);
    }
  });
}
