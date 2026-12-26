/**
 * Capability matrix per engine x destination type x operation, with evidence (accessed 2026-12-22).
 *
 * Rule: a library method existing is NOT support. Nothing below was verified against a live WhatsApp account (no
 * live test has been authorized), so nothing is SUPPORTED. A documented operation is UNVERIFIED; an operation the
 * library documents as unavailable, or that has no API at all, is UNSUPPORTED. Direct messages are refused by policy
 * (WhatsApp Terms prohibit "bulk messaging, auto-messaging"; client scope is channels only).
 * Changing an entry to SUPPORTED needs the live test procedure in docs/sandbox/WHATSAPP_GATEWAY.md, run on a
 * dedicated test account with owner authorization, and its evidence recorded here.
 */
import type { Capability, CapabilityStatus, DestinationType, EngineName, Evidence, Operation } from "./types.ts";
import { DESTINATION_TYPES } from "./types.ts";

const A = "2026-12-22";
const ev = (url: string, note: string): Evidence => ({ url, accessed: A, note });

const TOS = ev("https://www.whatsapp.com/legal/terms-of-service",
  "Acceptable use: no \"bulk messaging, auto-messaging, auto-dialing\"; no reverse engineering (Effective Jan 4, 2021)");
const UNOFFICIAL = ev("https://faq.whatsapp.com/1217634902127718",
  "About unofficial WhatsApp apps: linking an account to unofficial versions violates the Terms; bans possible");
const NOT_LIVE = ev("docs/sandbox/WHATSAPP_GATEWAY.md#live-test-procedure",
  "not executed: no live test has been authorized; status stays UNVERIFIED");

const B_NEWS = ev("https://baileys.wiki/features/newsletters.md",
  "Baileys 7.3.0: channel JIDs end in @newsletter; posts via sock.sendMessage(channelJid, {text}); media, polls " +
  "documented; admin requirement for posting not documented");
const B_NEWS_TYPES = ev("node_modules/baileys/lib/Socket/index.d.ts",
  "7.3.0 typings: newsletterMetadata('jid'|'invite', key), newsletterFetchMessages; no list-of-followed/owned " +
  "newsletters method");
const B_GROUPS = ev("https://baileys.wiki/features/groups.md",
  "groups: groupFetchAllParticipating, sendMessage to @g.us");
const B_COMM = ev("https://baileys.wiki/features/communities.md",
  "post with sendMessage to the community announcement group JID (isCommunityAnnounce); " +
  "communityFetchAllParticipating");
const B_SEND = ev("https://baileys.wiki/messaging/sending-messages.md", "sock.sendMessage(jid, content)");

const W_README = ev("https://github.com/wwebjs/whatsapp-web.js",
  "1.34.8 README feature table: Channels supported, Groups supported, Communities planned (not available), media " +
  "supported (video needs Google Chrome)");
const W_CHANNEL = ev("https://docs.wwebjs.dev/Channel.html",
  "Channel.sendMessage, fetchMessages, isReadOnly (1.34.8); admin requirement for sending not documented");
const W_CLIENT = ev("https://docs.wwebjs.dev/Client.html", "Client.getChannels(), getChats(), sendMessage(chatId)");

type Row = [DestinationType, Operation, CapabilityStatus, Evidence[]];

const BAILEYS: Row[] = [
  ["channel", "discover", "UNSUPPORTED", [B_NEWS_TYPES]], // only by known JID/invite, never enumerated
  ["channel", "send_text", "UNVERIFIED", [B_NEWS, NOT_LIVE]],
  ["channel", "send_media", "UNVERIFIED", [B_NEWS, NOT_LIVE]],
  ["channel", "lookup", "UNVERIFIED", [B_NEWS_TYPES, NOT_LIVE]],
  ["group", "discover", "UNVERIFIED", [B_GROUPS, NOT_LIVE]],
  ["group", "send_text", "UNVERIFIED", [B_GROUPS, B_SEND, NOT_LIVE]],
  ["group", "send_media", "UNVERIFIED", [B_GROUPS, B_SEND, NOT_LIVE]],
  ["group", "lookup", "UNSUPPORTED", [B_SEND]], // no documented history fetch for groups in the socket API
  ["community", "discover", "UNVERIFIED", [B_COMM, NOT_LIVE]],
  ["community", "send_text", "UNVERIFIED", [B_COMM, NOT_LIVE]],
  ["community", "send_media", "UNVERIFIED", [B_COMM, NOT_LIVE]],
  ["community", "lookup", "UNSUPPORTED", [B_COMM]],
];
const WWEBJS: Row[] = [
  ["channel", "discover", "UNVERIFIED", [W_CLIENT, NOT_LIVE]],
  ["channel", "send_text", "UNVERIFIED", [W_README, W_CHANNEL, NOT_LIVE]],
  ["channel", "send_media", "UNVERIFIED", [W_README, W_CHANNEL, NOT_LIVE]],
  ["channel", "lookup", "UNVERIFIED", [W_CHANNEL, NOT_LIVE]],
  ["group", "discover", "UNVERIFIED", [W_CLIENT, NOT_LIVE]],
  ["group", "send_text", "UNVERIFIED", [W_README, W_CLIENT, NOT_LIVE]],
  ["group", "send_media", "UNVERIFIED", [W_README, W_CLIENT, NOT_LIVE]],
  ["group", "lookup", "UNVERIFIED", [W_CLIENT, NOT_LIVE]],
  ["community", "discover", "UNSUPPORTED", [W_README]],
  ["community", "send_text", "UNSUPPORTED", [W_README]],
  ["community", "send_media", "UNSUPPORTED", [W_README]],
  ["community", "lookup", "UNSUPPORTED", [W_README]],
];

function build(engine: EngineName, rows: Row[]): Capability[] {
  const out: Capability[] = rows.map(([d, o, s, e]) => ({
    engine, destination_type: d, operation: o, status: s, policy: "EXPERIMENTAL_TEST_ACCOUNT_ONLY",
    evidence: [...e, UNOFFICIAL],
  }));
  for (const o of ["discover", "send_text", "send_media", "lookup"] as Operation[]) {
    out.push({ engine, destination_type: "direct", operation: o, status: "UNSUPPORTED", policy: "REFUSED_BY_POLICY",
               evidence: [TOS, UNOFFICIAL] });
  }
  return out;
}

export const MATRIX: Readonly<Record<EngineName, readonly Capability[]>> = {
  baileys: build("baileys", BAILEYS),
  wwebjs: build("wwebjs", WWEBJS),
};

export function capability(engine: EngineName, d: DestinationType, o: Operation): Capability {
  const c = MATRIX[engine].find((x) => x.destination_type === d && x.operation === o);
  if (!c) throw new Error(`capability matrix incomplete: ${engine}/${d}/${o}`);
  return c;
}

/** Sanity: every (destination, operation) is declared for every engine. */
export function matrixComplete(): boolean {
  return (["baileys", "wwebjs"] as EngineName[]).every((e) => DESTINATION_TYPES.every((d) =>
    (["discover", "send_text", "send_media", "lookup"] as Operation[]).every((o) =>
      MATRIX[e].filter((x) => x.destination_type === d && x.operation === o).length === 1)));
}
