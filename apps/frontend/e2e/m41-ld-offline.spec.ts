/**
 * Mission 41 Lane D (operator-approved beyond RC4; sandbox, pre-T00) offline checks (chromium project, Offline Demo
 * Mode server): every category-intelligence page says it needs Connected Sandbox Mode, shows no sample data, carries
 * the Lane D label and makes no Lane D request.
 */
import { expect, test } from "@playwright/test";

const PAGES = ["/platform/taxonomy", "/platform/taxonomy/authorizations", "/platform/knowledge", "/workspace/niches", "/intelligence/knowledge", "/intelligence/why", "/learning"];
const LANE_D_API = /\/api\/sandbox\/(platform\/(taxonomy|knowledge|clients\/[^/]+\/(taxonomy|promotions))|clients\/[^/]+\/(taxonomy|brands\/[^/]+\/(niches|knowledge-grants)|client-intelligence|knowledge-sources|promotions|shared-knowledge)|category-knowledge|learning)/;

test.describe("M41 Lane D pages offline", () => {
  for (const path of PAGES) {
    test(`${path}: needs Connected Sandbox Mode, labelled, no Lane D request`, async ({ page }) => {
      const hits: string[] = [];
      await page.route("**/api/sandbox/**", (route) => {
        hits.push(new URL(route.request().url()).pathname);
        return route.abort();
      });
      await page.goto(path);
      await expect(page.getByTestId("offline-demo-indicator")).toBeVisible();
      await expect(page.getByTestId("connected-only")).toBeVisible();
      await expect(page.getByText("Mission 41 Lane D (operator-approved beyond RC4)").first()).toBeVisible();
      await page.waitForLoadState("networkidle");
      expect(hits.filter((h) => LANE_D_API.test(h))).toEqual([]);
    });
  }
});
