/**
 * Mission 45: what every page owes to everybody who opens it, as one check: no serious or critical finding of axe-core (WCAG 2.1
 * A and AA), one main heading, targets a finger can hit, and no words of the makers. Used for the empty and the filled page.
 */
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { expect, type Page } from "@playwright/test";

const AXE = readFileSync(createRequire(__filename).resolve("axe-core/axe.min.js"), "utf8");
type Finding = { id: string; impact: string | null; nodes: { target: string[]; failureSummary?: string }[] };
declare const axe: { run: (root: Document, o: object) => Promise<{ violations: Finding[] }> };

export async function findings(page: Page): Promise<string[]> {
  await page.evaluate(AXE);
  const v = await page.evaluate(async () => (await axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"], resultTypes: ["violations"] })).violations);
  return v.filter((x) => x.impact === "serious" || x.impact === "critical").flatMap((x) => x.nodes.slice(0, 3).map((n) => `${x.id}: ${n.target.join(" ")} ${(n.failureSummary ?? "").split("\n")[1] ?? ""}`.slice(0, 220)));
}

/** What a finger has to hit is at least 24 x 24 (WCAG 2.2 AA); a link inside a sentence and a box with its label are not meant. */
export const smallTargets = (page: Page) =>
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

/** The same without a finding of its own: what is wrong on the open page, in words. */
export async function faults(page: Page, name: string, width: number): Promise<string[]> {
  const bad = (await findings(page)).map((f) => `${name} ${f}`);
  if (width <= 840) bad.push(...(await smallTargets(page)).map((t) => `${name} hard to touch: ${t}`));
  const said = await page.locator("main").evaluate((main) => {
    // technical names may stand only in the folded "Technical details"
    const folded = [...main.querySelectorAll<HTMLElement>("[data-technical]")];
    folded.forEach((d) => (d.hidden = true));
    const text = (main as HTMLElement).innerText;
    folded.forEach((d) => (d.hidden = false));
    return text;
  });
  for (const m of new Set(said.match(CODES) ?? [])) bad.push(`${name} says "${m}": ${said.split("\n").find((l) => l.includes(m))?.slice(0, 120)}`);
  const heads = await page.locator("main h1").count();
  if (heads !== 1) bad.push(`${name} has ${heads} main headings`);
  return bad;
}

/** The page as it stands now, with its data, at a desk and on a phone. */
export async function usable(page: Page, name: string): Promise<void> {
  const bad: string[] = [];
  const before = page.viewportSize();
  await page.emulateMedia({ reducedMotion: "reduce" });
  for (const width of [1366, 390]) {
    await page.setViewportSize({ width, height: 844 });
    await page.waitForTimeout(150);
    bad.push(...(await faults(page, `${name} at ${width}:`, width)));
  }
  if (before) await page.setViewportSize(before);
  expect(bad).toEqual([]);
}

/** The buttons a person decides with lie on the screen at both widths: nothing has to be pushed sideways to reach them. */
export async function inReach(page: Page, table: string, ...buttons: string[]) {
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.getByTestId(table).evaluate((e) => { const wrap = e.closest(".table-wrap")!; return wrap.scrollWidth - wrap.clientWidth; }), `${table} at ${width}`).toBeLessThanOrEqual(1);
    for (const id of buttons) {
      const box = (await page.getByTestId(id).boundingBox())!;
      expect(box.width, `${id} at ${width}`).toBeGreaterThan(0);
      expect(box.x, `${id} at ${width}`).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width, `${id} at ${width}`).toBeLessThanOrEqual(width);
    }
  }
}
