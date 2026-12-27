/**
 * Mission 45: figures and observed demand as a person has them (a pasted export, a sentence, a date), turned into the
 * request of research/backfills and research/signals. No ids and no clock times are asked for. Everything entered here is
 * the client's own export or observation, never test data; the backend checks it again and a second person approves it.
 */
import type { ResearchBackfillCreate, ResearchSignalsCreate } from "../contracts/generated";

const DAY = 86_400_000;
export const MAX_LINES = 300;
export const SPANS = [
  { id: "1", label: "1 day" },
  { id: "7", label: "7 days" },
  { id: "30", label: "30 days" },
] as const;
export type Span = (typeof SPANS)[number]["id"];

export const UNITS = [
  { value: "count", label: "Number" },
  { value: "percent", label: "Percent" },
  { value: "index", label: "Index (0 to 100)" },
];
export const ABOUT = [
  { value: "demand", label: "What people look for or ask" },
  { value: "content", label: "How our own content did" },
];
export const SEEN_AS = [
  { value: "search_spike", label: "More people search for it" },
  { value: "community_question", label: "People ask about it" },
  { value: "platform_trend", label: "It is spreading on a platform" },
  { value: "news_event", label: "It is in the news" },
  { value: "scheduled_release", label: "It has a fixed date" },
];
export const LEVEL_NAMES = [
  { value: "low", label: "Low" },
  { value: "medium", label: "Medium" },
  { value: "high", label: "High" },
];

/** Letters without their accents: "Köln" -> "Koln". */
const plain = (s: string) => s.normalize("NFKD").replace(/[\u0300-\u036f]/g, "");

/** "Shop till, export" -> "shop-till-export"; empty when nothing usable is left. */
export function sourceIdOf(name: string): string {
  return plain(name).replace(/[^A-Za-z0-9]+/g, "-").replace(/^-+|-+$/g, "").toLowerCase().slice(0, 80).replace(/-+$/, "");
}

/** "Bookings per week" -> "bookings_per_week"; the name of a figure begins with a letter. */
export function metricOf(name: string): string {
  return plain(name).replace(/[^A-Za-z0-9]+/g, "_").toLowerCase().replace(/^[^a-z]+/, "").slice(0, 48).replace(/_+$/, "");
}

const iso = (ms: number) => new Date(ms).toISOString();

/** Midnight (UTC) of a written day, or null for something that is no day of the calendar. */
export function dayOf(text: string): number | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
  if (!m) return null;
  const t = Date.UTC(+m[1], +m[2] - 1, +m[3]);
  return iso(t).slice(0, 10) === text ? t : null;
}

export interface Figure { start: string; end: string; value: number | null }
export interface Parsed { figures: Figure[]; errors: string[]; heading: boolean }

/** A number as people write it: 1250, 1,250, 1,25,000, 12.5. "12,5" could mean two things and is refused. */
function numberOf(text: string): number | null | undefined {
  const t = text.replace(/%$/, "").trim();
  if (!t) return null;
  if (/^\d+(\.\d+)?$/.test(t)) return Number(t);
  if (/^\d{1,3}(,\d{2,3})*,\d{3}(\.\d+)?$/.test(t)) return Number(t.replace(/,/g, ""));
  return undefined;
}

