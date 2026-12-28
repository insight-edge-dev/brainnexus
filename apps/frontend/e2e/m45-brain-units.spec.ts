import { expect, test } from "@playwright/test";
import type { AgentKnowledge, LearningInsight } from "../src/contracts/generated";
import { seedSourceText } from "../src/lib/category-intel";
import { formatText, planErrors, type PlanForm } from "../src/lib/experiments";
import { draftErrors, insightState, linesOf, needText, readiness } from "../src/lib/intelligence-use";
import { NO_FIGURES, NO_SIGNAL, dayOf, figuresBody, figuresErrors, metricOf, parseFigures, periodOf, signalBody, signalErrors, sourceIdOf } from "../src/lib/research-entry";
import { isInstallationPage, portalNav } from "../src/lib/portal";

/** Mission 45, brain lane units: no browser. */
const agent = (needs: AgentKnowledge["needs"]): AgentKnowledge => ({ role_id: "A12", name: "Agent", department: "D", why: "why", needs, times: 0, with_knowledge: 0 });
const need = (stored: boolean, count: number | null = null) => ({ source: "brand", label: "Memory of the brand", stored, count });

test("an agent is called ready only when everything on its list is stored", () => {
  expect(readiness(agent([])).tone).toBe("idle");
  expect(readiness(agent([need(false), need(false)])).text).toBe("Nothing stored yet");
  expect(readiness(agent([need(true), need(false)])).text).toBe("1 of 2 sources stored");
  expect(readiness(agent([need(true)])).tone).toBe("ok");
  expect(needText(need(false, 0))).toBe("Memory of the brand: nothing yet");
  expect(needText(need(true, 4))).toBe("Memory of the brand: 4");
  expect(needText(need(true))).toBe("Memory of the brand");
});

test("an insight says where it stands, and only an active one is in use", () => {
  const i = (state: LearningInsight["state"], proposal_status: string | null = null) => insightState({ state, proposal_status } as LearningInsight);
  expect(i("open").text).toBe("Could be learned");
  expect(i("set_aside").text).toBe("Set aside");
  for (const s of ["PROPOSED", "EVALUATED", "APPROVED", "REJECTED", "HELD", "SUPERSEDED", "ROLLED_BACK"]) expect(i("proposed", s).text).not.toContain("In use");
  expect(i("proposed", "ACTIVE").text).toBe("In use for the next pieces");
});

test("a draft needs lines and a reason", () => {
  const s = { task_guidance: "", output_format: "", examples: "", tone: "" };
  expect(draftErrors(s, "").length).toBe(2);
  expect(draftErrors({ ...s, tone: "Calm.\n\n Warm. " }, "too stiff")).toEqual([]);
  expect(draftErrors({ ...s, tone: Array(11).fill("x").join("\n") }, "too stiff")[0]).toContain("At most 10");
  expect(linesOf(" a \n\n b")).toEqual(["a", "b"]);
});

test("a comparison needs two different versions and enough pieces", () => {
  const f: PlanForm = { account_id: "a", format: "youtube_short", question: "Which opening keeps people?", variable: "opening", version_a: "A statement", version_b: "A question", metric: "views", window_days: "7", pieces_per_version: "10" };
  expect(planErrors(f, 10)).toEqual([]);
  expect(planErrors({ ...f, version_b: " a STATEMENT " }, 10)).toHaveLength(1);
  expect(planErrors({ ...f, pieces_per_version: "3", window_days: "0" }, 10)).toHaveLength(2);
  expect(formatText("youtube_short")).toBe("Short video");
});

test("a learning version says what it rests on", () => {
  expect(seedSourceText({ source: { kind: "feedback", pieces: 1, people: 1, evidence_synthetic_only: true } })).toBe("rests on what 1 person said about 1 piece (practice)");
  expect(seedSourceText({ source: { kind: "experiment", pieces: 20, window_days: 7 } })).toBe("rests on a comparison of 20 published pieces, 7 days each");
  expect(seedSourceText({})).toBeNull();
});

test("the agents page is in both menus; instructions stay with the platform", () => {
  for (const p of ["super_admin", "client"] as const) expect(portalNav(p).flatMap((g) => g.items.map((i) => i.href))).toContain("/intelligence/agents");
  expect(isInstallationPage("/prompts")).toBe(true);
});

