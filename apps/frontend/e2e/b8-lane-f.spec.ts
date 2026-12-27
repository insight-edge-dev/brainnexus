/**
 * Batch 8 lane F offline checks: the /demo page and the read-only /api/demo route over a local demonstration-run
 * directory (BN_DEMO_RUNS_DIR, set by playwright.config.ts to a git-ignored per-port directory). Fixtures are
 * synthetic and written here; no test talks to the backend (every /api/sandbox and /api/auth request is aborted).
 */
import { expect, test, type Page } from "@playwright/test";
import { createHash } from "node:crypto";
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { demoMediaKind, demoMediaUrl, parseManifest } from "../src/lib/demo-runs";

const PORT = Number(process.env.BN_E2E_PORT ?? 3100);
const DIR = `${process.cwd()}/.e2e-demo-runs/${PORT}`;
const RUN = "20261220T000000Z-abc123";
// 1x1 PNG (synthetic fixture)
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");
const SVG = Buffer.from('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>');
const sha = (b: Buffer) => createHash("sha256").update(b).digest("hex");
const STAGES = ["login", "brand and property selection", "research and knowledge retrieval", "Central Brain planning", "content generation", "financial claim extraction", "compliance checks", "creative generation (specs)", "media rendering", "independent approval", "scheduling preparation", "synthetic publication receipt", "recorded performance", "optimization proposal"];

function manifest(over: Record<string, unknown> = {}) {
  return {
    schema: "bn.demo_run.v1",
    run_id: RUN,
    brand_id: "brand-demo-synthetic",
    brand_name: "Demo Brand (SYNTHETIC)",
    approval_status: "NOT_APPROVED_SYNTHETIC_DEMO",
    stages: STAGES,
    scenarios: [
      {
        scenario: "carousel",
        title: "Carousel creative (W10 carousel)",
        workflow_id: "W10",
        channel_id: "brand-demo-synthetic-whatsapp-3",
        outcome: "COMPLETED_WITH_HOLDS",
        stages: STAGES.map((name, i) => ({ index: i + 1, name, status: i === 13 ? "HELD" : "PASS", reason: i === 13 ? "POLICY_HOLD: synthetic-only evidence" : "ok" })),
        negatives: [{ name: "spending_refused", passed: true }],
        media: [
          { path: "carousel/artifacts/media/w10_slide_1.png", mime_type: "image/png", bytes: PNG.length, sha256: sha(PNG), synthetic: true, publish: "BLOCKED" },
          { path: "carousel/artifacts/media/storyboard_preview.svg", mime_type: "image/svg+xml", bytes: SVG.length, sha256: sha(SVG), synthetic: true, publish: "BLOCKED" },
        ],
        report: "carousel/report.md",
      },
    ],
    synthetic: true,
    real_publication: false,
    real_spend: false,
    real_provider_calls: false,
    ...over,
  };
}

function writeRun() {
  const media = path.join(DIR, RUN, "carousel", "artifacts", "media");
  mkdirSync(media, { recursive: true });
  writeFileSync(path.join(media, "w10_slide_1.png"), PNG);
  writeFileSync(path.join(media, "storyboard_preview.svg"), SVG);
  writeFileSync(path.join(media, "unlisted.png"), PNG);
  writeFileSync(path.join(DIR, RUN, "demo_manifest.json"), JSON.stringify(manifest()));
  // a run whose manifest claims a real publication is never listed
  mkdirSync(path.join(DIR, "bad-run"), { recursive: true });
  writeFileSync(path.join(DIR, "bad-run", "demo_manifest.json"), JSON.stringify(manifest({ run_id: "bad-run", real_publication: true })));
}

async function noBackend(page: Page): Promise<string[]> {
  const calls: string[] = [];
  for (const glob of ["**/api/sandbox/**", "**/api/auth/**"]) {
    await page.route(glob, (route) => {
      calls.push(route.request().url());
      return route.abort();
    });
  }
  return calls;
}

test.describe.configure({ mode: "serial" });