/** One line per period: a day (2026-12-01) or a month (2026-12), then the figure. An empty figure stays missing. */
export function parseFigures(text: string, span: Span, now: number): Parsed {
  const out: Parsed = { figures: [], errors: [], heading: false };
  const seen = new Set<string>();
  const lines = text.split(/\r?\n/).map((l, i) => ({ t: l.trim(), n: i + 1 })).filter((l) => l.t);
  if (lines.length > MAX_LINES + 1) return { ...out, errors: [`At most ${MAX_LINES} lines at once; there are ${lines.length}.`] };
  lines.forEach(({ t, n }, i) => {
    const m = /^"?(\d{4}-\d{2}(?:-\d{2})?)"?\s*(?:[,;\t]|\s|$)\s*"?([^"]*)"?$/.exec(t);
    if (!m) {
      if (i === 0 && !/^\W*\d/.test(t)) out.heading = true;
      else out.errors.push(`Line ${n}: begin with the date, as 2026-12-01 or 2026-12.`);
      return;
    }
    const month = m[1].length === 7;
    const start = dayOf(month ? `${m[1]}-01` : m[1]);
    if (start === null) return void out.errors.push(`Line ${n}: ${m[1]} is no date.`);
    const d = new Date(start);
    const end = month ? Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1) : start + Number(span) * DAY;
    if (end > now) return void out.errors.push(`Line ${n}: this period is not over yet.`);
    const value = numberOf(m[2].trim());
    if (value === undefined) return void out.errors.push(`Line ${n}: "${m[2].trim()}" is no figure (write 1250 or 12.5).`);
    const key = `${start}|${end}`;
    if (seen.has(key)) return void out.errors.push(`Line ${n}: the period of ${m[1]} is there twice.`);
    seen.add(key);
    out.figures.push({ start: iso(start), end: iso(end), value });
  });
  if (out.figures.length > MAX_LINES) out.errors.push(`At most ${MAX_LINES} figures at once.`);
  return out;
}

export interface FiguresForm { measure: string; source: string; proof: string; unit: string; about: string; span: Span; lines: string; region: string; ai: string }
export const NO_FIGURES: FiguresForm = { measure: "", source: "", proof: "", unit: "count", about: "demand", span: "7", lines: "", region: "", ai: "" };

const named = (label: string, v: string, min = 3, max = 200) => (v.trim().length < min || v.trim().length > max ? [`${label}: ${min} to ${max} characters.`] : []);

export function figuresErrors(f: FiguresForm, now: number): string[] {
  const p = parseFigures(f.lines, f.span, now);
  return [
    ...(metricOf(f.measure).length < 2 ? ["What was measured: a name in Latin letters."] : []),
    ...(sourceIdOf(f.source) ? [] : ["Where the figures come from: a name in Latin letters."]),
    ...named("Where it can be looked up", f.proof),
    ...(f.region.trim() ? named("Place", f.region, 2, 60) : []),
    ...aiErrors(f.ai),
    ...(p.errors.length ? p.errors : p.figures.length ? [] : ["Figures: at least one line with a date and a figure."]),
  ];
}

export function figuresBody(brand: string, f: FiguresForm, now: number, mark: string): ResearchBackfillCreate {
  const { figures } = parseFigures(f.lines, f.span, now);
  const start = figures.map((x) => x.start).sort()[0], end = figures.map((x) => x.end).sort().at(-1)!;
  const content = f.about === "content";
  const source_id = sourceIdOf(f.source), proof = f.proof.trim();
  return {
    brand_id: brand,
    trigger: "missing_coverage",
    demand_window_start_at: start,
    demand_window_end_at: end,
    content_window_start_at: content ? start : null,
    content_window_end_at: content ? end : null,
    sources: [{ source_id, category: content ? "platform_history" : "search_demand", connector_id: "manual_import", method: "manual_upload", authorization: "owner_export", authorization_ref: proof, ai_use: "allowed" }],
    records: figures.map((x, i) => ({
      record_id: `fig-${mark}-${i + 1}`,
      source_id,
      kind: content ? "content" : "demand",
      metric: metricOf(f.measure),
      value: x.value,
      unit: f.unit,
      period_start_at: x.start,
      period_end_at: x.end,
      observed_at: iso(now),
      basis: "period_native",
      evidence_ref: proof,
      synthetic: false,
      missing_reason: x.value === null ? "No figure in the export for this period" : null,
      region: f.region.trim() || null,
    })),
    note: null,
  } as ResearchBackfillCreate;
}

export interface SignalForm { subject: string; seen: string; as: string; on: string; span: Span; first: string; firstProof: string; second: string; secondProof: string; risk: string; urgency: string; ai: string }
export const NO_SIGNAL: SignalForm = { subject: "", seen: "", as: "community_question", on: "", span: "30", first: "", firstProof: "", second: "", secondProof: "", risk: "low", urgency: "medium", ai: "" };

