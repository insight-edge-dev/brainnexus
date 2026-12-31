/**
 * Mission 39 lane G (PROPOSED beyond RC4 where the backend docs say so; sandbox, pre-T00): typed client for the
 * universal publishing engine (/sandbox/v1/publishing/*) and the YouTube connection, OAuth and analytics routes
 * (/sandbox/v1/youtube/*), through the same-origin BFF. Every type is the generated contract type.
 *
 * - The backend decides every authorization, approval, budget and delivery outcome. Live publishing is OFF: every
 *   delivery goes to the mock Google transport and returns a receipt marked `synthetic: true`.
 * - No token, authorization code, PKCE verifier or upload-session URI ever reaches this module: the backend never
 *   returns them (docs/sandbox/YOUTUBE_INTEGRATION.md §6). The OAuth `state` is single-use and only its hash is stored
 *   by the backend; the browser keeps nothing (no localStorage/sessionStorage for OAuth).
 * - The YouTube routes take no tenant_id: they act in the principal's own tenant.
 */
import type {
  FormatSettingBody,
  FormatSettingSaved,
  FormatSettingsView,
  ChannelPolicy,
  ChannelPolicyList,
  HandOverList,
  PolicyBody,
  ReleaseView,
  UploadPermissionBody,
  UploadPermissionView,
  UploadsView,
  PiecePerformanceView,
  VideoViewing,
  PublicationEventList,
  PublicationJobList,
  PublicationJobView,
  PublishingCapabilityList,
  YouTubeChoices,
  YouTubeCompareView,
  YouTubeConnectionList,
  YouTubeConnectionView,
  YouTubeDecisions,
  YouTubeHealthView,
  YouTubeMockConsentView,
  YouTubeOAuthStartView,
  YouTubePackage,
  YouTubePlanBody,
  YouTubePreview,
  YouTubeProposalList,
  YouTubeQuotaView,
  YouTubeReachView,
  YouTubeReadinessView,
  YouTubeSnapshotList,
  YouTubeSnapshotView,
  WebsiteContractView,
} from "../contracts/generated";
import { intentKey, qs, registerErrorText, seg } from "./multiclient-client";
import { sandboxGet, sandboxPost, sandboxPut } from "./sandbox-client";

export type {
  PublicationEventView,
  PublicationJobView,
  PublishingCapabilityView,
  YouTubeCompareRow,
  YouTubeConnectionView,
  YouTubeHealthView,
  YouTubeReadinessView,
  YouTubeSnapshotView,
} from "../contracts/generated";

export const PUBLICATION_STATES = ["PENDING", "DELIVERING", "PUBLISHED", "FAILED_RETRYABLE", "FAILED_TERMINAL", "RECONCILE_REQUIRED", "DENIED", "HELD", "CANCELLED"] as const;
export type PublicationState = (typeof PUBLICATION_STATES)[number];

/** Mirrors publishing/engine/service.py (display only; the backend refuses anything else). */
const CLOSED: readonly string[] = ["PUBLISHED", "FAILED_TERMINAL", "CANCELLED", "DENIED"];
const EXECUTABLE: readonly string[] = ["PENDING", "FAILED_RETRYABLE", "HELD"];
/** SUBMIT_ROLES / resolve rule in publishing/engine/service.py. */
export const PUBLISH_ROLES = {
  execute: ["publisher"],
  cancel: ["publisher", "brand_editor"],
  resolve: ["publisher"],
  formatLimits: ["tenant_admin", "publisher"],
  ytManage: ["tenant_admin", "publisher"],
  ytAnalyst: ["publisher", "brand_editor"],
} as const;

