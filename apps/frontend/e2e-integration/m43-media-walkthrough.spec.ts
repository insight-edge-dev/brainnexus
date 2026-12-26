import { expect, test, type Browser, type Locator, type Page } from "@playwright/test";
import { readFile } from "node:fs/promises";

/**
 * Mission 43 (operator OP-03/OP-13, beyond RC4): the media walkthrough against a LIVE stack (BN_E2E_BASE_URL), not
 * fixtures: list -> detail -> lightbox, slides, players, text, downloads, the execution and back, then the same item in
 * the read-only client portal, and another client refused.
 *
 * Read-only: nothing is created, decided, published or spent. The client's team is the stack's default development
 * principal; the read-only account and the Super Admin sign in at the loopback development identity provider. A step whose
 * data or identity does not exist in the stack is skipped with the reason: a skip is not a pass.
 *
 * The videos are H.264, which Playwright's own Chromium cannot decode, so an installed browser is used
 * (BN_E2E_CHANNEL: msedge on Windows by default, chrome elsewhere).
 */
test.use({
  channel: process.env.BN_E2E_CHANNEL ?? (process.platform === "win32" ? "msedge" : "chrome"),
  launchOptions: { args: ["--autoplay-policy=no-user-gesture-required"] },
});

/**
 * BN_E2E_MEDIA_CLIENT=demo-forex walks through a demo client (./dev.sh demo clients), whose automations made every kind of
 * file; its editor signs in as the client's team.
 */
const DEMO = process.env.BN_E2E_MEDIA_CLIENT || null;
const TENANT = DEMO ?? "tenant-synthetic-1";
const OTHER = DEMO ? "tenant-synthetic-1" : "tenant-synthetic-2";
const BRAND = DEMO ? `${DEMO}-brand` : "brand-synthetic-a";
const VIEWER = DEMO ? `${DEMO}-viewer` : "dev-client-viewer";
const WAIT = { timeout: 20_000 };
const API = "/api/sandbox/content";

interface Asset {
  sha256: string;
  kind: string;
  mime_type: string | null;
  previewable: boolean;
  slide_index: number | null;
  version: number;
}
interface Item {
  content_id: string;
  tenant_id: string;
  title: string;
  thumbnail_sha256: string | null;
  asset_count: number;
}
interface Detail extends Item {
  selected_version: number;
  assets: Asset[];
  about: { internal: unknown };
  costs: unknown;
  links: { execution: string | null; production_run: string | null };
}

/** Every host the browser contacts apart from the console and the loopback identity provider: a storage address is one. */
function externalHosts(page: Page, baseURL: string | undefined): string[] {
  const own = new Set(["127.0.0.1", "localhost", new URL(baseURL ?? "http://127.0.0.1:3100").hostname]);
  const seen: string[] = [];
  page.on("request", (r) => {
    const u = new URL(r.url());
    if (/^https?:$/.test(u.protocol) && !own.has(u.hostname)) seen.push(u.host);
  });
  return seen;
}

async function get<T>(page: Page, path: string): Promise<T> {
  const r = await page.request.get(path);
  expect(r.status(), path).toBe(200);
  return (await r.json()) as T;
}
const items = async (page: Page, query = "limit=100") => (await get<{ items: Item[] }>(page, `${API}/items?${query}`)).items;
const current = (d: Detail) => d.assets.filter((a) => a.version === d.selected_version);

/** The first item in this person's scope whose current version satisfies `want`. */
async function find(page: Page, want: (d: Detail) => boolean): Promise<Detail | null> {
  for (const it of (await items(page)).filter((x) => x.asset_count > 0)) {
    const d = await get<Detail>(page, `${API}/items/${it.content_id}`);
    if (want(d)) return d;
  }
  return null;
}
const has = (kind: string) => (d: Detail) => current(d).some((a) => a.kind === kind && a.previewable);

async function openItem(page: Page, d: Pick<Detail, "content_id">): Promise<void> {
  await page.goto(`/content/${d.content_id}`);
  await expect(page.getByTestId("content-detail")).toHaveAttribute("data-content-id", d.content_id, WAIT);
}
const assetRow = (page: Page, sha: string) => page.locator(`[data-testid=content-asset][data-sha="${sha}"]`);

async function loaded(img: Locator): Promise<void> {
  await expect(img).toBeVisible(WAIT);
  await expect.poll(() => img.evaluate((e: HTMLImageElement) => (e.complete ? e.naturalWidth : 0)), WAIT).toBeGreaterThan(0);
}

