/**
 * Mission 43 (operator-approved beyond RC4): pure checks of the provider-selection helpers and of the creative lab's
 * "words and figures" rows. No backend is contacted; every value below is made up for the test.
 */
import { expect, test } from "@playwright/test";
import { batchBody, batchErrors, emptyCopy, emptyData, parseRows, type BatchRow, type RowData } from "../src/lib/creative-lab-client";
import { choiceName, conditionText, selectionText, sourceText } from "../src/lib/provider-selection-client";
import { findNav } from "../src/lib/nav";

const row: BatchRow = { topic: "Office visits by quarter", topicKey: "", formatKey: "data_visualization", platform: "whatsapp", aspect: "" };
const data = (o: Partial<RowData> = {}): RowData => ({
  ...emptyData(), title: "Office visits", measure: "Visits per quarter", source: "Client visit log", asOf: "2026-12-20",
  rows: "Q1; 1,200\nQ2; 1,450", ...o,
});

test("figures are read row by row, and an unreadable or missing number is never guessed", () => {
  expect(parseRows("Rent; 18,000\n Food\t-250.5 \n", "compare")).toEqual({
    rows: [{ label: "Rent", value: 18000 }, { label: "Food", value: -250.5 }], problem: null });
  expect(parseRows("A; 1; 2\nB; 3; 4", "snapshot").rows[1]).toEqual({ label: "B", value: 3, previous: 4 });
  for (const bad of ["Rent; about 18", "Rent", "; 5", "Rent; ", "Rent; 1; 2", "Rent; 1e5", "Rent; 5%"])
    expect(parseRows(`${bad}\nB; 2`, "compare").problem, bad).toContain("cannot read");
  expect(parseRows("A; 1\nB; 2", "trend").problem).toContain("3 to 12");
  expect(parseRows("A; 1", "compare").problem).toContain("2 to 8");
});

test("figures need a title, a source and a date; market figures also need a time and cannot be samples", () => {
  const errors = (d: RowData) => batchErrors("s", [{ ...row, data: d }]);
  expect(errors(data())).toEqual([]);
  expect(errors(data({ source: " " }))[0]).toContain("source");
  expect(errors(data({ asOf: "" }))[0]).toContain("date");
  expect(errors(data({ market: true }))[0]).toContain("time");
  expect(errors(data({ market: true, asOfTime: "15:30", basis: "sample" }))[0]).toContain("sample");
});

test("the batch carries the client's own words and figures, and nothing when they were not given", () => {
  const copy = { ...emptyCopy(), scriptRef: " approval-7 ", headline: "A new branch", points: "Open daily\n\nFree parking " };
  const item = batchBody("b", "s", [{ ...row, category: "real_estate", copy, data: data({ asOfTime: "15:30" }) }], true, false).items[0];
  expect(item.category).toBe("real_estate");
  expect(item.copy_override).toMatchObject({ script_ref: "approval-7", points: ["Open daily", "Free parking"], sources: [] });
  expect(item.dataset).toMatchObject({ rows: [{ label: "Q1", value: 1200 }, { label: "Q2", value: 1450 }],
    source: { name: "Client visit log", as_of: "2026-12-20", as_of_time: "15:30 IST" } });
  const plain = batchBody("b", "s", [row], true, false).items[0];
  for (const k of ["category", "copy_override", "dataset"]) expect(k in plain).toBe(false);
});

test("a selection reads as a sentence and names where it came from", () => {
  const none = { language: null, content_type: null, min_seconds: null, max_seconds: null, automation_id: null };
  expect(conditionText(none)).toBe("everything");
  expect(conditionText({ ...none, language: "hi", content_type: "longform", min_seconds: 600 })).toBe("Hindi, long video, from 600 s");
  expect(selectionText({ narration: "elevenlabs", voices: { hi: "v1" } })).toBe("Narration voice: ElevenLabs · voice set for Hindi");
  expect(choiceName("mock")).toContain("Simulated");
  expect(choiceName(null)).toBe("No change");
  expect(sourceText("db:brand:Hindi voice")).toBe("Brand selection “Hindi voice”");
  expect(sourceText("brand:x")).toContain("Configuration file");
  expect(sourceText("default")).toBe("Built-in default");
});

test("the provider selection page is in the navigation", () => {
  expect(findNav("/platform/provider-selection")).toBeTruthy();
});