/** What a human can do with a publication job now (null = allowed as far as the UI can tell; the backend decides). */
export function jobActions(job: Pick<PublicationJobView, "state">): { execute: string | null; reconcile: string | null; resolve: string | null; cancel: string | null; unknown: string | null } {
  const s = job.state;
  return {
    execute: EXECUTABLE.includes(s) ? null : s === "RECONCILE_REQUIRED" ? "Reconcile first: the last attempt may have reached the platform." : `A ${s} job is not executed again.`,
    reconcile: s === "RECONCILE_REQUIRED" || s === "DELIVERING" ? null : "Only an ambiguous or stale delivery is reconciled.",
    resolve: s === "RECONCILE_REQUIRED" ? null : "Only a job whose reconciliation is unresolved can be resolved by a human.",
    unknown: s === "DELIVERING" ? null : "Nothing of this publication is being sent right now.",
    cancel: CLOSED.includes(s) || s === "DELIVERING" || s === "RECONCILE_REQUIRED" ? `A ${s} job cannot be cancelled.` : null,
  };
}

/** Plain-language meaning of each engine state; AMBIGUOUS outcomes are never shown as published or failed. */
export const STATE_TEXT: Record<string, string> = {
  PENDING: "Queued; not yet attempted.",
  DELIVERING: "An attempt is in progress (or stalled; reconcile checks it).",
  PUBLISHED: "Delivered and the receipt was verified (test: simulated receipt).",
  FAILED_RETRYABLE: "Failed; a new attempt is allowed after the backoff.",
  FAILED_TERMINAL: "Failed permanently; no further attempts.",
  RECONCILE_REQUIRED: "Outcome unknown (AMBIGUOUS): the platform may or may not have the item. It is never retried before reconciliation.",
  DENIED: "Refused by the sole delivery gateway (scope, role, platform allowlist, approval or live OFF).",
  HELD: "Held by a control (approval, takeover fence, account authorization or budget).",
  CANCELLED: "Cancelled by a person.",
};

export const YT_SCOPE_PREFIX = "https://www.googleapis.com/auth/";
/** publishing/youtube/connections.py REQUIRED_SCOPES + DEFAULT_SCOPES (analytics is optional for publishing). */
export const YT_REQUIRED_SCOPES = [`${YT_SCOPE_PREFIX}youtube.upload`, `${YT_SCOPE_PREFIX}youtube.readonly`] as const;
export const YT_OPTIONAL_SCOPES = [`${YT_SCOPE_PREFIX}yt-analytics.readonly`] as const;

export interface ScopeRow {
  scope: string;
  short: string;
  required: boolean;
  granted: boolean | null;
}

/** Granted vs required scopes. `granted` null = the backend did not report granted scopes (never assumed). */
export function scopeStatus(granted: readonly string[] | null | undefined): { rows: ScopeRow[]; missingRequired: string[]; complete: boolean | null } {
  const have = Array.isArray(granted) ? new Set(granted) : null;
  const known = [...YT_REQUIRED_SCOPES, ...YT_OPTIONAL_SCOPES] as string[];
  const extra = have ? [...have].filter((s) => !known.includes(s)) : [];
  const rows: ScopeRow[] = [...known, ...extra].map((s) => ({
    scope: s,
    short: s.startsWith(YT_SCOPE_PREFIX) ? s.slice(YT_SCOPE_PREFIX.length) : s,
    required: (YT_REQUIRED_SCOPES as readonly string[]).includes(s),
    granted: have ? have.has(s) : null,
  }));
  const missingRequired = have ? YT_REQUIRED_SCOPES.filter((s) => !have.has(s)).map((s) => s.slice(YT_SCOPE_PREFIX.length)) : [];
  return { rows, missingRequired, complete: have ? missingRequired.length === 0 : null };
}

/** The OAuth redirect path served by this frontend (must be registered exactly on the Google OAuth client). */
export const YT_CALLBACK_PATH = "/oauth/youtube/callback";

export function callbackRedirectUri(origin: string): string {
  return `${origin.replace(/\/+$/, "")}${YT_CALLBACK_PATH}`;
}

