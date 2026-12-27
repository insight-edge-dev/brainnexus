import { expect, test, type Browser, type Page } from "@playwright/test";

/**
 * Mission 41 lane I (operator instruction 2026-12-24; development only): both portals through a real browser sign-in
 * against the DEVELOPMENT-ONLY loopback OIDC provider (`./dev.sh idp up`, memberships from `./dev.sh idp seed`).
 *
 * - Super Admin: `dev-platform-admin` signs in from /session with "Sign in to the Super Admin workspace" (tenant-wide,
 *   the platform operator tenant the backend reports), picks itself on the provider's user list, and gets the
 *   Super Admin portal: the platform pages render the backend's own answers.
 * - Client portal, read-only: `dev-client-viewer` signs in to the client brand and gets the viewer layout; platform
 *   administration is refused by the backend and shown as not permitted.
 *
 * Skips with a reason when the backend reports no identity provider, the provider is not the loopback dev provider,
 * or the identities are not seeded. Every identity is synthetic; nothing leaves 127.0.0.1.
 */
const TENANT = "tenant-synthetic-1";
const BRAND = "brand-synthetic-a";

type Json = Record<string, unknown>;

async function loopbackOnly(page: Page): Promise<string[]> {
  const external: string[] = [];
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.hostname === "127.0.0.1" || url.hostname === "localhost") return route.continue();
    external.push(url.href);
    return route.abort();
  });
  return external;
}

function callback(page: Page): string {
  return new URL("/auth/callback", page.url() && page.url() !== "about:blank" ? page.url() : (test.info().project.use.baseURL ?? "http://127.0.0.1:3100")).href;
}

async function devIdpOrSkip(page: Page): Promise<void> {
  const st = await page.request.get("/api/auth/status");
  const status = st.ok() ? ((await st.json()) as Json) : {};
  test.skip(status.login_available !== true, "no identity provider configured (./dev.sh idp up, then restart the backend)");
  const start = await page.request.post("/api/auth/login", { data: { redirect_uri: callback(page), tenant_id: TENANT, brand_id: null } });
  test.skip(!start.ok(), `login start refused (HTTP ${start.status()})`);
  const url = String(((await start.json()) as Json).authorization_url ?? "");
  const host = new URL(url).hostname;
  test.skip(host !== "127.0.0.1" && host !== "localhost", "the configured identity provider is not the loopback dev provider");
  const listing = await (await page.request.get(url)).text();
  test.skip(!listing.includes("DEVELOPMENT ONLY"), "the configured identity provider is not the dev provider");
  test.skip(!listing.includes("dev-platform-admin") || !listing.includes("dev-client-viewer"), "this dev provider predates Mission 41 lane I (restart it: ./dev.sh idp stop && ./dev.sh idp up)");
}

async function newPage(browser: Browser, baseURL: string | undefined): Promise<{ page: Page; external: string[] }> {
  const ctx = await browser.newContext({ baseURL });
  const page = await ctx.newPage();
  const external = await loopbackOnly(page);
  await page.goto("/session");
  return { page, external };
}

/** The areas of the menu and the address of every page in it; an empty or unfinished menu is a failure, never "nothing forbidden in it". */
async function menu(page: Page): Promise<{ areas: string[]; pages: string[] }> {
  const nav = page.locator("nav[aria-label=Primary]");
  await expect(nav).toBeVisible({ timeout: 15_000 });
  await expect(nav.locator('li[data-area="overview"]')).toBeVisible({ timeout: 20_000 });
  await expect(nav.getByRole("status")).toHaveCount(0);
  return {
    areas: await nav.locator("li[data-area]").evaluateAll((all) => all.map((e) => e.getAttribute("data-area") ?? "")),
    pages: await nav.locator("a").evaluateAll((all) => all.map((e) => new URL((e as HTMLAnchorElement).href).pathname)),
  };
}

