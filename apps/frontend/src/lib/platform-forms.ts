/** What a person fills in on the platforms page, turned into exactly what the platform endpoints take (Mission 45). Pure. */
import type { PlatformQuotaOp } from "../contracts/generated";

export type PostPlatform = "youtube" | "whatsapp";
export interface PostDraft {
  format: "short_video" | "long_video";
  title: string;
  text: string; // the description on YouTube, the words of an update on WhatsApp
  tags: string; // separated by commas
  media: "none" | "image" | "video" | "document" | "audio";
}
export const EMPTY_POST: PostDraft = { format: "short_video", title: "", text: "", tags: "", media: "none" };

/** `sha`: the checksum of the file that goes with the post. */
export function postContent(platform: PostPlatform, d: PostDraft, sha = ""): Record<string, unknown> {
  if (platform === "whatsapp") return { text: d.text, media_type: d.media, ...(d.media !== "none" && sha.trim() ? { media_sha256: sha.trim() } : {}) };
  const tags = d.tags.split(",").map((t) => t.trim()).filter(Boolean);
  return { format: d.format, title: d.title.trim(), description: d.text, tags, privacy_status: "private" };
}

export function postErrors(platform: PostPlatform, d: PostDraft): string[] {
  if (platform === "youtube") return d.title.trim() ? [] : ["Write a title"];
  return d.text.trim() || d.media !== "none" ? [] : ["Write a text or choose a file type"];
}

export interface FigureRow {
  metric: string;
  value: string;
  definition: string;
}
export interface CommentRow {
  kind: "question" | "feedback" | "poll_response" | "community_note";
  text: string;
  count: string;
}
export const EMPTY_FIGURE: FigureRow = { metric: "", value: "", definition: "" };
export const EMPTY_COMMENT: CommentRow = { kind: "question", text: "", count: "1" };

/** An empty number stays "not reported" and never becomes a zero. */
export function figureRows(rows: FigureRow[]): { rows: Record<string, unknown>[]; errors: string[] } {
  const errors: string[] = [];
  rows.forEach((r, i) => {
    if (!r.metric.trim()) errors.push(`Line ${i + 1}: name the figure`);
    if (!r.definition.trim()) errors.push(`Line ${i + 1}: say what the figure counts`);
    if (r.value.trim() && !/^-?\d+(\.\d+)?$/.test(r.value.trim())) errors.push(`Line ${i + 1}: a number, or leave it empty when it was not reported`);
  });
  return { errors, rows: rows.map((r) => ({ metric: r.metric.trim(), value: r.value.trim() ? Number(r.value) : null, definition: r.definition.trim() })) };
}

export function commentRows(rows: CommentRow[]): { rows: Record<string, unknown>[]; errors: string[] } {
  const errors: string[] = [];
  rows.forEach((r, i) => {
    if (!r.text.trim()) errors.push(`Line ${i + 1}: write what people said`);
    if (!/^[1-9]\d{0,6}$/.test(r.count.trim())) errors.push(`Line ${i + 1}: how often it was said, 1 or more`);
  });
  return { errors, rows: rows.map((r) => ({ kind: r.kind, text: r.text.trim(), count: Number(r.count) })) };
}

export interface DayPlan {
  day: string;
  uploads: string;
  covers: string;
  captions: string;
}
/** The requests one day of uploads needs, at noon UTC so that the day is the same for YouTube. */
export function quotaOps(p: DayPlan): { ops: PlatformQuotaOp[]; error: string | null } {
  const n = (v: string) => (/^\d{1,3}$/.test(v.trim()) ? Number(v) : NaN);
  const counts: [string, number][] = [
    ["videos.insert", n(p.uploads)],
    ["thumbnails.set", n(p.covers)],
    ["captions.insert", n(p.captions)],
  ];
  const total = counts.reduce((a, [, c]) => a + c, 0);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(p.day)) return { ops: [], error: "Choose a day" };
  if (Number.isNaN(total)) return { ops: [], error: "Whole numbers from 0 to 999" };
  if (total < 1 || total > 1000) return { ops: [], error: "Between 1 and 1000 requests in all" };
  return { error: null, ops: counts.flatMap(([method, c]) => Array.from({ length: c }, () => ({ method, at: `${p.day}T12:00:00.000Z` }))) };
}

export const isoDay = (ms: number) => new Date(ms).toISOString().slice(0, 10);
