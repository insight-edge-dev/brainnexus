/** Mission 44: what a person can have made, in one list: the words, the production line, and the exact format that is ordered. */
import type { DesignAsk, ProductionRunCreate } from "../contracts/generated";

export interface Piece {
  v: string;
  t: string;
  pipeline: ProductionRunCreate["pipeline"];
  /** The format the creative engine makes. Always sent, so the piece that starts is the piece that was picked. */
  design: NonNullable<DesignAsk["format"]>;
  /** The kind of piece the studio works out people and cost for. */
  ask: string;
  /** Fixed by the kind of piece; undefined: a person or the settings decide. */
  presenter?: boolean;
}

export const PIECES: readonly Piece[] = [
  { v: "presenter_short", t: "Short video with a presenter", pipeline: "shorts", design: "presenter_short", ask: "presenter_short", presenter: true },
  { v: "hybrid_short", t: "Short video with a presenter and pictures", pipeline: "shorts", design: "hybrid_short", ask: "hybrid_short", presenter: true },
  { v: "faceless_short", t: "Short video without a presenter", pipeline: "shorts", design: "faceless_short", ask: "faceless_short", presenter: false },
  { v: "motion_graphic", t: "Short video with moving graphics", pipeline: "shorts", design: "motion_graphic", ask: "youtube_short", presenter: false },
  { v: "youtube_longform", t: "Long video", pipeline: "longform", design: "longform_education", ask: "youtube_longform" },
  { v: "educational_graphic", t: "Picture that explains", pipeline: "static", design: "educational_graphic", ask: "static", presenter: false },
  { v: "social_static", t: "Picture for a post", pipeline: "static", design: "social_static", ask: "static", presenter: false },
  { v: "youtube_thumbnail", t: "YouTube thumbnail", pipeline: "static", design: "youtube_thumbnail", ask: "static", presenter: false },
  { v: "carousel", t: "Carousel", pipeline: "carousel", design: "carousel", ask: "carousel", presenter: false },
];
export const DEFAULT_PIECE = "presenter_short";
export const pieceOf = (v: string | null | undefined): Piece | undefined => PIECES.find((p) => p.v === v);

/** Names of earlier choices that are no longer offered as such. */
const EARLIER: Record<string, string> = { youtube_short: "Short video", presenter_video: "Presenter video", static: "Picture", shorts: "Short video", longform: "Long video" };
export const formatText = (v: unknown): string => pieceOf(String(v))?.t ?? EARLIER[String(v)] ?? (typeof v === "string" && v ? v.replace(/_/g, " ") : "Not stated");

/** The page that works out people and cost and starts the piece. `tenant`: only for a platform administrator. */
export function createHref(piece: string, topic: string, tenant: string | null, brand: string | null): string {
  const q = new URLSearchParams({ make: piece });
  if (topic.trim()) q.set("topic", topic.trim().slice(0, 200));
  if (tenant) q.set("tenant", tenant);
  if (tenant && brand) q.set("brand", brand);
  return `/avatar-studio/plan?${q.toString()}`;
}
