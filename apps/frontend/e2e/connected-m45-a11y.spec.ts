/**
 * Mission 45: every page of the menu, for the owner and for a client, at desk and phone width: no serious or critical
 * finding of axe-core (WCAG 2.1 A and AA: names, labels, contrast, structure), no sideways scrolling, one main heading.
 */
import { expect, test } from "@playwright/test";
import { portalNav } from "../src/lib/portal";
import { faults } from "./fixtures/a11y";
import { installM37 } from "./fixtures/m37-backend";
import { m41Gets, serveMedia } from "./fixtures/m41-backend";

/** Every page is also resized to these, as a window or a folding phone does it. */
const SIZES: Record<number, [number, number][]> = { 1366: [[1366, 844], [1920, 1080], [1530, 900], [1280, 800], [1024, 768], [840, 1000], [720, 1000]], 390: [[390, 844], [415, 900], [360, 740], [844, 390]] };
const KINDS = [["owner", "admin", "super_admin"], ["client", "editor", "client"]] as const;
for (const [who, portal, kind] of KINDS) {
  const pages = [...new Set(portalNav(kind).flatMap((g) => g.items.map((i) => i.href!)))];
  for (const width of [1366, 390]) {
    for (let n = 0; n < pages.length; n += 8) {
      const part = pages.slice(n, n + 8);
      test(`${who}, ${width} px: ${part.join(" ")}`, async ({ page }) => {
        test.setTimeout(180_000);
        await page.setViewportSize({ width, height: 844 });
        await page.emulateMedia({ reducedMotion: "reduce" });
        await installM37(page, m41Gets(portal));
        await serveMedia(page);
        const bad: string[] = [];
        for (const path of part) {
          await page.goto(path);
          await expect(page.locator("main h1").first(), path).toBeVisible();
          await page.waitForTimeout(400);
          bad.push(...(await faults(page, path, width)));
          for (const [w, h] of SIZES[width]) {
            await page.setViewportSize({ width: w, height: h });
            await page.waitForTimeout(120);
            const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
            if (over > 0) bad.push(`${path} scrolls sideways by ${over} px at ${w} x ${h}`);
          }
          await page.setViewportSize({ width, height: 844 });
        }
        expect(bad).toEqual([]);
      });
    }
  }
}
