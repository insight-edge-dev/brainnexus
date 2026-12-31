/**
 * Mission 48 (PROPOSED ADR-0089, beyond RC4): the research about one company, `clients/{t}/brands/{b}/company-intelligence` (backend: brain_nexus.intelligence).
 * The server decides who may read, change and approve; this file names the paths, the twenty screens and the words for what comes back.
 */
import type {
  CiAnswers, CiBatches, CiCompetitors, CiContradictions, CiCoverage, CiDecideIn, CiDecisions, CiFactIn, CiFacts, CiFactState, CiGaps, CiGapState, CiHistory, CiIdeas, CiIdeasTaken, CiJob, CiJobIn, CiJobs,
  CiMissing, CiModel, CiModelIn, CiModelOrder, CiPageOne, CiPages, CiProfile, CiProfileRead, CiProfileSave, CiProfileSaved, CiProposed, CiRemoved, CiSeasons, CiSource, CiSourceDecision, CiSourceIn, CiSources,
  CiStatus, CiTimeline, CiTopicCounts,
} from "../contracts/generated";
import { ldKey, qs, seg } from "./category-intel";
import { humanize } from "./format";
import type { StateName } from "../components/ui/kit";
import { SandboxApiError, sandboxGet, sandboxPost, sandboxPut } from "./sandbox-client";
import { dateText } from "./studio-client";

export const PAGE = 25;
export const MOST_CHOSEN = 100; // the server decides about at most this many statements at once
export type Settings = CiProfileSave["settings"];
type Asked = Record<string, string | number | boolean | null | undefined>;

/** The key of an act that may have reached the server without an answer: the same act sent again carries the same key, so it is carried out once. */
const open = new Map<string, string>();
export async function act<T>(path: string, body: unknown, send: (path: string, body: unknown, key: string) => Promise<T> = sandboxPost): Promise<T> {
  const what = `${path}\n${JSON.stringify(body)}`;
  const key = open.get(what) ?? ldKey("company");
  open.set(what, key);
  try {
    const r = await send(path, body, key);
    open.delete(what);
    return r;
  } catch (e) {
    const s = e instanceof SandboxApiError ? e.status : 0;
    if (s >= 400 && s < 500 && s !== 408 && s !== 429) open.delete(what); // refused: nothing was done, the next try is a new act
    throw e;
  }
}

