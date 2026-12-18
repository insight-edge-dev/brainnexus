import { expect, test, type Page } from "@playwright/test";

/** Connected Sandbox Mode against the live local FastAPI backend (synthetic data). */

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

test("connected mode indicator and backend health on dashboard", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/");
  await expect(page.getByTestId("mode-indicator")).toContainText("Connected Sandbox Mode");
  await expect(page.getByTestId("offline-demo-indicator")).toHaveCount(0);
  await expect(page.getByTestId("loading-state")).toHaveCount(0, { timeout: 15_000 });
  const error = page.getByTestId("connection-error");
  expect(await error.count()).toBe(0);
  await expect(page.getByTestId("backend-health")).toContainText("database ok");
  await expect(page.getByTestId("backend-health")).toContainText("Temporal");
  await expect(page.getByTestId("actor-context")).toContainText("sandbox-operator");
  await expect(page.getByTestId("scope-validation")).toContainText("scope validation: PASSED");
  await expect(page.getByTestId("brand-list")).toContainText("Brand A (synthetic)");
  await expect(page.getByTestId("approvals-waiting")).toContainText("pending");
  expect(external).toEqual([]);
});

test("connected platforms come from /sandbox/v1/channels (19 rows, live OFF)", async ({ page }) => {
  await page.goto("/platforms");
  await expect(page.getByTestId("mode-indicator")).toContainText("Connected Sandbox Mode");
  await expect(page.getByTestId("platform-row")).toHaveCount(19, { timeout: 15_000 });
  await expect(page.locator("[data-testid=platform-row][data-platform=whatsapp]")).toHaveCount(7);
  await expect(page.locator("[data-testid=platform-row][data-platform=youtube]")).toHaveCount(3);
  const live = page.getByTestId("live-publish-control");
  await expect(live).toHaveCount(19);
  for (const b of await live.all()) await expect(b).toBeDisabled();
});

test("connected approvals come from /sandbox/v1/approvals with HOLD signal", async ({ page }) => {
  await page.goto("/approvals");
  await expect(page.getByTestId("approval-row")).toHaveCount(3, { timeout: 15_000 });
  const signal = page.locator("[data-testid=approval-row][data-kind=signal]");
  await expect(signal).toHaveCount(1);
  await expect(signal.getByTestId("hold-badge")).toHaveText("HOLD");
  for (const b of await page.getByTestId("approve-button").all()) await expect(b).toBeDisabled();
});

test("connected spend page shows cap 0 and synthetic provider rows", async ({ page }) => {
  await page.goto("/spend");
  await expect(page.getByTestId("spend-cap")).toContainText("0 INR", { timeout: 15_000 });
  await expect(page.getByTestId("real-calls")).toHaveText("ALL DENIED");
  await expect(page.getByTestId("provider-row")).toHaveCount(2);
  await expect(page.getByRole("table").getByTestId("synthetic-label")).toHaveCount(2);
});

test("backend unavailable shows visible connection error with retry (no mock fallback)", async ({ page }) => {
  await page.route("**/api/sandbox/**", (route) => route.abort());
  await page.goto("/platforms");
  await expect(page.getByTestId("connection-error")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("connection-error")).toContainText("Connection error");
  await expect(page.getByTestId("retry-button")).toBeVisible();
  // No mock rows are shown when the backend call fails.
  await expect(page.getByTestId("platform-row")).toHaveCount(0);
  await page.unroute("**/api/sandbox/**");
  await page.getByTestId("retry-button").click();
  await expect(page.getByTestId("platform-row")).toHaveCount(19, { timeout: 15_000 });
});

test("backend token is not exposed in the browser DOM or page source", async ({ page }) => {
  const token = process.env.BN_SANDBOX_API_TOKEN;
  test.skip(!token, "BN_SANDBOX_API_TOKEN not passed to the test process");
  const res = await page.goto("/");
  const html = (await res?.text()) ?? "";
  const dom = await page.locator("body").innerHTML();
  expect(html.includes(token!)).toBe(false);
  expect(dom.includes(token!)).toBe(false);
});
