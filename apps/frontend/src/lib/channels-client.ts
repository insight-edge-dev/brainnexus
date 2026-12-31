/**
 * Mission 48 (PROPOSED): typed client for the Telegram channels and Facebook Pages of a client (/sandbox/v1/telegram/*, /sandbox/v1/facebook/*).
 *
 * The backend decides everything, and both platforms are closed as shipped. The key of a bot goes to the backend once, in the body of one request, and
 * comes back in no answer. A sign-in at Facebook returns to this frontend with a code that is sent on once; tokens never reach the browser.
 */
import type {
  ChannelConnectionView,
  ChannelDecisions,
  ChannelFiguresView,
  ChannelHealthView,
  ChannelPackage,
  ChannelPlanBody,
  ChannelPreview,
  FacebookCallbackBody,
  FacebookPages,
  FacebookPracticeView,
  FacebookStartView,
  PublicationJobView,
} from "../contracts/generated";
import { intentKey, qs, registerErrorText, seg } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export type ChannelPlatform = "telegram" | "facebook";
export const CHANNEL_PLATFORMS: readonly ChannelPlatform[] = ["telegram", "facebook"];
export const isChannelPlatform = (p: string): p is ChannelPlatform => p === "telegram" || p === "facebook";

/** How each platform is spoken of. */
export const CHANNEL_WORDS = {
  telegram: { name: "Telegram", unit: "channel", units: "Telegram channels", operator: "Bot" },
  facebook: { name: "Facebook", unit: "Page", units: "Facebook Pages", operator: "Signed in as" },
} as const;

/** The address at which Facebook sends a person back; it is registered exactly like this with the app at Meta and on the server. */
export const FB_CALLBACK_PATH = "/oauth/facebook/callback";
export const facebookRedirectUri = (origin: string): string => `${origin.replace(/\/+$/, "")}${FB_CALLBACK_PATH}`;

/** Only the sign-in dialog of Facebook may receive the browser. */
export function isFacebookDialogUrl(url: string): boolean {
  try {
    const u = new URL(url);
    return u.protocol === "https:" && u.host === "www.facebook.com" && !u.username && /^\/v\d+\.\d+\/dialog\/oauth$/.test(u.pathname);
  } catch {
    return false;
  }
}

/** ``client``: only for the Super Admin, who works on the channel of that client. */
const tenant = (client?: string | null) => qs({ tenant_id: client });

export const channelsApi = (platform: ChannelPlatform) => ({
  health: (accountId: string, client?: string | null) => sandboxGet<ChannelHealthView>(`${platform}/accounts/${seg(accountId)}/health${tenant(client)}`),
  /** Asks the platform again: does the access count, is it the same channel, may we post there? */
  check: (accountId: string, client?: string | null) => sandboxPost<ChannelHealthView>(`${platform}/accounts/${seg(accountId)}/check${tenant(client)}`, {}, intentKey(`${platform}-check`)),
  revoke: (accountId: string, reason: string, client?: string | null) =>
    sandboxPost<ChannelConnectionView>(`${platform}/accounts/${seg(accountId)}/revoke${tenant(client)}`, { reason }, intentKey(`${platform}-revoke`)),
  figures: (accountId: string) => sandboxGet<ChannelFiguresView>(`${platform}/accounts/${seg(accountId)}/figures`),
  fetchFigures: (accountId: string) => sandboxPost<ChannelFiguresView>(`${platform}/accounts/${seg(accountId)}/figures`, {}, intentKey(`${platform}-figures`)),
  preview: (body: ChannelDecisions) => sandboxPost<ChannelPreview>(`${platform}/jobs/preview`, body, intentKey(`${platform}-preview`)),
  fromApproval: (body: ChannelPlanBody, key: string) => sandboxPost<PublicationJobView>(`${platform}/jobs/from-approval`, body, key),
  contentPackage: (jobId: string) => sandboxGet<ChannelPackage>(`${platform}/jobs/${seg(jobId)}/package`),
});

export const telegramApi = {
  ...channelsApi("telegram"),
  connect: (accountId: string, body: { bot_token: string; channel: string }, client?: string | null) =>
    sandboxPost<ChannelConnectionView>(`telegram/accounts/${seg(accountId)}/connect${tenant(client)}`, body, intentKey("telegram-connect")),
};

