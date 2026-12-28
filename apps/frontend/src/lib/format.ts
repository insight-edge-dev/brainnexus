/** Deterministic formatting helpers (identical on server and client; no locale/timezone drift). */
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function pad(n: number): string {
  return n < 10 ? `0${n}` : String(n);
}

/** "18 Dec 2026, 09:46 UTC" from an RFC 3339 UTC timestamp. */
export function formatUtc(ts: string | null | undefined): string {
  if (!ts) return "—";
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}, ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())} UTC`;
}

/** "21 Dec 2026, 15:30 GMT+5:30": the reader's own time with its zone. Only after data has loaded in the browser. */
export function formatLocalTime(ts: string): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZoneName: "short" }).format(d);
}

export function formatTimeUtc(ts: string | null | undefined): string {
  if (!ts) return "—";
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())} UTC`;
}

/** Relative time. Only call from client-side code paths that run after data loads. */
export function relativeTime(ts: string | null | undefined, now: number = Date.now()): string {
  if (!ts) return "—";
  const t = new Date(ts).getTime();
  if (Number.isNaN(t)) return ts;
  const s = Math.round((now - t) / 1000);
  if (s < 0) {
    const f = -s;
    if (f < 3600) return `in ${Math.max(1, Math.round(f / 60))} min`;
    if (f < 86400) return `in ${Math.round(f / 3600)} h`;
    return `in ${Math.round(f / 86400)} d`;
  }
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} d ago`;
}

/** Integer with thin grouping, e.g. 1,000,000. */
export function formatInt(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  return String(Math.trunc(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

/** Minor units (paise) → "₹0.00". Absent → "not reported" (never shown as ₹0.00). */
export function formatInrMinor(minor: number | null | undefined): string {
  if (minor === null || minor === undefined) return "not reported";
  const v = minor / 100;
  const [i, f] = v.toFixed(2).split(".");
  return `₹${formatInt(Number(i))}.${f}`;
}

export function shortId(id: string | null | undefined, n = 8): string {
  if (!id) return "—";
  return id.length > n + 2 ? `${id.slice(0, n)}…` : id;
}

/**
 * Sandbox approval subjects look like "sandbox:<category>:<slug>:<Title>" or
 * "task:<workflow_id>". Split into a readable title + category for display.
 */
export function parseSubject(subject: string): { title: string; category: string | null } {
  if (subject.startsWith("task:")) {
    return { title: "Content request draft", category: "workflow" };
  }
  const parts = subject.split(":");
  if (parts.length >= 4 && parts[0] === "sandbox") {
    return { title: parts.slice(3).join(":"), category: parts[1] };
  }
  return { title: subject, category: null };
}

/** The English name of a country, and for a part of it the code beside it: IN → India, IN-MH → India (IN-MH). */
export function regionName(code: string): string {
  const country = new Intl.DisplayNames(["en"], { type: "region" }).of(code.slice(0, 2)) ?? code;
  return code.length > 2 ? `${country} (${code})` : country;
}

export function humanize(s: string | null | undefined): string {
  if (!s) return "—";
  return s
    .replace(/[_-]+/g, " ")
    .toLowerCase()
    .replace(/^\w/, (c) => c.toUpperCase())
    .replace(/\b(youtube|whatsapp|linkedin)\b/gi, (n) => ({ youtube: "YouTube", whatsapp: "WhatsApp" })[n.toLowerCase()] ?? "LinkedIn");
}

/** What still has to be read or decided about a text ("Text pending compliance review"), without the word for our test system. */
export const reviewWord = (code: string): string => humanize(code.replace(/^SANDBOX_/, ""));

export function platformLabel(p: string): string {
  const map: Record<string, string> = {
    whatsapp: "WhatsApp",
    youtube: "YouTube",
    instagram: "Instagram",
    facebook: "Facebook",
    x: "X",
    linkedin: "LinkedIn",
    telegram: "Telegram",
    tiktok: "TikTok",
    pinterest: "Pinterest",
    threads: "Threads",
    website: "Website",
    sandbox: "Sandbox",
  };
  return map[p] ?? humanize(p);
}

const WORK: [RegExp, string][] = [
  [/^Monitor and verify live signals\b/, "What was noticed is checked"],
  [/^Ingest historical sources\b/, "Older figures are read in"],
  [/^Prepare the publication schedule for calendar entry\b/, "Publishing time of a planned piece"],
];
/** The title of a task as a person would say it: the subject alone, without the order to the Brain and without codes. */
export function workTitle(said: string | null | undefined): string {
  const s = (said ?? "").trim().split("\n")[0];
  const known = WORK.find(([k]) => k.test(s));
  if (known) return known[1];
  return (
    s
      .replace(/^Topic: /, "")
      .replace(/ (Create educational \S+ content explaining|Run the standard content pipeline for) .*$/, "")
      .replace(/ (for|of) brand [a-z0-9]+(?:[-_][a-z0-9]+)+/g, "")
      .replace(/ \([a-z]+(?:_[a-z]+)+\)/g, "")
      .trim() || "Subject not recorded"
  );
}
