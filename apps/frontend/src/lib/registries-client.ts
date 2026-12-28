/**
 * Final mission FM-6: consent, destination-verification and platform link-rule registries (Batch 7 lane E backend,
 * publishing/registries). Append-only: RECORD or REVOKE by a human brand_editor/publisher; a RECORD counts (W15) only
 * when ACTIVE, i.e. approved by a different human sandbox_approver (SELF_REVIEW refused). Nothing is published.
 * Client validation mirrors publishing/registries/store.py `validate`; the backend re-validates everything.
 */
import type { ChannelGrowth, NextSteps, PlatformRules, Playlists, RegistryEntryCreate, RegistryEntryList, RegistryEntryView, RegistryReviewCreate, ResultOrigins } from "../contracts/generated";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export type RegistryName = RegistryEntryView["registry"];
export const REGISTRIES: { id: RegistryName; title: string; subject: string; hint: string }[] = [
  { id: "consent", title: "Consent", subject: "Subject key (e.g. audience or contact list reference)", hint: "Needs a lawful basis and a purpose (3-200 characters each)." },
  { id: "destination", title: "Destination verification", subject: "Destination URL (https, no credentials)", hint: "The text of a real piece leads to the page that fits its topic. A page without a purpose fits every topic; a regulated page is never put in by itself. Without its notice the page is registered, but no real post leads to it." },
  { id: "link_rule", title: "Platform link rule", subject: "Platform id (lowercase, e.g. whatsapp)", hint: "Whether a post on that platform may have a link. Without the tick, real pieces get none, and a post with a link is stopped there until another person approves a new rule." },
  { id: "callback_source", title: "Reporting source", subject: "Name (small letters, digits, hyphens)", hint: "A website or shop that reports clicks and results. The server keeps its key; here only the name of the key is recorded." },
  { id: "journey", title: "Journey", subject: "Name (small letters, digits, hyphens)", hint: "Joins a published piece, the page it links to and the consent to measure. Its results show on the Analytics page." },
  { id: "visit_rule", title: "Qualified visit", subject: "Definition", hint: "What a website counts as a qualified visit. Its report names the entry it counted under. A new definition starts a new count; figures of two definitions are never added." },
  { id: "metric", title: "Meaning of a figure", subject: "Figure", hint: "What a figure of the platform counts, from the platform's own description. It is shown beside the figure." },
];

const seg = (s: string) => encodeURIComponent(s);

export const registriesApi = {
  /** `tenant`: the client a platform administrator reads; the server decides and records it. */
  entries: (registry: RegistryName, brandId: string, tenant: string | null = null) =>
    sandboxGet<RegistryEntryList>(`registries/${registry}/entries?${new URLSearchParams({ brand_id: brandId, limit: "100", ...(tenant ? { tenant_id: tenant } : {}) })}`),
  /** What is recorded about one subject, the newest first. */
  of: (registry: RegistryName, brandId: string, subject: string) =>
    sandboxGet<RegistryEntryList>(`registries/${registry}/entries?${new URLSearchParams({ brand_id: brandId, subject_key: subject, limit: "20" })}`),
  create: (registry: RegistryName, body: RegistryEntryCreate, key: string) => sandboxPost<RegistryEntryView>(`registries/${registry}/entries`, body, key),
  review: (registry: RegistryName, entryId: string, body: RegistryReviewCreate, key: string) =>
    sandboxPost<RegistryEntryView>(`registries/${registry}/entries/${seg(entryId)}/review`, body, key),
};

/** What each piece asks for, with the counted clicks and results. */
export const stepsApi = { view: (brandId: string) => sandboxGet<NextSteps>(`next-steps?${new URLSearchParams({ brand_id: brandId })}`) };

/** The channels over time: approved figures, invitations, and what automatic posting still needs. */
export const originsApi = { view: (brandId: string) => sandboxGet<ResultOrigins>(`result-origins?${new URLSearchParams({ brand_id: brandId })}`) };
export const growthApi = { view: (brandId: string) => sandboxGet<ChannelGrowth>(`channel-growth?${new URLSearchParams({ brand_id: brandId })}`) };

/** Playlists of published videos, which of them are still active, and what could belong together. */
export const playlistsApi = { view: (brandId: string) => sandboxGet<Playlists>(`playlists?${new URLSearchParams({ brand_id: brandId })}`) };
/** The official rules of each platform: what our AI saw and what two people of the client stand for. */
export const rulesApi = { view: (brandId: string) => sandboxGet<PlatformRules>(`platform-rules?${new URLSearchParams({ brand_id: brandId })}`) };

