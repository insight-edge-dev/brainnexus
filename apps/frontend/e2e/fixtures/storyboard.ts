/** A clearly synthetic storyboard in the shape of the backend's readable answer. No engine and no client made it. */
import type { ContentStoryboard, StoryboardScene } from "../../src/contracts/generated";
import { CID, detail } from "./m41-backend";

export const VIDEO = "7".repeat(64);
const scene = (n: number, start: number, end: number, over: Partial<StoryboardScene>): StoryboardScene => ({
  scene_id: `s${n}`, start_s: start, end_s: end, narration: null, words: null, objective: null, carried_by: null, subject: null, background: null, foreground: null,
  presenter: { visible: false, seconds: 0, framing: null, position: null }, shots: [], transition: "cut", relevance: { ok: true, score: 0.9, reasons: [], note: null }, ...over,
});

export const STORYBOARD: ContentStoryboard = {
  content_id: CID,
  version: 1,
  storyboard: {
    direction: {
      objective: "SYNTHETIC EXAMPLE. A beginner can say how much of an account one trade may put at risk.", audience: "Adults who are new to trading", hook: "How much should one trade be allowed to cost you?",
      visual_concept: "A presenter at a trading desk; one drawing grows as each idea is added.", setting: "A quiet trading room in the evening", narrative: "Question, rule, example, reminder",
      motion: "Calm", presenter: "Opens and closes the video, and comes back beside the drawing", cta: "Save this and practise on a demo account.",
      disclosures: ["Education only. Trading can lose money."], prohibited: ["Warehouses and vans", "Prices that look real", "Promises of profit", "Broker logos"],
    },
    scenes: [
      scene(1, 0, 4.2, { narration: "How much should one trade be allowed to cost you?", carried_by: "presenter", subject: "the presenter at a trading desk", background: "a trading room in the evening, out of focus", presenter: { visible: true, seconds: 4.2, framing: "close", position: "centre" }, shots: [{ kind: "close", start_s: 0, end_s: 4.2, words: "One trade. How much?", motion: "slow push in" }], relevance: { ok: true, score: 0.95, reasons: ["The trading desk belongs to the topic"], note: null } }),
      scene(2, 4.2, 11.8, { narration: "Many teachers use a small, fixed part of the account, for example one percent.", carried_by: "diagram", subject: "an account bar with one small part marked", foreground: "the word “Illustrative”", presenter: { visible: true, seconds: 3, framing: "half body", position: "right" }, shots: [{ kind: "diagram", start_s: 4.2, end_s: 8.8, words: "1 %", motion: "draws itself" }, { kind: "wide", start_s: 8.8, end_s: 11.8, words: null, motion: null }], transition: "dissolve", words: "One small part", relevance: { ok: true, score: 0.92, reasons: ["The drawing shows what is said"], note: null } }),
      scene(3, 11.8, 17, { narration: "Decide the size before you open the trade, not after.", carried_by: "place", subject: "a person carrying boxes in a warehouse", shots: [{ kind: "picture", start_s: 11.8, end_s: 17, words: null, motion: "slow pan" }], relevance: { ok: false, score: 0.12, reasons: ["A warehouse has nothing to do with trading"], note: "The picture is not shown" } }),
      scene(4, 17, 22, { narration: "Save this and practise on a demo account.", carried_by: "presenter", subject: "the presenter at a trading desk", presenter: { visible: true, seconds: 5, framing: "close", position: "centre" }, relevance: { ok: true, score: 0.95, reasons: [], note: null } }),
    ],
  },
};

export const videoDetail = (over: Record<string, unknown> = {}) => {
  const d = detail();
  return detail({
    title: "Position size for beginners (synthetic)",
    assets: [{ ...d.assets[0], sha256: VIDEO, kind: "video", mime_type: "video/webm", role: "video", slide_index: null, width: 1080, height: 1920, duration_ms: 22_000 }],
    quality: { ...d.quality, findings: [{ level: "stops", code: "V-RELEVANT:u3", text: "Scene 3 shows a warehouse. The topic is trading." }, { level: "note", code: null, text: "Test fixture, never publishable." }] },
    ...over,
  });
};