test("Super Admin: dev-platform-admin signs in through the browser and gets the platform portal from the backend", async ({ browser, baseURL }) => {
  test.setTimeout(180_000);
  const { page, external } = await newPage(browser, baseURL);
  await devIdpOrSkip(page);
  await page.goto("/session");
  const btn = page.getByTestId("auth-sign-in-platform");
  await expect(btn).toBeEnabled({ timeout: 20_000 });
  const operatorTenant = await btn.getAttribute("data-tenant");
  expect(operatorTenant).toBeTruthy();
  await btn.click();
  const pick = page.locator("a[data-user=dev-platform-admin]");
  await expect(pick, "the dev provider lists the synthetic Super Admin").toBeVisible({ timeout: 20_000 });
  await pick.click();
  const cb = page.getByTestId("auth-callback");
  await expect(cb).not.toHaveAttribute("data-state", /idle|working/, { timeout: 20_000 });
  test.skip((await cb.getAttribute("data-state")) !== "done", "dev-platform-admin is not seeded in the operator tenant (./dev.sh idp seed)");

  const session = (await (await page.request.get("/api/auth/session")).json()) as Json;
  expect(session.roles).toEqual(["platform_admin"]);
  expect(session.mfa).toBe(true);
  const me = (await (await page.request.get("/api/sandbox/portal/me")).json()) as Json;
  expect(me.portal).toBe("super_admin");
  expect(me.platform_role).toBe("platform_admin");
  expect(me.tenant_id).toBe(operatorTenant);

  await page.goto("/");
  await expect(page.getByTestId("portal-label")).toHaveAttribute("data-portal", "super_admin", { timeout: 20_000 });
  const owner = await menu(page);
  expect(owner.areas).toEqual(expect.arrayContaining(["overview", "brands", "live", "decisions", "incidents", "settings"]));
  expect(owner.pages).toEqual(expect.arrayContaining(["/platform", "/platform/clients"]));

  // the platform pages render the backend's own answers, never a refusal or a connection error
  const clients = await page.request.get("/api/sandbox/platform/clients");
  expect(clients.status()).toBe(200);
  const items = (((await clients.json()) as Json).items ?? []) as { tenant_id: string }[];
  await page.goto("/platform/clients");
  await expect(page.getByTestId("access-denied")).toHaveCount(0);
  await expect(page.getByTestId("connection-error")).toHaveCount(0);
  if (items.length > 0) {
    await expect(page.getByTestId("clients-table")).toBeVisible({ timeout: 20_000 });
    await expect(page.locator(`[data-testid=client-row][data-tenant="${items[0].tenant_id}"]`)).toBeVisible();
  }
  await page.goto("/platform");
  await expect(page.getByTestId("platform-kpis")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId("access-denied")).toHaveCount(0);
  await page.goto("/platform/readiness");
  await expect(page.locator("main h1").first()).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId("access-denied")).toHaveCount(0);

  // sign out: the session ends and the console falls back to the development principal (not a platform admin)
  await page.goto("/session");
  await page.getByTestId("auth-sign-out").click();
  await expect.poll(async () => (await page.request.get("/api/auth/session")).status(), { timeout: 20_000 }).toBe(401);
  const after = (await (await page.request.get("/api/sandbox/portal/me")).json()) as Json;
  expect(after.platform_role).not.toBe("platform_admin");
  expect(external).toEqual([]);
});

test("Client portal (read-only): dev-client-viewer signs in to the client brand; platform administration is refused", async ({ browser, baseURL }) => {
  test.setTimeout(150_000);
  const { page, external } = await newPage(browser, baseURL);
  await devIdpOrSkip(page);
  const r = await page.request.post("/api/auth/login", { data: { redirect_uri: callback(page), tenant_id: TENANT, brand_id: BRAND } });
  expect(r.ok()).toBeTruthy();
  const url = String(((await r.json()) as Json).authorization_url);
  await page.goto(`${url}&login_hint=dev-client-viewer`);
  const cb = page.getByTestId("auth-callback");
  await expect(cb).not.toHaveAttribute("data-state", /idle|working/, { timeout: 20_000 });
  test.skip((await cb.getAttribute("data-state")) !== "done", "dev-client-viewer is not seeded (./dev.sh idp seed)");

  const me = (await (await page.request.get("/api/sandbox/portal/me")).json()) as Json;
  expect(me.portal).toBe("client");
  expect(me.client_role).toBe("client_viewer");
  expect(me.tenant_id).toBe(TENANT);

  await page.goto("/");
  await expect(page.getByTestId("portal-label")).toHaveAttribute("data-portal", "client_viewer", { timeout: 20_000 });
  const client = await menu(page);
  expect(client.areas).toEqual(expect.arrayContaining(["overview", "content", "settings"]));
  for (const internal of ["brands", "live", "decisions", "incidents", "intelligence"]) expect(client.areas).not.toContain(internal);
  expect(client.pages).toContain("/content");
  expect(client.pages.filter((p) => /^\/(platform|providers|admin)(\/|$)/.test(p))).toEqual([]);

  // the content list is the client's own backend list
  const list = await page.request.get("/api/sandbox/content/items?limit=20");
  expect(list.status()).toBe(200);
  await page.goto("/content");
  await expect(page.getByTestId("connection-error")).toHaveCount(0);

  // platform administration: refused by the backend and shown as not permitted. A client principal is refused before
  // any route check (deny-by-default for client principals on endpoints that are not client-readable: 403 FORBIDDEN),
  // so the platform-admin check (PLATFORM_ADMIN_REQUIRED) is never reached; the page opens nothing of it.
  const refused = await page.request.get("/api/sandbox/platform/clients");
  expect(refused.status()).toBe(403);
  const code = String(((await refused.json()) as Json).error_code ?? "");
  expect(["FORBIDDEN", "PLATFORM_ADMIN_REQUIRED"]).toContain(code);
  await page.goto("/platform/clients");
  await expect(page.getByTestId("portal-guard")).toHaveAttribute("data-mode", "block", { timeout: 20_000 });
  // a team-only surface is refused for a read-only client account
  expect((await page.request.get("/api/sandbox/approvals")).status()).toBe(403);

  await page.goto("/session");
  await page.getByTestId("auth-sign-out").click();
  await expect.poll(async () => (await page.request.get("/api/auth/session")).status(), { timeout: 20_000 }).toBe(401);
  expect(external).toEqual([]);
});