export interface RegistryDraft {
  registry: RegistryName;
  action: "RECORD" | "REVOKE";
  subject: string;
  basis: string;
  purpose: string;
  /** A consent that also covers which registered pages one visit opens. */
  pages: boolean;
  regulated: boolean;
  linksAllowed: boolean;
  /** Mission 45: a reporting source and a journey. */
  provider: string;
  providerAccount: string;
  destination: string;
  keyRef: string;
  title: string;
  jobId: string;
  source: string;
  consent: string;
  expiresOn: string;
  /** What a figure counts. */
  counts: string;
  countWindow: string;
  sourceUrl: string;
  numerator: string;
  denominator: string;
  refresh: string;
  splitBy: string;
  permission: string;
  /** Where a page may stand, and the page that takes its place. */
  languages: string;
  platforms: "" | "whatsapp" | "youtube";
  replacement: string;
  /** The notice that has to stand on the page, and what its forms may ask for. */
  notice: string;
  forms: PageForm[];
  note: string;
}

export const EMPTY_REGISTRY_DRAFT: Omit<RegistryDraft, "registry"> = {
  action: "RECORD", subject: "", basis: "", purpose: "", pages: false, regulated: false, linksAllowed: false, note: "",
  provider: "own-website", providerAccount: "", destination: "", keyRef: "BN_CALLBACK_KEY_", title: "", jobId: "", source: "", consent: "", expiresOn: "", counts: "", countWindow: "", sourceUrl: "",
  numerator: "", denominator: "", refresh: "", splitBy: "", permission: "", languages: "", platforms: "", replacement: "", notice: "", forms: [],
};

export type PageForm = "payment" | "sign_in" | "personal_data";
export const PAGE_FORMS: { id: PageForm; label: string }[] = [
  { id: "payment", label: "a payment" }, { id: "sign_in", label: "a sign-in" }, { id: "personal_data", label: "personal data" },
];

/** Registries with one fixed subject: nobody has to type it. */
export const FIXED_SUBJECT: Partial<Record<RegistryName, string>> = { visit_rule: "qualified-visit" };

const PLATFORM = /^[a-z][a-z0-9_]{0,39}$/; // store.py PLATFORM_RE
const NAME = /^[a-z0-9][a-z0-9-]{2,59}$/; // store.py NAME_RE

function httpsUrl(s: string): boolean {
  try {
    const u = new URL(s);
    return u.protocol === "https:" && !!u.hostname && !u.username && !u.password;
  } catch {
    return false;
  }
}

export function registryDraftErrors(d: RegistryDraft): string[] {
  const e: string[] = [];
  const s = d.subject.trim();
  if (!s) e.push("Subject key is required.");
  if (s.length > 500) e.push("Subject key: at most 500 characters.");
  if (d.registry === "destination" && s && !httpsUrl(s)) e.push("A destination subject is an https URL without credentials.");
  if (d.registry === "destination" && d.action === "RECORD" && d.purpose.trim() && (d.purpose.trim().length < 3 || d.purpose.trim().length > 200)) e.push("What the page is for: 3-200 characters (or leave it empty).");
  if (d.registry === "destination" && d.action === "RECORD" && d.languages.trim() && !/^[a-z]{2}(\s*,\s*[a-z]{2})*$/.test(d.languages.trim())) e.push("Languages: two small letters each, for example en, hi.");
  if (d.registry === "destination" && d.action === "RECORD" && d.replacement.trim() && !httpsUrl(d.replacement.trim())) e.push("The page that takes its place: an https address.");
  if (d.registry === "destination" && d.action === "RECORD" && d.notice.trim() && d.notice.trim().length < 10) e.push("The notice on the page: 10-500 characters, exactly as it stands there.");
  if (d.registry === "link_rule" && s && !PLATFORM.test(s)) e.push("A link-rule subject is a platform id (lowercase).");
  if ((d.registry === "callback_source" || d.registry === "journey") && s && !NAME.test(s)) e.push("Name: 3-60 small letters, digits and hyphens.");
  if (d.action === "RECORD" && (d.registry === "callback_source" || d.registry === "journey") && !d.destination) e.push("Choose the page.");
  if (d.action === "RECORD" && d.registry === "callback_source") {
    if (!NAME.test(d.provider.trim())) e.push("Provider: a short name such as own-website.");
    if (!/^[A-Za-z0-9._:/-]{1,120}$/.test(d.providerAccount.trim())) e.push("Account: the name of the website or shop.");
    if (!/^BN_CALLBACK_KEY_[A-Z0-9_]{1,40}$/.test(d.keyRef.trim())) e.push("Name of the key: BN_CALLBACK_KEY_ and capital letters. Never the key itself.");
  }
  if (d.action === "RECORD" && d.registry === "journey") {
    if (!d.title.trim()) e.push("Give the journey a title.");
    if (!d.jobId) e.push("Choose the published piece.");
    if (!d.consent) e.push("Choose the consent to measure.");
    if (!d.expiresOn) e.push("Choose the last day.");
  }
  if (d.action === "RECORD" && d.registry === "metric") {
    if (d.title.trim().length < 2 || d.title.trim().length > 60) e.push("Short name: 2-60 characters.");
    if (d.counts.trim().length < 10 || d.counts.trim().length > 300) e.push("What it counts: 10-300 characters.");
    if (d.countWindow.trim() && (d.countWindow.trim().length < 3 || d.countWindow.trim().length > 100)) e.push("Which days: 3-100 characters (or leave it empty).");
    if (!httpsUrl(d.sourceUrl.trim())) e.push("Source: the https address where the platform describes the figure.");
    if (!!d.numerator.trim() !== !!d.denominator.trim()) e.push("A rate has both parts: what is divided and what it is divided by.");
  }
  if (d.action === "RECORD" && d.registry === "visit_rule") {
    if (d.title.trim().length < 2 || d.title.trim().length > 60) e.push("Short name: 2-60 characters.");
    if (d.counts.trim().length < 10 || d.counts.trim().length > 300) e.push("What has to happen: 10-300 characters.");
  }
  if (d.action === "RECORD" && d.registry === "consent") {
    for (const [k, v] of [["Basis", d.basis], ["Purpose", d.purpose]] as const) {
      const n = v.trim().length;
      if (n < 3 || n > 200) e.push(`${k}: 3-200 characters.`);
    }
  }
  const n = d.note.trim().length;
  if (n > 0 && (n < 3 || n > 1000)) e.push("Note: 3-1000 characters (or leave it empty).");
  return e;
}

