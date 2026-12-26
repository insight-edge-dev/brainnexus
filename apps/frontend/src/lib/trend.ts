/** Geometry of the small lines and the trend chart (Mission 45). Pure; a day without a value is a gap, never a zero. */
export type Point = { x: number; y: number | null };
export type Placed = { x: number; y: number | null };

const r1 = (n: number) => Math.round(n * 10) / 10;

export function scaleOf(points: Point[], w: number, h: number, o: { min?: number; max?: number; count?: number } = {}): { points: Placed[]; areas: string[] } {
  const vals = points.map((p) => p.y).filter((v): v is number => v !== null);
  const min = o.min ?? Math.min(...vals), max = o.max ?? Math.max(...vals);
  const n = o.count ?? points.length;
  const placed = points.map((p) => ({
    x: r1(n > 1 ? (p.x / (n - 1)) * w : w / 2),
    y: p.y === null ? null : r1(max === min ? h / 2 : h - ((p.y - min) / (max - min)) * h),
  }));
  const areas = runs(placed).filter((r) => r.length > 1).map((r) => `M${r[0].x} ${h}${r.map((p) => `L${p.x} ${p.y}`).join("")}L${r[r.length - 1].x} ${h}Z`);
  return { points: placed, areas };
}

/** The connected parts between the gaps. */
function runs(points: Placed[]): { x: number; y: number }[][] {
  const out: { x: number; y: number }[][] = [];
  let open = false;
  for (const p of points) {
    if (p.y === null) { open = false; continue; }
    if (!open) out.push([]);
    out[out.length - 1].push({ x: p.x, y: p.y });
    open = true;
  }
  return out;
}

export function linePath(points: Placed[]): string {
  return runs(points).map((r) => (r.length === 1 ? `M${r[0].x} ${r[0].y}h0.01` : r.map((p, i) => `${i ? "L" : "M"}${p.x} ${p.y}`).join(""))).join("");
}

export const nearest = (share: number, count: number) => Math.min(count - 1, Math.max(0, Math.round(share * (count - 1))));

/** The change against the period before in words. Without a value before there is no percentage. */
export function changeOf(now: number | null, before: number | null): { direction: "up" | "down" | "flat"; text: string } | null {
  if (now === null || before === null) return null;
  if (now === before) return { direction: "flat", text: "as in the period before" };
  if (before === 0) return { direction: now > 0 ? "up" : "down", text: "none in the period before" };
  const pct = ((now - before) / Math.abs(before)) * 100;
  return { direction: pct > 0 ? "up" : "down", text: `${pct > 0 ? "+" : "−"}${Math.abs(pct) >= 10 ? Math.round(Math.abs(pct)) : Math.abs(pct).toFixed(1)} % on the period before` };
}
