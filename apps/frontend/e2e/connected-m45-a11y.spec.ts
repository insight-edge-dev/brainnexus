/**
 * Mission 45: every page of the menu, for the owner and for a client, at desk and phone width: no serious or critical
 * finding of axe-core (WCAG 2.1 A and AA: names, labels, contrast, structure), no sideways scrolling, one main heading.
 */
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { expect, test, type Page } from "@playwright/test";
import { portalNav } from "../src/lib/portal";
import { installM37 } from "./fixtures/m37-backend";
import { m41Gets, serveMedia } from "./fixtures/m41-backend";

const AXE = readFileSync(createRequire(__filename).resolve("axe-core/axe.min.js"), "utf8");
type Finding = { id: string; impact: string | null; nodes: { target: string[]; failureSummary?: string }[] };
declare const axe: { run: (root: Document, o: object) => Promise<{ violations: Finding[] }> };

async function findings(page: Page): Promise<string[]> {
  await page.evaluate(AXE);
  const v = await page.evaluate(async () => (await axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"], resultTypes: ["violations"] })).violations);
  return v.filter((x) => x.impact === "serious" || x.impact === "critical").flatMap((x) => x.nodes.slice(0, 3).map((n) => `${x.id}: ${n.target.join(" ")} ${(n.failureSummary ?? "").split("\n")[1] ?? ""}`.slice(0, 220)));
}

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
          bad.push(...(await findings(page)).map((f) => `${path} ${f}`));
          const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
          if (over > 0) bad.push(`${path} scrolls sideways by ${over} px`);
          const heads = await page.locator("main h1").count();
          if (heads !== 1) bad.push(`${path} has ${heads} main headings`);
        }
        expect(bad).toEqual([]);
      });
    }
  }
}
