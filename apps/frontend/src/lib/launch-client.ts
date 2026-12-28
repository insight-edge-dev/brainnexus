/**
 * Mission 45 (T16, T17, T42): the launch of a client, the properties of its brands, access per person, downloads.
 * The backend decides every step (core/properties.py, core/access_grants.py); this file only calls it and holds the words.
 */
import type {
  BrandBasicsOut,
  ClientLaunch,
  MemberAccess,
  MemberAccessIn,
  DestinationDecision,
  DestinationIn,
  PlaceMap,
  PropertyDryRun,
  PropertyIn,
  PropertyList,
  PropertyOut,
  PropertyPatch,
  PropertyRouteIn,
  PropertyStep,
  RouteEvidenceIn,
  SwitchDecisionIn,
  SwitchesIn,
} from "../contracts/generated";
import { intentKey, qs, seg } from "./multiclient-client";
import { openBrandHeader } from "./open-brand";
import { SandboxApiError, sandboxGet, sandboxPatch, sandboxPost, sandboxPut } from "./sandbox-client";

const C = (tid: string) => `clients/${seg(tid)}`;
const P = (tid: string, pid: string) => `${C(tid)}/properties/${seg(pid)}`;

export const launchApi = {
  launch: (tid: string) => sandboxGet<ClientLaunch>(`${C(tid)}/launch`),
  list: (tid: string, brandId?: string | null) => sandboxGet<PropertyList>(`${C(tid)}/properties${qs({ brand_id: brandId })}`),
  places: (tid: string) => sandboxGet<PlaceMap>(`${C(tid)}/places`),
  get: (tid: string, pid: string) => sandboxGet<PropertyOut>(P(tid, pid)),
  basics: (tid: string, brandId: string) => sandboxGet<BrandBasicsOut>(`${C(tid)}/brands/${seg(brandId)}/basics`),
  create: (tid: string, brandId: string, body: PropertyIn) => sandboxPost<PropertyOut>(`${C(tid)}/brands/${seg(brandId)}/properties`, body, intentKey("property")),
  update: (tid: string, pid: string, body: PropertyPatch) => sandboxPatch<PropertyOut>(P(tid, pid), body),
  switches: (tid: string, pid: string, body: SwitchesIn) => sandboxPut<PropertyOut>(`${P(tid, pid)}/switches`, body),
  decideSwitches: (tid: string, pid: string, body: SwitchDecisionIn) => sandboxPost<PropertyOut>(`${P(tid, pid)}/switches/decision`, body, intentKey("switch-decision")),
  dryRun: (tid: string, pid: string) => sandboxGet<PropertyDryRun>(`${P(tid, pid)}/dry-run`),
  step: (tid: string, pid: string, body: PropertyStep) => sandboxPost<PropertyOut>(`${P(tid, pid)}/status`, body, intentKey("property-step")),
  propose: (tid: string, pid: string, body: DestinationIn) => sandboxPost<PropertyOut>(`${P(tid, pid)}/destinations`, body, intentKey("destination")),
  decide: (tid: string, pid: string, id: string, body: DestinationDecision) =>
    sandboxPost<PropertyOut>(`${P(tid, pid)}/destinations/${seg(id)}/decision`, body, intentKey("destination-decision")),
  route: (tid: string, pid: string, body: PropertyRouteIn) => sandboxPut<PropertyOut>(`${P(tid, pid)}/routes`, body),
  evidence: (tid: string, pid: string, id: string, body: RouteEvidenceIn) => sandboxPost<PropertyOut>(`${P(tid, pid)}/routes/${seg(id)}/evidence`, body, intentKey("evidence")),
  access: (tid: string, actor: string) => sandboxGet<MemberAccess>(`${C(tid)}/team/${seg(actor)}/access`),
  setAccess: (tid: string, actor: string, body: MemberAccessIn) => sandboxPut<MemberAccess>(`${C(tid)}/team/${seg(actor)}/access`, body),
  withdraw: (tid: string, actor: string, grant: string, reason: string) =>
    sandboxPost<MemberAccess>(`${C(tid)}/team/${seg(actor)}/access/${seg(grant)}/withdraw`, { reason }, intentKey("withdraw")),
};

