/**
 * Mission 41 lane A (operator-approved product scope beyond RC4: OP-02 dual portals, OP-03/OP-04 Content Command
 * Center): the content and portal API client. Every shape is generated from the backend contract.
 *
 * The backend decides everything that matters: tenant, brand and property scope come from the principal (a platform
 * administrator names the client with tenant_id; anyone else is pinned), media bytes are served only for an asset the
 * item in scope records, and every action goes through the existing approval / production / automation paths. What
 * this module adds is display: the lifecycle tone, the portal navigation and the route guard are UX, never security.
 */
import type {
  PaidOffer,
  ContentActionOut,
  ContentArchiveIn,
  ContentAsset,
  ContentBoard,
  ContentDecisionIn,
  ContentItemDetail,
  ContentItemList,
  ContentItemSummary,
  ContentLifecycle,
  ContentOverview,
  ContentRegenerateIn,
  ContentRevisionIn,
  ContentStoryboard,
  ContentTextPreview,
  PortalMe,
  PublishedList,
} from "../contracts/generated";
import { intentKey, qs } from "./multiclient-client";
import { SandboxApiError, sandboxGet, sandboxPost } from "./sandbox-client";

export type { ContentActionOut, ContentAsset, ContentItemDetail, ContentItemList, ContentItemSummary, ContentOverview, PortalMe, PublishedList };
export type ContentStatus = ContentItemSummary["status"];

/** The lifecycle states in pipeline order (mirrors core/content_items.py STATUSES). */
export const CONTENT_STATUSES: readonly ContentStatus[] = [
  "researching", "planning", "generating", "rendering", "quality_review", "revision_required", "awaiting_approval",
  "approved", "scheduled", "publishing", "published", "failed", "held", "cancelled",
];
export const IN_PRODUCTION: readonly ContentStatus[] = ["researching", "planning", "generating", "rendering", "quality_review"];

/** Badge class per lifecycle state. Scheduled is never shown as a success: nothing is published until a verified receipt. */
export function statusBadgeClass(s: string): string {
  switch (s) {
    case "published":
    case "approved":
      return "badge-ok";
    case "failed":
      return "badge-bad";
    case "held":
      return "badge-hold";
    case "revision_required":
    case "awaiting_approval":
      return "badge-warn";
    case "scheduled":
    case "publishing":
      return "badge-accent";
    case "cancelled":
      return "badge-neutral";
    default:
      return "badge-info";
  }
}

/** Badge class for a production stage / timeline phase status (PASS, WAITING, HELD, BLOCKED, FAILED, PENDING …). */
export function stageBadgeClass(s: string): string {
  if (s === "PASS") return "badge-ok";
  if (s === "FAILED") return "badge-bad";
  if (s === "HELD" || s === "BLOCKED") return "badge-hold";
  if (s === "WAITING") return "badge-warn";
  return "badge-neutral";
}

const CONTENT_ID = /^(pr|ar)-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const SHA = /^[0-9a-f]{64}$/;
const TENANT = /^[A-Za-z0-9_.-]{1,128}$/;
const DAY = /^\d{4}-\d{2}-\d{2}$/;

export function isContentId(id: string): boolean {
  return CONTENT_ID.test(id);
}

function cid(id: string): string {
  // no item can have such an identifier: the backend's own answer for it is "not found"
  if (!CONTENT_ID.test(id)) throw new SandboxApiError("content item not found", 404, "NOT_FOUND", null, false);
  return id;
}

function tenant(t: string | null | undefined): string | undefined {
  if (!t) return undefined;
  if (!TENANT.test(t)) throw new SandboxApiError("Invalid client identifier.", 400, "VALIDATION_FAILED", null, false);
  return t;
}

export interface ContentFilters {
  /** Platform administrators only (anyone else is pinned to their own client by the backend). */
  tenant_id?: string | null;
  brand_id?: string;
  platform?: string;
  destination?: string;
  format?: string;
  origin?: string;
  language?: string;
  provider?: string;
  release?: string;
  status?: readonly ContentStatus[];
  automation_id?: string;
  /** YYYY-MM-DD (inclusive, UTC). */
  created_from?: string;
  /** YYYY-MM-DD (exclusive, UTC). */
  created_to?: string;
  q?: string;
  /** One step of the lifecycle (content-view.ts STEPS). */
  phase?: string;
  /** Only archived pieces; without it only the others. */
  archived?: boolean;
  limit?: number;
  offset?: number;
}

/** The list query string: repeated `status`, dates validated before any request is made. */
export function listQuery(f: ContentFilters): string {
  const u = filterParams(f);
  for (const s of f.status ?? []) if ((CONTENT_STATUSES as readonly string[]).includes(s)) u.append("status", s);
  if (f.phase) u.set("phase", f.phase);
  if (f.archived) u.set("archived", "true");
  u.set("limit", String(Math.max(1, Math.min(100, f.limit ?? 25))));
  u.set("offset", String(Math.max(0, f.offset ?? 0)));
  return `?${u.toString()}`;
}