/**
 * Only Google's authorization endpoint may receive the browser for a real consent. Anything else (a mock or a
 * tampered URL) is refused before navigation.
 */
export function isGoogleConsentUrl(url: string): boolean {
  try {
    const u = new URL(url);
    return u.protocol === "https:" && u.hostname === "accounts.google.com" && u.pathname === "/o/oauth2/v2/auth";
  } catch {
    return false;
  }
}

/** The callback query (Google appends `code` + `state`, or `error` + `state`). */
export function parseCallback(search: string): { state: string | null; code: string | null; error: string | null; mock: boolean } {
  const p = new URLSearchParams(search);
  const clean = (v: string | null, max: number) => (v && v.length <= max && /^[A-Za-z0-9._~/+=-]+$/.test(v) ? v : null);
  return { state: clean(p.get("state"), 512), code: clean(p.get("code"), 2048), error: clean(p.get("error"), 128), mock: p.get("bn_mock") === "1" };
}

function iso(d: Date): string {
  return d.toISOString().slice(0, 10);
}

/** Two adjacent periods of `days` days ending yesterday (UTC): current and the one before it. */
export function comparePeriods(days: number, today: Date = new Date()): { current_start: string; current_end: string; previous_start: string; previous_end: string } {
  const n = Math.max(1, Math.min(365, Math.trunc(days)));
  const end = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() - 1));
  const start = new Date(end.getTime() - (n - 1) * 86_400_000);
  const pEnd = new Date(start.getTime() - 86_400_000);
  const pStart = new Date(pEnd.getTime() - (n - 1) * 86_400_000);
  return { current_start: iso(start), current_end: iso(end), previous_start: iso(pStart), previous_end: iso(pEnd) };
}

/** Metric display names (snake_case keys as the backend reports them). */
/** How old a figure is, in words (youtube/analytics.py state_of). Old figures are never shown as today's. */
export function figureAge(f: { state: "current" | "old" | "ended"; fetched_at: string }): string {
  const day = f.fetched_at.slice(0, 10);
  if (f.state === "ended") return `last known figures of ${day}: the channel is no longer connected`;
  return f.state === "old" ? `old figures of ${day}: fetch them again` : `as of ${day}`;
}

export const YT_METRIC_LABEL: Record<string, string> = {
  views: "Views",
  estimated_minutes_watched: "Minutes watched (estimated)",
  average_view_duration_seconds: "Average view duration (s)",
  subscribers_gained: "Subscribers gained",
  subscribers_lost: "Subscribers lost",
  likes: "Likes",
  comments: "Comments",
  shares: "Shares",
  thumbnail_impressions: "Thumbnail impressions",
  thumbnail_impressions_ctr: "Thumbnail CTR",
};

