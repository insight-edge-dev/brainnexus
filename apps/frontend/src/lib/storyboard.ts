/** Mission 44: the storyboard of a finished piece in plain words (pure functions; the backend keeps and checks the document). */
import type { PieceStoryboard, StoryboardScene } from "../contracts/generated";
import { humanize } from "./format";

/** 75.4 → "1:15". A time nobody recorded stays unknown. */
export function clock(s: number | null | undefined): string {
  if (s === null || s === undefined || !Number.isFinite(s) || s < 0) return "–";
  const t = Math.floor(s);
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
}

export function timeText(s: Pick<StoryboardScene, "start_s" | "end_s">): string {
  return s.start_s === null ? "Time not recorded" : `${clock(s.start_s)} to ${clock(s.end_s)}`;
}

const secondsText = (n: number) => `${Number.isInteger(n) ? n : n.toFixed(1)} second${n === 1 ? "" : "s"}`;

const TREATMENT: Record<string, string> = { presenter: "Presenter", diagram: "Drawn diagram", place: "Place" };
export const treatmentText = (v: string | null): string | null => (v ? (TREATMENT[v] ?? humanize(v)) : null);

const TRANSITION: Record<string, string> = { cut: "Straight cut", none: "None", fade: "Fades in", crossfade: "Fades in from the scene before", dissolve: "Fades in from the scene before", slideleft: "Slides in", wipeleft: "Wipes in" };
/** The kinds of shot the video engine cuts between. */
const SHOT: Record<string, string> = { wide: "Presenter", close: "Presenter, close", diagram: "Diagram", picture: "Picture", detail: "Picture, closer", clip: "Filmed clip", type: "Words", motion: "Moving graphic" };
export const shotText = (v: string | null): string | null => (v ? (SHOT[v] ?? humanize(v)) : null);
export const transitionText = (v: string | null): string | null => (v ? (TRANSITION[v.toLowerCase()] ?? humanize(v)) : null);

export function presenterText(p: StoryboardScene["presenter"]): string {
  if (!p) return "Not recorded";
  if (p.visible === false || p.seconds === 0) return "Not on screen";
  const how = [p.framing, p.position].filter(Boolean).map((x) => humanize(String(x)).toLowerCase());
  return [p.seconds !== null ? `${secondsText(p.seconds)} on screen` : "On screen", ...how].join(", ");
}

/** The two things a reviewer wants to know first: how long the presenter is seen, and whether every picture fits the topic. */
export function summary(b: PieceStoryboard): { presenter: string | null; fit: string | null; unfit: number } {
  const seen = b.scenes.map((s) => (s.presenter?.visible === false ? 0 : (s.presenter?.seconds ?? null)));
  const end = Math.max(0, ...b.scenes.map((s) => s.end_s ?? 0));
  const checked = b.scenes.filter((s) => s.relevance);
  const unfit = checked.filter((s) => !s.relevance?.ok).length;
  const open = b.scenes.length - checked.length;
  const rest = checked.length && open ? `; ${open} not checked` : "";
  return {
    presenter: seen.some((x) => x === null) || !end ? null : seen.every((x) => x === 0) ? "No presenter on screen" : `Presenter on screen ${Math.round(seen.reduce<number>((a, x) => a + (x ?? 0), 0))} of ${Math.round(end)} seconds`,
    fit: !checked.length ? null : `${unfit ? `Picture does not fit the topic in ${unfit} of ${checked.length} scenes` : `${open ? "Every checked scene fits" : "All scenes fit"} the topic`}${rest}`,
    unfit,
  };
}

/** The scene that is on screen at `t` seconds (-1: none). */
export function sceneAt(scenes: readonly StoryboardScene[], t: number): number {
  let at = -1;
  scenes.forEach((s, i) => {
    if (s.start_s !== null && t >= s.start_s - 0.05) at = i;
  });
  return at;
}

export const BACKGROUNDS = [
  ["auto", "Automatic"],
  ["studio", "Studio"],
  ["category_place", "Trading or working place of the category"],
  ["motion_graphics", "Moving graphics"],
  ["brand_colour", "Clean brand colour"],
] as const;
export type Background = (typeof BACKGROUNDS)[number][0];
