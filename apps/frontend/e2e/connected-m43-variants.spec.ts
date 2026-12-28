/**
 * Mission 43 (operator-approved beyond RC4; sandbox, pre-T00): the "Result" choice of the article, evidence, analytics,
 * research and calendar forms, against the hermetic fixture backend: what each form sends, what it shows afterwards, and
 * the choice a link from the Central Brain page makes. That the backend runs each variant is proved by its own tests.
 */
import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { installM37, m37Gets, posts } from "./fixtures/m37-backend";
import { MOCK_ARTICLE_RULES } from "../src/mock/operations";
import { MOCK_EVIDENCE_DEFINITIONS } from "../src/mock/data";
import { MOCK_RESEARCH_CONNECTORS } from "../src/mock/research";
import { MOCK_USAGE_CONTROLS } from "../src/mock/usage";
import { attributionBody, eventRow, metricsBody, obsRow } from "../src/lib/analytics-client";

const RUN = "a47f506c-69a3-46cb-ac1c-5bf5a795c41e";
const SOURCE = "696b63af-5fda-432c-a6a8-c8dfbbdce9b0";
const APPROVAL = "0c5b1f0e-6d0f-4a53-9b56-1d5a0f6f0c11";
const BRAND = "fx-brand-a";
const channel = (platform: string, i: number) => ({ brand_id: BRAND, channel_id: `${BRAND}-${platform}-${i}`, label: `${platform} channel ${i}`, live_enabled: false, planning_scope: true, platform, state: "PLANNING_SCOPE_LIVE_OFF", synthetic: true });
const config = (platform: string) => ({ channel_id: `${BRAND}-${platform}-1`, label: `${platform} channel 1`, min_gap_minutes: 60, platform, posts_per_week: 3, slots: ["10:00"], source: "sandbox_default", timezone: "Asia/Kolkata", updated_by: null });
const EMPTY = { items: [], next_cursor: null, synthetic: true };
const gets = () => ({
  ...m37Gets(),
  brands: { items: [{ brand_id: BRAND, name: "Fixture Brand A", tenant_id: "fx-client-a" }], synthetic: true },
  channels: { items: [channel("whatsapp", 1), channel("youtube", 1)], synthetic: true },
  articles: EMPTY, "articles/rules": MOCK_ARTICLE_RULES,
  "evidence/snapshots": EMPTY, "analytics/runs": EMPTY, "analytics/proposals": EMPTY, "research/runs": EMPTY, "research/connectors": MOCK_RESEARCH_CONNECTORS,
  "calendar/entries": { items: [], counts: {}, next_cursor: null }, "calendar/config": { items: [config("whatsapp"), config("youtube")], synthetic: true }, "calendar/schedules": EMPTY,
});
const install = (page: Page) =>
  installM37(page, gets(), (c) => {
    if (c.path === "evidence/definitions") return { body: MOCK_EVIDENCE_DEFINITIONS[c.search.includes("youtube") ? "youtube" : "whatsapp"] };
    if (c.method !== "POST") return undefined;
    if (c.path === "evidence/manual") return { status: 201, body: { execution_id: RUN, status: "AWAITING_APPROVAL", approval_id: APPROVAL, snapshot_id: SOURCE, channel_id: (c.body as { channel_id: string }).channel_id, window: [], entries: [], synthetic: true } };
    return { status: 202, body: { execution_id: RUN, status: "AWAITING_APPROVAL", approval_id: APPROVAL, synthetic: true } };
  });
const shown = async (page: Page, variant: string) => {
  const o = page.getByTestId("variant-outcome");
  await expect(o).toHaveAttribute("data-variant", variant);
  await expect(o.getByRole("link")).toHaveAttribute("href", `/intelligence/brain?execution_id=${RUN}`);
};

