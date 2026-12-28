/** Avatar & Voice Studio fixtures (Mission 44). Synthetic people, prices and dates; no provider and no real look. */
import { T } from "./m37-backend";

export const note = (code: string, message: string) => ({ code, message });
export const person = (person_id: string, name: string, over: Record<string, unknown> = {}) => ({
  provider_id: "heygen", kind: "avatar", person_id, name, group_id: null, type: "avatar", gender: null, orientation: "portrait", own: false, available: true, selectable: true,
  blocked_by: [], needed_for_real: [], rights: { status: "NOT_NEEDED", expires_on: null }, engines: ["avatar_6"], provider_engines: [], languages: [], accents: [], styles: ["business"],
  clothing: [], backgrounds: [], tags: ["business"], previews: ["image"], favourite: false, collections: [], last_seen_at: T, voice: null, ...over,
});
export const voice = (person_id: string, name: string, over: Record<string, unknown> = {}) =>
  person(person_id, name, {
    provider_id: "elevenlabs", kind: "voice", type: "professional", orientation: null, engines: [], languages: ["en", "hi"], previews: ["audio"],
    voice: { characteristics: { use_case: "narration" }, description: null, ends_on: null, free_plan_allowed: null, from_voice_library: false, models: [], note: null, notice_days: null, tiers: [], verified_languages: [] }, ...over,
  });
