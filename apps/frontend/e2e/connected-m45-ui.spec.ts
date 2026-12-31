/**
 * Mission 45: what both dashboards share: the menu on a narrow screen, what a client's people never read (the AI
 * services of the platform and the pages about the installation), and a start page whose parts fail one by one.
 */
import { expect, test } from "@playwright/test";
import { JOINED, joinMenu, tabsFor } from "../src/lib/joined";
import { portalNav } from "../src/lib/portal";
import { m41Gets, portalMe } from "./fixtures/m41-backend";
import { CTX_EDITOR, err, installM37, m37Gets } from "./fixtures/m37-backend";
import { ESTIMATE, PREFS, PROPOSAL, setting, studioGets } from "./fixtures/studio";

const SERVICES = /heygen|eleven ?labs|openai|cloudinary/i;

test.describe("the menu at 390 px", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("opens over the page with names, takes the focus, and closes by Escape, by the page beside it and by a choice", async ({ page }) => {
    await installM37(page, m41Gets("editor"));
    await page.goto("/");
    const nav = page.getByRole("navigation", { name: "Primary" });
    const button = page.getByTestId("menu-button");
    await expect(nav).toBeHidden();
    await expect(button).toHaveAttribute("aria-expanded", "false");
    await button.click();
    await expect(nav.getByRole("link", { name: "Approvals" })).toBeVisible();
    await expect(nav.getByRole("link", { name: "Overview" })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(nav).toBeHidden();
    await expect(button).toBeFocused();
    await button.click();
    await page.mouse.click(195, 60); // the page above the menu
    await expect(nav).toBeHidden();
    await button.click();
    await nav.getByRole("link", { name: "Approvals" }).click();
    await expect(page).toHaveURL(/\/approvals$/);
    await expect(nav).toBeHidden();
  });

  test("the start page fits its width", async ({ page }) => {
    await installM37(page, m41Gets("editor"));
    await page.goto("/");
    await expect(page.getByTestId("made-trend")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
  });
});

test.describe("what a client's people do not read", () => {
  test("pages about the installation are not opened and ask for nothing", async ({ page }) => {
    const log = await installM37(page, m41Gets("editor"));
    for (const path of ["/providers", "/health", "/spend", "/platform/readiness", "/platform/guardian", "/platform/guardian/links", "/platform/guardian/queue", "/platform/guardian/renewals"]) {
      await page.goto(path);
      await expect(page.getByTestId("portal-guard"), path).toHaveAttribute("data-mode", "block");
      await expect(page.getByTestId("portal-guard")).toContainText("platform team");
    }
    expect(log.calls.filter((c) => /^(providers|spend|watchdog|guardian|platform|youtube|whatsapp|media\/workers)/.test(c.path))).toEqual([]);
  });

  test("the studio names a service by what it does; a Super Admin keeps the names", async ({ page }) => {
    await installM37(page, { ...m37Gets(CTX_EDITOR), ...studioGets(), "portal/me": portalMe("editor") });
    await page.goto("/avatar-studio/preferences");
    await expect(page.getByTestId("portal-label")).toBeVisible();
    await expect(page.getByTestId("studio-preferences")).toContainText("Presenter");
    expect(PREFS.settings.length).toBeGreaterThan(0);
    await expect(page.locator("main")).not.toContainText(SERVICES);
    await page.goto("/avatar-studio/engines");
    await expect(page.getByTestId("studio-tabs").getByRole("link", { name: "Budget" })).toHaveAttribute("aria-current", "page");
    await expect(page.getByTestId("test-mode")).toBeVisible();
    await expect(page.getByTestId("engines")).toHaveCount(0);
    await expect(page.locator("main")).not.toContainText(SERVICES);
    await installM37(page, { ...m37Gets(CTX_EDITOR), ...studioGets() }); // whose portal it is is not known: the console
    await page.goto("/avatar-studio/engines");
    await expect(page.getByTestId("engines")).toContainText(SERVICES);
  });

  for (const [width, height] of [[1440, 900], [390, 844]] as const)
    test(`at ${width} px the studio asks for no engine list and no price for a client, and shows none`, async ({ page }) => {
      await page.setViewportSize({ width, height });
      const refused: string[] = [];
      page.on("response", (r) => (r.status() >= 400 && r.url().includes("/api/sandbox/studio/") ? refused.push(r.url()) : undefined));
      // what the server sends to somebody signed in for a client: no amount, no price, no supplier beside it
      const estimate = {
        ...ESTIMATE, amounts_visible: false, expected_microcredits: null, highest_microcredits: null, expected_usd: null, highest_usd: null, complete: null, not_known: [], not_confirmed: [],
        lines: ESTIMATE.lines.map((l) => ({ ...l, unit: "second", price: null, provider_id: null, engine: "avatar_6", expected_microcredits: null, highest_microcredits: null })),
      };
      const proposal = { ...PROPOSAL, engine: { ...PROPOSAL.engine, provider_id: null } };
      const kept = {
        selection_id: "5d1c9a10-58a8-4a59-9c5e-2f6b2c1f9a10", tenant_id: "fx-client-a", brand_id: "fx-brand-a", execution_id: null, automation_id: null, account_id: null, mode: "automatic", status: "CHOSEN", simulated: true,
        avatar_provider: "heygen", avatar_id: "look_b", voice_provider: "elevenlabs", voice_id: "v_a", presenter_engine: "avatar_6", supersedes: null, made_by: "fx-editor", made_by_human: true, created_at: "2026-12-21T10:00:00.000Z", ask: { language: "en", content_format: "youtube_short" }, result: proposal,
      };
      const gets: Record<string, unknown> = {
        ...m37Gets(CTX_EDITOR), ...studioGets(), "portal/me": portalMe("editor"), "studio/selections": { tenant_id: "fx-client-a", brand_id: "fx-brand-a", items: [kept], total: 1, limit: 10, offset: 0 },
        "studio/preferences": { ...PREFS, settings: [...PREFS.settings, setting("speech_model", "Speech model", { value: "eleven_v3", options: ["automatic", "eleven_v3"] })] },
      };
      const log = await installM37(page, gets, (c) =>
        c.path === "studio/engines" || c.path === "studio/speech-models" ? { status: 403, body: { error_code: "PLATFORM_ONLY", message: "kept by the platform team" } }
          : c.path === "studio/recommend" ? { body: proposal } : c.path === "studio/estimate" ? { body: estimate } : undefined);
      await page.goto("/avatar-studio/engines");
      await expect(page.getByTestId("test-mode")).toBeVisible();
      await expect(page.getByTestId("engines")).toHaveCount(0);
      await expect(page.getByTestId("models")).toHaveCount(0);
      await page.goto("/avatar-studio/plan");
      await page.getByTestId("plan-work").click();
      const parts = page.getByTestId("estimate-parts");
      await expect(parts.getByTestId("estimate-line")).toHaveCount(ESTIMATE.lines.length);
      await expect(parts).toContainText("30 seconds");
      await expect(page.getByTestId("estimate")).toHaveCount(0);
      await expect(page.getByTestId("plan-result")).toContainText("Look B");
      await expect(parts).not.toContainText(/USD|\$|price|undefined|null/i);
      await expect(page.locator("main")).not.toContainText(SERVICES);
      await page.getByTestId("selection-override").click();
      const dialog = page.getByTestId("override-dialog");
      await expect(dialog.getByLabel("Speech model").locator("option")).toHaveText(["Keep", "Automatic", "Version 3"]); // what was opened to this client
      await expect(dialog).not.toContainText(SERVICES);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
      expect(refused).toEqual([]);
      expect(log.calls.filter((c) => /^studio\/(engines|speech-models)/.test(c.path))).toEqual([]);
    });

  test("the menu of a client is a short, fixed list", () => {
    const nav = portalNav("client");
    expect(nav.filter((g) => !g.folded).flatMap((g) => g.items).length).toBeLessThanOrEqual(20);
    expect(nav.flatMap((g) => g.items).length).toBeLessThanOrEqual(68); // with the pages behind tabs (68: the company research of Mission 48 as a tab of the knowledge; the page of trading signals of Mission 47 as a tab of the content; credit records and content from the calendar as tabs; overviews and questions; playlists; Training Center and feedback; own plan and data; references and ratings; sources, guides and competitors; corrections, quality, search figures, selections; what steers a piece, how the work runs); what is read as a menu is the next line
    expect(joinMenu(nav).flatMap((g) => g.items).length).toBeLessThanOrEqual(26);
  });
});

test.describe("pages about one subject", () => {
  const hrefs = (groups: ReturnType<typeof portalNav>) => groups.flatMap((g) => g.items.map((i) => i.href));

  test("no page is lost: each one is an entry of the menu or a tab of one", () => {
    for (const kind of ["super_admin", "client", "client_viewer"] as const) {
      const all = portalNav(kind);
      const menu = hrefs(joinMenu(all));
      for (const h of hrefs(all)) expect(menu.includes(h) || menu.includes(tabsFor(all, h!)?.pages[0].href), `${kind} ${h}`).toBe(true);
      expect(new Set(menu).size).toBe(menu.length);
    }
    expect(joinMenu(portalNav("super_admin")).flatMap((g) => g.items).length).toBeLessThanOrEqual(38);
    // every page of a set is found under one row of tabs only, in every navigation
    for (const kind of ["super_admin", "client", "client_viewer"] as const) {
      const rows = new Map(JOINED.flatMap((j) => j.pages).map((p) => tabsFor(portalNav(kind), p.href)).filter((t) => t !== null).map((t) => [t.label, t.pages.map((p) => p.href)]));
      const all = [...rows.values()].flat();
      expect(new Set(all).size, kind).toBe(all.length);
    }
  });

  test("tabs show only what the account may open, and none stay for a page on its own", () => {
    expect(tabsFor(portalNav("client"), "/plan")?.pages.map((p) => p.href)).toEqual(["/plan", "/credits", "/spending", "/my-data"]); // the other money pages are the platform's
    // drafts for the team: a client's reader does not have them in the menu
    for (const kind of ["client", "super_admin"] as const) expect(tabsFor(portalNav(kind), "/content")?.pages.map((p) => p.href)).toContain("/content/posts");
    expect(tabsFor(portalNav("client_viewer"), "/content")?.pages.map((p) => p.href)).toEqual(["/content", "/content/requests", "/content/published", "/content/corrections"]);
    expect(tabsFor(portalNav("super_admin"), "/platform/clients/fx-client-a")).toBeNull();
    expect(tabsFor(portalNav("super_admin"), "/budget")?.active).toBe("/budget");
    // what the agents know and are told is one subject for the platform; a client has its own knowledge only
    expect(tabsFor(portalNav("super_admin"), "/platform/library")).toMatchObject({ label: "Intelligence", active: "/platform/library" });
    expect(tabsFor(portalNav("super_admin"), "/learning")?.label).toBe("Intelligence");
    expect(tabsFor(portalNav("client"), "/learning")?.label).toBe("Memory & Learning");
    expect(tabsFor(portalNav("client"), "/intelligence/sources")?.label).toBe("Knowledge");
    expect(tabsFor(portalNav("client"), "/intelligence/feed")?.pages.some((p) => p.href.startsWith("/platform/"))).toBe(false);
  });

  test("a tab opens its page, the menu keeps its entry marked and the browser tab names the page", async ({ page }) => {
    await installM37(page, m41Gets("editor"));
    await page.goto("/content");
    const tabs = page.getByTestId("page-tabs");
    await expect(tabs.getByRole("link", { name: "All content" })).toHaveAttribute("aria-current", "page");
    await tabs.getByRole("link", { name: "Published" }).click();
    await expect(page).toHaveURL(/\/content\/published$/);
    await expect(tabs.getByRole("link", { name: "Published" })).toHaveAttribute("aria-current", "page");
    await expect(page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Content", exact: true })).toHaveAttribute("aria-current", "page");
    await expect(page).toHaveTitle("Published Library · Brain Nexus");
  });
});

test("start page: one failed part shows its own error, and its second try brings it back", async ({ page }) => {
  let down = true;
  await installM37(page, m41Gets("editor"), (c) => (down && c.path === "command-overview" ? err(500, "INTERNAL", "fixture failure") : undefined));
  await page.goto("/");
  await expect(page.getByTestId("command-state")).toContainText("fixture failure");
  await expect(page.getByTestId("activity-review").getByTestId("content-row")).toHaveCount(1);
  down = false;
  await page.getByTestId("command-state").getByRole("button", { name: "Try again" }).click();
  await expect(page.getByTestId("figure-made")).toContainText("6");
});

test("the browser tab has an icon, and a page asks for no file that is missing", async ({ page, request }) => {
  await installM37(page, m41Gets("editor"));
  await page.goto("/");
  const icon = await page.locator('link[rel="icon"]').first().getAttribute("href");
  const r = await request.get(String(icon));
  expect([r.status(), r.headers()["content-type"]]).toEqual([200, "image/svg+xml"]);
});
