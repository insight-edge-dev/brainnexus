/** Mission 44: the words of the media status (src/lib/media-status.ts) and what the pages do without the backend's answer. */
import { creditsOf, creditsText, microOf } from "../src/lib/credits";
import { expect, test } from "@playwright/test";
import { madeOf } from "../src/components/m41/ContentOverviewPanel";
import { deliverableRows, sampleRows } from "../src/lib/benchmark-client";
import { downloadName, isFixture, lifecycleText, ORIGIN, ORIGIN_OPTIONS, releaseText, statusOf } from "../src/lib/media-status";
import { CLEARED, mediaStatus, REAL } from "./fixtures/m41-backend";

const st = (x: unknown) => x as NonNullable<Parameters<typeof statusOf>[0]["media_status"]>;

test("nothing without a record of its origin reads as real", () => {
  expect(statusOf({}).origin).toBe("UNKNOWN");
  expect(statusOf({ synthetic: false }).origin).toBe("UNKNOWN");
  expect(statusOf({ synthetic: true }).origin).toBe("TEST_FIXTURE");
  expect(statusOf({ synthetic: true, media_status: st(REAL) }).origin).toBe("REAL_AI_GENERATED"); // the backend decides
  expect(statusOf({}).release).toBe("NOT_APPROVED");
  expect(ORIGIN_OPTIONS.map(([k]) => k).filter(Boolean).sort()).toEqual(Object.keys(ORIGIN).sort());
});

test("the three statuses and the rehearsal have their own words", () => {
  expect(ORIGIN.TEST_FIXTURE.label).toBe("TEST FIXTURE");
  expect(ORIGIN.REAL_AI_GENERATED.label).toBe("REAL AI GENERATED");
  expect(releaseText(st(CLEARED))).toMatch(/^APPROVED FOR PUBLICATION by fx-approver, /);
  expect(releaseText(st(mediaStatus({ rehearsed: true })))).toBe("Approved in the rehearsal");
  expect(releaseText(st(mediaStatus({ development_test: true })))).toContain("not approved for publication");
});

test("a fixture leaves the application under a name that says so, once", () => {
  expect(downloadName("a.mp4", { synthetic: true })).toBe("TEST-FIXTURE_a.mp4");
  expect(downloadName("TEST-FIXTURE_a.mp4", { synthetic: true })).toBe("TEST-FIXTURE_a.mp4");
  expect(downloadName("a.mp4", { media_status: st(REAL) })).toBe("a.mp4");
  expect(isFixture({ media_status: st(REAL), synthetic: true })).toBe(false);
});

test("the home page says how many pieces are test fixtures", () => {
  expect(madeOf({ no_media: 1, own_render: 0, real_ai_generated: 0, test_fixture: 4, unknown: 0, uploaded: 0 })).toBe("4 TEST FIXTURE · 1 without media");
});

test("benchmark rows take the status of their own file", () => {
  const A = "a".repeat(64);
  const run = { mode: "live", stage: "smoke", samples: [{ sample_id: "L1", status: "SUCCEEDED", synthetic: false, primary_sha256: A }], deliverables: [{ deliverable_id: "D01", status: "PRODUCED", synthetic: false, primary_sha256: A, assets: [{ sha256: A, synthetic: false }] }], asset_statuses: [{ sha256: A, media_status: st(REAL) }] };
  expect(sampleRows(run)[0].origin.media_status?.origin).toBe("REAL_AI_GENERATED");
  const def = { deliverables: [{ deliverable_id: "D01", stages: ["smoke"] }] } as unknown as Parameters<typeof deliverableRows>[0];
  expect(deliverableRows(def, run)[0].files[0].media_status?.origin).toBe("REAL_AI_GENERATED");
  expect(statusOf(sampleRows({ ...run, asset_statuses: null })[0].origin).origin).toBe("UNKNOWN");
});

test("the lifecycle has the owner's words, and the steps in between keep theirs", () => {
  expect(["awaiting_approval", "approved", "scheduled", "published", "failed", "held"].map((x) => lifecycleText(x))).toEqual(["REVIEW REQUIRED", "APPROVED", "SCHEDULED", "PUBLISHED", "FAILED", "HELD"]);
  expect(lifecycleText("rendering", "Rendering")).toBe("Rendering");
});

test("credits: written and read as amounts, counted in millionths; what is no amount never becomes one", () => {
  expect(["0", "50000", "1234567", "1000000", ""].map(creditsOf)).toEqual(["0", "0.05", "1.234567", "1", ""]);
  expect(["0.05", "1", "1.234567", " 2.5 ", "0", "", "1."].map(microOf)).toEqual(["50000", "1000000", "1234567", "2500000", "0", "", "1000000"]);
  for (const bad of ["12x", "-1", "0.0000001", "1,5", "1e3", "9".repeat(16)]) expect(/^\d+$/.test(microOf(bad)), bad).toBe(false);
  expect(creditsText(1_234_500_000_000)).toBe("1,234,500 credits");
});