export const publishingApi = {
  capabilities: () => sandboxGet<PublishingCapabilityList>("publishing/capabilities"),
  websiteContract: () => sandboxGet<WebsiteContractView>("publishing/website-contract"),
  jobs: (p: { brand_id?: string | null; account_id?: string | null; state?: string | null; limit?: number }) =>
    sandboxGet<PublicationJobList>(`publishing/jobs${qs({ brand_id: p.brand_id, account_id: p.account_id, state: p.state, limit: p.limit ?? 100 })}`),
  job: (id: string) => sandboxGet<PublicationJobView>(`publishing/jobs/${seg(id)}`),
  history: (id: string) => sandboxGet<PublicationEventList>(`publishing/jobs/${seg(id)}/history`),
  execute: (id: string) => sandboxPost<PublicationJobView>(`publishing/jobs/${seg(id)}/execute`, {}, intentKey("pub-execute")),
  reconcile: (id: string) => sandboxPost<PublicationJobView>(`publishing/jobs/${seg(id)}/reconcile`, {}, intentKey("pub-reconcile")),
  /** A person says that a running send does not come back; its result is unknown until it is checked. */
  markUnknown: (id: string, reason: string) => sandboxPost<PublicationJobView>(`publishing/jobs/${seg(id)}/hold`, { reason }, intentKey("pub-unknown")),
  resolve: (id: string, body: { published: boolean; platform_ref?: string | null; reason: string }) =>
    sandboxPost<PublicationJobView>(`publishing/jobs/${seg(id)}/resolve`, body, intentKey("pub-resolve")),
  cancel: (id: string, reason: string) => sandboxPost<PublicationJobView>(`publishing/jobs/${seg(id)}/cancel`, { reason }, intentKey("pub-cancel")),
  /** Another time for a publication that is not sent; one with a calendar entry moves with its entry. */
  moveJob: (id: string, notBefore: string) => sandboxPost<PublicationJobView>(`publishing/jobs/${seg(id)}/reschedule`, { not_before: notBefore }, intentKey("pub-move")),
  /** Targets and limits per channel and format, with what is planned and went out on these days. */
  formatSettings: (brandId: string, start: string, end: string) => sandboxGet<FormatSettingsView>(`publishing/format-settings${qs({ brand_id: brandId, start, end })}`),
  saveFormatSetting: (accountId: string, format: string, body: FormatSettingBody) => sandboxPut<FormatSettingSaved>(`publishing/format-settings/${seg(accountId)}/${seg(format)}`, body),
};

/** What may go out on a channel by itself, its emergency stop, and finished updates a person takes over (Mission 47, PROPOSED). */
export const channelApi = {
  uploads: (accountId: string) => sandboxGet<UploadsView>(`publishing/channels/${seg(accountId)}/uploads`),
  permit: (accountId: string, body: UploadPermissionBody) => sandboxPost<UploadPermissionView>(`publishing/channels/${seg(accountId)}/permissions`, body, intentKey("yt-permit")),
  endPermit: (id: string, reason: string) => sandboxPost<UploadPermissionView>(`publishing/permissions/${seg(id)}/end`, { reason }, intentKey("yt-permit-end")),
  policies: (brandId: string) => sandboxGet<ChannelPolicyList>(`publishing/policies${qs({ brand_id: brandId })}`),
  savePolicy: (accountId: string, body: PolicyBody) => sandboxPut<ChannelPolicy>(`publishing/policies/${seg(accountId)}`, body),
  stop: (accountId: string, reason: string) => sandboxPost<ChannelPolicy>(`publishing/policies/${seg(accountId)}/stop`, { reason }, intentKey("pub-stop")),
  handOvers: (brandId: string) => sandboxGet<HandOverList>(`publishing/hand-overs${qs({ brand_id: brandId })}`),
  takeOver: (approvalId: string, accountId: string) => sandboxPost<ReleaseView>("publishing/hand-overs", { approval_id: approvalId, account_id: accountId }, intentKey("pub-take")),
};

const STARTED = "bn_yt_client";
/** A Super Admin who connects the channel of a client comes back from Google to a page that knows only the state: which client it was stays in this tab. */
export function rememberClient(state: string, client: string | null): void {
  try {
    if (client) window.sessionStorage.setItem(STARTED, JSON.stringify({ state, client }));
    else window.sessionStorage.removeItem(STARTED);
  } catch {
    /* without it the answer is refused: the sign-in is started again */
  }
}
export function clientOfState(state: string): string | null {
  try {
    const x = JSON.parse(window.sessionStorage.getItem(STARTED) ?? "null") as { state?: unknown; client?: unknown } | null;
    window.sessionStorage.removeItem(STARTED);
    return x?.state === state && typeof x.client === "string" ? x.client : null;
  } catch {
    return null;
  }
}