test.describe("figures and observed demand as a person has them", () => {
  const NOW = Date.UTC(2026, 11, 20, 9);

  test("names become ids, and a day has to exist", () => {
    expect(sourceIdOf(" Shop till, Köln ")).toBe("shop-till-koln");
    expect(sourceIdOf("!!")).toBe("");
    expect(metricOf("7 Bookings per week")).toBe("bookings_per_week");
    expect(dayOf("2026-02-30")).toBeNull();
    expect(dayOf("2026-02-28")).toBe(Date.UTC(2026, 1, 28));
  });

  test("lines are read with their period; what is unclear is named with its line, a missing figure stays missing", () => {
    const p = parseFigures("Week,Bookings\n2026-11-02, 1,250\n2026-11-09;12.5\n2026-11-16\t\n2026-10, 1,25,000", "7", NOW);
    expect(p.errors).toEqual([]);
    expect(p.heading).toBe(true);
    expect(p.figures.map((x) => x.value)).toEqual([1250, 12.5, null, 125000]);
    expect(p.figures[0]).toMatchObject({ start: "2026-11-02T00:00:00.000Z", end: "2026-11-09T00:00:00.000Z" });
    expect(p.figures[3]).toMatchObject({ start: "2026-10-01T00:00:00.000Z", end: "2026-11-01T00:00:00.000Z" });
    const bad = parseFigures("2026-11-02, 12,5\n2026-11-31, 4\n2026-12-19, 4\n2026-11-09, 4\n2026-11-09, 5\n09.11.2026, 5\n2026-11-16, -3", "7", NOW).errors;
    expect(bad).toHaveLength(6);
    expect(bad.map((x) => x.split(":")[0])).toEqual(["Line 1", "Line 2", "Line 3", "Line 5", "Line 6", "Line 7"]);
    expect(parseFigures(Array.from({ length: 302 }, () => "2026-11-02, 1").join("\n"), "1", NOW).errors).toHaveLength(1);
  });

  test("the request is the client's own export over exactly the time of its figures, never practice data", () => {
    const f = { ...NO_FIGURES, measure: "Bookings", source: "Shop till", proof: "bookings.csv", lines: "2026-11-09, 5\n2026-11-02, ", ai: "allowed" };
    expect(figuresErrors(NO_FIGURES, NOW)).toHaveLength(5);
    expect(figuresErrors({ ...f, ai: "" }, NOW)).toEqual(["May AI read it: choose an answer."]);
    expect(figuresErrors({ ...f, ai: "refused" }, NOW)).toHaveLength(1);
    expect(figuresErrors(f, NOW)).toEqual([]);
    expect(figuresErrors({ ...f, region: "P" }, NOW)).toHaveLength(1);
    expect(figuresBody("b", { ...f, region: " Pune " }, NOW, "abcd1234").records?.map((x) => x.region)).toEqual(["Pune", "Pune"]);
    const b = figuresBody("b", f, NOW, "abcd1234");
    expect([b.demand_window_start_at, b.demand_window_end_at, b.content_window_start_at]).toEqual(["2026-11-02T00:00:00.000Z", "2026-11-16T00:00:00.000Z", null]);
    expect(b.sources).toEqual([{ source_id: "shop-till", category: "search_demand", connector_id: "manual_import", method: "manual_upload", authorization: "owner_export", authorization_ref: "bookings.csv", ai_use: "allowed" }]);
    expect(b.records!.map((r) => [r.value, r.synthetic, !!r.missing_reason])).toEqual([[5, false, false], [null, false, true]]);
    const own = figuresBody("b", { ...f, about: "content" }, NOW, "abcd1234");
    expect([own.content_window_start_at, own.sources![0].category, own.records![0].kind]).toEqual(["2026-11-02T00:00:00.000Z", "platform_history", "content"]);
  });

  test("an observation needs a day that is neither to come nor run out, and a second place that is another one", () => {
    const f = { ...NO_SIGNAL, subject: "Rye starter", seen: "Asked in three classes", on: "2026-12-10", first: "Class", firstProof: "list.pdf", ai: "allowed" };
    expect(signalErrors(f, NOW)).toEqual([]);
    expect(signalErrors({ ...f, on: "2026-12-24" }, NOW)[0]).toContain("still to come");
    expect(signalErrors({ ...f, span: "7" }, NOW)[0]).toContain("run out");
    expect(signalErrors({ ...f, second: "class ", secondProof: "x-1" }, NOW)[0]).toContain("different one");
    expect(signalErrors({ ...f, secondProof: "till.csv" }, NOW)).toEqual(["Second place: a name in Latin letters."]);
    expect(signalBody("b", f, "m").signals![0].evidence).toHaveLength(1);
    const two = signalBody("b", { ...f, second: "Till", secondProof: "till.csv" }, "m");
    expect(two.sources!.map((s) => s.source_id)).toEqual(["class", "till"]);
    expect(two.signals![0]).toMatchObject({ source_id: "class", observed_at: "2026-12-10T00:00:00.000Z", expires_at: "2027-01-09T00:00:00.000Z", synthetic: false });
  });

  test("1, 7 and 30 days are compared with the time before; a longer figure says nothing about a shorter time", () => {
    const day = (d: number, value: number) => ({ start_at: new Date(Date.UTC(2026, 10, d)).toISOString(), end_at: new Date(Date.UTC(2026, 10, d + 1)).toISOString(), value });
    const pts = Array.from({ length: 14 }, (_, i) => day(i + 1, i < 7 ? 10 : 15));
    expect(periodOf(pts, 7)).toMatchObject({ now: 15, before: 10, change: 50 });
    expect(periodOf(pts, 1)).toMatchObject({ now: 15, before: 15, change: 0 });
    expect(periodOf(pts, 30)).toMatchObject({ before: null, change: null });
    expect(periodOf(pts, null).points).toHaveLength(14);
    const month = [{ start_at: "2026-10-01T00:00:00.000Z", end_at: "2026-11-01T00:00:00.000Z", value: 4 }];
    expect(periodOf(month, 7)).toMatchObject({ points: [], now: null });
    expect(periodOf([{ start_at: "2026-09-01T00:00:00.000Z", end_at: "2026-10-01T00:00:00.000Z", value: 2 }, ...month], 30)).toMatchObject({ now: 4, before: 2, change: 100 });
  });
});
