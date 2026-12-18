import { expect, test } from "@playwright/test";

/** Offline Demo Mode must show a clear offline indicator and must not call the backend. */
test("offline demo mode shows the offline indicator and no connection error", async ({ page }) => {
  const backendCalls: string[] = [];
  await page.route("**/api/sandbox/**", (route) => {
    backendCalls.push(route.request().url());
    return route.abort();
  });
  await page.goto("/");
  await expect(page.getByTestId("offline-demo-indicator")).toBeVisible();
  await expect(page.getByTestId("offline-demo-indicator")).toContainText("Offline Demo Mode");
  await expect(page.getByTestId("mode-indicator")).toHaveCount(0);
  await expect(page.getByTestId("connection-error")).toHaveCount(0);
  expect(backendCalls).toEqual([]);
});
