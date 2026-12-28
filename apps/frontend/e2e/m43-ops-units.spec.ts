/** Mission 43: pure helpers of the knowledge operations client (no browser, no network). */
import { expect, test } from "@playwright/test";
import { COLLECTORS, sourceFormErrors, type SourceForm } from "../src/lib/category-intel";
import { MAX_IMPORT_BYTES, competitorRows, importFileError, insufficientHistory, opportunityRows, scoreText, toBase64, trendRows } from "../src/lib/m43-ops";

const base: SourceForm = {
  level: "client", node_id: "10000000-0000-4000-8000-000000000003", name: "Licensed set", collector: "licensed_import", url: "", permission_basis: "licensed", terms_url: "",
  terms_reviewed: true, robots_policy: "not_applicable", compliance_notes: "licence L-1",
};

test("the source form covers every collector and mirrors the import authorization rules", () => {
  expect(COLLECTORS.map((c) => c.value)).toEqual(["fixture", "manual", "rss", "website_fetch", "public_api", "youtube_channel", "document_upload", "licensed_import", "social_export", "client_knowledge"]);
  expect(sourceFormErrors(base)).toEqual([]);
  expect(sourceFormErrors({ ...base, compliance_notes: " " }).join(" ")).toContain("COMPLIANCE_REQUIRED");
  expect(sourceFormErrors({ ...base, collector: "social_export" }).join(" ")).toContain("COMPLIANCE_REQUIRED");
  expect(sourceFormErrors({ ...base, collector: "social_export", permission_basis: "client_supplied" })).toEqual([]);
  expect(sourceFormErrors({ ...base, level: "shared", collector: "client_knowledge" }).join(" ")).toContain("never a platform source");
});

test("a file is checked before it is read, and its bytes survive base64", () => {
  expect(importFileError("notes.MD", 10)).toBeNull();
  expect(importFileError("deck.pdf", 10)).toContain("export its text");
  expect(importFileError("run.exe", 10)).toContain("Choose one of");
  expect(importFileError("a.txt", 0)).toContain("empty");
  expect(importFileError("a.txt", MAX_IMPORT_BYTES + 1)).toContain("2 MiB");
  const bytes = Uint8Array.from({ length: 70000 }, (_, i) => i % 256);
  expect(Buffer.from(toBase64(bytes), "base64").equals(Buffer.from(bytes))).toBe(true);
});

test("a missing number stays missing, never zero", () => {
  expect(scoreText(null)).toBe("not reported");
  expect(scoreText(0)).toBe("0.00");
  const i = {
    trends: { status: "INSUFFICIENT_HISTORY", history_days: 3, required_history_days: 60, topics: [{ topic: "rye", label: "Rye", direction: "insufficient_history", current_count: 2, previous_count: null, confidence: null }] },
    opportunities: { opportunities: [{ topic: "rye", score: 0.4 }] },
    competitors: [{ competitor_id: "c1", name: "Other", status: "no_data", item_count: 0, top_topics: [] }],
  };
  expect(trendRows(i)[0]).toMatchObject({ label: "Rye", current: 2, previous: null, confidence: null });
  expect(insufficientHistory(i)).toContain("3 of 60 days");
  expect(opportunityRows(i)[0]).toMatchObject({ label: "rye", score: 0.4, rationale: null });
  expect(competitorRows(i)[0].items).toBeNull();
  expect(trendRows({ trends: {} })).toEqual([]);
});