export function companyApi(tenant: string, brand: string) {
  const at = `clients/${seg(tenant)}/brands/${seg(brand)}/company-intelligence`;
  return {
    profile: () => sandboxGet<CiProfileRead>(`${at}/profile`),
    save: (body: CiProfileSave) => sandboxPut<CiProfileSaved>(`${at}/profile`, body),
    setStatus: (status: CiProfile["status"], reason: string) => act<CiProfileSaved>(`${at}/profile/status`, { status, reason }),
    status: () => sandboxGet<CiStatus>(`${at}/status`),
    sources: (q: Asked = {}) => sandboxGet<CiSources>(`${at}/sources${qs(q)}`),
    propose: (body: CiSourceIn) => act<CiSource>(`${at}/sources`, body),
    fromProfile: () => act<CiProposed>(`${at}/sources/from-profile`, {}),
    decideSource: (id: string, body: CiSourceDecision) => act<CiSource>(`${at}/sources/${seg(id)}/decision`, body),
    changeSource: (id: string, action: "pause" | "go_on" | "revoke", reason: string) => act<CiSource>(`${at}/sources/${seg(id)}/change`, { action, reason }),
    sourceForAi: (id: string, answer: "allowed" | "refused", note: string) => act<CiSource>(`${at}/sources/${seg(id)}/ai-use`, { answer, note }),
    work: () => sandboxGet<CiJobs>(`${at}/work`),
    start: (body: CiJobIn) => act<CiJob>(`${at}/work`, body),
    parts: (id: string, q: Asked = {}) => sandboxGet<CiBatches>(`${at}/work/${seg(id)}/parts${qs(q)}`),
    changeWork: (id: string, action: "pause" | "go_on" | "cancel", reason: string) => act<CiJob>(`${at}/work/${seg(id)}/change`, { action, reason }),
    retry: (id: string) => act<CiJob>(`${at}/work/${seg(id)}/retry`, {}),
    pages: (q: Asked = {}) => sandboxGet<CiPages>(`${at}/pages${qs({ limit: PAGE, ...q })}`),
    page: (id: string) => sandboxGet<CiPageOne>(`${at}/pages/${seg(id)}`),
    removePage: (id: string, reason: string) => act<CiRemoved>(`${at}/pages/${seg(id)}/remove`, { reason }),
    addFact: (id: string, body: CiFactIn) => act<CiFactState>(`${at}/pages/${seg(id)}/statements`, body),
    facts: (q: Asked = {}) => sandboxGet<CiFacts>(`${at}/statements${qs({ limit: PAGE, ...q })}`),
    decide: (body: CiDecideIn) => act<CiDecisions>(`${at}/statements/decisions`, body),
    revoke: (id: string, reason: string) => act<CiFactState>(`${at}/statements/${seg(id)}/revoke`, { reason }),
    ask: (question: string) => act<CiAnswers>(`${at}/questions`, { question }),
    gaps: () => sandboxGet<CiGaps>(`${at}/questions/open`),
    dismiss: (id: string) => act<CiGapState>(`${at}/questions/${seg(id)}/dismiss`, {}),
    coverage: () => sandboxGet<CiCoverage>(`${at}/coverage`),
    timeline: (q: Asked = {}) => sandboxGet<CiTimeline>(`${at}/timeline${qs(q)}`),
    competitors: () => sandboxGet<CiCompetitors>(`${at}/competitors`),
    contradictions: () => sandboxGet<CiContradictions>(`${at}/contradictions`),
    seasons: () => sandboxGet<CiSeasons>(`${at}/seasons`),
    topicCounts: () => sandboxGet<CiTopicCounts>(`${at}/topics`),
    missing: () => sandboxGet<CiMissing>(`${at}/missing`),
    ideas: () => sandboxGet<CiIdeas>(`${at}/ideas`),
    takeIdeas: (keys: string[]) => act<CiIdeasTaken>(`${at}/ideas/propose`, { keys }),
    history: (offset: number) => sandboxGet<CiHistory>(`${at}/history${qs({ limit: PAGE, offset })}`),
    model: () => sandboxGet<CiModel>(`${at}/model-reading`),
    orderModel: (body: CiModelIn) => act<CiModelOrder>(`${at}/model-reading`, body),
    cancelModel: (id: string, reason: string) => act<CiModelOrder>(`${at}/model-reading/${seg(id)}/cancel`, { reason }),
    exportAll: () => act<Record<string, unknown>>(`${at}/export`, {}),
  };
}
export type CompanyApi = ReturnType<typeof companyApi>;