test("demo manifest reader refuses non-synthetic, traversal and cross-scenario paths", () => {
  expect(parseManifest(manifest())?.scenarios[0].media).toHaveLength(2);
  expect(parseManifest(manifest({ real_publication: true }))).toBeNull();
  expect(parseManifest(manifest({ synthetic: false }))).toBeNull();
  expect(parseManifest(manifest({ real_spend: true }))).toBeNull();
  const bad = (p: string) => {
    const m = manifest();
    (m.scenarios[0].media[0] as { path: string }).path = p;
    return parseManifest(m);
  };
  expect(bad("carousel/artifacts/media/../../../secret.png")).toBeNull();
  expect(bad("whatsapp/artifacts/media/x.png")).toBeNull();
  expect(bad("carousel/report.json")).toBeNull();
  expect(demoMediaKind("image/svg+xml")).toBe("none");
  expect(demoMediaKind("video/mp4")).toBe("video");
  expect(demoMediaUrl(RUN, "carousel/artifacts/media/a.png", true)).toBe(`/api/demo/runs/${RUN}/media/carousel/artifacts/media/a.png?download=1`);
});

test("/demo shows an honest empty state with the demo commands when no run exists", async ({ page }) => {
  rmSync(DIR, { recursive: true, force: true });
  mkdirSync(DIR, { recursive: true });
  const calls = await noBackend(page);
  await page.goto("/demo");
  await expect(page.getByTestId("demo-runs-empty")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("demo-commands")).toContainText("./dev.sh demo init");
  await expect(page.getByTestId("demo-commands")).toContainText("./dev.sh demo run all");
  expect(calls).toEqual([]);
});

test("/demo keeps to the window with a run of many long names", async ({ page }) => {
  rmSync(DIR, { recursive: true, force: true });
  mkdirSync(path.join(DIR, RUN), { recursive: true });
  const one = manifest().scenarios[0];
  const many = ["whatsapp", "carousel", "youtube_short", "youtube_long", "article", "newsletter", "campaign"].map((scenario) => ({ ...one, scenario, media: [], report: null }));
  writeFileSync(path.join(DIR, RUN, "demo_manifest.json"), JSON.stringify(manifest({ scenarios: many })));
  await noBackend(page);
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/demo");
    await expect(page.getByTestId("demo-run-select")).toBeVisible({ timeout: 15_000 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `${width}`).toBeLessThanOrEqual(0);
  }
});

test("/demo lists a run, shows 14 stages with holds as holds, previews and downloads synthetic media", async ({ page }) => {
  writeRun();
  const calls = await noBackend(page);
  await page.goto("/demo");
  await expect(page.getByTestId("demo-run")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("demo-run-select").locator("option")).toHaveCount(1); // the non-synthetic manifest is refused
  const sc = page.locator("[data-testid=demo-scenario][data-scenario=carousel]");
  await expect(sc.getByTestId("demo-stage")).toHaveCount(14);
  await expect(sc.locator("[data-testid=demo-stage][data-status=HELD]")).toHaveCount(1);
  await expect(sc).toContainText("reported as holds");
  const img = sc.locator("[data-testid=demo-media][data-kind=image]");
  await expect(img.getByTestId("demo-media-image")).toBeVisible();
  // FM-6: "visible" can precede decode on a loaded host; wait for the bytes instead of racing them (same assertion).
  await expect.poll(() => img.getByTestId("demo-media-image").evaluate((e) => (e as HTMLImageElement).naturalWidth), { timeout: 10_000 }).toBe(1);
  await expect(img).toHaveAttribute("data-publish", "BLOCKED");
  await expect(img.getByTestId("demo-media-download")).toHaveAttribute("href", /\?download=1$/);
  const svg = sc.locator("[data-testid=demo-media][data-mime='image/svg+xml']");
  await expect(svg.getByTestId("demo-media-none")).toBeVisible();
  await expect(svg.locator("img, object, iframe, embed")).toHaveCount(0);
  expect(calls).toEqual([]);
});

