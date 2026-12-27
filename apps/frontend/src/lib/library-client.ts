/**
 * Mission 45: the library of knowledge people feed. The same calls for the platform's own knowledge and for the private
 * knowledge of one client. What a person may do comes with every answer (`may_feed`, `may`), the backend decides.
 */
import type {
  AiUseDecision, AiUseDecisionIn, AiUseOverview, AiUseSource,
  CompetitorBook,
  GuideIn, GuideProposal,
  LibraryConsequence,
  LibraryDecisionIn,
  LibraryDeleted,
  LibraryDetails,
  LibraryEntries,
  LibraryEntry,
  LibraryEntryDetail,
  LibraryFed,
  LibraryFeedIn,
  LibraryJob,
  LibraryJobs,
  LibraryOptions,
  LibraryVersionIn,
  PlaygroundAnswer,
  PlaygroundAsk,
  PlaygroundTries,
  RivalIn,
  RivalNoteIn,
  SubjectGuides,
} from "../contracts/generated";
import { qs, seg } from "./category-intel";
import { sandboxGet, sandboxPost, sandboxPut } from "./sandbox-client";

/** Whose knowledge: `null` is the platform, otherwise one client. */
export type Owner = string | null;

export function libraryApi(owner: Owner) {
  const base = owner === null ? "platform/library" : `clients/${seg(owner)}/library`;
  const at = (id: string, rest = "") => `${base}/${seg(id)}${rest}`;
  return {
    list: (f: Record<string, string | number | null | undefined>) => sandboxGet<LibraryEntries>(`${base}${qs(f)}`),
    feed: (body: LibraryFeedIn, key: string) => sandboxPost<LibraryFed>(base, body, key),
    aiUse: (state: AiUseSource["ai_use"]) => sandboxGet<AiUseOverview>(`${base}/ai-use${qs({ state })}`),
    decideAiUse: (body: AiUseDecisionIn, key: string) => sandboxPost<AiUseDecision>(`${base}/ai-use`, body, key),
    guides: () => sandboxGet<SubjectGuides>(`${base}/guides`),
    guideProposal: (id: string) => sandboxGet<GuideProposal>(at(id, "/guide-proposal")),
    saveGuide: (body: GuideIn, key: string) => sandboxPost<LibraryFed>(`${base}/guides`, body, key),
    jobs: (limit = 30) => sandboxGet<LibraryJobs>(`${base}/jobs${qs({ limit })}`),
    retry: (jobId: string, key: string) => sandboxPost<LibraryFed>(`${base}/jobs/${seg(jobId)}/retry`, {}, key),
    stop: (jobId: string, key: string) => sandboxPost<LibraryJob>(`${base}/jobs/${seg(jobId)}/stop`, {}, key),
    entry: (id: string, version?: number | null) => sandboxGet<LibraryEntryDetail>(at(id, qs({ version }))),
    edit: (id: string, body: LibraryDetails) => sandboxPut<LibraryEntryDetail>(at(id), body),
    newVersion: (id: string, body: LibraryVersionIn, key: string) => sandboxPost<LibraryFed>(at(id, "/versions"), body, key),
    useVersion: (id: string, v: number, reason: string, key: string) => sandboxPost<LibraryEntryDetail>(at(id, `/versions/${v}/use`), { reason }, key),
    review: (id: string, v: number, body: LibraryDecisionIn, key: string) => sandboxPost<LibraryEntryDetail>(at(id, `/versions/${v}/review`), body, key),
    originalHref: (id: string, v: number) => `/api/sandbox/${base}/${seg(id)}/versions/${v}/original`,
    again: (id: string, key: string) => sandboxPost<LibraryFed>(at(id, "/again"), {}, key),
    archive: (id: string, reason: string, key: string) => sandboxPost<LibraryEntryDetail>(at(id, "/archive"), { reason }, key),
    bringBack: (id: string, key: string) => sandboxPost<LibraryEntryDetail>(at(id, "/bring-back"), {}, key),
    consequence: (id: string) => sandboxGet<LibraryConsequence>(at(id, "/consequence")),
    remove: (id: string, reason: string, key: string) => sandboxPost<LibraryDeleted>(at(id, "/delete"), { reason }, key),
  };
}

/** A question to the knowledge. Asking stores the question and what was found, so a reload shows it again. */
export const playgroundApi = {
  ask: (body: PlaygroundAsk, key: string) => sandboxPost<PlaygroundAnswer>("knowledge-playground/tries", body, key),
  tries: (tenant: string, brand: string) => sandboxGet<PlaygroundTries>(`knowledge-playground/tries${qs({ tenant_id: tenant, brand_id: brand, limit: 15 })}`),
};

/** What a brand sees at its competitors. Every change answers with the whole book as it is stored now. */
export function bookApi(tenant: string, brand: string) {
  const book = `clients/${seg(tenant)}/brands/${seg(brand)}/competitor-book`;
  return {
    read: () => sandboxGet<CompetitorBook>(book),
    add: (body: RivalIn, key: string) => sandboxPost<CompetitorBook>(`${book}/competitors`, body, key),
    edit: (id: string, body: RivalIn) => sandboxPut<CompetitorBook>(`${book}/competitors/${seg(id)}`, body),
    note: (body: RivalNoteIn, key: string) => sandboxPost<CompetitorBook>(`${book}/notes`, body, key),
    withdraw: (noteId: string, reason: string, key: string) => sandboxPost<CompetitorBook>(`${book}/notes/${seg(noteId)}/withdraw`, { reason }, key),
    study: (key: string) => sandboxPost<LibraryFed>(`${book}/study`, {}, key),
  };
}