export const youtubeApi = {
  readiness: () => sandboxGet<YouTubeReadinessView>("youtube/readiness"),
  quota: (day?: string | null) => sandboxGet<YouTubeQuotaView>(`youtube/quota${qs({ day })}`),
  /** ``client``: only for the Super Admin, who works on the channel of that client. */
  connections: (brandId?: string | null, client?: string | null) => sandboxGet<YouTubeConnectionList>(`youtube/connections${qs({ brand_id: brandId, tenant_id: client })}`),
  health: (accountId: string, client?: string | null) => sandboxGet<YouTubeHealthView>(`youtube/accounts/${seg(accountId)}/health${qs({ tenant_id: client })}`),
  /** The backend validates the redirect URI against its exact-match allowlist (REDIRECT_URI_NOT_ALLOWED otherwise). */
  startOAuth: (accountId: string, redirectUri: string, client?: string | null) =>
    sandboxPost<YouTubeOAuthStartView>(`youtube/accounts/${seg(accountId)}/oauth/start${qs({ tenant_id: client })}`, { redirect_uri: redirectUri }, intentKey("yt-oauth-start")),
  /** Sandbox only: simulates Google's consent screen for a started session (mock transport; 409 otherwise). */
  mockConsent: (state: string, client?: string | null) => sandboxPost<YouTubeMockConsentView>(`youtube/oauth/mock-consent${qs({ tenant_id: client })}`, { state }, intentKey("yt-mock-consent")),
  callback: (body: { state: string; code?: string | null; error?: string | null; redirect_uri?: string | null }, client?: string | null) =>
    sandboxPost<YouTubeConnectionView>(`youtube/oauth/callback${qs({ tenant_id: client })}`, body, intentKey("yt-oauth-callback")),
  refresh: (accountId: string, client?: string | null) => sandboxPost<YouTubeHealthView>(`youtube/accounts/${seg(accountId)}/refresh${qs({ tenant_id: client })}`, {}, intentKey("yt-refresh")),
  revoke: (accountId: string, reason: string, client?: string | null) => sandboxPost<YouTubeConnectionView>(`youtube/accounts/${seg(accountId)}/revoke${qs({ tenant_id: client })}`, { reason }, intentKey("yt-revoke")),
  ingest: (accountId: string, body: { start: string; end: string; video_id?: string | null }) =>
    sandboxPost<YouTubeSnapshotView>(`youtube/accounts/${seg(accountId)}/analytics/ingest`, body, intentKey("yt-ingest")),
  /** Every video over the same days after its publication, beside comparable ones; the second call asks YouTube for what is missing. */
  pieces: (accountId: string, days: number) => sandboxGet<PiecePerformanceView>(`youtube/accounts/${seg(accountId)}/analytics/pieces${qs({ days })}`),
  fetchPieces: (accountId: string, days: number) => sandboxPost<PiecePerformanceView>(`youtube/accounts/${seg(accountId)}/analytics/pieces`, { days }, intentKey("yt-pieces")),
  viewing: (accountId: string, jobId: string, days: number) => sandboxGet<VideoViewing>(`youtube/accounts/${seg(accountId)}/analytics/viewing${qs({ job_id: jobId, days })}`),
  fetchViewing: (accountId: string, jobId: string, days: number) => sandboxPost<VideoViewing>(`youtube/accounts/${seg(accountId)}/analytics/viewing`, { job_id: jobId, days }, intentKey("yt-viewing")),
  reach: (accountId: string) => sandboxPost<YouTubeReachView>(`youtube/accounts/${seg(accountId)}/analytics/reach`, {}, intentKey("yt-reach")),
  snapshots: (accountId: string, limit = 50) => sandboxGet<YouTubeSnapshotList>(`youtube/accounts/${seg(accountId)}/analytics/snapshots${qs({ limit })}`),
  compare: (accountId: string, p: ReturnType<typeof comparePeriods>) => sandboxGet<YouTubeCompareView>(`youtube/accounts/${seg(accountId)}/analytics/compare${qs(p)}`),
  /** A job from an approved piece (Mission 45): the covers to choose from, exactly what would be sent, and the plan. */
  choices: (approvalId: string) => sandboxGet<YouTubeChoices>(`youtube/pieces/${seg(approvalId)}/choices`),
  preview: (body: YouTubeDecisions) => sandboxPost<YouTubePreview>("youtube/jobs/preview", body, intentKey("yt-preview")),
  fromApproval: (body: YouTubePlanBody, key: string) => sandboxPost<PublicationJobView>("youtube/jobs/from-approval", body, key),
  contentPackage: (jobId: string) => sandboxGet<YouTubePackage>(`youtube/jobs/${seg(jobId)}/package`),
  proposals: (accountId: string, p: ReturnType<typeof comparePeriods>) => sandboxGet<YouTubeProposalList>(`youtube/accounts/${seg(accountId)}/analytics/proposals${qs(p)}`),
};