// ---- the twenty screens -----------------------------------------------------------------------------------------------------------------
export const BASE = "/intelligence/company";
export const GROUPS = ["Overview", "Set up", "Sources", "Reading", "Knowledge", "What it shows"] as const;
export interface Screen {
  id: string;
  name: string;
  short: string;
  group: (typeof GROUPS)[number];
  text: string;
}
const s = (id: string, name: string, short: string, group: Screen["group"], text: string): Screen => ({ id, name, short, group, text });
/** In the order of the requirement; the address of each one is /intelligence/company/<id>. */
export const SCREENS = [
  s("overview", "Intelligence Overview", "Overview", "Overview", "What is known about this company, what waits for a person, and what is being read now."),
  s("configuration", "Company Intelligence Configuration", "Company", "Set up", "What the company is called, what it sells, whom it watches and which words matter."),
  s("range", "Historical Data Range", "Range", "Set up", "From which day on the history is read, and up to which day."),
  s("discovery", "Source Discovery", "Find", "Sources", "Addresses that could be read. Each one says where it was found."),
  s("sources", "Source Registry and Approvals", "Registry", "Sources", "Every address with its state. It is read only after another person approved it."),
  s("backfill", "Historical Backfill", "Backfill", "Reading", "Read the past in parts. It can be paused and goes on where it stopped."),
  s("progress", "Live Collection Progress", "Progress", "Reading", "What is being read now, counted in parts and pages."),
  s("library", "Documents and Knowledge Library", "Documents", "Knowledge", "Every page that was found, with its days and its words."),
  s("review", "Knowledge Review Queue", "Review", "Knowledge", "Statements wait here until a person decides. Nothing is used before."),
  s("facts", "Facts and Claims", "Facts", "Knowledge", "Every statement with the exact words it rests on, and statements that do not agree."),
  s("timeline", "Company and Industry Timeline", "Timeline", "What it shows", "Approved statements by the day of what happened."),
  s("competitors", "Competitor Intelligence", "Competitors", "What it shows", "What approved sources say about the competitors in the profile."),
  s("topics", "Topic and Trend Intelligence", "Topics", "What it shows", "How often the subjects of the profile are named, what comes back every year, and what is missing."),
  s("ask", "Ask Company Knowledge", "Ask", "Knowledge", "The answer is a list of approved statements with their sources. No model writes it."),
  s("schedule", "Research Schedule", "Schedule", "Set up", "How often approved sources are looked at again."),
  s("budgets", "Research Budgets and Usage", "Budgets", "Set up", "How many pages may be read, how much a model may cost, and what was used."),
  s("coverage", "Collection Errors and Coverage", "Errors and coverage", "Reading", "What was read of the pages that approved sources list, and what failed."),
  s("freshness", "Data Freshness and Health", "Freshness", "Reading", "When sources were last read, and which statements are out of date."),
  s("history", "Audit History", "History", "Overview", "Who changed what in this research. Nobody can change this list."),
  s("planning", "Content Planning Integration", "Planning", "What it shows", "Subjects for content that rest on approved statements. You choose which ones go to the queue."),
] as const satisfies readonly Screen[];
export const screenOf = (id: string): Screen | null => SCREENS.find((x) => x.id === id) ?? null;
export const pathOf = (id: string): string => (id === "overview" ? BASE : `${BASE}/${id}`);

// ---- words ------------------------------------------------------------------------------------------------------------------------------
type Word = readonly [string, StateName];
const word = (m: Record<string, Word>) => (k: string): Word => m[k] ?? [humanize(k), "unknown"];
export const sourceState = word({ candidate: ["Waits for approval", "waiting"], approved: ["Approved", "approved"], refused: ["Refused", "blocked"], paused: ["Paused", "paused"], revoked: ["Revoked", "blocked"] });
export const factState = word({ waiting: ["Waits for review", "waiting"], held: ["Held back", "blocked"], approved: ["Approved", "approved"], refused: ["Refused", "off"], revoked: ["Taken back", "off"] });
export const pageState = word({ found: ["Not read yet", "requested"], read: ["Read", "done"], outside: ["Outside the range", "off"], skipped: ["Left out", "off"], gone: ["No longer there", "old"], failed: ["Could not be read", "error"], deleted: ["Removed", "archived"] });
export const jobState = word({ running: ["Running", "running"], paused: ["Paused", "paused"], budget: ["Stopped: pages used up", "blocked"], done: ["Done", "done"], failed: ["Failed", "error"], cancelled: ["Cancelled", "off"] });
export const partState = word({ waiting: ["Waits", "requested"], running: ["Being read", "running"], done: ["Done", "done"], failed: ["Failed", "error"], cancelled: ["Cancelled", "off"], not_started: ["Not started", "unknown"], open: ["Being read", "running"] });
export const orderState = word({ waiting: ["Waits", "requested"], running: ["Reading", "running"], done: ["Done", "done"], held: ["Stopped", "blocked"], cancelled: ["Cancelled", "off"] });