/** Plays in the page: time advances, and a jump forward keeps playing from there. */
async function plays(page: Page, player: Locator): Promise<void> {
  await expect(player).toBeVisible(WAIT);
  await expect(page.getByTestId("viewer-broken"), "the browser could not load this file").toHaveCount(0);
  await expect.poll(() => player.evaluate((e: HTMLMediaElement) => e.readyState), WAIT).toBeGreaterThanOrEqual(1);
  await player.evaluate(async (e: HTMLMediaElement) => {
    e.volume = 0.05;
    await e.play();
  });
  const time = () => player.evaluate((e: HTMLMediaElement) => e.currentTime);
  await expect.poll(time, WAIT).toBeGreaterThan(0.2);
  const target = await player.evaluate((e: HTMLMediaElement) => {
    const t = e.duration / 2;
    e.currentTime = t;
    void e.play();
    return t;
  });
  await expect.poll(time, WAIT).toBeGreaterThan(target);
  await player.evaluate((e: HTMLMediaElement) => e.pause());
}

async function downloaded(page: Page, link: Locator): Promise<Buffer> {
  const [file] = await Promise.all([page.waitForEvent("download", { timeout: 60_000 }), link.click()]);
  expect(await file.failure()).toBeNull();
  const bytes = await readFile(await file.path());
  expect(bytes.length).toBeGreaterThan(0);
  return bytes;
}