export type ExportWhat = "content" | "figures" | "properties";

/** Fetches the CSV file with the person's own rights; a refusal arrives as a normal error with its text. */
export async function downloadCsv(tid: string, what: ExportWhat, brandId: string | null, month: string | null): Promise<string> {
  const res = await fetch(`/api/sandbox/${C(tid)}/export${qs({ what, brand_id: brandId, month })}`, { cache: "no-store", headers: { ...openBrandHeader() } });
  if (!res.ok) {
    const e = (await res.json().catch(() => null)) as { message?: string; error_code?: string } | null;
    throw new SandboxApiError(e?.message ?? `The file could not be made (HTTP ${res.status}).`, res.status, e?.error_code ?? `HTTP_${res.status}`, null, false);
  }
  const name = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") ?? "")?.[1] ?? `${what}.csv`;
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
  return name;
}

// ---- words ---------------------------------------------------------------------------------------------------------
export const PROPERTY_STATUS: Record<PropertyOut["status"], { label: string; tone: string }> = {
  draft: { label: "Draft", tone: "idle" },
  requested: { label: "Waiting for activation", tone: "pending" },
  active: { label: "Active", tone: "ok" },
  paused: { label: "Paused", tone: "hold" },
  archived: { label: "Archived", tone: "idle" },
};
export const FUNCTIONS: { key: keyof PropertyOut["switches"]; label: string; what: string }[] = [
  { key: "research", label: "Research", what: "Collects and sums up sources for this brand." },
  { key: "content", label: "Content", what: "Plans and produces content, also by automations." },
  { key: "publishing", label: "Publishing", what: "Sends approved content out through the accounts below." },
  { key: "analytics", label: "Analytics", what: "Reads the figures of connected accounts." },
  { key: "seo", label: "Search optimisation", what: "Works on how the website is found." },
  { key: "website", label: "Website", what: "Prepares articles for the website." },
  { key: "cta", label: "Calls to action", what: "Sends people to an approved address." },
];
export const KIND_WORDS: Record<PropertyOut["kind"], string> = {
  branded: "branded", generic: "generic, without the brand's name", adjacent: "about a subject next to the brand's",
};
export const PRESENCE: Record<PropertyOut["presence"], string> = {
  website: "It has a website",
  social_only: "Only social channels",
  independent_media: "Its own media page",
};
export const PURPOSE: Record<DestinationIn["purpose"], string> = {
  website: "Website",
  article: "Article",
  contact_form: "Contact form",
  community: "Community",
  shop: "Shop",
  booking: "Booking",
  other: "Something else",
};
export const ACTION: Record<PropertyRouteIn["action"], string> = { publish: "Publish", read_analytics: "Read figures", reply: "Answer people" };
export const ROUTE_MODE: Record<NonNullable<PropertyRouteIn["mode"]>, string> = { off: "Off", manual: "A person starts it", automatic: "Automatic after approval" };
/** What the publishing part sends per platform. */
export const PUBLISH_FORMATS: Record<string, { key: string; label: string }[]> = {
  whatsapp: [{ key: "channel_update", label: "Channel update" }],
  youtube: [
    { key: "short_video", label: "Short" },
    { key: "long_video", label: "Long video" },
  ],
};
export const FORMAT_TEXT: Record<string, string> = { channel_update: "Channel update", short_video: "Short", long_video: "Long video", all_formats: "Whole account", whatsapp_text: "Text", whatsapp_image: "Picture with text", whatsapp_carousel: "Several pictures", poll: "Poll", document: "Document", community: "Community post", live: "Live stream" };
export const ACCESS_ROLE: Record<MemberAccess["possible_roles"][number], { label: string; what: string }> = {
  viewer: { label: "Look only", what: "Sees content and settings. No figures, no downloads." },
  analyst: { label: "Look and analyse", what: "Also sees figures and may download them." },
  approver: { label: "Approve", what: "Also approves or refuses content." },
  editor: { label: "Edit", what: "Also creates and changes content." },
  publisher: { label: "Publish", what: "Also schedules and publishes approved content." },
  full: { label: "Everything of the team role", what: "All rights that the roles in the team list give." },
};
const EVENTS: Record<string, string> = {
  created: "Created",
  changed: "Settings changed",
  switched: "Functions switched",
  switch_requested: "Asked to switch functions on",
  switch_confirmed: "Functions switched on after a review",
  switch_returned: "Request to switch on sent back",
  destination_proposed: "Address proposed",
  destination_approved: "Address approved",
  destination_refused: "Address refused",
  destination_withdrawn: "Address withdrawn",
  route_added: "Account added",
  route_mode: "Account mode changed",
  route_declared: "Permission named",
  route_verified: "Permission confirmed",
  route_none: "Permission taken back",
  activation_requested: "Activation requested",
  activated: "Activated",
  returned: "Sent back to draft",
  paused: "Paused",
  archived: "Archived",
};
export const eventText = (e: string): string => EVENTS[e] ?? e.replace(/_/g, " ");

