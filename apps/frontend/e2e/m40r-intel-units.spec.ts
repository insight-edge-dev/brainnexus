/**
 * Mission 40 recovery PA: unit tests of the Intelligence Hub console helpers (Node only, no page) and one Offline Demo
 * Mode page check (chromium project). The helpers mirror backend rules for early feedback; the backend stays the
 * authority, so these tests pin the mirror, not the policy.
 */
import { expect, test } from "@playwright/test";
import {
  briefSections,
  freshnessText,
  freshnessTone,
  num,
  parseSourceRows,
  pct,
  records,
  runSummary,
  sourcePolicyError,
  str,
} from "../src/lib/intelligence";
import { opaqueFor } from "../src/lib/sandbox-client";
import { validateWire } from "../src/contracts/validate";

test.describe("bulk source registration (paste rows)", () => {
  test("parses tab, comma and semicolon rows, skips the header and blank lines, picks the collector", () => {
    const text = [
      "source_type,name,url,permission_basis",
      "youtube_channel,Rival finance channel,https://youtube.example/rival,public_api_terms",
      "",
      "whatsapp_channel\tOur WhatsApp channel\t\town_property",
      "document;Quarterly fund factsheet;;",
      'website,"Money, Simplified blog",https://blog.example/,licensed',
    ].join("\n");
    const p = parseSourceRows(text);
    expect(p.errors).toEqual([]);
    expect(p.rows).toEqual([
      { source_type: "youtube_channel", name: "Rival finance channel", url: "https://youtube.example/rival", permission_basis: "public_api_terms", collector: "fixture" },
      { source_type: "whatsapp_channel", name: "Our WhatsApp channel", url: null, permission_basis: "own_property", collector: "fixture" },
      { source_type: "document", name: "Quarterly fund factsheet", url: null, permission_basis: null, collector: "manual" },
      { source_type: "website", name: "Money, Simplified blog", url: "https://blog.example/", permission_basis: "licensed", collector: "fixture" },
    ]);
  });

  test("every policy and format problem is reported with its line; any error rejects the paste", () => {
    const p = parseSourceRows([
      "rss_feed,Market news,https://news.example/rss,",
      "whatsapp_channel,Rival WhatsApp,,public_api_terms",
      "tiktok_account,Unknown type,,licensed",
      "website,Site,ftp://site.example,licensed",
      "website,Other site,,scraped",
      "youtube_channel,,https://youtube.example/x,public_api_terms",
      "website,Site,https://site.example,licensed",
    ].join("\n"));
    expect(p.errors).toEqual([
      "Line 1: A collected source needs a permission basis (PERMISSION_BASIS_REQUIRED).",
      "Line 2: A WhatsApp channel is collected only from the client's own channel or a client-supplied export (PERMISSION_BASIS_INVALID).",
      'Line 3: unknown source type "tiktok_account".',
      "Line 4: the URL must start with http:// or https://.",
      'Line 5: unknown permission basis "scraped".',
      "Line 6: a name is required.",
      'Line 7: "Site" appears twice in this paste.',
    ]);
  });

  test("an empty paste and more than 50 rows are refused", () => {
    expect(parseSourceRows("source_type,name\n\n").errors).toEqual(["Paste at least one row."]);
    const many = Array.from({ length: 51 }, (_, i) => `website,Site ${i},,licensed`).join("\n");
    const p = parseSourceRows(many);
    expect(p.rows).toHaveLength(51);
    expect(p.errors).toEqual(["At most 50 sources per paste (got 51)."]);
  });

  test("the permission-basis mirror: manual types need none; WhatsApp only own or client-supplied", () => {
    expect(sourcePolicyError("manual_entry", "")).toBeNull();
    expect(sourcePolicyError("document", null)).toBeNull();
    expect(sourcePolicyError("youtube_channel", "")).toContain("PERMISSION_BASIS_REQUIRED");
    expect(sourcePolicyError("youtube_channel", "public_api_terms")).toBeNull();
    expect(sourcePolicyError("whatsapp_channel", "licensed")).toContain("PERMISSION_BASIS_INVALID");
    expect(sourcePolicyError("whatsapp_channel", "client_supplied")).toBeNull();
    expect(sourcePolicyError("whatsapp_channel", "own_property")).toBeNull();
  });
});