export function registryBody(d: RegistryDraft, brandId: string): RegistryEntryCreate {
  let value: Record<string, unknown> = {};
  if (d.action === "RECORD") {
    if (d.registry === "consent") value = { basis: d.basis.trim(), purpose: d.purpose.trim(), ...(d.pages ? { pages: true } : {}) };
    else if (d.registry === "destination") value = { regulated: d.regulated, ...(d.purpose.trim() ? { purpose: d.purpose.trim() } : {}), ...(d.languages.trim() ? { languages: d.languages.split(",").map((x) => x.trim()) } : {}), ...(d.platforms ? { platforms: [d.platforms] } : {}), ...(d.replacement.trim() ? { replacement: d.replacement.trim() } : {}), ...(d.notice.trim() ? { notice: d.notice.trim() } : {}), ...(d.forms.length ? { forms: d.forms } : {}) };
    else if (d.registry === "callback_source") value = { provider: d.provider.trim(), provider_account: d.providerAccount.trim(), destination: d.destination, key_ref: d.keyRef.trim() };
    else if (d.registry === "journey") value = { name: d.title.trim(), job_id: d.jobId, destination: d.destination, source: d.source || null, consent: d.consent, expires_on: d.expiresOn };
    else if (d.registry === "visit_rule") value = { label: d.title.trim(), meaning: d.counts.trim() };
    else if (d.registry === "metric") value = { label: d.title.trim(), counts: d.counts.trim(), window: d.countWindow.trim() || null, source_url: d.sourceUrl.trim(), ...Object.fromEntries(([["numerator", d.numerator], ["denominator", d.denominator], ["refresh", d.refresh], ["split_by", d.splitBy], ["permission", d.permission]] as const).filter(([, x]) => x.trim()).map(([k, x]) => [k, x.trim()])) };
    else value = { links_allowed: d.linksAllowed };
  }
  return { subject_key: d.subject.trim(), action: d.action, value, brand_id: brandId || null, note: d.note.trim() || null };
}

/** What the server says about this signed-in person and one entry (Mission 46: names are not compared here, a person can have two accounts). */
export type Checkable = Pick<RegistryEntryView, "entry_id" | "may_decide" | "why_not">;

/** Why this person cannot check a waiting entry; `role` is the page's own sentence about the missing role. */
export function checkBlock(e: Checkable, role: string | null): string | null {
  if (e.may_decide) return null;
  if (e.why_not === "OWN_WORK") return "You recorded this entry, with this account or another one of yours, so another approver has to check it.";
  if (e.why_not === "OTHER_PROPERTY") return "This does not belong to your property alone, so somebody who works for the whole brand checks it.";
  return role ?? "The system does not accept your check of this entry.";
}

/** Why the review buttons of an entry are disabled (null = the backend may accept it). */
export function reviewBlock(e: RegistryEntryView, role: string | null): string | null {
  if (e.action === "REVOKE") return "A revocation applies at once and is not reviewed.";
  if (e.review) return `Already ${e.review.decision.toLowerCase()} by ${e.review.reviewer_id}.`;
  if (e.synthetic) return "A test entry is reviewed only by a fixture; it never counts.";
  return checkBlock(e, role);
}

export const REGISTRY_STATUS_TEXT: Record<RegistryEntryView["status"], string> = {
  ACTIVE: "Active: approved and current",
  PENDING_REVIEW: "Waits for the check of another approver; it does not count yet",
  REJECTED: "Rejected by the reviewer; does not count",
  REVOCATION: "Revocation: the subject no longer counts",
  SUPERSEDED: "Superseded by a later entry",
  SYNTHETIC_NOT_COUNTED: "Test: never counts",
};
