/**
 * Mission 43 (operator OP-11, beyond RC4; sandbox, pre-T00): typed client and pure helpers for the Super Admin's
 * provider selections (/sandbox/v1/platform/provider-selections). A selection chooses a provider; activation, budget
 * and consent stay with the backend's gateway.
 */
import type { ProviderChoice, ProviderSelectionCreate, ProviderSelectionList, ProviderSelectionOut, ProviderSelectionPreview, ProviderSelectionUpdate } from "../contracts/generated";
import { intentKey, qs, seg } from "./multiclient-client";
import { sandboxGet, sandboxPatch, sandboxPost } from "./sandbox-client";

const BASE = "platform/provider-selections";

export interface PreviewQuery {
  tenant_id: string;
  brand_id: string;
  language?: string;
  content_type?: string;
  seconds?: string;
}

export const providerSelectionApi = {
  list: (includeRetired: boolean) => sandboxGet<ProviderSelectionList>(`${BASE}${qs({ include_retired: includeRetired ? "true" : null })}`),
  preview: (q: PreviewQuery) => sandboxGet<ProviderSelectionPreview>(`${BASE}/preview${qs({ ...q })}`),
  create: (body: ProviderSelectionCreate) => sandboxPost<ProviderSelectionOut>(BASE, body, intentKey("provider-selection")),
  update: (id: string, body: ProviderSelectionUpdate) => sandboxPatch<ProviderSelectionOut>(`${BASE}/${seg(id)}`, body),
  retire: (id: string, version: number, reason: string) =>
    sandboxPost<ProviderSelectionOut>(`${BASE}/${seg(id)}/retire`, { expected_version: version, reason }, intentKey("provider-selection-retire")),
};

export const STEPS = [
  { key: "text", label: "Writing and artwork" },
  { key: "narration", label: "Narration voice" },
  { key: "presenter", label: "Presenter" },
  { key: "presenter_audio", label: "Presenter's voice" },
] as const;
export type StepKey = (typeof STEPS)[number]["key"];

const NAMES: Record<string, string> = {
  openai: "OpenAI",
  elevenlabs: "ElevenLabs",
  heygen: "HeyGen",
  mock: "Simulated (no provider)",
  none: "Not used",
  provider_tts: "The presenter provider's own voice",
  external_audio_lipsync: "Our narration, lip-synced",
  assembly: "Our narration over the visuals",
};
export const choiceName = (v: string | null | undefined): string => (v ? NAMES[v] ?? v : "No change");

export const LANGUAGES = [
  { value: "en", label: "English" },
  { value: "hi", label: "Hindi" },
] as const;
export const CONTENT_TYPES = [
  { value: "static", label: "Static post" },
  { value: "carousel", label: "Carousel" },
  { value: "shorts", label: "Short video" },
  { value: "longform", label: "Long video" },
  { value: "whatsapp", label: "WhatsApp update" },
] as const;

const named = (list: readonly { value: string; label: string }[], v: string) => list.find((x) => x.value === v)?.label ?? v;

/** "Hindi, long video, from 600 s": the conditions of a selection in plain words. */
export function conditionText(r: Pick<ProviderSelectionOut, "language" | "content_type" | "min_seconds" | "max_seconds" | "automation_id">): string {
  const out: string[] = [];
  if (r.automation_id) out.push(`automation ${r.automation_id}`);
  if (r.language) out.push(named(LANGUAGES, r.language));
  if (r.content_type) out.push(named(CONTENT_TYPES, r.content_type).toLowerCase());
  if (r.min_seconds) out.push(`from ${r.min_seconds} s`);
  if (r.max_seconds) out.push(`up to ${r.max_seconds} s`);
  return out.join(", ") || "everything";
}

export function selectionText(s: ProviderChoice): string {
  const parts: string[] = STEPS.filter(({ key }) => s[key]).map(({ key, label }) => `${label}: ${choiceName(s[key])}`);
  const voices = Object.keys(s.voices ?? {});
  if (voices.length) parts.push(`voice set for ${voices.map((v) => named(LANGUAGES, v)).join(", ")}`);
  return parts.join(" · ");
}

/** "db:brand:Hindi voice" → "Brand selection “Hindi voice”"; the file registry and the default are named as such. */
export function sourceText(s: string): string {
  if (s === "default") return "Built-in default";
  const [origin, level, ...rest] = s.split(":");
  if (origin !== "db") return `Configuration file (${s})`;
  const name = rest.join(":");
  const word = { platform: "Platform", client: "Client", brand: "Brand", rule: "Rule", automation: "Automation" }[level ?? ""] ?? level;
  return `${word} selection “${name}”`;
}