const text = (m: Record<string, string>) => (k: string): string => m[k] ?? humanize(k);
export const CATEGORY = { company: "The company itself", competitor: "Competitors", partner: "Partners", regulator: "Authorities", industry: "The industry", news: "News", social: "Public social pages" } as const;
export const categoryText = text(CATEGORY);
export const KIND = { launch: "Launch", funding: "Funding", acquisition: "Acquisition", leadership: "Leadership", partnership: "Partnership", pricing: "Prices", regulation: "Regulation", result: "Results", event: "Event", figure: "Figure", statement: "Statement" } as const;
export const kindText = text(KIND);
export const SOURCE_KIND = { website: "Website", feed: "News feed (RSS or Atom)", document: "One document or PDF", youtube_channel: "YouTube channel (public feed)", api: "Public data service" } as const;
export const sourceKindText = text(SOURCE_KIND);
export const foundBy = text({ person: "named by a person", profile: "from the profile of the company", sitemap: "in the site's list of pages", page_link: "a link in a page that was read", feed_link: "a feed named by a page that was read", search: "a search" });
export const robotsText = text({ unknown: "not asked yet", allowed: "reading is allowed", partly: "some pages are closed to programs", disallowed: "the site does not want programs to read it", none: "the site has no rules for programs", unavailable: "the rules of the site could not be read" });
export const JOB: Record<string, string> = { history: "Reading the history", refresh: "Looking for news", discovery: "Looking for new addresses", reread: "Reading known pages again" };
export const jobText = text(JOB);
export const stepText = text({ list: "Find the pages", read: "Read pages of this time", undated: "Read pages without a day", recheck: "Look at known pages again" });
export const PART = { month: "Month by month", quarter: "Quarter by quarter", year: "Year by year" } as const;
export const FREQUENCY = { manual: "Only when a person starts it", six_hours: "Every six hours", daily: "Every day", weekly: "Every week", monthly: "Every 30 days" } as const;
const SURE: Record<string, string> = { stated: "stated in the source", derived: "worked out from the source", estimated: "estimated" };

/** Why a page, a part or a source was not read, by the code the reader stored. */
export const whyText = text({
  LEFT_OUT: "It names something the profile leaves out.", NEEDS_PAYMENT: "The page asks for a payment. It was not read.", NOT_FOUND: "The page does not exist.", NOT_PUBLIC: "The page is not open to everybody. It was not read.",
  NO_DATE: "The page names no day, and the profile leaves such pages out.", OUT_OF_RANGE: "Its day is outside the range.", RATE_LIMITED: "The site asked to slow down.", READER_ERROR: "The page could not be worked through.",
  ROBOTS_DISALLOWED: "The site does not want programs to read this.", ROBOTS_UNAVAILABLE: "The rules of the site could not be read, so nothing was read.", SAME_TEXT: "The same text stands in another page.", RESPONSE_TOO_LARGE: "The file is too large.",
  SITE_ASKS_NOT_TO_KEEP: "The site asks not to keep this page.", SITE_BUSY: "The site did not answer.", CONTENT_TYPE_REFUSED: "This kind of file is not read.", DOCUMENT_INVALID: "The document is damaged or not safe to open.",
  CONNECTOR_NOT_APPROVED: "Reading websites is not approved on this installation.", CONNECTOR_UNKNOWN: "Reading websites is not approved on this installation.", CONNECTOR_RECORD_ENDED: "The approval for reading websites has ended.", CONNECTOR_MAY_NOT: "The approval does not cover this.",
  KILL_SWITCH: "Reading websites was stopped for the whole installation.", EGRESS_DISABLED: "Collection is switched off on this installation.", REDIRECT_REFUSED: "The page leads to another site that nobody approved.", REMOVED_BY_PERSON: "A person removed it.",
  HOST_NOT_APPROVED: "This site is not approved.", HOST_NOT_ALLOWLISTED: "This site is not approved.",
});
const NOT_DECIDED: Record<string, string> = {
  NOT_FOUND: "it is no longer there", SELF_APPROVAL: "you added it yourself, so another person decides", INVALID_STATE: "somebody decided about it already", STALE: "its page says something else now", SOURCE_NOT_OPEN: "its source is not approved", NOTE_REQUIRED: "it was held back: write why you approve it",
};
export const notDecided = (code: string | null | undefined): string => (code ? (NOT_DECIDED[code] ?? humanize(code)) : "no reason was given");
/** What to do about a refusal, where the sentence of the server does not say it. */
export const HINT: Record<string, string> = {
  SELF_APPROVAL: "Another person has to decide about this.", VERSION_CONFLICT: "Somebody changed the profile in the meantime. Load the page again and repeat your change.", SCOPE_DENIED: "Your account has no access to this.",
  CLIENT_ADMIN_REQUIRED: "Only an editor of the brand or an administrator of the client can do this.", FORBIDDEN: "Your account may not do that.", NO_SUBJECT: "First choose the subject area in the configuration.",
};
export const FLAG = text({ instruction_like: "It contains sentences that speak to a program. They were not followed.", text_not_kept: "The words were not kept." });