test.describe("the client's team", () => {
  test.beforeEach(async ({ page }) => {
    test.setTimeout(150_000);
    if (DEMO) expect(await signInOn(page, `${DEMO}-editor`, TENANT, BRAND)).toBeNull();
    const me = await get<{ portal: string; tenant_id: string; client_role: string | null }>(page, "/api/sandbox/portal/me");
    test.skip(me.portal !== "client" || me.tenant_id !== TENANT || me.client_role === "client_viewer", `the stack's default principal is not in the team of ${TENANT}`);
  });

  test("list -> detail -> lightbox -> one file and the whole version downloaded", async ({ page, baseURL }) => {
    const external = externalHosts(page, baseURL);
    const it = (await items(page, "limit=25")).find((x) => x.thumbnail_sha256);
    test.skip(!it, "no content item with an image among the newest 25");
    await page.goto("/content");
    await page.getByTestId("view-grid").click();
    const tile = page.locator(`[data-testid=content-row][data-content-id="${it!.content_id}"]`);
    await loaded(tile.locator("img"));
    await tile.getByTestId("content-row-link").click();
    await expect(page.getByTestId("content-detail")).toHaveAttribute("data-content-id", it!.content_id, WAIT);
    await expect(page.getByTestId("lifecycle").getByTestId("lifecycle-phase")).toHaveCount(13, WAIT);

    const d = await get<Detail>(page, `${API}/items/${it!.content_id}`);
    const image = current(d).find((a) => a.kind === "image" && a.previewable)!;
    await assetRow(page, image.sha256).getByTestId("content-asset-view").click();
    await loaded(page.getByTestId("content-preview").getByTestId("content-preview-image"));
    await page.getByTestId("viewer-open").click();
    const box = page.getByTestId("lightbox");
    await expect(box).toHaveAttribute("data-item", image.sha256);
    await loaded(box.getByTestId("content-preview-image"));
    await page.keyboard.press("Escape");
    await expect(box).toHaveCount(0);

    await downloaded(page, assetRow(page, image.sha256).getByTestId("content-asset-download"));
    const zip = await downloaded(page, page.getByTestId("content-package-download"));
    expect(zip.subarray(0, 2).toString("latin1")).toBe("PK");
    expect(zip.includes("contents.json")).toBe(true);
    await expect(page.getByTestId("connection-error")).toHaveCount(0);
    expect(external).toEqual([]);
  });

  test("carousel: next, previous, contact sheet, and the keys in the lightbox", async ({ page, baseURL }) => {
    const external = externalHosts(page, baseURL);
    const deck = (d: Detail) => current(d).filter((a) => a.kind === "image" && a.slide_index !== null);
    const d = await find(page, (x) => deck(x).length > 1);
    test.skip(!d, "no carousel with more than one slide in this stack");
    const n = deck(d!).length;
    await openItem(page, d!);
    const at = page.getByTestId("content-slide-position");
    const shown = page.getByTestId("content-preview").getByTestId("content-preview-image");
    await expect(at).toContainText(`Slide 1 of ${n}`);
    await loaded(shown);
    const first = await shown.getAttribute("src");
    await page.getByTestId("content-slide-next").click();
    await expect(at).toContainText(`Slide 2 of ${n}`);
    await expect(shown).not.toHaveAttribute("src", first!);
    await loaded(shown);
    await page.getByTestId("content-slide-prev").click();
    await expect(shown).toHaveAttribute("src", first!);
    await expect(page.getByTestId("contact-sheet-item")).toHaveCount(n);
    await page.getByTestId("contact-sheet-item").last().click();
    await expect(at).toContainText(`Slide ${n} of ${n}`);
    await page.getByTestId("viewer-open").click();
    const box = page.getByTestId("lightbox");
    const last = await box.getAttribute("data-item");
    await page.keyboard.press("ArrowLeft");
    await expect(box).not.toHaveAttribute("data-item", last!);
    await loaded(box.getByTestId("content-preview-image"));
    expect(external).toEqual([]);
  });

  for (const kind of ["video", "audio"] as const) {
    test(`${kind} plays and seeks in place, served in byte ranges`, async ({ page, baseURL }) => {
      const external = externalHosts(page, baseURL);
      const d = await find(page, has(kind));
      test.skip(!d, `no content item with ${kind} in this stack`);
      const file = current(d!).find((a) => a.kind === kind && a.previewable)!;
      const preview = `${API}/items/${d!.content_id}/media/${file.sha256}/preview`;
      const part = await page.request.get(preview, { headers: { Range: "bytes=0-99" } });
      expect(part.status()).toBe(206);
      expect((await part.body()).length).toBe(100);
      await openItem(page, d!);
      await assetRow(page, file.sha256).getByTestId("content-asset-view").click();
      const player = page.getByTestId("content-preview").getByTestId(`content-preview-${kind}`);
      await expect(player).toHaveAttribute("src", preview);
      await plays(page, player);
      expect(external).toEqual([]);
    });
  }

  test("a text file opens as text", async ({ page }) => {
    const text = (a: Asset) => /^(text\/|application\/(json|x-subrip))/.test(a.mime_type ?? "") && a.kind !== "image";
    const d = await find(page, (x) => current(x).some(text));
    test.skip(!d, "no content item with a text file in this stack");
    const file = current(d!).find(text)!;
    const body = await get<{ text: string }>(page, `${API}/items/${d!.content_id}/media/${file.sha256}/text`);
    expect(body.text.length).toBeGreaterThan(0);
    await openItem(page, d!);
    await assetRow(page, file.sha256).getByTestId("content-asset-view").click();
    await expect(page.getByTestId("viewer-text")).toContainText(body.text.trim().split(/\r?\n/)[0].slice(0, 60), WAIT);
  });

  test("the execution opens from the item and leads back to it", async ({ page }) => {
    const d = await find(page, (x) => x.links.execution !== null);
    test.skip(!d, "no content item with an execution in this stack");
    await openItem(page, d!);
    await page.getByTestId("content-link-execution").click();
    await expect(page).toHaveURL(/\/executions\/(automation|production)\/[0-9a-f-]{36}/, WAIT);
    await expect(page.getByTestId("not-found")).toHaveCount(0);
    await page.getByTestId("ex-content").click();
    await expect(page.getByTestId("content-detail")).toHaveAttribute("data-content-id", d!.content_id, WAIT);
  });

  test("naming another client is refused on every content route", async ({ page }) => {
    const it = (await items(page)).find((x) => x.thumbnail_sha256);
    test.skip(!it, "no content item with an image in this stack");
    const id = it!.content_id;
    const media = `${API}/items/${id}/media/${it!.thumbnail_sha256}`;
    for (const path of [`${API}/items`, `${API}/items/${id}`, `${API}/lifecycle/${id}`, `${media}/preview`, `${media}/download`, `${media}/text`, `${API}/items/${id}/package/download`, `${API}/requests`]) {
      const r = await page.request.get(`${path}?tenant_id=${OTHER}`);
      expect([path, r.status(), ((await r.json()) as { error_code: string }).error_code]).toEqual([path, 403, "SCOPE_DENIED"]);
    }
  });
});

// ---- the portals of signed-in people ---------------------------------------------------------------------------------
/** A page in its own browser context, signed in at the loopback development identity provider, or why it is not. */
async function signedIn(browser: Browser, baseURL: string | undefined, user: string, tenant: string, brand: string | null): Promise<{ page: Page } | { why: string }> {
  const page = await (await browser.newContext({ baseURL })).newPage();
  const why = await signInOn(page, user, tenant, brand);
  return why ? { why } : { page };
}

