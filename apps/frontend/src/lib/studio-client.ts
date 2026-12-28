/**
 * Avatar & Voice Studio (Mission 44, operator-approved, beyond RC4; sandbox, pre-T00): typed client and pure helpers for
 * /sandbox/v1/studio. One set of routes for both dashboards: the backend decides what each person sees and may change; only a
 * platform administrator names the client. A provider's address or key never arrives here: previews come from our own route.
 */
import type {
  StudioCatalogueState, StudioChanges, StudioCollection, StudioCollectionCreate, StudioCollections, StudioCollectionUpdate, StudioEngines, StudioEstimate, StudioEstimateBody,
  StudioAsk, StudioFavourite, StudioFilters, StudioLibraryAdded, StudioLibraryVoices, StudioNote, StudioOverride, StudioPeople, StudioPerson, StudioPersonRef, StudioPreferences,
  StudioPreferencesUpdate, StudioPrice, StudioPronunciations, StudioPronunciationSet, StudioProposal, StudioRight, StudioRightCreate, StudioRightDecision, StudioRights, StudioSelection, StudioSelections, StudioSetting,
  StudioSpeechModels, StudioSwitch, StudioSync, TestModeOut,
} from "../contracts/generated";
import { serviceName } from "./audience";
import { intentKey, qs, seg } from "./multiclient-client";
import { choiceName } from "./provider-selection-client";
import { SandboxApiError, sandboxGet, sandboxPatch, sandboxPost, sandboxPut } from "./sandbox-client";

export type Kind = "avatar" | "voice";
export type PreviewPart = "image" | "video" | "audio";
export const PEOPLE_LIMIT = 24;

/** The client a request is about: only a platform administrator names it. */
export interface At {
  tenant: string | null;
  brand: string | null;
}
export interface Place extends At {
  account?: string | null;
  automation?: string | null;
}
const at = (a: At) => ({ tenant_id: a.tenant, brand_id: a.brand });
const place = (p: Place) => ({ ...at(p), account_id: p.account, automation_id: p.automation });

export const FILTERS = ["provider", "gender", "orientation", "type", "engine", "style", "clothing", "background", "language", "accent"] as const;
export type FilterKey = (typeof FILTERS)[number];
export interface Browse {
  q: string;
  only: string;
  sort: string;
  offset: number;
  filters: Partial<Record<FilterKey, string>>;
}