const LABEL: Record<string, string> = {
  description: "description", industry: "industry", sub_industries: "special fields", audience: "audience", leave_out_domains: "domains to leave out", uses: "what this research may do",
  history_from: "first day", history_to: "last day", part: "size of the parts", frequency: "how often", website: "website", domains: "own domains", names: "names", products: "products", people: "people", competitors: "competitors", regulators: "authorities",
  topics: "subjects", leave_out: "words to leave out", languages: "languages", regions: "regions", categories: "kinds of sources", node_id: "subject area", undated: "pages without a day", fresh_days: "how long a statement is good", keep_text_days: "how long texts are kept",
  depth: "links followed", pages_per_source: "pages for each source", pages_history: "pages for one history", pages_month: "pages in a month", money_month_microcredits: "amount for a model",
};
export const fieldText = text(LABEL);
export const actionText = text({
  profile_saved: "Saved the profile", profile_status: "Changed the state of the research", source_proposed: "Proposed a source", source_decided: "Decided about a source", source_changed: "Changed a source", source_ai_use: "Changed whether AI may read a source", source_left_alone: "A source is left alone for a while",
  work_started: "Started reading", work_changed: "Changed the work", work_retried: "Tried failed parts again", work_finished: "Finished reading", look_skipped: "A planned look was left out", budget_used_up: "The pages were used up", texts_ended: "Old texts were removed after their time",
  facts_decided: "Decided about statements", fact_revoked: "Took a statement back", fact_added: "Added a statement", page_removed: "Removed a page", gap_dismissed: "Closed an open question", ideas_taken: "Sent subjects to the queue", exported: "Exported everything",
  model_ordered: "Asked a model to read pages", model_cancelled: "Cancelled the reading by a model", model_finished: "A model finished reading",
});

/** Only an ordinary web address becomes a link; everything else that was collected stays text. */
export function safeHref(url: string | null | undefined): string | null {
  try {
    const u = new URL(url ?? "");
    return u.protocol === "https:" || u.protocol === "http:" ? u.href : null;
  } catch {
    return null;
  }
}
export const plural = (n: number, one: string, many: string): string => `${n.toLocaleString("en")} ${n === 1 ? one : many}`;
export const sentence = (t: string): string => (t ? `${t[0].toUpperCase()}${t.slice(1)}${/[.!?]$/.test(t) ? "" : "."}` : t);