/** What narrows the list and the steps alike. */
function filterParams(f: ContentFilters): URLSearchParams {
  const u = new URLSearchParams();
  const t = tenant(f.tenant_id);
  if (t) u.set("tenant_id", t);
  for (const k of ["brand_id", "platform", "destination", "format", "origin", "release", "language", "provider", "automation_id"] as const) {
    const v = f[k]?.trim();
    if (v) u.set(k, v);
  }
  for (const k of ["created_from", "created_to"] as const) {
    const v = f[k]?.trim();
    if (!v) continue;
    if (!DAY.test(v)) throw new SandboxApiError(`${k} must be a date (YYYY-MM-DD).`, 400, "VALIDATION_FAILED", null, false);
    u.set(k, v);
  }
  const q = f.q?.trim();
  if (q) u.set("q", q.slice(0, 200));
  return u;
}

const T = (t: string | null | undefined) => ({ tenant_id: tenant(t) });

/**
 * The next version of a piece, made for real. `run`: only as long as this run is the piece's current version, so that a page
 * that is out of date never replaces a newer version.
 */
export function nextVersionApi(contentId: string, tenant: string | null, run?: string) {
  let version = 0;
  return {
    offer: async () => {
      const d = await contentApi.get(contentId, tenant);
      if (run && d.production_run_id !== run) throw new SandboxApiError(`This piece has a newer version (${d.version}). Open the piece to go on from there.`, 409, "NEWER_VERSION", null, false);
      version = d.actions.expected_version;
      return contentApi.regenerateOffer(contentId, tenant, version);
    },
    start: async ({ confirm, max_microcredits, code }: { confirm: boolean; max_microcredits: number; code?: string | null }, key: string) => {
      const r = await contentApi.regenerate(contentId, tenant, { expected_version: version, paid: { confirm, max_microcredits, code } }, key);
      return { run_id: r.production_run_id ?? "" };
    },
  };
}

export const contentApi = {
  /** Portal and permission summary of the calling principal (the shell; every endpoint still enforces its own rule). */
  portalMe: () => sandboxGet<PortalMe>("portal/me"),
  list: (f: ContentFilters) => sandboxGet<ContentItemList>(`content/items${listQuery(f)}`),
  /** Every step from the idea to what was learned, with the newest pieces of each. */
  board: (f: ContentFilters) => {
    const s = filterParams(f).toString();
    return sandboxGet<ContentBoard>(`content/board${s ? `?${s}` : ""}`);
  },
  get: (contentId: string, tenantId: string | null, version?: number | null) =>
    sandboxGet<ContentItemDetail>(`content/items/${cid(contentId)}${qs({ ...T(tenantId), version: version ?? undefined })}`),
  /** The one lifecycle of a content item, or of a content request (`rq-<request id>`). */
  lifecycle: (itemId: string, tenantId: string | null, version?: number | null) => {
    if (!CONTENT_ID.test(itemId.replace(/^rq-/, "pr-"))) throw new SandboxApiError("content item not found", 404, "NOT_FOUND", null, false);
    return sandboxGet<ContentLifecycle>(`content/lifecycle/${itemId}${qs({ ...T(tenantId), version: version ?? undefined })}`);
  },
  storyboard: (contentId: string, tenantId: string | null, version: number) => sandboxGet<ContentStoryboard>(`content/items/${cid(contentId)}/storyboard${qs({ ...T(tenantId), version })}`),
  text: (contentId: string, sha: string, tenantId: string | null) => sandboxGet<ContentTextPreview>(`content/items/${cid(contentId)}/media/${sha}/text${qs(T(tenantId))}`),
  published: (tenantId: string | null, limit = 25, offset = 0) => sandboxGet<PublishedList>(`content/published${qs({ ...T(tenantId), limit, offset })}`),
  overview: (tenantId: string | null) => sandboxGet<ContentOverview>(`content/overview${qs(T(tenantId))}`),
  /** One Idempotency-Key per user intent (the caller keeps it across a retry of the same confirmation). */
  approve: (contentId: string, tenantId: string | null, body: ContentDecisionIn, key: string) =>
    sandboxPost<ContentActionOut>(`content/items/${cid(contentId)}/approve${qs(T(tenantId))}`, body, key),
  reject: (contentId: string, tenantId: string | null, body: ContentDecisionIn, key: string) =>
    sandboxPost<ContentActionOut>(`content/items/${cid(contentId)}/reject${qs(T(tenantId))}`, body, key),
  requestRevision: (contentId: string, tenantId: string | null, body: ContentRevisionIn, key: string) =>
    sandboxPost<ContentActionOut>(`content/items/${cid(contentId)}/revision${qs(T(tenantId))}`, body, key),
  /** What the next version costs at most when real providers make it. Orders nothing. */
  regenerateOffer: (contentId: string, tenantId: string | null, expectedVersion: number) =>
    sandboxPost<PaidOffer>(`content/items/${cid(contentId)}/regenerate/offer${qs(T(tenantId))}`, { expected_version: expectedVersion }, intentKey("paid-version-offer")),
  regenerate: (contentId: string, tenantId: string | null, body: ContentRegenerateIn, key: string) =>
    sandboxPost<ContentActionOut>(`content/items/${cid(contentId)}/regenerate${qs(T(tenantId))}`, body, key),
  archive: (contentId: string, tenantId: string | null, body: ContentArchiveIn, key: string) =>
    sandboxPost<ContentActionOut>(`content/items/${cid(contentId)}/archive${qs(T(tenantId))}`, body, key),
  restore: (contentId: string, tenantId: string | null, body: ContentArchiveIn, key: string) =>
    sandboxPost<ContentActionOut>(`content/items/${cid(contentId)}/restore${qs(T(tenantId))}`, body, key),
};

