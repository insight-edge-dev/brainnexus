/**
 * Mission 43 (operator OP-11, beyond RC4; sandbox, pre-T00): typed client and pure helpers for the Super Admin's
 * provider selections (/sandbox/v1/platform/provider-selections). A selection chooses a provider; activation, budget
 * and consent stay with the backend's gateway.
 */
import type { PeopleOut, PersonConsent, ProviderChoice, ProviderOptionsOut, ProviderOptionsUpdate, ProviderSelectionCreate, ProviderSelectionList, ProviderSelectionOut, ProviderSelectionPreview, ProviderSelectionUpdate } from "../contracts/generated";
import { serviceName } from "./audience";
import { intentKey, qs, seg } from "./multiclient-client";
import { sandboxGet, sandboxPatch, sandboxPost, sandboxPut } from "./sandbox-client";

const BASE = "platform/provider-selections";
export const PEOPLE_PAGE = 24;

export interface PreviewQuery {
  tenant_id: string;
  brand_id: string;
  language?: string;
  content_type?: string;
  seconds?: string;
}

export const providerSelectionApi = {
  list: (includeRetired: boolean) => sandboxGet<ProviderSelectionList>(`${BASE}${qs({ include_retired: includeRetired ? "true" : null })}`),
  people: (q: { tenant_id: string; brand_id: string; q: string; avatar_3: boolean; offset: number }) =>
    sandboxGet<PeopleOut>(`${BASE}/presenters${qs({ tenant_id: q.tenant_id, brand_id: q.brand_id || null, q: q.q || null, avatar_3: q.avatar_3 ? "true" : null, limit: PEOPLE_PAGE, offset: q.offset || null })}`),
  preview: (q: PreviewQuery) => sandboxGet<ProviderSelectionPreview>(`${BASE}/preview${qs({ ...q })}`),
  create: (body: ProviderSelectionCreate) => sandboxPost<ProviderSelectionOut>(BASE, body, intentKey("provider-selection")),
  update: (id: string, body: ProviderSelectionUpdate) => sandboxPatch<ProviderSelectionOut>(`${BASE}/${seg(id)}`, body),
  retire: (id: string, version: number, reason: string) =>
    sandboxPost<ProviderSelectionOut>(`${BASE}/${seg(id)}/retire`, { expected_version: version, reason }, intentKey("provider-selection-retire")),
};

/** What one client may see and choose for itself. */
export const providerOptionsApi = {
  get: (tenant: string | null, brand: string | null) => sandboxGet<ProviderOptionsOut>(`provider-options${qs({ tenant_id: tenant, brand_id: brand })}`),
  people: (tenant: string | null, brand: string | null) => sandboxGet<PeopleOut>(`provider-options/presenters${qs({ tenant_id: tenant, brand_id: brand })}`),
  save: (tenant: string | null, brand: string | null, body: ProviderOptionsUpdate) => sandboxPut<ProviderOptionsOut>(`provider-options${qs({ tenant_id: tenant, brand_id: brand })}`, body),
};

export const STEPS = [
  { key: "text", label: "Writing and artwork" },
  { key: "narration", label: "Narration voice" },
  { key: "presenter", label: "Presenter" },
  { key: "presenter_audio", label: "Presenter's voice" },
  { key: "presenter_engine", label: "Presenter engine" },
  { key: "script", label: "Script by" },
  { key: "pictures", label: "Pictures by" },
  { key: "broll", label: "Background scenes" },
  { key: "motion", label: "Motion graphics" },
  { key: "quality", label: "Quality level" },
] as const;
export type StepKey = (typeof STEPS)[number]["key"];