test("the choices are exactly the results each request accepts", async ({ page }) => {
  const schemas = JSON.parse(readFileSync("../../packages/contracts/openapi.json", "utf8")).components.schemas;
  const accepted = (name: string): string[] => schemas[name].properties.variant.anyOf.flatMap((x: { enum?: string[]; const?: string }) => x.enum ?? (x.const ? [x.const] : []));
  await install(page);
  const offered = (id: string) => page.getByTestId(id).locator("option").evaluateAll((l) => l.map((o) => (o as HTMLOptionElement).value).filter(Boolean));
  const forms: [string, string, string][] = [
    ["/articles", "ArticleCreate", "w11-variant"],
    ["/analytics", "AnalyticsMetricsCreate", "w16-variant"],
    ["/analytics", "AnalyticsAttributionCreate", "w17-variant"],
    ["/analytics", "AnalyticsOptimizationCreate", "w18-variant"],
    ["/research", "ResearchBackfillCreate", "w02-variant"],
    ["/research", "ResearchSignalsCreate", "w03-variant"],
  ];
  for (const [path, schema, id] of forms) {
    if (!page.url().endsWith(path)) await page.goto(path);
    await expect(page.getByTestId(id)).toHaveValue("");
    expect((await offered(id)).sort(), schema).toEqual(accepted(schema).sort());
  }
  await page.goto("/evidence");
  await expect(page.getByTestId("w04-variant").locator("option")).toHaveText(["Standard", "WhatsApp channel performance"]);
  const w04 = await offered("w04-variant");
  await page.getByTestId("evidence-channel").selectOption(`${BRAND}-youtube-1`);
  await expect(page.getByTestId("w04-variant").locator("option")).toHaveText(["Standard", "YouTube search diagnostics"]);
  expect([...w04, ...(await offered("w04-variant"))].sort()).toEqual(accepted("ManualEvidenceCreate").sort());
});

test("articles: the linked result is preselected and sent, and the recorded run says which one it was", async ({ page }) => {
  const log = await install(page);
  await page.goto("/articles?variant=glossary");
  await expect(page.getByTestId("w11-variant")).toHaveValue("glossary");
  await expect(page.getByTestId("w11-variant")).toBeInViewport();
  await page.getByTestId("w11-title").fill("Sourdough words explained");
  await page.getByTestId("w11-keyword").fill("sourdough glossary");
  await page.getByTestId("w11-purpose").fill("Explain the words a new baker meets");
  await page.getByTestId("w11-audience").fill("New bakers");
  await page.getByTestId("w11-submit").click();
  await shown(page, "glossary");
  await page.getByTestId("w11-variant").selectOption("");
  await shown(page, "glossary"); // it describes the recorded run, not the form
  await page.getByTestId("w11-submit").click();
  await expect(page.getByTestId("w11-result")).toBeVisible();
  await expect(page.getByTestId("variant-outcome")).toHaveCount(0);
  const sent = posts(log.calls, "articles").map((c) => c.body as Record<string, unknown>);
  expect(sent.map((b) => b.variant)).toEqual(["glossary", undefined]);
  expect("variant" in sent[1]).toBe(false);
});

test("evidence: a YouTube result opens on a YouTube channel, is reviewed by name and sent", async ({ page }) => {
  const log = await install(page);
  await page.goto("/evidence?variant=youtube_search_diagnostics");
  await expect(page.getByTestId("evidence-channel")).toHaveValue(`${BRAND}-youtube-1`);
  await expect(page.getByTestId("w04-variant")).toHaveValue("youtube_search_diagnostics");
  await page.getByTestId("evidence-source").fill("Studio reach screen, read by the owner");
  await page.getByTestId("evidence-review").click();
  await expect(page.getByTestId("evidence-review-summary")).toContainText("YouTube search diagnostics");
  await page.getByRole("button", { name: "File manual evidence" }).click();
  await shown(page, "youtube_search_diagnostics");
  const [c] = log.calls.filter((x) => x.method === "POST");
  expect(c.body).toMatchObject({ channel_id: `${BRAND}-youtube-1`, variant: "youtube_search_diagnostics" });
  await page.getByTestId("evidence-channel").selectOption(`${BRAND}-whatsapp-1`);
  await expect(page.getByTestId("w04-variant")).toHaveValue(""); // never carried to a platform that cannot use it
});

