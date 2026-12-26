import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { changeOf, linePath, nearest, scaleOf } from "../src/lib/trend";

/** The shared look (Mission 45): one set of colours, readable everywhere, and lines that never invent a day. */

const CSS = ["app/globals.css", "src/components/flow/flow.css", "src/components/m43/execution.css"].map((f) => fs.readFileSync(path.join(process.cwd(), f), "utf8"));
const token = (name: string) => {
  const m = CSS[0].match(new RegExp(`--${name}: (#[0-9a-f]{6});`));
  if (!m) throw new Error(`no colour --${name}`);
  return m[1];
};
const lum = (hex: string) => {
  const c = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
};
const contrast = (a: string, b: string) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };

test.describe("Mission 45 · one look", () => {
  test("every text colour is readable on every surface (4.5:1)", () => {
    for (const s of ["bg", "bg-deep", "surface", "surface-2", "surface-3", "surface-control", "surface-field"])
      for (const t of ["text", "text-2", "text-3", "cyan", "cyan-text", "primary-text", "steel", "success", "success-text", "warning", "warning-text", "danger", "danger-text"])
        expect(contrast(token(t), token(s)), `--${t} on --${s}`).toBeGreaterThanOrEqual(4.5);
    expect(contrast(token("on-primary"), token("primary"))).toBeGreaterThanOrEqual(4.5);
    expect(contrast(token("on-danger"), token("danger"))).toBeGreaterThanOrEqual(4.5);
  });

  test("the violet of the first console is gone", () => {
    for (const css of CSS) expect(css).not.toMatch(/#6366f1|#8b5cf6|#a5b4fc|#c4b5fd|99, 102, 241|139, 92, 246/i);
  });

  test("a day without a value is a gap, not a zero", () => {
    const s = scaleOf([{ x: 0, y: 0 }, { x: 1, y: 10 }, { x: 2, y: null }, { x: 3, y: 5 }], 30, 10);
    expect(s.points.map((p) => p.y)).toEqual([10, 0, null, 5]);
    expect(linePath(s.points)).toBe("M0 10L10 0M30 5h0.01");
    expect(s.areas).toHaveLength(1);
    expect(nearest(0.5, 7)).toBe(3);
  });

  test("the change needs a value before", () => {
    expect(changeOf(5, null)).toBeNull();
    expect(changeOf(null, 5)).toBeNull();
    expect(changeOf(5, 0)).toEqual({ direction: "up", text: "none in the period before" });
    expect(changeOf(12, 10)).toEqual({ direction: "up", text: "+20 % on the period before" });
    expect(changeOf(9.5, 10)).toEqual({ direction: "down", text: "−5.0 % on the period before" });
  });
});