/** Same-origin BFF URL of one asset of one item (the backend serves it only if the item in scope records it). */
export function contentMediaUrl(contentId: string, sha: string, kind: "preview" | "download", tenantId: string | null): string | null {
  if (!CONTENT_ID.test(contentId) || !SHA.test(sha)) return null;
  let t: string | undefined;
  try {
    t = tenant(tenantId);
  } catch {
    return null;
  }
  return `/api/sandbox/content/items/${contentId}/media/${sha}/${kind}${qs({ tenant_id: t })}`;
}

/** Same-origin address of one version (null: the current one) as a zip archive. */
export function contentPackageUrl(contentId: string, tenantId: string | null, version: number | null): string | null {
  if (!CONTENT_ID.test(contentId) || (tenantId && !TENANT.test(tenantId))) return null;
  return `/api/sandbox/content/items/${contentId}/package/download${qs({ tenant_id: tenantId || undefined, version: version ?? undefined })}`;
}

/** Detail page URL; a platform administrator's link names the client. */
export function contentHref(contentId: string, tenantId: string | null, version?: number | null, tab?: string): string {
  const p = new URLSearchParams();
  if (tenantId) p.set("tenant", tenantId);
  if (version) p.set("version", String(version));
  if (tab) p.set("tab", tab);
  const s = p.toString();
  return `/content/${encodeURIComponent(contentId)}${s ? `?${s}` : ""}`;
}

/** Assets of one version in a stable viewing order: slides by index, then images, video, audio, the rest. */
export function versionAssets(assets: readonly ContentAsset[], version: number): ContentAsset[] {
  const rank: Record<ContentAsset["kind"], number> = { image: 1, video: 2, audio: 3, subtitle: 4, document: 5, manifest: 6 };
  return assets
    .filter((a) => a.version === version)
    .slice()
    .sort((a, b) => {
      const sa = a.slide_index ?? Number.MAX_SAFE_INTEGER;
      const sb = b.slide_index ?? Number.MAX_SAFE_INTEGER;
      return sa !== sb ? sa - sb : rank[a.kind] - rank[b.kind];
    });
}

/** Carousel slides of a version (role slide_<n>), in order. */
export function slides(assets: readonly ContentAsset[]): ContentAsset[] {
  return assets.filter((a) => a.slide_index !== null && a.kind === "image").sort((a, b) => (a.slide_index ?? 0) - (b.slide_index ?? 0));
}

export function durationText(ms: number | null | undefined): string {
  if (typeof ms !== "number" || !Number.isFinite(ms) || ms < 0) return "not reported";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  const tenths = Math.round(ms / 100);
  if (tenths < 600) return `${(tenths / 10).toFixed(1)} s`;
  const t = Math.round(ms / 1000);
  return `${Math.floor(t / 60)} min ${t % 60} s`;
}

/** Plain-language hints for the refusal codes the Content Command Center routes return. */
export const CONTENT_ERROR_TEXT: Record<string, string> = {
  VERSION_CHANGED: "The item changed after you loaded it (a new version exists). Review the latest version and try again.",
  ASSET_HASH_MISMATCH: "The content changed after you loaded it: the approval binds to the exact bytes you reviewed. Reload and review again.",
  ALREADY_DECIDED: "This version was already decided by someone else.",
  NO_APPROVAL_REQUEST: "This version has no approval request yet: the run has not reached the approval stage.",
  ALREADY_REGENERATED: "A newer version was already started from this one.",
  NOT_REGENERABLE: "Regeneration is offered only when a version needs revision, failed or is held.",
  SCOPE_DENIED: "Outside this principal's scope: only the client's own team acts on its content.",
  PACKAGE_TOO_LARGE: "The files of this version are too large for one archive. Download them one by one.",
  NOT_STORED: "The asset is recorded on the run, but its bytes are not stored any more.",
  CALENDAR_RELEASE_FAILED: "The previous version's calendar entry could not be released, so no new version was started.",
};

/** The production of this item is still working: the page looks again by itself. */
export const isProducing = (status: string | null | undefined): boolean => ["researching", "planning", "generating", "rendering", "quality_review"].includes(status ?? "");