export const studioApi = {
  people: (kind: Kind, a: At, b: Browse) =>
    sandboxGet<StudioPeople>(`studio/people${qs({ kind, ...at(a), q: b.q.trim(), only: b.only, sort: b.sort === "name" ? null : b.sort, limit: PEOPLE_LIMIT, offset: b.offset || null, ...b.filters })}`),
  filters: (kind: Kind) => sandboxGet<StudioFilters>(`studio/people/filters${qs({ kind })}`),
  person: (p: StudioPersonRef, a: At) => sandboxGet<StudioPerson>(`studio/people/${p.provider_id}/${p.kind}/${seg(p.person_id)}${qs(at(a))}`),
  favourite: (p: StudioPersonRef, a: At, favourite: boolean) => sandboxPut<StudioFavourite>(`studio/favourites${qs({ tenant_id: a.tenant })}`, { provider_id: p.provider_id, kind: p.kind, person_id: p.person_id, favourite }),
  collections: (a: At) => sandboxGet<StudioCollections>(`studio/collections${qs({ tenant_id: a.tenant })}`),
  createCollection: (body: StudioCollectionCreate) => sandboxPost<StudioCollection>("studio/collections", body, intentKey("studio-collection")),
  changeCollection: (id: string, body: StudioCollectionUpdate) => sandboxPatch<StudioCollection>(`studio/collections/${seg(id)}`, body),
  rights: (a: At) => sandboxGet<StudioRights>(`studio/rights${qs({ tenant_id: a.tenant })}`),
  recordRight: (a: At, body: StudioRightCreate) => sandboxPost<StudioRight>(`studio/rights${qs({ tenant_id: a.tenant })}`, body, intentKey("studio-right")),
  decideRight: (a: At, id: string, body: StudioRightDecision) => sandboxPost<StudioRight>(`studio/rights/${seg(id)}/decision${qs({ tenant_id: a.tenant })}`, body, intentKey("studio-right-decision")),
  preferences: (p: Place) => sandboxGet<StudioPreferences>(`studio/preferences${qs(place(p))}`),
  savePreferences: (p: Place, body: StudioPreferencesUpdate) => sandboxPut<StudioPreferences>(`studio/preferences${qs(place(p))}`, body),
  pronunciations: (a: At) => sandboxGet<StudioPronunciations>(`studio/pronunciations${qs(at(a))}`),
  setPronunciation: (a: At, body: StudioPronunciationSet) => sandboxPost<StudioPronunciations>(`studio/pronunciations${qs(at(a))}`, body, intentKey("studio-pronunciation")),
  endPronunciation: (a: At, id: string) => sandboxPost<StudioPronunciations>(`studio/pronunciations/${seg(id)}/end${qs(at(a))}`, {}, intentKey("studio-pronunciation-end")),
  engines: () => sandboxGet<StudioEngines>("studio/engines"),
  speechModels: () => sandboxGet<StudioSpeechModels>("studio/speech-models"),
  recommend: (a: At, body: StudioAsk) => sandboxPost<StudioProposal>(`studio/recommend${qs({ tenant_id: a.tenant })}`, body, intentKey("studio-recommend")),
  estimate: (a: At, body: StudioEstimateBody) => sandboxPost<StudioEstimate>(`studio/estimate${qs({ tenant_id: a.tenant })}`, body, intentKey("studio-estimate")),
  store: (a: At, body: StudioAsk) => sandboxPost<StudioSelection>(`studio/selections${qs({ tenant_id: a.tenant })}`, body, intentKey("studio-selection")),
  selections: (a: At, execution: string | null, offset = 0) => sandboxGet<StudioSelections>(`studio/selections${qs({ ...at(a), execution_id: execution, limit: 20, offset: offset || null })}`),
  override: (a: At, id: string, body: StudioOverride) => sandboxPost<StudioSelection>(`studio/selections/${seg(id)}/override${qs(at(a))}`, body, intentKey("studio-override")),
  catalogue: () => sandboxGet<StudioCatalogueState>("studio/catalogue"),
  importLists: () => sandboxPost<StudioCatalogueState>("studio/catalogue/import", {}, intentKey("studio-import")),
  setSwitch: (on: boolean, reason: string) => sandboxPut<StudioSwitch>("studio/catalogue/switch", { on, reason }),
  sync: (body: StudioSync) => sandboxPost<StudioCatalogueState>("studio/catalogue/sync", body, intentKey("studio-sync")),
  readCredits: () => sandboxPost<StudioCatalogueState>("studio/catalogue/credits", {}, intentKey("studio-credits")),
  libraryVoices: (p: Record<string, string | number | null>) => sandboxGet<StudioLibraryVoices>(`studio/library-voices${qs(p)}`),
  addLibraryVoice: (id: string, name: string, confirm: string) => sandboxPost<StudioLibraryAdded>(`studio/library-voices/${seg(id)}/add`, { name, confirm }, intentKey("studio-voice-add")),
  /** Development testing: a platform administrator names the client, a client's team asks about itself. */
  testMode: (tenant: string | null) => sandboxGet<TestModeOut>(tenant ? `platform/provider-selections/test-mode${qs({ tenant_id: tenant })}` : "media/generations/test-mode"),
  stopTestMode: (tenant: string | null, reason: string) =>
    sandboxPost<TestModeOut>(tenant ? `platform/provider-selections/test-mode/stop${qs({ tenant_id: tenant })}` : "media/generations/test-mode/stop", { reason }, intentKey("test-mode-stop")),
};

// ---- previews ----------------------------------------------------------------------------------------------------------
export interface PreviewFile {
  url: string;
  /** When the file was kept, for one that comes from our own store; null: read from the provider just now. */
  storedAt: string | null;
}

export const previewPath = (p: StudioPersonRef, part: PreviewPart, tenant: string | null) => `studio/people/${p.provider_id}/${p.kind}/${seg(p.person_id)}/preview/${part}${qs({ tenant_id: tenant })}`;
export const libraryPreviewPath = (voice: string) => `studio/library-voices/${seg(voice)}/preview`;

