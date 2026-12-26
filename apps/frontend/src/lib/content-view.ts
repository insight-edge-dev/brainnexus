/**
 * Mission 45: what the Content Command Center shows, kept in its address. A reload, a bookmark and a link show the same
 * view and the same filters again; every value is checked here and once more by the backend.
 */
import { CONTENT_STATUSES, type ContentFilters, type ContentStatus } from "./content-client";

export type ContentViewName = "steps" | "list" | "grid";
export const CONTENT_VIEWS: { id: ContentViewName; label: string; title: string }[] = [
  { id: "steps", label: "Steps", title: "From the idea to what was learned" },
  { id: "list", label: "List", title: "One row for each piece" },
  { id: "grid", label: "Gallery", title: "The pictures and videos" },
];

export const STEPS = [
  "requested", "researching", "planning", "generating", "rendering", "quality_review", "awaiting_approval", "approved", "scheduled",
  "publishing", "published", "performance", "learning",
] as const;
export type ContentStep = (typeof STEPS)[number];

const TEXT_KEYS = ["client", "brand", "platform", "format", "destination", "automation", "origin", "release", "language", "provider", "from", "to", "q"] as const;
type TextKey = (typeof TEXT_KEYS)[number];
export type ContentView = Record<TextKey, string> & { view: ContentViewName; status: ContentStatus[]; step: ContentStep | ""; archived: boolean };

export const EMPTY_VIEW: ContentView = {
  client: "", brand: "", platform: "", format: "", destination: "", automation: "", origin: "", release: "", language: "", provider: "", from: "", to: "", q: "",
  view: "list", status: [], step: "", archived: false,
};

type Raw = Record<string, string | string[] | undefined>;
const many = (v: string | string[] | undefined): string[] => (v === undefined ? [] : Array.isArray(v) ? v : [v]);

const ok: Partial<Record<TextKey, RegExp>> = { client: /^[A-Za-z0-9_.-]{1,128}$/, from: /^\d{4}-\d{2}-\d{2}$/, to: /^\d{4}-\d{2}-\d{2}$/ };

export function viewFrom(sp: Raw): ContentView {
  const out: ContentView = { ...EMPTY_VIEW, status: many(sp.status).filter((s): s is ContentStatus => (CONTENT_STATUSES as readonly string[]).includes(s)) };
  for (const k of TEXT_KEYS) {
    const v = (many(sp[k])[0] ?? "").trim().slice(0, 200);
    if (v && (ok[k]?.test(v) ?? true)) out[k] = v;
  }
  const [view, step] = [many(sp.view)[0], many(sp.step)[0]];
  if (CONTENT_VIEWS.some((v) => v.id === view)) out.view = view as ContentViewName;
  if ((STEPS as readonly string[]).includes(step ?? "")) out.step = step as ContentStep;
  out.archived = many(sp.archived)[0] === "1";
  return out;
}

/** The address of a view; only what differs from the plain page is written. */
export function viewQuery(v: ContentView): string {
  const p = new URLSearchParams();
  if (v.view !== EMPTY_VIEW.view) p.set("view", v.view);
  for (const k of TEXT_KEYS) if (v[k]) p.set(k, v[k]);
  for (const s of v.status) p.append("status", s);
  if (v.step) p.set("step", v.step);
  if (v.archived) p.set("archived", "1");
  const s = p.toString();
  return s ? `?${s}` : "";
}

/** The filters of the backend for this view. */
export function filtersOf(v: ContentView): ContentFilters {
  return {
    brand_id: v.brand, platform: v.platform, format: v.format, destination: v.destination, automation_id: v.automation, origin: v.origin, release: v.release,
    language: v.language, provider: v.provider, created_from: v.from, created_to: v.to, q: v.q, status: v.status, phase: v.step, archived: v.archived,
  };
}

/** Whether anything narrows the list (the client and the view do not). */
export const isFiltered = (v: ContentView): boolean => TEXT_KEYS.some((k) => k !== "client" && !!v[k]) || v.status.length > 0 || !!v.step || v.archived;
/** Whether one of the rarely used filters is set: they are folded, but never while they act. */
export const hasMore = (v: ContentView): boolean => !!(v.destination || v.automation || v.origin || v.release || v.language || v.provider || v.from || v.to);