test("analytics: each form offers its own results; only the linked form is preselected", async ({ page }) => {
  const log = await install(page);
  await page.goto("/analytics?variant=first_party_interaction_signal");
  await expect(page.getByTestId("w18-variant")).toHaveValue("first_party_interaction_signal");
  await expect(page.getByTestId("w18-variant")).toBeInViewport();
  await expect(page.getByTestId("w16-variant")).toHaveValue("");
  await expect(page.getByTestId("w17-variant")).toHaveValue("");
  await page.getByTestId("w18-sources").fill(SOURCE);
  await page.getByTestId("w18-submit").click();
  await shown(page, "first_party_interaction_signal");
  await page.getByTestId("w17-variant").selectOption("link_tag_validation");
  await page.getByTestId("w17-submit").click();
  await expect(page.getByTestId("w17-result").getByTestId("variant-outcome")).toHaveAttribute("data-variant", "link_tag_validation");
  await page.getByTestId("w16-variant").selectOption("first_party_interaction_facts");
  await page.getByTestId("w16-submit").click();
  await expect(page.getByTestId("w16-result").getByTestId("variant-outcome")).toHaveAttribute("data-variant", "first_party_interaction_facts");
  expect(log.calls.filter((c) => c.method === "POST").map((c) => [c.path, (c.body as Record<string, unknown>).variant])).toEqual([
    ["analytics/optimizations", "first_party_interaction_signal"],
    ["analytics/attribution", "link_tag_validation"],
    ["analytics/metrics", "first_party_interaction_facts"],
  ]);
});

test("research and calendar follow the link too; an unknown name changes nothing", async ({ page }) => {
  const log = await install(page);
  await page.goto("/research?variant=emerging_signals");
  await expect(page.getByTestId("w03-variant")).toHaveValue("emerging_signals");
  await expect(page.getByTestId("w02-variant")).toHaveValue("");
  await page.goto("/calendar?variant=long_video");
  const form = page.getByTestId("calendar-add-entry");
  await expect(form.getByLabel("Channel")).toHaveValue(`${BRAND}-youtube-1`);
  await expect(page.getByTestId("entry-format")).toHaveValue("long_video");
  await form.getByLabel("Topic").fill("How a starter is fed");
  await page.getByTestId("add-entry-button").click();
  await expect.poll(() => posts(log.calls, "calendar/entries").map((c) => (c.body as Record<string, unknown>).format)).toEqual(["long_video"]);
  await page.goto("/calendar");
  await expect(form.getByLabel("Channel")).toHaveValue(`${BRAND}-whatsapp-1`);
  await page.goto("/articles?variant=long_video");
  await expect(page.getByTestId("w11-variant")).toHaveValue("");
});

test("pure helpers: an analytics body names its variant only when one was chosen", () => {
  const T = "2026-12-01T00:00:00.000Z";
  const m = { brandId: "b", trigger: "manual_import", start: T, end: T, observations: [obsRow(0)], note: "" };
  const a = { brandId: "b", trigger: "journey_event", start: T, end: T, compStart: "", compEnd: "", events: [eventRow(0)], note: "" };
  expect("variant" in metricsBody(m) || "variant" in attributionBody({ ...a, variant: "" })).toBe(false);
  expect(metricsBody({ ...m, variant: "first_party_interaction_facts" }).variant).toBe("first_party_interaction_facts");
  expect(attributionBody({ ...a, variant: "funnel_metric_definitions" }).variant).toBe("funnel_metric_definitions");
});