test("/api/demo serves only manifest-listed, hash-verified files with safe headers", async ({ request }) => {
  writeRun();
  const base = `/api/demo/runs/${RUN}/media/carousel/artifacts/media`;
  const ok = await request.get(`${base}/w10_slide_1.png`);
  expect(ok.status()).toBe(200);
  expect(ok.headers()["content-type"]).toBe("image/png");
  expect(ok.headers()["x-content-type-options"]).toBe("nosniff");
  expect(ok.headers()["content-disposition"]).toMatch(/^inline;/);
  expect(ok.headers()["x-synthetic"]).toBe("true");
  expect(Buffer.from(await ok.body()).equals(PNG)).toBe(true);
  const dl = await request.get(`${base}/w10_slide_1.png?download=1`);
  expect(dl.headers()["content-disposition"]).toMatch(/^attachment;/);
  const svg = await request.get(`${base}/storyboard_preview.svg`);
  expect(svg.status()).toBe(200);
  expect(svg.headers()["content-disposition"]).toMatch(/^attachment;/); // SVG is never served inline
  expect(svg.headers()["content-security-policy"]).toContain("sandbox");
  expect((await request.get(`${base}/unlisted.png`)).status()).toBe(404);
  expect([400, 404]).toContain((await request.get(`/api/demo/runs/${RUN}/media/carousel/..%2F..%2Fdemo_manifest.json`)).status());
  expect((await request.get(`/api/demo/runs/bad-run`)).status()).toBe(404);
  expect((await request.get(`/api/demo/other`)).status()).toBe(400);
  // tampered bytes no longer match the manifest sha256 -> not served
  writeFileSync(path.join(DIR, RUN, "carousel", "artifacts", "media", "w10_slide_1.png"), Buffer.concat([PNG, Buffer.from("x")]));
  expect((await request.get(`${base}/w10_slide_1.png`)).status()).toBe(404);
  const list = await (await request.get("/api/demo/runs")).json();
  expect(list.items.map((r: { run_id: string }) => r.run_id)).toEqual([RUN]);
});

test("FM-6: /api/demo media answers byte ranges (206/416, Accept-Ranges) so players can seek; traversal still refused", async ({ request }) => {
  writeRun();
  const url = `/api/demo/runs/${RUN}/media/carousel/artifacts/media/w10_slide_1.png`;
  const full = await request.get(url);
  expect(full.status()).toBe(200);
  expect(full.headers()["accept-ranges"]).toBe("bytes");
  const part = await request.get(url, { headers: { Range: "bytes=0-9" } });
  expect(part.status()).toBe(206);
  expect(part.headers()["content-range"]).toBe(`bytes 0-9/${PNG.length}`);
  // Next.js may stream the body (chunked) and drop Content-Length; Content-Range carries the exact span.
  expect(part.headers()["x-synthetic"]).toBe("true");
  expect(part.headers()["content-encoding"]).toBeUndefined();
  expect(Buffer.from(await part.body()).equals(PNG.subarray(0, 10))).toBe(true);
  const tail = await request.get(url, { headers: { Range: "bytes=-5" } });
  expect(tail.status()).toBe(206);
  expect(Buffer.from(await tail.body()).equals(PNG.subarray(PNG.length - 5))).toBe(true);
  const open = await request.get(url, { headers: { Range: `bytes=${PNG.length - 3}-` } });
  expect(open.headers()["content-range"]).toBe(`bytes ${PNG.length - 3}-${PNG.length - 1}/${PNG.length}`);
  const bad = await request.get(url, { headers: { Range: `bytes=${PNG.length}-` } });
  expect(bad.status()).toBe(416);
  expect(bad.headers()["content-range"]).toBe(`bytes */${PNG.length}`);
  // multi-range and malformed headers fall back to the full representation
  expect((await request.get(url, { headers: { Range: "bytes=0-1,4-5" } })).status()).toBe(200);
  expect((await request.get(url, { headers: { Range: "items=0-1" } })).status()).toBe(200);
  // a range never bypasses the manifest/traversal checks
  expect((await request.get(`/api/demo/runs/${RUN}/media/carousel/artifacts/media/unlisted.png`, { headers: { Range: "bytes=0-1" } })).status()).toBe(404);
  expect([400, 404]).toContain((await request.get(`/api/demo/runs/${RUN}/media/carousel/..%2F..%2Fdemo_manifest.json`, { headers: { Range: "bytes=0-1" } })).status());
});
