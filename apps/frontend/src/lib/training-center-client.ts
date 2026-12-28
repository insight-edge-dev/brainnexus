/** The Intelligence and Training Center (Mission 45): one overview of a brand's knowledge, and all feedback of people. Reads only. */
import type { AllFeedback, TrainingCenter } from "../contracts/generated";
import { sandboxGet } from "./sandbox-client";

const q = (o: Record<string, string | number | null | undefined>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(o)) if (v !== null && v !== undefined && v !== "") p.set(k, String(v));
  return `?${p}`;
};

export const trainingCenterApi = {
  overview: (brand_id: string, tenant_id: string | null) => sandboxGet<TrainingCenter>(`training-center${q({ brand_id, tenant_id })}`),
  feedback: (f: { brand_id: string; tenant_id: string | null; about: string; state: string; offset: number }) => sandboxGet<AllFeedback>(`training-center/feedback${q({ ...f, limit: PAGE })}`),
};
export const PAGE = 50;

export const ABOUT_TEXT: Record<string, string> = { piece: "Pieces", reference: "References", knowledge: "Knowledge", instruction: "Instructions" };
export const LED_TEXT: Record<string, { label: string; tone: "ok" | "warn" | "idle" }> = {
  open: { label: "Needs a decision", tone: "warn" },
  waiting: { label: "Not used yet", tone: "idle" },
  applied: { label: "Used", tone: "ok" },
  closed: { label: "Finished", tone: "idle" },
  counted: { label: "Counted", tone: "idle" },
};

const PLACES: Record<string, { href: string; text: string }> = {
  proposal: { href: "/learning", text: "Learning" },
  averages: { href: "/quality", text: "How we judge" },
  quality: { href: "/quality", text: "How we judge" },
  ratings: { href: "/creative/ratings", text: "Ratings" },
  correction: { href: "/content/corrections", text: "Corrections" },
  reference: { href: "/creative/references", text: "References" },
  entry: { href: "/intelligence/library", text: "Library" },
  approvals: { href: "/approvals", text: "Approvals" },
  instruction: { href: "/prompts", text: "Instructions" },
};
/** Where a person sees what it led to. A read-only account of a client has only the pages of its own pieces and knowledge. */
export function ledHref(led: { to: string | null; ref: string | null }, team: boolean, tenant: string | null, own: boolean): { href: string; text: string } | null {
  if (led.to === "piece" && led.ref) return { href: `/content/${encodeURIComponent(led.ref)}${tenant ? `?${new URLSearchParams({ tenant })}` : ""}`, text: "The piece" };
  if (own && led.to === "instruction") return null; // the page of the instructions belongs to the platform
  return led.to && (team || led.to === "entry") ? (PLACES[led.to] ?? null) : null;
}
