import { expect, test } from "@playwright/test";
import { accessSummary, dayOf, endOf } from "../src/components/m45/MemberAccess";
import { LANGUAGE_CODE, REGION_CODE, STEPS, brandIdOf, nextStep } from "../src/lib/launch-client";
import { SLUG } from "../src/lib/multiclient-client";

/** Mission 45, T16/T17 units: no browser. */
test("the launch goes on at the first step with an open point", () => {
  expect(nextStep([])).toBe("start");
  expect(nextStep(["functions", "languages"])).toBe("places");
  expect(nextStep(["identity", "goals"])).toBe("identity");
  const checks = STEPS.flatMap((s) => [...s.checks]);
  expect(new Set(checks).size).toBe(checks.length); // every open point belongs to one step only
});

test("the id of a new brand comes from its name and is always a valid one", () => {
  expect(brandIdOf("acme", "Café Größe & Co.")).toBe("acme-cafe-gro-e-co");
  expect(brandIdOf("acme", "  ")).toBe("");
  expect(brandIdOf("acme", "हिन्दी")).toBe("");
  const long = brandIdOf("a-client-with-a-long-name", "x ".repeat(80));
  expect(long).toMatch(SLUG);
  expect(long.endsWith("-")).toBe(false);
});

test("an end date is the end of that day; an untouched one keeps its exact time", () => {
  const exact = "2026-12-30T09:15:00.000Z";
  expect(endOf(dayOf(exact), exact)).toBe(exact);
  expect(endOf("", exact)).toBeNull();
  const end = new Date(endOf("2027-01-31", exact)!);
  expect([end.getFullYear(), end.getMonth(), end.getDate(), end.getHours()]).toEqual([2027, 0, 31, 23]);
});

test("languages and regions by code; the summary of an access", () => {
  for (const ok of ["pt-BR", "zh-Hans", "hi"]) expect(ok).toMatch(LANGUAGE_CODE);
  for (const bad of ["english", "EN", "e"]) expect(bad).not.toMatch(LANGUAGE_CODE);
  for (const ok of ["IN", "IN-MH", "worldwide"]) expect(ok).toMatch(REGION_CODE);
  expect("in").not.toMatch(REGION_CODE);
  expect(accessSummary({ access_mode: "selected", include_new_brands: true, access_expires_at: null })).toBe("chosen brands, and new ones");
  expect(accessSummary({ access_mode: "all", access_expires_at: "2020-01-01T00:00:00Z" })).toBe("access ended");
});