export const facebookApi = {
  ...channelsApi("facebook"),
  start: (accountId: string, body: { redirect_uri: string; with_figures: boolean }, client?: string | null) =>
    sandboxPost<FacebookStartView>(`facebook/accounts/${seg(accountId)}/oauth/start${tenant(client)}`, body, intentKey("facebook-start")),
  practiceConsent: (state: string, client?: string | null) => sandboxPost<FacebookPracticeView>(`facebook/oauth/practice-consent${tenant(client)}`, { state }, intentKey("facebook-practice")),
  callback: (body: FacebookCallbackBody, client?: string | null) => sandboxPost<FacebookPages>(`facebook/oauth/callback${tenant(client)}`, body, intentKey("facebook-callback")),
  choose: (sessionId: string, pageId: string, client?: string | null) =>
    sandboxPost<ChannelConnectionView>(`facebook/oauth/${seg(sessionId)}/choose${tenant(client)}`, { page_id: pageId }, intentKey("facebook-choose")),
  /** The person chooses no Page: the access they gave is destroyed at once. */
  giveUp: (sessionId: string, client?: string | null) => sandboxPost<null>(`facebook/oauth/${seg(sessionId)}/give-up${tenant(client)}`, {}, intentKey("facebook-give-up")),
};

/** The state of a route in plain words. Only a connection that the platform confirmed is called connected. */
export const READINESS_TEXT: Record<ChannelHealthView["readiness"], { label: string; tone: "ok" | "warn" | "hold" | "neutral" }> = {
  NOT_CONNECTED: { label: "Not connected", tone: "neutral" },
  UNHEALTHY: { label: "Needs a person", tone: "warn" },
  HELD: { label: "Connected, held", tone: "hold" },
  SANDBOX_PUBLISH_READY: { label: "Practice connection", tone: "warn" },
  CONNECTED_PUBLISHING_OFF: { label: "Connected, posting is switched off", tone: "hold" },
  CONNECTED_RELEASE_NEEDED: { label: "Connected", tone: "ok" },
};

/** Plain-language hints for the codes of these two platforms (the message of the backend is shown too). */
registerErrorText({
  BOT_TOKEN_INVALID: "The key of a bot is a number, a colon and letters. BotFather shows it when the bot is made.",
  BOT_TOKEN_REFUSED: "Telegram does not know this key. Copy it again, or let BotFather make a new one.",
  RIGHT_MISSING: "The right to post is missing at the platform. Give it there first, then connect again.",
  CHANNEL_INVALID: "Give the name of the channel with @, or its link.",
  REAL_CONNECTION_OFF: "Connecting this platform is switched off on this server. The platform team switches it on when everything outside is ready.",
  META_APP_MISSING: "The app at Meta is not set up on this server yet. The platform team enters its App ID and App secret.",
  REDIRECT_URI_NOT_CONFIGURED: "The return address of this dashboard is not set up for the app at Meta yet.",
  NO_PAGE: "Facebook showed no Page. During the sign-in, choose the Page the application may use.",
  NOTHING_TO_CHOOSE: "This sign-in is over. Start the connection again.",
  POST_LINK_INVALID: "This is not the link of a post in this channel.",
  HELD_OUTSIDE: "Something outside this system is missing. The page of the connection names it.",
});

/** The shared hints speak of YouTube, a video or an upload. For a post in a Telegram channel or on a Facebook Page the same code is told in these words. */
const POST_TEXT: Record<string, string> = {
  CHANNEL_MISMATCH: "The account is bound to one channel or Page. Connect exactly that one, or make a new account for another.",
  CHANNEL_ALREADY_CONNECTED: "This channel or Page is already connected to another account.",
  ACCOUNT_NOT_CONNECTED: "No real channel or Page is connected to this account.",
  ACCOUNT_NEEDS_REAUTH: "The access does not count any more. A person connects the account again.",
  OAUTH_EXCHANGE_DISABLED: "The real connection is switched off here.",
  UPLOADS_RUN_IN_WORKER: "The publisher worker of the server posts this by itself at its time.",
  RELEASE_NEEDED: "Every post needs the GO of a named person, or a standing permission.",
  INCIDENT_OPEN: "An incident is open. Posts wait until people have repaired and closed it.",
  TRIAL_WAITS: "The first post of this place is made. The next one waits until the trial is recorded as passed.",
  TRIAL_WITHOUT_UPLOAD: "The trial of this version was passed without a post by the application. A new trial has to be started.",
  TRIAL_PRIVATE_ONLY: "The first post on a Page is not public. Plan it again as not public.",
  NEEDS_GO: "Nobody has released exactly this post yet.",
  NEEDS_OWN_GO: "This post never goes out on a standing permission. It needs its own GO.",
  AUTHORIZATION_DAY_FULL: "The standing permission allows no more posts today.",
  AUTHORIZATION_NEEDS_TIME: "A standing permission covers only posts planned after it was given.",
  PERMISSION_CHANGED: "The permission changed while the post was prepared. It is looked at again.",
  UPLOAD_NOT_SETTLED: "It is not known yet what became of an earlier send of this post.",
  DUPLICATE_PUBLICATION: "This piece is already planned or posted for this account.",
};
export const postText = (code: string): string | null => POST_TEXT[code] ?? null;