/** The file through the same-origin proxy (which signs the request); the page only ever holds a blob address. */
export async function loadPreview(path: string, signal?: AbortSignal): Promise<PreviewFile> {
  let res: Response;
  try {
    res = await fetch(`/api/sandbox/${path}`, { headers: { accept: "*/*" }, credentials: "same-origin", signal });
  } catch (e) {
    if (signal?.aborted) throw e;
    throw new SandboxApiError("The server cannot be reached.", 0, "NETWORK_ERROR", null, true);
  }
  if (!res.ok) {
    const j = (await res.json().catch(() => null)) as { error_code?: string; message?: string } | null;
    throw new SandboxApiError(j?.message ?? `The preview answered HTTP ${res.status}.`, res.status, j?.error_code ?? `HTTP_${res.status}`, null, res.status >= 500);
  }
  return { url: URL.createObjectURL(await res.blob()), storedAt: res.headers.get("x-preview-stored-at") };
}

export const PREVIEW_PROBLEM: Record<string, string> = {
  READING_IS_OFF: "Reading from the provider is switched off, and this file was not kept earlier.",
  KEY_NOT_CONFIGURED: "This installation cannot read the provider yet.",
  NO_PREVIEW: "The provider offers no such preview.",
  PREVIEW_EXPIRED: "The provider's preview is no longer there.",
};

// ---- words ---------------------------------------------------------------------------------------------------------------
export const PROVIDER_NAME: Record<string, string> = { heygen: "HeyGen", elevenlabs: "ElevenLabs", openai: "OpenAI", mock: "Simulated", cloudinary: "Cloudinary", local: "Made here", none: "Not used" };
export const providerName = (p: string | null | undefined): string => (p ? (serviceName(p) ?? PROVIDER_NAME[p] ?? p) : "not reported");