/** Signs this page in; null when done, otherwise the reason. */
async function signInOn(page: Page, user: string, tenant: string, brand: string | null): Promise<string | null> {
  await page.goto("/session");
  const status = await page.request.get("/api/auth/status");
  if (!status.ok() || ((await status.json()) as { login_available?: boolean }).login_available !== true) return "no identity provider is configured (./dev.sh idp up)";
  const start = await page.request.post("/api/auth/login", { data: { redirect_uri: new URL("/auth/callback", page.url()).href, tenant_id: tenant, brand_id: brand } });
  if (!start.ok()) return `the sign-in start was refused (HTTP ${start.status()})`;
  const url = String(((await start.json()) as { authorization_url: string }).authorization_url);
  if (!["127.0.0.1", "localhost"].includes(new URL(url).hostname)) return "the identity provider is not the loopback development provider";
  await page.goto(`${url}&login_hint=${user}`);
  const cb = page.getByTestId("auth-callback");
  await expect(cb).not.toHaveAttribute("data-state", /idle|working/, WAIT);
  return (await cb.getAttribute("data-state")) === "done" ? null : `${user} is not seeded (./dev.sh idp seed)`;
}

test("client portal: the same item without internal fields, and another client's item does not exist", async ({ page: team, browser, baseURL }) => {
  test.setTimeout(240_000);
  const viewer = await signedIn(browser, baseURL, VIEWER, TENANT, BRAND);
  test.skip("why" in viewer, "why" in viewer ? viewer.why : "");
  const { page } = viewer as { page: Page };
  const external = externalHosts(page, baseURL);
  const it = (await items(page)).find((x) => x.thumbnail_sha256);
  test.skip(!it, "the read-only account has no content item with an image");
  const id = it!.content_id;

  const asViewer = await get<Detail>(page, `${API}/items/${id}`);
  expect([asViewer.about.internal, asViewer.costs, asViewer.links.execution, asViewer.links.production_run]).toEqual([null, null, null, null]);
  const asTeam = await team.request.get(`${API}/items/${id}`); // the same item, read by the client's team
  if (asTeam.ok()) expect(((await asTeam.json()) as Detail).about.internal).not.toBeNull();

  await openItem(page, it!);
  await assetRow(page, current(asViewer).find((a) => a.kind === "image" && a.previewable)!.sha256).getByTestId("content-asset-view").click();
  await loaded(page.getByTestId("content-preview").getByTestId("content-preview-image"));
  await expect(page.getByTestId("lifecycle")).toBeVisible(WAIT);
  await expect(page.getByTestId("content-about")).toBeVisible();
  for (const x of ["content-research", "content-agents", "content-providers", "content-costs", "content-link-execution", "content-link-run"]) await expect(page.getByTestId(x)).toHaveCount(0);
  await expect(page.getByTestId("content-action-approve-button")).toBeDisabled();
  await downloaded(page, page.getByTestId("content-package-download"));
  expect(external).toEqual([]);
  expect((await page.request.get(`${API}/items?tenant_id=${OTHER}`)).status()).toBe(403);

  // a real item of another client, found by a Super Admin, is "not found" for this client: item, files, archive, lifecycle
  const operator = (await get<{ operator_tenant_id: string }>(page, "/api/sandbox/portal/me")).operator_tenant_id;
  const admin = await signedIn(browser, baseURL, "dev-platform-admin", operator, null);
  const foreign = "page" in admin ? (await items(admin.page)).find((x) => x.tenant_id !== TENANT && x.thumbnail_sha256) : undefined;
  test.skip(!foreign, "why" in admin ? `the part about another client's item did not run: ${admin.why}` : "the part about another client's item did not run: no other client has an item with an image");
  const media = `${API}/items/${foreign!.content_id}/media/${foreign!.thumbnail_sha256}`;
  for (const path of [`${API}/items/${foreign!.content_id}`, `${API}/lifecycle/${foreign!.content_id}`, `${media}/preview`, `${media}/download`, `${media}/text`, `${API}/items/${foreign!.content_id}/package/download`]) {
    expect([path, (await page.request.get(path)).status()]).toEqual([path, 404]);
  }
  await page.goto(`/content/${foreign!.content_id}`);
  await expect(page.getByTestId("not-found").first()).toBeVisible(WAIT);
  await expect(page.getByTestId("content-detail")).toHaveCount(0);
});
