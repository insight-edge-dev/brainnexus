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

/** Every page is also resized to these, as a window or a folding phone does it. */
const SIZES: Record<number, [number, number][]> = { 1366: [[1366, 844], [1920, 1080], [1530, 900], [1280, 800], [1024, 768], [840, 1000], [720, 1000]], 390: [[390, 844], [415, 900], [360, 740], [844, 390]] };
/** What a finger has to hit is at least 24 x 24 (WCAG 2.2 AA); a link inside a sentence and a box with its label are not meant. */
const smallTargets = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>("button, select, a[class], summary, input:not([type=checkbox]):not([type=radio]):not([type=hidden])")]
      .filter((e) => e.checkVisibility({ visibilityProperty: true }) && !e.closest("p, .sr-only, .skip-link"))
      .map((e) => [e, e.getBoundingClientRect()] as const)
      .filter(([, r]) => r.width > 1 && r.height > 1 && (r.width < 24 || r.height < 24))
      .slice(0, 4)
      .map(([e, r]) => `${(e.getAttribute("aria-label") ?? e.innerText ?? e.tagName).slice(0, 40)} ${Math.round(r.width)} x ${Math.round(r.height)}`),
  );

/** Words of the makers: codes of workflows and agents, names of parts and calls. A page says what a person would say. */
const CODES = /\bW\d{2}\b|\b(?:GET|POST|PATCH) \/|\bbackend\b|\bsandbox\b|\bprincipal\b|\bTemporal\b|\bidempoten\w+|\bpre-T00\b|\bsnake_case\b|\bADR-\d+/gi;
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
          for (const [w, h] of SIZES[width]) {
            await page.setViewportSize({ width: w, height: h });
            await page.waitForTimeout(120);
            const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
            if (over > 0) bad.push(`${path} scrolls sideways by ${over} px at ${w} x ${h}`);
          }
          await page.setViewportSize({ width, height: 844 });
          if (width === 390) bad.push(...(await smallTargets(page)).map((t) => `${path} hard to touch: ${t}`));
          // technical names may stand only in the folded "Technical details"
          await page.evaluate(() => document.querySelectorAll("main [data-technical]").forEach((d) => ((d as HTMLElement).hidden = true)));
          const said = await page.locator("main").innerText();
          for (const m of new Set(said.match(CODES) ?? [])) bad.push(`${path} says "${m}": ${said.split("\n").find((l) => l.includes(m))?.slice(0, 120)}`);
          const heads = await page.locator("main h1").count();
          if (heads !== 1) bad.push(`${path} has ${heads} main headings`);
        }
        expect(bad).toEqual([]);
      });
    }
  }
}
