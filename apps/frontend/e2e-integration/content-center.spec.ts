import { expect, test, type Page } from "@playwright/test";

/**
 * Mission 41 lane A (operator-approved, beyond RC4) against the live local sandbox stack (Connected Sandbox Mode,
 * the default dev principal `sandbox-operator`: publisher + sandbox_approver in tenant-synthetic-1 / brand-synthetic-a,
 * a client team member, so the client portal). Read-only: nothing is created, decided, published or spent. Every
 * response passes the BFF wire contract (a violation renders connection-error). Run centrally after the merge.
 */
const TENANT = "tenant-synthetic-1";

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

test("client portal: the shell, the navigation without platform administration and the content overview on the home page", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/");
  await expect(page.getByTestId("mode-indicator")).toContainText("Connected Sandbox Mode");
  await expect(page.getByTestId("portal-label")).toContainText("Client portal", { timeout: 15_000 });
  await expect(page.getByTestId("portal-indicator")).toContainText(TENANT);
  const nav = page.getByRole("navigation", { name: "Primary" });
  await expect(nav).toHaveAttribute("data-portal", "client");
  await expect(nav.locator('a[href="/platform"], a[href^="/platform/"]')).toHaveCount(0);
  await expect(nav.getByRole("link", { name: "Content Command Center" })).toHaveAttribute("href", "/content");
  await expect(page.getByTestId("content-kpis")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("content-kpi-performance")).toContainText("not reported");
  await expect(page.getByTestId("content-kpi-published")).toContainText("live publishing is OFF");
  await expect(page.getByTestId("kpi-grid")).toBeVisible(); // the console dashboard stays for the client's team
  await expect(page.getByTestId("loading-state")).toHaveCount(0, { timeout: 15_000 });
  await expect(page.getByTestId("connection-error")).toHaveCount(0);
  expect(external).toEqual([]);
});

test("the backend decides the portal and the client scope, not the console", async ({ page }) => {
  await loopbackOnly(page);
  await page.goto("/content");
  const me = await page.request.get("/api/sandbox/portal/me");
  expect(me.status()).toBe(200);
  const body = (await me.json()) as Json;
  expect([body.portal, body.tenant_id, body.platform_role]).toEqual(["client", TENANT, null]);
  const other = await page.request.get("/api/sandbox/content/items?tenant_id=tenant-synthetic-2");
  expect(other.status()).toBe(403);
  expect(((await other.json()) as Json).error_code).toBe("SCOPE_DENIED");
  expect((await page.request.get("/api/sandbox/platform/clients")).status()).toBe(403);
  await page.goto("/platform/clients");
  await expect(page.getByTestId("portal-guard")).toContainText("Super Admin portal", { timeout: 15_000 });
  await expect(page.getByTestId("portal-guard")).toHaveAttribute("data-mode", "block"); // the refusal itself is the 403 above
});

test("Content Command Center: list, status chips and an item's detail tabs from the backend", async ({ page }) => {
  test.setTimeout(90_000);
  const external = await loopbackOnly(page);
  await page.goto("/content");
  await expect(page.getByTestId("content-table").or(page.getByTestId("content-empty"))).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId("content-status-chips").getByRole("button")).toHaveCount(14);
  await expect(page.getByTestId("connection-error")).toHaveCount(0);
  const rows = page.getByTestId("content-row");
  if ((await rows.count()) === 0) {
    await expect(page.getByTestId("content-empty")).toContainText("No content yet");
    expect(external).toEqual([]);
    return;
  }
  // scheduled is never shown as published
  for (const r of await page.locator("[data-testid=content-row][data-status=scheduled] [data-testid=content-row-status]").all()) await expect(r).not.toHaveClass(/badge-ok/);
  await rows.first().getByTestId("content-row-link").click();
  await expect(page.getByTestId("content-detail")).toBeVisible({ timeout: 20_000 });
  for (const tab of ["preview", "script", "timeline", "quality", "versions", "history"]) {
    await page.getByTestId(`content-tab-${tab}`).click();
    await expect(page.getByTestId(`content-panel-${tab}`)).toBeVisible();
  }
  await page.getByTestId("content-tab-timeline").click();
  expect(await page.getByTestId("content-phase").count()).toBeGreaterThan(0);
  await expect(page.getByTestId("content-publication")).toBeVisible();
  await expect(page.getByTestId("content-actions")).toBeVisible();
  await expect(page.getByTestId("connection-error")).toHaveCount(0);
  expect(external).toEqual([]);
});

test("media of an item: hash-addressed previews with Range through the BFF; an unrecorded hash is not found", async ({ page }) => {
  await loopbackOnly(page);
  await page.goto("/content");
  const list = await page.request.get("/api/sandbox/content/items?limit=100");
  expect(list.status()).toBe(200);
  const items = ((await list.json()) as { items: { content_id: string; thumbnail_sha256: string | null }[] }).items;
  const withMedia = items.find((i) => i.thumbnail_sha256);
  test.skip(!withMedia, "no content item with media in the sandbox yet (start a production run first)");
  const base = `/api/sandbox/content/items/${withMedia!.content_id}/media`;
  const part = await page.request.get(`${base}/${withMedia!.thumbnail_sha256}/preview`, { headers: { Range: "bytes=0-15" } });
  expect(part.status()).toBe(206);
  expect((await part.body()).length).toBe(16);
  expect((await page.request.get(`${base}/${"0".repeat(64)}/preview`)).status()).toBe(404);
});

test("Published Library: an honest empty state while live publishing is OFF", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/content/published");
  await expect(page.getByTestId("published-empty")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("published-empty")).toContainText(/publish/i);
  await expect(page.getByTestId("published-not-publications")).toContainText("prepared schedule(s)");
  await expect(page.getByTestId("connection-error")).toHaveCount(0);
  expect(external).toEqual([]);
});