export const libraryOptions = () => sandboxGet<LibraryOptions>("library/options");

type Tone = "ok" | "warn" | "bad" | "info" | "";
export type EntryState = LibraryEntry["state"];
export type Stage = LibraryJob["stage"];

export const ENTRY_STATE: Record<EntryState, [string, Tone]> = {
  working: ["Being read", "info"],
  waits_for_review: ["Waits for another person", "warn"],
  failed: ["Could not be read", "bad"],
  stopped: ["Stopped", "warn"],
  in_use: ["In use", "ok"],
  not_yet_valid: ["Not valid yet", "warn"],
  expired: ["Out of date, not used", "warn"],
  archived: ["Archived, not used", ""],
  deleted: ["Deleted", ""],
};

/** The way of a file. The last step is `ready`, or `review` when another person has to look at it. */
export const STAGES: [Stage, string][] = [
  ["uploaded", "Received"],
  ["queued", "Waiting"],
  ["extracting", "Reading the text"],
  ["checking", "Checking"],
  ["indexing", "Making it findable"],
  ["ready", "Ready"],
];
export const STAGE_TEXT: Record<Stage, [string, Tone]> = {
  uploaded: ["Received", "info"],
  queued: ["Waiting", "info"],
  extracting: ["Reading the text", "info"],
  checking: ["Checking", "info"],
  indexing: ["Making it findable", "info"],
  ready: ["Ready", "ok"],
  review: ["Waits for another person", "warn"],
  failed: ["Failed", "bad"],
  stopped: ["Stopped", "warn"],
};
export const isOpen = (s: Stage) => STAGES.slice(0, 5).some(([k]) => k === s);

/** How many steps are done, from the stored history (a repeated step counts once). */
export function stepsDone(job: { stage: Stage; history?: { stage: string }[] }): number {
  if (job.stage === "ready" || job.stage === "review") return STAGES.length;
  const seen = [...(job.history ?? []).map((h) => h.stage), job.stage];
  return Math.max(0, ...seen.map((s) => STAGES.findIndex(([k]) => k === s)));
}

export const KIND_TEXT: Record<LibraryEntry["kind"], string> = { file: "Document", text: "Text", address: "Web page", image: "Picture", transcript: "Transcript" };
export const SCOPE_TEXT: Record<LibraryEntry["scope"], string> = { platform: "Everyone", category: "One subject area", client: "Whole client", brand: "One brand" };
export const TRUST_TEXT: Record<LibraryEntry["trust"], string> = { high: "High: checked or official", normal: "Normal", low: "Low: a hint only, never proof" };
export const PURPOSE_TEXT = { facts: "Knowledge", guide: "Guide of a subject area", competitors: "Study of competitors" } as const;
export const REVIEW_TEXT = { unreviewed: "Not approved yet: context only", approved: "Approved: may support a statement", rejected: "Refused" } as const;
export const BASIS_TEXT: Record<LibraryEntry["permission_basis"], string> = {
  client_supplied: "The client gave it to us",
  own_property: "It is our own",
  licensed: "We have a licence",
  open_license: "It has an open licence",
  public_api_terms: "The terms of a public service allow it",
};

/** May AI read it: the word, the tone and what it means. */
export const AI_USE_TEXT: Record<AiUseSource["ai_use"], [string, Tone, string]> = {
  unknown: ["Not decided", "warn", "AI does not read it until somebody says so."],
  allowed: ["AI may read it", "ok", "AI may read it."],
  refused: ["AI may not read it", "", "AI does not read it. People still see it."],
};
export interface AiUseAnswer { answer: "" | "allowed" | "refused"; note: string }
export const NO_AI_ANSWER: AiUseAnswer = { answer: "", note: "" };
/** What a form sends. An open question is not sent at all: the backend keeps it as not decided. */
export const aiUseBody = (v: AiUseAnswer): { ai_use?: "allowed" | "refused"; ai_use_note?: string } => (v.answer ? { ai_use: v.answer, ...(v.note.trim() ? { ai_use_note: v.note.trim() } : {}) } : {});
export const basesFor = (owner: Owner) => (Object.keys(BASIS_TEXT) as LibraryEntry["permission_basis"][]).filter((b) => owner !== null || b !== "client_supplied");

export const extensionOf = (name: string) => (name.includes(".") ? name.slice(name.lastIndexOf(".") + 1).toLowerCase() : "");
export const isPicture = (name: string) => ["png", "jpg", "jpeg", "webp"].includes(extensionOf(name));

/** What the page can say before a file is sent; the backend checks again. */
export function fileProblem(f: { name: string; size: number }, o: LibraryOptions): string | null {
  const ext = extensionOf(f.name);
  if (!o.file_types.includes(ext)) return `${ext ? `.${ext} files` : "Files without a type in their name"} cannot be read. Possible are: ${o.file_types.join(", ")}.`;
  if (f.size <= 0) return "The file is empty.";
  const most = o.largest_by_type[ext] ?? o.largest_file;
  return f.size > most ? `The file is larger than ${Math.round(most / 1048576)} MB.` : null;
}

/** A day from a date field as the moment the backend stores: from its start, or until its end. */
export const dayStart = (d: string) => (d ? `${d}T00:00:00.000Z` : null);
export const dayEnd = (d: string) => (d ? `${d}T23:59:59.000Z` : null);
export const dayOf = (at: string | null | undefined) => (at ? at.slice(0, 10) : "");
export const words = (s: string) => [...new Set(s.split(/[,;\n]/).map((x) => x.trim()).filter(Boolean))];