/** Same-origin address of the package (ZIP: instructions, words, video, cover, captions). */
export function youtubePackageUrl(jobId: string): string | null {
  return /^[0-9a-f-]{36}$/.test(jobId) ? `/api/sandbox/youtube/jobs/${jobId}/package/download` : null;
}

/** Plain-language hints for the publishing / YouTube refusal codes (the backend message is shown too). */
export const PUBLISHING_ERROR_TEXT: Record<string, string> = {
  HUMAN_PUBLISHER_REQUIRED: "Only a person with the publisher role can decide about a result that is unknown.",
  PLATFORM_CLOSED: "The Super Admin closed this platform for now. What waits goes on when it is open again.",
  DAILY_LIMIT_REACHED: "The day limit of this format on the channel is reached. It can go out on another day, or a person changes the limit in the calendar.",
  NOT_UPLOADED: "Only a video that a person really uploaded and recorded can have been made public.",
  PUBLIC_TIME: "The time must be after the upload and not in the future.",
  OTHER_VIDEO: "This is the link of another video.",
  LIMITS_UNKNOWN: "Nothing goes out here by itself until a person has set the shortest gap, the quiet hours and the most posts on one day in the calendar.",
  AUDIENCE_UNKNOWN: "Nothing goes out here by itself until a person has looked at the audience of this channel and another one approved it, on the results page.",
  PLATFORM_RULES_UNKNOWN: "Nothing goes out for real on this platform until a person has read its official rules and another one approved that, on the policy page.",
  TRADING_SIGNAL_HELD: "This is a trading signal, and something it needs is missing. The page of the trading signals names it.",
  TRADING_SIGNAL_OVER: "This trading signal has ended, was corrected or was recalled.",
  PLATFORM_RULES_TOO_OLD: "The last look at the official rules of this platform is too old. Read them again on the policy page.",
  PLATFORM_RULES_CHANGED: "What the official rules ask for changed after this piece was approved. It has to be approved again.",
  PAGE_NOTICE_NOT_REGISTERED: "Nobody has registered which notice stands on the page this piece leads to. Record it with the page on the policy page.",
  PAGE_NOT_READ: "The page this piece leads to was not read in the last 24 hours. Check it again on the page of the links.",
  PAGE_NOTICE_MISSING: "The registered notice does not stand visibly on the page this piece leads to.",
  PAGE_NOTICE_NOT_SURE: "The registered notice is on the page this piece leads to, but it is not known whether visitors see it. A person has to look at the page.",
  PAGE_NOT_LOOKED_AT: "No person has looked at the page this piece leads to on a phone, or nobody has approved that look yet.",
  PAGE_LOOK_OUT_OF_DATE: "The page this piece leads to changed since a person looked at it on a phone. Somebody has to look again.",
  PAGE_LOOK_FOUND_PROBLEM: "A person looked at the page this piece leads to on a phone and found a problem.",
  PAGE_FORM_NOT_REGISTERED: "The page this piece leads to asks for a payment, a sign-in or personal data, and nobody registered that it may.",
  PAGE_CONSENT_PRESET: "On the page this piece leads to a consent is given beforehand. Every visitor has to give it.",
  PAGE_SENDS_ON: "The page this piece leads to sends visitors on to a page that nobody registered.",
  PAGE_BUTTON_NOT_REGISTERED: "A button on the page this piece leads to opens another website that nobody registered.",
  PAGE_NOT_FOR_PHONES: "The page this piece leads to is not laid out for phones.",
  QUIET_HOURS: "The channel has its quiet hours now. It can go out when they are over, or a person changes them in the calendar.",
  SHORTEST_GAP_NOT_REACHED: "The last post on this channel is too recent. Wait until the shortest gap is over, or change the gap in the calendar.",
  URGENT_POST_FIRST: "An urgent post of this channel is approved and goes first. This one can go after it, or when the urgent one was not sent within two hours.",
  AFTER_LAST_HOUR: "The news of this post is not true any more at that time. Choose an earlier one.",
  FORMAT_NOT_SUPPORTED: "This channel has no such format.",
  NOT_SENDING: "Nothing of this publication is being sent right now. Reload and look at its state.",
  MARKED_UNKNOWN: "A person said that the send did not come back. Check the channel before anything is sent again.",
  LATE_RESULT_SAYS_SENT: "The send came back later and named a published item. Look for it on the channel and record it as published.",
  DELIVERY_IN_PROGRESS: "The send or a check of it is still running. Try again when it has ended.",
  NOT_RECONCILABLE: "This job is not waiting for reconciliation.",
  NOT_CANCELLABLE: "This job can no longer be cancelled.",
  RECONCILIATION_REQUIRED: "The last attempt may have reached the platform: reconcile before any new attempt.",
  PLATFORM_REF_NOT_CONFIRMED: "The platform does not confirm that reference; nothing was marked published.",
  CONCURRENT_UPDATE: "The job changed meanwhile. Reload and review it.",
  DUPLICATE_PUBLICATION: "This exact asset and content version is already queued or published for the account.",
  OAUTH_STATE_INVALID: "The sign-in link is unknown, expired or already used. Start the connection again.",
  MOCK_CONSENT_UNAVAILABLE: "A simulated consent exists only in the test connection.",
  REDIRECT_URI_NOT_ALLOWLISTED: "The address of this page is not registered for the connection with Google. The platform team can add it.",
  REDIRECT_URI_MISMATCH: "The callback address differs from the one the connection was started with.",
  OAUTH_STATE_EXPIRED: "The sign-in link expired (10 minutes). Start the connection again.",
  OAUTH_STATE_REPLAYED: "That sign-in link was already used. Start the connection again.",
  OAUTH_ACTOR_MISMATCH: "The connection was started by another person: the same person must finish it.",
  OAUTH_DENIED: "Consent was declined on the provider's screen; nothing was connected.",
  OAUTH_EXCHANGE_DISABLED: "The real connection with Google is switched off here (simulated only).",
  CHANNEL_MISMATCH: "A reconnect must authorize the same YouTube channel as before.",
  NOT_A_YOUTUBE_ACCOUNT: "This account is not a YouTube account.",
  ACCOUNT_NOT_CONNECTABLE: "The account cannot be connected in its current status.",
  ANALYTICS_SCOPE_NOT_GRANTED: "The grant does not include yt-analytics.readonly: reconnect to allow analytics.",
  LIVE_PUBLISHING_OFF: "Real publishing is switched off on this installation.",
  RELEASE_NEEDED: "Every upload needs the GO of a named person, or a standing permission.",
  UPLOADS_RUN_IN_WORKER: "The publisher worker of the server uploads this by itself at its time.",
  ACCOUNT_NOT_CONNECTED: "No real YouTube channel is connected to this account.",
  RELEASE_NOT_CLEARED: "The installed version is not cleared for this place yet: see the page Releases.",
  INCIDENT_OPEN: "An incident is open. Uploads wait until people have repaired and closed it.",
  GO_BEFORE_INCIDENT: "There was a critical incident after the GO. Take this release back and ask for a new one.",
  TRIAL_WAITS: "The first upload of this place is made. The next one waits until the trial is recorded as passed.",
  TRIAL_WITHOUT_UPLOAD: "The trial of this version was passed without an upload by the application. A new trial has to be started.",
  TRIAL_PRIVATE_ONLY: "The first upload of a place is private. Plan it again as private.",
  NEEDS_GO: "Nobody has released exactly this video yet.",
  GO_PENDING: "People still have to review the release and give the GO.",
  GO_FOR_SOMETHING_ELSE: "Something changed after the GO. It needs a new one.",
  NEEDS_OWN_GO: "This video never goes out on a standing permission. It needs its own GO.",
  AUTHORIZATION_ENDED: "The standing permission was ended or is over.",
  AUTHORIZATION_USED_UP: "The standing permission is used up.",
  AUTHORIZATION_DAY_FULL: "The standing permission allows no more uploads today.",
  NOBODY_LISTENED: "This piece speaks, and nobody has listened to it yet. One person does that on the page of the piece; then it goes out by itself.",
  AI_CHECK_MISSING: "The AI review has not passed exactly this version yet, or its result is no longer current.",
  OTHER_CATEGORY: "The category of the brand changed after the standing permission was given.",
  CATEGORY_NOT_ON_RECORD: "No category is set for this brand.",
  AUTHORIZATION_NEEDS_TIME: "A standing permission covers only videos planned after it was given.",
  PERMISSION_CHANGED: "The permission changed while the upload was prepared. It is looked at again.",
  DATE_PASSED: "The planned time passed while nothing could be sent. Choose a new time.",
  QUOTA_EXCEEDED: "The project's YouTube quota for the day is used up.",
  SCOPES_INSUFFICIENT: "The grant lacks a required scope (youtube.upload and youtube.readonly).",
  ACCOUNT_PERMISSION_DENIED: "YouTube refused this channel the permission. Look at the channel on YouTube, then connect it again.",
  ACCOUNT_NEEDS_REAUTH: "The grant expired or was revoked: reconnect the channel.",
  CHANNEL_ALREADY_CONNECTED: "That YouTube channel is already connected to another account.",
  ANALYTICS_TRANSPORT_DISABLED: "This server may connect the channel, but it does not read its results yet.",
  REPORTING_TRANSPORT_DISABLED: "This server may connect the channel, but it does not read its results yet.",
  VIDEO_NOT_FOUND: "No publication of this channel has this video.",
  CONNECTION_OF_ANOTHER_KIND: "This channel was connected in another way. Connect it again, or ask the administrator.",
  GOOGLE_CLIENT_SECRET_ABSENT: "The Google access of this server is not complete.",
  APPROVAL_REQUIRED: "Publication needs an independent approval on the exact asset.",
  CONTENT_CHANGED: "This is not the approved version. It must be approved again.",
  PREVIEW_CHANGED: "Something changed after the preview. Look at the preview again.",
  DECISION_MISSING: "A question is not answered yet.",
  FILE_NOT_MEASURED: "The finished file could not be read as a video.",
  NOT_ONE_FILE: "One YouTube video is one file.",
  NOT_PRIVATE: "Only a private upload can be released.",
  OTHER_CHANNEL: "This link belongs to another channel.",
  LINK_ALREADY_USED: "This link is already recorded for another publication.",
  STAND_IN_RECEIPT: "This link comes from a practice delivery. It never counts as a real one.",
  CHANNEL_URL_INVALID: "This is not the link of a channel.",
  PLACEMENT_URL_INVALID: "This is not the link of the published item.",
  TAKEOVER_ACTIVE: "A manual takeover is active for this brand: automated publication is held.",
};

registerErrorText(PUBLISHING_ERROR_TEXT);