export const LANGUAGES = ["en", "hi", "bn", "ta", "te", "mr", "gu", "kn", "ml", "pa", "ur", "es", "fr", "de", "it", "pt", "ar", "ru", "zh", "ja"] as const;
export const REGIONS = ["worldwide", "IN", "US", "GB", "AE", "SG", "AU", "CA", "DE", "FR", "IT", "ES", "ZA", "NG", "BR", "JP"] as const;
export const LANGUAGE_CODE = /^[a-z]{2,3}(-[A-Za-z]{4})?(-[A-Z]{2})?$/;
export const REGION_CODE = /^([A-Z]{2}(-[A-Z0-9]{1,3})?|worldwide)$/;

export function codeName(kind: "language" | "region", code: string): string {
  if (code === "worldwide") return "Worldwide";
  try {
    return new Intl.DisplayNames(["en"], { type: kind }).of(kind === "region" ? code.slice(0, 2) : code) ?? code;
  } catch {
    return code;
  }
}

/** Where each point about the brand is chosen; the other ones are answered in the form beside the list. */
export const POINT_PAGE: Partial<Record<BrandBasicsOut["items"][number]["key"], { href: string; label: string }>> = {
  niche: { href: "/workspace/niches", label: "Choose the subject" },
  strategy: { href: "/workspace/strategy", label: "Open the content plan" },
  workflows: { href: "/automations", label: "Open the workflows" },
  schedule: { href: "/calendar", label: "Open the calendar" },
  logo: { href: "/creative/references", label: "Add the logo" },
  presenter: { href: "/avatar-studio", label: "Choose presenter and voice" },
};
export const COLOURS = [
  { key: "color_primary", label: "Main colour" },
  { key: "color_secondary", label: "Second colour" },
  { key: "color_accent", label: "Highlight" },
  { key: "color_text", label: "Text" },
  { key: "color_background", label: "Background" },
] as const;
export const HEX = /^#[0-9A-Fa-f]{6}$/;

/** How well text can be read on a background: 1 (not at all) to 21. 4.5 is needed. */
export function readable(text: string, background: string): number {
  const light = (hex: string) => {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const [x, y] = [light(text), light(background)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

/** The steps of one property, in order, and which open points belong to which step. */
export const STEPS = [
  { key: "identity", label: "Who it is", checks: ["brand", "identity", "disclosure", "affiliation", "subject"] },
  { key: "places", label: "Languages and regions", checks: ["languages"] },
  { key: "destinations", label: "Addresses", checks: ["website", "cta"] },
  { key: "goals", label: "Goals and rights", checks: ["goals", "rights"] },
  { key: "people", label: "Approvers", checks: ["approvers"] },
  { key: "accounts", label: "Accounts", checks: ["publishing", "analytics"] },
  { key: "functions", label: "Functions", checks: ["functions", "seo"] },
  { key: "start", label: "Check and start", checks: [] },
] as const;
export type StepKey = (typeof STEPS)[number]["key"];

/** Where to go on: the first step with an open point, else the last one. */
export function nextStep(missing: readonly string[]): StepKey {
  return STEPS.find((s) => s.checks.some((c) => missing.includes(c)))?.key ?? "start";
}

/** Address part of a new brand's id from its name. */
export function brandIdOf(tenantId: string, name: string): string {
  const slug = name.normalize("NFKD").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  return slug ? `${tenantId}-${slug}`.slice(0, 63).replace(/-+$/, "") : "";
}