test("attribution: the stored visits and results are used without typing them, and nothing typed is sent beside them", async ({ page }) => {
  const log = await install(page);
  await page.goto("/analytics");
  await page.getByText("Enter visits and enquiries by hand", { exact: true }).click();
  await page.getByTestId("w17-events").locator('input[data-field="link_tag"]').first().fill("BAD TAG");
  await expect(page.getByTestId("w17-submit")).toBeDisabled();
  await page.getByTestId("w17-from-records").check();
  await expect(page.getByTestId("w17-events")).toHaveCount(0);
  await expect(page.getByTestId("w17-form-errors")).toHaveCount(0); // a typed event that is not sent blocks nothing
  await page.getByTestId("w17-submit").click();
  await expect(page.getByTestId("w17-result")).toBeVisible();
  const sent = log.calls.filter((c) => c.method === "POST");
  expect(sent.map((c) => c.path)).toEqual(["analytics/attribution"]);
  expect(sent[0].body).toMatchObject({ brand_id: BRAND, from_records: true, events: [] });
  await page.getByTestId("w17-from-records").uncheck();
  await expect(page.getByTestId("w17-events")).toBeVisible(); // what was typed is still there
  await expect(page.getByTestId("w17-form-errors")).toContainText("link tag has an invalid format");
});

const SIZES = { measured_at: "2026-12-28T01:00:00.000Z", total_bytes: 4_000_000, brands: [
  { brand_id: BRAND, brand_name: "Fixture Brand A", files: 12, bytes: 3_000_000, share_percent: 75 },
  { brand_id: "fx-brand-b", brand_name: "Fixture Brand B", files: 2, bytes: 1_000_000, share_percent: 25 },
] };
const usage = { "usage/controls": MOCK_USAGE_CONTROLS, "usage/rate-cards": EMPTY, "usage/records": EMPTY, "usage/runs": EMPTY };

test("usage: a common cost can be shared by what each brand stores; the figures are shown and no weight is sent", async ({ page }) => {
  const log = await installM37(page, { ...gets(), ...usage, "usage/basis/stored-size": SIZES }, (c) =>
    c.method === "POST" ? { status: 202, body: { execution_id: RUN, status: "AWAITING_APPROVAL", approval_id: APPROVAL, spec_workflow_id: "W29", synthetic: true } } : undefined);
  await page.goto("/usage");
  const form = page.getByTestId("w29-run-form");
  await expect(form.getByTestId("w29-weights")).toBeVisible();
  expect(log.calls.filter((c) => c.path === "usage/basis/stored-size")).toHaveLength(0); // nothing is measured before somebody asks
  await form.getByTestId("w29-stored-size").check();
  await expect(form.getByTestId("w29-stored-row")).toHaveCount(2);
  await expect(form.getByTestId("w29-stored-row").first()).toContainText("Fixture Brand A");
  await expect(form.getByTestId("w29-stored-row").first()).toContainText("75%");
  await expect(form.getByTestId("w29-weights")).toHaveCount(0);
  await form.getByTestId("w29-run-submit").click();
  await expect(form.getByTestId("w29-run-result")).toBeVisible();
  const sent = log.calls.filter((c) => c.method === "POST");
  expect(sent.map((c) => c.path)).toEqual(["usage/runs"]);
  expect(sent[0].body).toMatchObject({ brand_id: BRAND, basis_from: "stored_size", allocation_basis: [] });
});

test("usage: a person of one brand is told why the stored sizes are not shown", async ({ page }) => {
  await installM37(page, { ...gets(), ...usage }, (c) =>
    c.path === "usage/basis/stored-size" ? { status: 403, body: { error_code: "SCOPE_DENIED", message: "sharing by stored size needs a person of the whole client: it shows what every brand stores", correlation_id: "fx", details: {} } } : undefined);
  await page.goto("/usage");
  const form = page.getByTestId("w29-run-form");
  await form.getByTestId("w29-stored-size").check();
  await expect(form).toContainText("needs a person of the whole client");
  await expect(form.getByTestId("w29-stored-row")).toHaveCount(0);
});