/** The day something happened, or that nobody knows it. */
export function happened(f: { event_from: string | null; event_to: string | null; event_confidence: string }): string {
  if (!f.event_from) return "day not known";
  const days = f.event_to && f.event_to !== f.event_from ? `${dateText(f.event_from)} to ${dateText(f.event_to)}` : dateText(f.event_from);
  return SURE[f.event_confidence] ? `${days}, ${SURE[f.event_confidence]}` : days;
}
export const published = (d: { published_at: string | null; published_confidence: string }): string => (d.published_at ? `${dateText(d.published_at)}${SURE[d.published_confidence] ? `, ${SURE[d.published_confidence]}` : ""}` : "not reported");

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
export const monthName = (m: number): string => MONTHS[m - 1] ?? String(m);
/** "Mar 2020", "Q1 2020" or "2020" for a part of time that begins on this day. */
export function partName(from: string, part: string): string {
  const [y, m] = from.split("-").map(Number);
  return part === "year" ? String(y) : part === "quarter" ? `Q${Math.floor((m - 1) / 3) + 1} ${y}` : `${monthName(m).slice(0, 3)} ${y}`;
}

// ---- the profile as a form ----------------------------------------------------------------------------------------------------------------
export const LISTS = ["names", "products", "people", "competitors", "regulators", "topics", "leave_out", "domains", "languages", "regions", "sub_industries", "audience", "leave_out_domains"] as const;
const NUMBERS = { fresh_days: [1, 3650], keep_text_days: [30, 3650], depth: [0, 5], pages_per_source: [1, 100_000], pages_history: [1, 1_000_000], pages_month: [1, 1_000_000] } as const;
const MOST: Record<(typeof LISTS)[number], number> = { names: 20, products: 60, people: 60, competitors: 40, regulators: 20, topics: 60, leave_out: 60, domains: 20, languages: 20, regions: 40, sub_industries: 20, audience: 20, leave_out_domains: 60 };
type ListKey = (typeof LISTS)[number];
type NumberKey = keyof typeof NUMBERS;
export type ProfileForm = Record<ListKey | NumberKey, string> & {
  description: string; industry: string; uses: string[]; website: string; history_from: string; history_to: string; rolling: boolean; part: NonNullable<Settings["part"]>; frequency: NonNullable<Settings["frequency"]>; categories: string[]; node_id: string; undated: NonNullable<Settings["undated"]>; money: string;
};
/** What the research of this company may do; each one is checked by the server where the work begins. */
export const USES = {
  find_sources: "Look for new addresses on approved sites", read_history: "Read the history", look_again: "Look at approved sources again", model_reading: "Let a model read chosen pages", suggest_topics: "Suggest subjects for content",
} as const;
/** What the server fills in where a new profile says nothing (ProfileIn). */
const START: Required<Omit<Settings, "history_from">> = {
  history_to: null, part: "month", frequency: "manual", website: null, domains: [], names: [], products: [], people: [], competitors: [], regulators: [], topics: [], leave_out: [], languages: [], regions: [],
  description: null, industry: null, sub_industries: [], audience: [], leave_out_domains: [], uses: Object.keys(USES) as (keyof typeof USES)[],
  categories: ["company", "competitor", "regulator", "industry", "news"], node_id: null, undated: "keep", fresh_days: 365, keep_text_days: 1095, depth: 2, pages_per_source: 500, pages_history: 20_000, pages_month: 10_000, money_month_microcredits: 0,
};
export function toForm(saved: Partial<Settings> | null): ProfileForm {
  const x = { ...START, history_from: "", ...saved };
  return {
    ...(Object.fromEntries(LISTS.map((k) => [k, x[k].join("\n")])) as Record<ListKey, string>), ...(Object.fromEntries(Object.keys(NUMBERS).map((k) => [k, String(x[k as NumberKey])])) as Record<NumberKey, string>),
    description: x.description ?? "", industry: x.industry ?? "", uses: x.uses, website: x.website ?? "", history_from: x.history_from, history_to: x.history_to ?? "", rolling: !x.history_to, part: x.part, frequency: x.frequency, categories: x.categories, node_id: x.node_id ?? "", undated: x.undated, money: String(x.money_month_microcredits),
  };
}
export const lines = (t: string): string[] => [...new Set(t.split("\n").map((x) => x.trim().replace(/\s+/g, " ")).filter(Boolean))];
export function toSettings(f: ProfileForm): Settings {
  return {
    ...(Object.fromEntries(LISTS.map((k) => [k, lines(f[k])])) as Record<ListKey, string[]>), ...(Object.fromEntries(Object.keys(NUMBERS).map((k) => [k, Number(f[k as NumberKey])])) as Record<NumberKey, number>),
    description: f.description.trim() || null, industry: f.industry.trim() || null, uses: f.uses as Settings["uses"], website: f.website.trim() || null, history_from: f.history_from, history_to: f.rolling ? null : f.history_to, part: f.part, frequency: f.frequency, categories: f.categories as Settings["categories"], node_id: f.node_id || null, undated: f.undated,
    money_month_microcredits: Number(f.money || "0"),
  };
}
export type ProfileErrors = Partial<Record<keyof ProfileForm, string>>;
export function profileErrors(f: ProfileForm, today = new Date().toISOString().slice(0, 10)): ProfileErrors {
  const e: ProfileErrors = {};
  if (!/^\d{4}-\d\d-\d\d$/.test(f.history_from)) e.history_from = "Choose the first day.";
  else if (f.history_from > today || f.history_from < "1900-01-01") e.history_from = "The first day lies in the past, in 1900 or later.";
  if (!f.rolling && !f.history_to) e.history_to = "Choose the last day, or let the range go on up to today.";
  else if (!f.rolling && f.history_to < f.history_from) e.history_to = "The last day is before the first one.";
  if (f.website.trim() && !/^https:\/\/[^\s/]+\.[^\s]+$/.test(f.website.trim())) e.website = "The address starts with https://";
  for (const k of LISTS) if (lines(f[k]).length > MOST[k]) e[k] = `At most ${MOST[k]} lines.`;
  for (const k of ["domains", "leave_out_domains"] as const) if (lines(f[k]).some((d) => !/^[a-z0-9-]+(\.[a-z0-9-]+)+$/i.test(d))) e[k] = "Only names such as example.com, one in each line.";
  if (f.description.length > 2000) e.description = "At most 2,000 characters.";
  if (f.industry.length > 120) e.industry = "At most 120 characters.";
  if (!f.categories.length) e.categories = "Choose at least one kind of source.";
  for (const [k, [least, most]] of Object.entries(NUMBERS) as [NumberKey, readonly [number, number]][]) if (!/^\d+$/.test(f[k].trim()) || Number(f[k]) < least || Number(f[k]) > most) e[k] = `A whole number from ${least} to ${most.toLocaleString("en")}.`;
  if (!/^\d*$/.test(f.money) || Number(f.money) > 1_500_000_000) e.money = "An amount from 0 to 1,500 credits.";
  return e;
}

/** What the server answers for a whole decision, in one sentence. */
export const decidedText = (r: CiDecisions): string => (r.decided ? `${plural(r.decided, "statement was", "statements were")} ${r.decision === "approve" ? "approved. Content and answers may use them now" : "refused"}.` : "Nothing was decided.");
/** The parts of a work that have ended, of all its parts: the only share these pages show for it. */
export const ended = (j: Pick<CiJob, "parts">): number => (j.parts.done ?? 0) + (j.parts.failed ?? 0) + (j.parts.cancelled ?? 0);
export const isOpen = (j: Pick<CiJob, "state">): boolean => j.state === "running" || j.state === "paused" || j.state === "budget";
/** Statements for each year in which something happened, without a hole between the first year and the last. */
export function perYear(events: readonly { event_from: string | null }[]): { name: string; value: number }[] {
  const years = events.flatMap((e) => (e.event_from ? [Number(e.event_from.slice(0, 4))] : []));
  if (!years.length) return [];
  const first = Math.min(...years), last = Math.max(...years);
  return Array.from({ length: last - first + 1 }, (_, i) => ({ name: String(first + i), value: years.filter((y) => y === first + i).length }));
}