test.describe("freshness, runs and analysis payload readers", () => {
  test("freshness labels map to tones; unknown or missing is never shown as fresh", () => {
    expect(freshnessTone("fresh")).toBe("ok");
    expect(freshnessTone("aging")).toBe("warn");
    for (const f of ["stale", "collector_disabled", "revoked"]) expect(freshnessTone(f)).toBe("bad");
    for (const f of ["never_collected", "manual", "something_new", null, undefined]) expect(freshnessTone(f)).toBe("idle");
    expect(freshnessText("never_collected")).toBe("Never collected");
    expect(freshnessText(null)).toBe("Not reported");
    expect(freshnessText("something_new")).toBe("something_new");
  });

  test("a failed run shows its error code, never zero items", () => {
    const base = { new_count: 0, duplicate_count: 0, rejected_count: 0, quarantined_count: 0 };
    expect(runSummary({ ...base, status: "failed", error_code: "COLLECTOR_DISABLED" })).toBe("Failed: COLLECTOR_DISABLED");
    expect(runSummary({ ...base, status: "failed", error_code: null })).toBe("Failed: error not reported");
    expect(runSummary({ ...base, status: "running", error_code: null })).toBe("Running");
    expect(runSummary({ status: "completed", new_count: 3, duplicate_count: 1, rejected_count: 0, quarantined_count: 1, error_code: null })).toBe(
      "3 new · 1 duplicate · 0 rejected · 1 quarantined",
    );
  });

  test("brief sections are narrowed defensively (older shapes skipped, evidence ids kept as strings only)", () => {
    const b = {
      sections: [
        { key: "trends", title: "Trends", status: "ok", content: { topics: [] }, evidence_item_ids: ["i1", 7, "i2"], note: null },
        { heading: "legacy section without key" },
        { key: "data_gaps", title: "Data gaps and freshness", status: "weird", content: null, evidence_item_ids: "i3", note: "No research source is registered: not reported." },
      ],
    };
    expect(briefSections(b)).toEqual([
      { key: "trends", title: "Trends", status: "ok", content: { topics: [] }, evidence_item_ids: ["i1", "i2"], note: null },
      { key: "data_gaps", title: "Data gaps and freshness", status: "no_data", content: null, evidence_item_ids: [], note: "No research source is registered: not reported." },
    ]);
    expect(briefSections({ sections: null })).toEqual([]);
  });

  test("readers keep numbers as numbers and everything else as not reported", () => {
    expect(num(0)).toBe(0);
    expect(num(Number.NaN)).toBeNull();
    expect(num("3")).toBeNull();
    expect(str("")).toBeNull();
    expect(str("x")).toBe("x");
    expect(records([{ a: 1 }, null, [1], "x", { b: 2 }])).toEqual([{ a: 1 }, { b: 2 }]);
    expect(records(undefined)).toEqual([]);
    expect(pct(0.456)).toBe("46%");
    expect(pct(null)).toBe("Not reported");
  });
});

test.describe("Intelligence Hub analysis responses are wire-checked", () => {
  const T = "2026-12-23T10:15:18.235Z";
  const trend = {
    status: "ok", window_days: 7, window_end: T, current_window_start: T, previous_window_start: T, history_days: 20, required_history_days: 14, min_items: 3,
    formula: "confidence = ...",
    topics: [{ topic: "sip", label: "SIP", direction: "rising", current_count: 5, previous_count: 3, growth: 0.67, sources: 2, competitors: 1, confidence: 0.61,
      components: { volume: 0.2, growth: 0.2, source_breadth: 0.1, competitor_breadth: 0.11 }, evidence_item_ids: ["i1"], synthetic: true }],
  };
  const brief = {
    brief_id: "b1", brief_type: "daily", title: "Daily", status: "generated", synthetic: true, created_at: T, generated_at: T,
    sections: [{ key: "new_since_last_brief", title: "New", status: "ok", note: null, evidence_item_ids: ["i1"],
      content: { since: T, count: 1, items: [{ item_id: "i1", title: "x", item_type: "video", source_name: "s", published_at: T, synthetic: true }] } }],
  };

  test("valid payloads pass", () => {
    expect(validateWire(trend, "$", opaqueFor("intelligence/analysis/trends?brand_id=b&window_days=7")).ok).toBe(true);
    expect(validateWire([brief], "$", opaqueFor("intelligence/briefs?brand_id=b")).ok).toBe(true);
  });

  test("a microsecond or non-UTC timestamp, or a camelCase key anywhere, is refused", () => {
    expect(validateWire([{ ...brief, generated_at: "2026-12-23T10:15:18.235161Z" }], "$", opaqueFor("intelligence/briefs")).ok).toBe(false);
    const camel = { ...trend, topics: [{ ...trend.topics[0], currentCount: 5 }] };
    expect(validateWire(camel, "$", opaqueFor("intelligence/analysis/trends")).ok).toBe(false);
    const nested = { ...brief, sections: [{ ...brief.sections[0], content: { ...brief.sections[0].content, items: [{ item_id: "i1", publishedAt: T }] } }] };
    expect(validateWire([nested], "$", opaqueFor("intelligence/briefs")).ok).toBe(false);
    const opp = { window_days: 14, own_coverage_basis: "not_reported", formula: "f", opportunities: [{ topic: "sip", latest_published_at: "2026-12-23 10:15:18" }] };
    expect(validateWire(opp, "$", opaqueFor("intelligence/opportunities")).ok).toBe(false);
  });
});

test("Offline Demo Mode: the Intelligence Hub needs Connected Sandbox Mode and calls no intelligence endpoint", async ({ page }) => {
  const hits: string[] = [];
  await page.route("**/api/sandbox/**", (route) => {
    hits.push(new URL(route.request().url()).pathname);
    return route.abort();
  });
  await page.goto("/intelligence");
  await expect(page.getByTestId("offline-demo-indicator")).toBeVisible();
  await expect(page.getByTestId("connected-only")).toContainText("The Intelligence Hub needs Connected Sandbox Mode");
  await page.waitForLoadState("networkidle");
  expect(hits.filter((h) => h.includes("/intelligence/"))).toEqual([]);
});
