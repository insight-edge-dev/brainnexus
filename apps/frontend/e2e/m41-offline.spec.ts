/**
 * Mission 41 lane A in Offline Demo Mode: the Content Command Center pages exist, show no sample data (they need the
 * backend), and the console navigation and dashboard stay as they were (no portal is known offline).
 */
import { expect, test } from "@playwright/test";

const CID = "pr-0b0f7d4e-58a8-4a59-9c5e-2f6b2c1f9a10";

test("offline: content pages explain that they need Connected Sandbox Mode; no request leaves the browser", async ({ page }) => {
  const api: string[] = [];
  page.on("request", (r) => {
    if (new URL(r.url()).pathname.startsWith("/api/")) api.push(r.url());
  });
  for (const path of ["/content", "/content/published", `/content/${CID}`]) {
    await page.goto(path);
    await expect(page.getByTestId("connected-only"), path).toBeVisible();
    await expect(page.getByTestId("portal-guard")).toHaveCount(0);
  }
  expect(api).toEqual([]);
});

test("offline: the console navigation lists the Command Center and the Published Library; the dashboard is unchanged", async ({ page }) => {
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Primary" });
  await expect(nav).toHaveAttribute("data-portal", "console");
  await expect(nav.getByRole("link", { name: "Content Command Center" })).toHaveAttribute("href", "/content");
  await expect(nav.getByRole("link", { name: "Published Library" })).toHaveAttribute("href", "/content/published");
  await expect(nav.locator('a[href="/platform/clients"]')).toHaveCount(1); // no portal offline: the full console
  await expect(page.getByTestId("portal-label")).toHaveCount(0);
  await expect(page.getByTestId("portal-indicator")).toHaveCount(0);
  await expect(page.getByTestId("home-content")).toHaveCount(0);
  await expect(page.getByText("Offline demonstration: sample data, system not connected")).toBeVisible();
});