const NAMES: Record<string, string> = {
  openai: "OpenAI",
  elevenlabs: "ElevenLabs",
  heygen: "HeyGen",
  // what the server says to a client in place of a name
  "presenter service": "Presenter service",
  "voice service": "Voice service",
  "text and picture service": "Text and picture service",
  "media storage": "Media storage",
  "graphics service": "Extended motion graphics",
  "script service": "Written by the script service",
  "picture service": "Generated pictures",
  "second picture service": "Generated pictures (second engine)",
  "generated scenes, second service": "Generated video scenes (second engine)",
  voice_model_multilingual_v2: "Multilingual",
  voice_model_v4: "Version 4",
  voice_model_v3: "Version 3",
  voice_model_flash_v2_5: "Fast (newer)",
  voice_model_flash_v2: "Fast",
  mock: "Simulated (no provider)",
  none: "Not used",
  provider_tts: "The presenter provider's own voice",
  external_audio_lipsync: "Our narration, lip-synced",
  assembly: "Our narration over the visuals",
  avatar_6: "Avatar 6 (premium)",
  avatar_3: "Avatar 3 (economical)",
  auto: "Automatic, by length and quality",
  picture: "Our animated pictures",
  automatic: "Automatic",
  manual: "Exactly the named ones",
  eleven_multilingual_v2: "Multilingual v2",
  eleven_v4: "Eleven v4",
  eleven_v3: "Eleven v3",
  eleven_flash_v2_5: "Flash v2.5",
  eleven_flash_v2: "Flash v2",
  video_1: "Generated video scenes (HeyGen Video 1)",
  openai_text: "OpenAI script",
  own_script: "Our own rules, from approved sentences (second engine)",
  openai_image: "OpenAI pictures",
  elevenlabs_image: "ElevenLabs pictures (second engine)",
  elevenlabs_clip: "Generated video scenes (ElevenLabs, second engine)",
  own: "Our own motion graphics",
  hyperframes: "HyperFrames",
  economy: "Economy",
  standard: "Standard",
  premium: "Premium",
};
export const choiceName = (v: string | null | undefined): string => (v ? serviceName(v) ?? NAMES[v] ?? v : "No change");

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
  if (s.avatar) parts.push("avatar set");
  if (voices.length) parts.push(`voice set for ${voices.map((v) => named(LANGUAGES, v)).join(", ")}`);
  const may = Object.entries(s.client_may ?? {}).filter(([, v]) => v.length);
  if (may.length) parts.push(`client may choose: ${may.map(([k]) => settingName(k).toLowerCase()).join(", ")}`);
  return parts.join(" · ");
}

/** The settings a client can have, in the words of both settings pages. */
const SETTING: Record<string, { name: string; help: string }> = {
  narration: { name: "Narration voice", help: "Who speaks when no presenter is on screen." },
  presenter_audio: { name: "Voice of the presenter", help: "Whether the presenter speaks with the chosen voice or with its own." },
  speech_model: { name: "Way of speaking", help: "The model that turns the script into speech." },
  presenter: { name: "Presenter", help: "Whether a presenter appears in your videos." },
  presenter_engine: { name: "Presenter engine", help: "The premium engine looks most natural; the economical one costs less." },
  pictures: { name: "Pictures by", help: "Who makes the pictures." },
  broll: { name: "Background scenes", help: "What moves behind the words." },
  motion: { name: "Motion graphics", help: "How figures and headings are animated." },
  quality: { name: "Quality level", help: "Higher quality costs more for each piece." },
  avatar: { name: "Who presents", help: "The person on screen." },
  voice_en: { name: "English voice", help: "The voice of English pieces." },
  voice_hi: { name: "Hindi voice", help: "The voice of Hindi pieces." },
};
export const settingName = (k: string): string => SETTING[k]?.name ?? k;
export const settingHelp = (k: string): string => SETTING[k]?.help ?? "";
export const languageName = (v: string): string => named(LANGUAGES, v);
export const engineText = (v: string): string => ({ avatar_6: "Avatar 6 (premium)", avatar_3: "Avatar 3 (economical)" })[v] ?? v;

const CONSENT: Record<string, string> = {
  IN_FORCE: "The owner recorded that this person or voice may be used for this brand.",
  BRAND_NOT_COVERED: "The recorded consent does not cover this brand.",
  VOICE_CONSENT_BRAND: "The recorded consent does not cover this brand.",
  VOICE_CONSENT_LANGUAGE: "The recorded consent does not cover this language.",
  USE_NOT_COVERED: "The recorded consent does not cover this kind of video.",
  VOICE_USE_NOT_COVERED: "The recorded consent does not cover this kind of piece.",
  EXPIRED: "The recorded consent has expired.",
  VOICE_CONSENT_EXPIRED: "The recorded consent has expired.",
  VOICE_CONSENT_REVOKED: "The consent was withdrawn.",
};
export const consentText = (c: PersonConsent): string => `${CONSENT[c.status] ?? "The owner has not recorded that it may be used."}${c.status === "IN_FORCE" && c.expires_on ? ` Until ${c.expires_on}.` : ""}`;

/** Only an https address of the provider's own sample is ever loaded. */
export const webUrl = (u: string | null | undefined): string | null => (u && /^https:\/\/[^\s"'<>]+$/.test(u) ? u : null);

/** The selection with one option opened or closed for the client; a setting without an option is left out. */
export function toggleMay(may: Record<string, string[]>, key: string, option: string): Record<string, string[]> {
  const now = may[key] ?? [];
  const next = now.includes(option) ? now.filter((x) => x !== option) : [...now, option];
  return Object.fromEntries(Object.entries({ ...may, [key]: next }).filter(([, v]) => v.length));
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