export const FILTER_LABEL: Record<FilterKey, string> = {
  provider: "Provider", gender: "Gender (provider's label)", orientation: "Orientation", type: "Type", engine: "Works with", style: "Style", clothing: "Clothing", background: "Background", language: "Language", accent: "Accent (provider's label)",
};
const LANGUAGE: Record<string, string> = { en: "English", hi: "Hindi" };
export const languageText = (v: string): string => LANGUAGE[v] ?? v;
export function filterValueText(key: FilterKey, v: string): string {
  if (key === "engine") return choiceName(v);
  if (key === "provider") return providerName(v);
  if (key === "language") return languageText(v);
  const t = v.replace(/_/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

export const LEVEL_TEXT: Record<string, string> = {
  platform: "Platform", client: "Client", brand: "Brand", rule: "Rule", channel: "Channel", automation: "Automation", request: "This piece", installation: "This installation", built_in: "Product default",
};
const SET_BY: Record<string, string> = {
  super_admin: "set by a Super Admin", client: "chosen by the client", workflow_step: "set in a workflow step", request: "chosen for this piece", settings_file: "from a settings file of the installation", ".env": "start value of the installation", product: "built in",
};
/** "Brand, chosen by the client": where a value comes from. */
export const originText = (s: Pick<StudioSetting, "level" | "set_by">): string => `${LEVEL_TEXT[s.level] ?? s.level}, ${SET_BY[s.set_by] ?? s.set_by}`;

const OPTION: Record<string, string> = {
  slower: "A little slower", normal: "As the voice speaks", faster: "A little faster", steady: "Calm and even", natural: "As the voice speaks", expressive: "Lively",
  openai_image: "OpenAI picture", heygen_voice: "HeyGen voice",   automatic: "Automatic", manual: "Exactly the named ones", eleven_multilingual_v2: "Multilingual v2", eleven_v4: "Eleven v4", eleven_v3: "Eleven v3", eleven_flash_v2_5: "Flash v2.5", eleven_flash_v2: "Flash v2",
};
export const optionText = (v: string | null | undefined): string => (v ? (serviceName(v) ?? OPTION[v] ?? choiceName(v)) : "not set");
export const PEOPLE_SETTINGS: Record<string, { kind: Kind; language: string | null }> = { avatar: { kind: "avatar", language: null }, voice_en: { kind: "voice", language: "en" }, voice_hi: { kind: "voice", language: "hi" } };

const RIGHT: Record<string, string> = {
  IN_FORCE: "Right recorded", NOT_RECORDED: "No right recorded", REQUESTED: "Right waits for a decision", REJECTED: "Right was rejected", REVOKED: "Right was withdrawn", EXPIRED: "Right has expired", NOT_COVERED: "Right does not cover this", NOT_NEEDED: "No right needed",
};
export const rightText = (s: string): string => RIGHT[s] ?? s;

// ---- money: a price nobody stated is "not known", and "from" is never shown as the price ------------------------------------
const usd = (m: number): string => `USD ${(m / 1_000_000).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: m !== 0 && Math.abs(m) < 100_000 ? 4 : 2 })}`;
export const usdText = (m: number | null | undefined): string => (m === null || m === undefined ? "not known" : usd(m));

const UNITS: Record<string, [string, string]> = { image: ["picture", "pictures"], character: ["character", "characters"], second: ["second", "seconds"], clip: ["clip", "clips"], request: ["request", "requests"] };
const unitWord = (u: string | null, many: boolean): string => (u ? (UNITS[u]?.[many ? 1 : 0] ?? u.replace(/_/g, " ")) : many ? "units" : "unit");
/** "720 characters". */
export const unitsText = (n: number, unit: string | null): string => `${n.toLocaleString("en-US")} ${unitWord(unit, n !== 1)}`;

export function priceText(p: Pick<StudioPrice, "status" | "unit" | "expected_per_unit" | "highest_per_unit">): string {
  if (p.status === "NO_REQUEST") return "no cost: no provider request";
  if (p.expected_per_unit === null || p.status === "NOT_KNOWN") return "not known";
  // A single character costs so little that it would round to nothing.
  const per = p.unit === "character" ? `${usd(p.expected_per_unit * 1000)} per 1,000 characters` : `${usd(p.expected_per_unit)} per ${unitWord(p.unit, false)}`;
  return p.status === "STARTING_PRICE" ? `from ${per}, final price not confirmed` : per;
}

export function amountText(m: number | null, status: StudioPrice["status"], side: "expected" | "highest"): string {
  if (status === "NO_REQUEST") return "none";
  if (m === null || status === "NOT_KNOWN") return "not known";
  if (status !== "STARTING_PRICE") return usd(m);
  return side === "expected" ? `from ${usd(m)}` : `${usd(m)} (our planning limit)`;
}

/** The sum with its uncertainty in words: a missing price makes it "at least", a starting price makes it "from". */
export function totalText(e: Pick<StudioEstimate, "expected_microcredits" | "highest_microcredits" | "complete" | "not_confirmed" | "lines">): { expected: string; highest: string } {
  if (e.lines.every((l) => l.price?.status === "NO_REQUEST")) return { expected: "nothing: no provider request", highest: "nothing: no provider request" };
  if (e.expected_microcredits === null || e.highest_microcredits === null || e.lines.every((l) => l.price?.status === "NO_REQUEST" || l.expected_microcredits === null)) return { expected: "not known", highest: "not known" };
  const lead = !e.complete ? "at least " : e.not_confirmed.length ? "from " : "";
  return { expected: lead + usd(e.expected_microcredits), highest: !e.complete ? "not known" : usd(e.highest_microcredits) + (e.not_confirmed.length ? " (our planning limit)" : "") };
}

/** Only the settings that differ from what is stored at this level; null gives the inherited value back. */
export function changesOf(settings: readonly StudioSetting[], draft: Record<string, string | null>): StudioChanges {
  const out: Record<string, string | null> = {};
  for (const s of settings) if (s.key in draft && draft[s.key] !== s.set_here) out[s.key] = draft[s.key];
  return out as StudioChanges;
}

/** "5 Jan 2027" for a calendar day (never shifted by a time zone). */
export function dateText(day: string | null | undefined): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(day ?? "");
  return m ? new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : "not reported";
}

/** A voice the provider will end, or has ended: said before it is chosen and where it is set. Null when no end is announced. */
export function endsText(day: string | null | undefined, today: string = new Date().toISOString().slice(0, 10)): string | null {
  if (!day) return null;
  return day.slice(0, 10) < today ? `The provider ended this voice on ${dateText(day)}. Choose another voice.` : `The provider ends this voice on ${dateText(day)}. Choose another voice before then.`;
}
export const notesText = (n: readonly StudioNote[]): string => n.map((x) => x.message).join(" ");
export const personKey = (p: Pick<StudioPersonRef, "provider_id" | "person_id">): string => `${p.provider_id}:${p.person_id}`;

export const SECTIONS = [
  { key: "presenters", label: "Presenters" }, { key: "voices", label: "Voices" }, { key: "preferences", label: "Preferences" }, { key: "plan", label: "Choice and cost" },
  { key: "rights", label: "Own avatars and rights" }, { key: "collections", label: "Collections" }, { key: "engines", label: "Engines and budget" },
  { key: "lists", label: "Provider lists", admin: true }, { key: "voice-library", label: "Voice Library", admin: true },
] as const;
export type SectionKey = (typeof SECTIONS)[number]["key"];
