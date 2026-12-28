/**
 * Mission 46 (QA501-Q03-04): all places of a client at a glance, also where a platform is off. Fixture backend; the rules themselves are
 * proved by test_m46_places.
 */
import { expect, test } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { CTX_EDITOR, err, installM37 } from "./fixtures/m37-backend";
import { m41Gets } from "./fixtures/m41-backend";
import { m38Gets } from "./fixtures/m38-backend";

const C = "clients/fx-client-a";
const SHOTS = process.env.BN_E2E_SHOTS;
const PLATFORMS = ["whatsapp", "youtube", "google_seo", "x", "instagram", "telegram"];
const LABEL: Record<string, string> = { whatsapp: "WhatsApp Channels", youtube: "YouTube", google_seo: "Google SEO", x: "X", instagram: "Instagram", telegram: "Telegram" };
const PROPS = Array.from({ length: 7 }, (_, i) => ({ property_id: `fx-p${i + 1}`, brand_id: "fx-brand-a", brand_name: "Fixture Brand A", name: `Example page ${i + 1}`, kind: "branded", status: "draft" }));
const f = (key: string, label: string, sent = false, goes_out_as: string[] = [], possible = sent || goes_out_as.length > 0) => ({ key, label, possible, sent, goes_out_as });
const isOn = (p: string) => p === "whatsapp" || p === "youtube";
const FORMATS: Record<string, unknown[]> = { whatsapp: [f("channel_update", "Channel update", true), f("poll", "Poll", false, ["channel_update"])], youtube: [f("short_video", "Short", true), f("community", "Community post")] };
const way = (format: string, mode: string) => ({ account_id: "fx-acc", account_name: "Fixture channel", format, mode, evidence_state: "verified" });
const cell = (property_id: string, platform: string) => {
  const mine = property_id === "fx-p1" && platform === "whatsapp" ? [way("channel_update", "manual"), way("poll", "off")] : [];
  return { property_id, platform, accounts: mine.length ? 1 : 0, state: !isOn(platform) ? "PLATFORM_OFF" : mine.length ? "MANUAL" : "NO_ACCOUNT", ways: mine };
};
const MAP = {
  tenant_id: "fx-client-a", properties: PROPS,
  platforms: PLATFORMS.map((p) => ({ platform: p, label: LABEL[p], kind: p === "google_seo" ? "search" : "posting", on: isOn(p), planned: p === "whatsapp" ? 7 : p === "youtube" ? 3 : 0, why_off: isOn(p) ? null : "Not part of the agreed scope. It stays listed and nothing can go out there.", formats: FORMATS[p] ?? [f("live", "Live stream")] })),
  cells: PROPS.flatMap((x) => PLATFORMS.map((p) => cell(x.property_id, p))),
};
const LAUNCH = { tenant_id: "fx-client-a", client_name: "Fixture Client A", client_status: "active", max_brands: 5, may_edit: true, brands: [{ brand_id: "fx-brand-a", name: "Fixture Brand A", status: "active" }], properties: [] };

test("all 42 places are listed, and a place that is off says so", async ({ page }) => {
  const log = await installM37(page, { ...m38Gets(CTX_EDITOR), [`${C}/launch`]: LAUNCH, [`${C}/places`]: MAP });
  await page.goto("/workspace?tab=properties");
  const box = page.getByTestId("places");
  await expect(box).toBeVisible();
  expect(log.calls.filter((c) => c.path === `${C}/places`)).toHaveLength(0); // read when somebody opens it
  await box.locator("> summary").click();
  await expect(box).toContainText("7 properties on 6 platforms: 42 places.");
  await expect(box.getByTestId("places-row")).toHaveCount(7);
  await expect(box.getByTestId("place")).toHaveCount(42);
  await expect(box.locator('[data-testid=place][data-state="PLATFORM_OFF"]')).toHaveCount(28);
  const one = box.locator('[data-property="fx-p1"] [data-platform="whatsapp"]');
  await expect(one).toContainText("A person starts it");
  await expect(one).toContainText("Fixture channel: Poll, off");
  await expect(box.locator("thead")).toContainText("is found, not posted");
  await box.getByTestId("places-formats").locator("summary").click();
  await expect(box.locator('[data-testid=places-format-list][data-platform="whatsapp"]')).toHaveText("Channel update, Poll (goes out as channel update).");
  await expect(box.locator('[data-testid=places-format-list][data-platform="youtube"]')).toHaveText("Short, Community post (nothing here sends it yet).");
  await expect(box.getByTestId("places-formats")).toContainText("Telegram (off: Not part of the agreed scope.");
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `places at ${width}`).toBeLessThanOrEqual(1);
    expect(await box.getByTestId("places-table").evaluate((e) => { const wrap = e.closest(".table-wrap")!; return wrap.scrollWidth - wrap.clientWidth; }), `the map at ${width}`).toBeLessThanOrEqual(1);
    for (const place of await box.locator('[data-property="fx-p1"] [data-testid=place]').all()) {
      const at = (await place.locator(".badge").first().boundingBox())!;
      expect(at.x >= 0 && at.x + at.width <= width, `a place at ${width}`).toBe(true);
    }
    if (SHOTS) await box.screenshot({ path: `${SHOTS}/places-${width}.png` });
  }
  await usable(page, "all places at a glance");
});

for (const kind of ["editor", "viewer"] as const)
  test(`a client's own page leads to its places (${kind})`, async ({ page }) => {
    await installM37(page, { ...m41Gets(kind), [`${C}/launch`]: { ...LAUNCH, may_edit: false }, [`${C}/places`]: MAP });
    await page.goto("/workspace");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Brand & account");
    await page.getByTestId("ws-tab-properties").click();
    await page.getByTestId("places").locator("> summary").click();
    await expect(page.getByTestId("place")).toHaveCount(42);
    await expect(page.getByTestId("add-property")).toHaveCount(0); // seeing them gives no right to change them
    await expect(page.getByTestId("add-brand")).toHaveCount(0);
  });

test("a client without a property and a failed read are said plainly", async ({ page }) => {
  let fail = true;
  await installM37(page, { ...m38Gets(CTX_EDITOR), [`${C}/launch`]: LAUNCH }, (c) => (c.path !== `${C}/places` ? undefined : fail ? err(503, "UNAVAILABLE", "not available") : { body: { ...MAP, properties: [], cells: [] } }));
  await page.goto("/workspace?tab=properties");
  await page.getByTestId("places").locator("> summary").click();
  await expect(page.getByTestId("places-error")).toBeVisible();
  fail = false;
  await page.reload();
  await page.getByTestId("places").locator("> summary").click();
  await expect(page.getByTestId("places-none")).toBeVisible();
});
