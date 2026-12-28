/** Mission 44: the words of the storyboard (pure functions, no page). The storyboard is synthetic. */
import { expect, test } from "@playwright/test";
import type { PieceStoryboard } from "../src/contracts/generated";
import { clock, presenterText, sceneAt, shotText, summary, timeText, transitionText, treatmentText } from "../src/lib/storyboard";
import { STORYBOARD } from "./fixtures/storyboard";

const B = STORYBOARD.storyboard as PieceStoryboard;

test("times, treatments and transitions are words; what nobody recorded stays unknown", () => {
  expect([clock(0), clock(75.4), clock(null), clock(-1)]).toEqual(["0:00", "1:15", "–", "–"]);
  expect([timeText({ start_s: 4.2, end_s: 11.8 }), timeText({ start_s: null, end_s: 3 })]).toEqual(["0:04 to 0:11", "Time not recorded"]);
  expect([treatmentText("diagram"), treatmentText("hand_drawing"), treatmentText(null)]).toEqual(["Drawn diagram", "Hand drawing", null]);
  expect([transitionText("CUT"), transitionText("dissolve"), transitionText(null)]).toEqual(["Straight cut", "Fades in from the scene before", null]);
  expect([shotText("wide"), shotText("detail"), shotText("new_kind"), shotText(null)]).toEqual(["Presenter", "Picture, closer", "New kind", null]);
});

test("the presenter's seconds: seen, not seen and not recorded are three things", () => {
  expect(presenterText(B.scenes[1].presenter)).toBe("3 seconds on screen, half body, right");
  expect(presenterText({ visible: true, seconds: 1, framing: null, position: null })).toBe("1 second on screen");
  expect(presenterText(B.scenes[2].presenter)).toBe("Not on screen");
  expect(presenterText({ visible: true, seconds: null, framing: null, position: null })).toBe("On screen");
  expect(presenterText(null)).toBe("Not recorded");
});

test("the summary never counts an unchecked scene as fitting, nor an unrecorded presenter as seconds", () => {
  expect(summary(B)).toEqual({ presenter: "Presenter on screen 12 of 22 seconds", fit: "Picture does not fit the topic in 1 of 4 scenes", unfit: 1 });
  const some: PieceStoryboard = { ...B, scenes: [B.scenes[0], { ...B.scenes[1], relevance: null, presenter: null }] };
  expect(summary(some)).toEqual({ presenter: null, fit: "Every checked scene fits the topic; 1 not checked", unfit: 0 });
  expect(summary({ ...B, scenes: [B.scenes[0], B.scenes[3]] }).fit).toBe("All scenes fit the topic");
  expect(summary({ ...B, scenes: [B.scenes[2]] }).presenter).toBe("No presenter on screen");
});

test("the scene on screen follows the player", () => {
  expect([sceneAt(B.scenes, 0), sceneAt(B.scenes, 4.2), sceneAt(B.scenes, 16.9), sceneAt(B.scenes, 99), sceneAt([], 1)]).toEqual([0, 1, 2, 3, -1]);
});