export const age = (provider_id: string, stale = false) => ({ provider_id, read_at: T, complete_read_at: T, age_days: stale ? 41.5 : 0.4, stale });
export const people = (items: Record<string, unknown>[], over: Record<string, unknown> = {}) => ({
  kind: items[0]?.kind ?? "avatar", tenant_id: "fx-client-a", brand_id: null, items, total: items.length, limit: 24, offset: 0, lists: [age("heygen"), age("elevenlabs")], ...over,
});
export const FILTERS = { kind: "avatar", source: "stored", sorts: ["name", "newest", "group"], filters: { orientation: [{ value: "portrait", count: 2 }], engine: [{ value: "avatar_6", count: 2 }] } };
export const setting = (key: string, label: string, over: Record<string, unknown> = {}) => ({
  key, label, value: null, value_name: null, inherited: null, inherited_name: null, set_here: null, level: "built_in", set_by: "product", fallback: false, may_change: true, options: [], ...over,
});
export const SAID = { tenant_id: "fx-client-a", brand_id: "fx-brand-a", may_change: true, most: 200, items: [{ pronunciation_id: "3f0a6a51-0000-4000-8000-000000000001", language: null, written: "SIP", spoken: "S I P", created_by: "fx-editor", created_at: "2026-12-21T10:00:00.000Z" }] };
export const PREFS = {
  tenant_id: "fx-client-a", brand_id: null, account_id: null, automation_id: null, level: "client", levels: ["client", "platform", "built_in"], problem: null, version: 3, client_may: { avatar: ["*"], voice_en: ["*"] },
  settings: [
    setting("mode", "How a presenter and a voice are chosen", { value: "automatic", options: ["manual", "automatic"] }),
    setting("avatar", "Presenter", { value: "look_b", value_name: "Look B", inherited: "look_b", inherited_name: "Look B", level: "platform", set_by: "super_admin" }),
    setting("voice_en", "English voice", { value: "v_a", value_name: "Voice A", inherited: "v_b", inherited_name: "Voice B", set_here: "v_a", level: "client", set_by: "client" }),
    setting("pace", "Pace of the voice", { value: "normal", inherited: "normal", level: "built_in", set_by: "product", options: ["slower", "normal", "faster"] }),
    setting("delivery", "Delivery", { value: "natural", inherited: "natural", level: "built_in", set_by: "product", options: ["steady", "natural", "expressive"] }),
    setting("quality", "Quality goal", { value: "best", inherited: "best", level: "platform", set_by: "super_admin", may_change: false, options: ["draft", "standard", "best"] }),
  ],
};
export const price = (status: string, per: number | null, unit: string | null) => ({ status, unit, expected_per_unit: per, highest_per_unit: per === null ? null : per * 2, source: "fixture" });
export const ENGINES = {
  items: [
    { key: "avatar_6", label: "Avatar VI", part: "presenter", provider_id: "heygen", setting: null, languages: null, clip_seconds: null, note: "Newest.", needed_for_real: [note("X", "A plan is needed.")], price: price("STARTING_PRICE", 50_000, "second") },
    { key: "clip", label: "Clip engine", part: "broll", provider_id: "openai", setting: null, languages: null, clip_seconds: [5, 10], note: "", needed_for_real: [], price: price("NOT_KNOWN", null, null) },
  ],
};
export const MODELS = {
  automatic: "eleven_multilingual_v2", read_at: null,
  items: [{ model_id: "eleven_multilingual_v2", name: "Multilingual v2", good_for: "Long lessons", languages: ["en", "hi"], max_characters: 10_000, credits_per_character: 1, credits_from: "documentation", account: "NOT_READ", usable: true, why_not: null, price: price("PUBLISHED", 80, "character") }],
};
const candidate = (person_id: string, name: string, provider_id: string) => ({ person_id, name, provider_id, engines: [], gender: null, needed_for_real: [], points: 5, reasons: ["named in the client settings"], rights: "NOT_NEEDED" });
export const PROPOSAL = {
  mode: "automatic", status: "PROPOSED", simulated: true, avatar: candidate("look_b", "Look B", "heygen"), voice: candidate("v_a", "Voice A", "elevenlabs"), candidates: { avatar: [candidate("look_b", "Look B", "heygen")], voice: [] },
  engine: { engine: "avatar_6", provider_id: "heygen", reasons: ["the look works with it"], passed_over: [] }, model: null, narration: "elevenlabs", presenter: "heygen", speech_model: null, quality: "best",
  needed_for_real: [note("PLAN", "The provider plan is not confirmed.")], notes: [], passed_over: [],
};
const line = (label: string, p: ReturnType<typeof price>, e: number | null) => ({ label, part: label, provider_id: "heygen", engine: null, requests: 1, unit: p.unit, units: 30, price: p, expected_microcredits: e, highest_microcredits: e === null ? null : e * 2, reasons: [] });
export const ESTIMATE = {
  assumed: [], complete: false, credits: null, expected_microcredits: 1_500_000, expected_usd: "1.50", highest_microcredits: 3_000_000, highest_usd: "3.00", lines: [line("Presenter video", price("STARTING_PRICE", 50_000, "second"), 1_500_000), line("Clips", price("NOT_KNOWN", null, null), null)],
  needed_for_real: [note("PLAN", "The provider plan is not confirmed.")], not_confirmed: ["Presenter video"], not_known: ["Clips"], note: "Nothing was reserved.", shape: "short", simulated_microcredits: 0, within_budget: null,
};
export const listState = (provider_id: string, kind: string, over: Record<string, unknown> = {}) => ({ provider_id, kind, total: 12_307, available: 12_300, read_at: T, complete_read_at: T, age_days: 0.5, stale: false, last_try: null, ...over });
export const CATALOGUE = {
  credits: null, readings: [], switch: { on: false, reason: null, changed_at: null, changed_by: null, not_possible_here: null },
  lists: [listState("heygen", "avatar", { stale: true, age_days: 41.5 }), listState("elevenlabs", "voice", { total: 25, available: 25, last_try: { status: "PARTIAL", error_code: "TIMEOUT", started_at: T, can_go_on: true } })],
};
export const LIBRARY = {
  source: "stored", page: 0, limit: 24, more: false, total: 1, problem: note("READING_IS_OFF", "Reading is switched off."),
  items: [{ voice_id: "lib_1", name: "Library Voice", language: "en", locale: null, accent: "british", gender: "female", age: null, category: "professional", descriptive: null, description: null, use_case: "narration", has_preview: true, in_account: false, can_be_added: true, blocked_by: [], free_plan_allowed: null, notice_days: 90, rate: 1, read_at: T, selectable: false }],
};
export const COLLECTION = { collection_id: "11111111-1111-4111-8111-111111111111", name: "Business presenters", description: "For lessons", status: "active", avatars: 3, voices: 0, clients: ["fx-client-a"], updated_at: T, version: 1 };
export const RIGHT = {
  right_id: "22222222-2222-4222-8222-222222222222", provider_id: "heygen", kind: "avatar", person_id: "look_own", display_name: "Own Look", custom: true, subject: "Test Person", status: "REQUESTED", in_force: false, uses: ["ads"], languages: ["en"], brands: [], voice_ids: [], consent_ref: "DOC-1",
  expires_on: "2027-12-31", requested_by: "fx-editor", created_at: T, decided_at: null, decided_by: null, decision_note: null, may_decide: false, why_not: "ROLE",
};
export const studioGets = (): Record<string, unknown> => ({
  "studio/people/filters": FILTERS, "studio/preferences": PREFS, "studio/pronunciations": SAID, "studio/engines": ENGINES, "studio/speech-models": MODELS, "studio/collections": { items: [COLLECTION] }, "studio/rights": { items: [RIGHT] }, "studio/catalogue": CATALOGUE,
  "studio/library-voices": LIBRARY, "studio/selections": { tenant_id: "fx-client-a", brand_id: null, items: [], total: 0, limit: 10, offset: 0 },
});
/** `/studio/people` answers for both kinds from one path, so it is a handler. */
export const byKind = (search: string) => (new URLSearchParams(search).get("kind") === "voice" ? people([voice("v_a", "Voice A"), voice("v_b", "Voice B")]) : people([person("look_a", "Look A"), person("look_b", "Look B")]));