/** What is entered here is for the agents, so it is taken only when somebody says that AI may read it. */
export const AI_MAY = [{ value: "", label: "Choose…" }, { value: "allowed", label: "Yes" }, { value: "refused", label: "No" }];
const aiErrors = (ai: string) => (ai === "allowed" ? [] : [ai ? "May AI read it: without a yes it cannot be used here. Keep it in your own records." : "May AI read it: choose an answer."]);

export function signalErrors(f: SignalForm, now: number): string[] {
  const on = dayOf(f.on);
  const second = f.second.trim() || f.secondProof.trim();
  return [
    ...named("Subject", f.subject, 3, 160),
    ...named("What was seen", f.seen, 3, 300),
    ...(on === null ? ["Seen on: choose the day."] : on > now ? ["Seen on: this day is still to come."] : on + Number(f.span) * DAY <= now ? ["This observation has already run out: choose a longer time or a newer one."] : []),
    ...(sourceIdOf(f.first) ? [] : ["First place: a name in Latin letters."]),
    ...named("First place, where it can be looked up", f.firstProof),
    ...aiErrors(f.ai),
    ...(second ? [...(sourceIdOf(f.second) ? [] : ["Second place: a name in Latin letters."]), ...named("Second place, where it can be looked up", f.secondProof)] : []),
    ...(second && sourceIdOf(f.first) && sourceIdOf(f.first) === sourceIdOf(f.second) ? ["The second place has to be a different one."] : []),
  ];
}

export function signalBody(brand: string, f: SignalForm, mark: string): ResearchSignalsCreate {
  const on = dayOf(f.on)!;
  const places = [[f.first, f.firstProof], [f.second, f.secondProof]].filter(([n]) => n.trim()).map(([n, proof]) => ({ source_id: sourceIdOf(n), proof: proof.trim() }));
  return {
    brand_id: brand,
    trigger: "manual_observation",
    sources: places.map((p) => ({ source_id: p.source_id, category: "manual_research", connector_id: "manual_import", method: "manual_upload", authorization: "owner_export", authorization_ref: p.proof, ai_use: "allowed" })),
    signals: [{
      signal_id: `seen-${mark}`,
      source_id: places[0].source_id,
      kind: f.as,
      topic: f.subject.trim(),
      claim: f.seen.trim(),
      observed_at: iso(on),
      expires_at: iso(on + Number(f.span) * DAY),
      risk: f.risk,
      urgency: f.urgency,
      synthetic: false,
      evidence: places.map((p) => ({ evidence_ref: p.proof, source_id: p.source_id, stance: "supports", synthetic: false })),
    }],
    audience: [],
    note: null,
  } as ResearchSignalsCreate;
}

export interface Point { start_at: string; end_at: string; value: number }
export interface Period { points: Point[]; now: number | null; before: number | null; change: number | null }

const mean = (v: number[]) => (v.length ? v.reduce((a, b) => a + b, 0) / v.length : null);

/**
 * The last `days` days up to the newest figure, and the average against the same number of days before. A figure that
 * covers more than the chosen time says nothing about it and is left out (a month of 31 days counts as 30); without figures on both sides there is no change.
 */
export function periodOf(points: Point[], days: number | null): Period {
  const last = Math.max(...points.map((p) => Date.parse(p.end_at)));
  const fits = days === null ? points : points.filter((p) => Date.parse(p.end_at) - Date.parse(p.start_at) <= days * DAY * 1.05);
  const middle = (p: Point) => (Date.parse(p.start_at) + Date.parse(p.end_at)) / 2;
  const within = (from: number, to: number) => fits.filter((p) => middle(p) > from && middle(p) <= to);
  const cur = days === null ? fits : within(last - days * DAY, last);
  const old = days === null ? [] : within(last - 2 * days * DAY, last - days * DAY);
  const a = mean(cur.map((p) => p.value)), b = mean(old.map((p) => p.value));
  return { points: cur, now: a, before: b, change: a !== null && b ? Math.round(((a - b) / b) * 100) : null };
}
