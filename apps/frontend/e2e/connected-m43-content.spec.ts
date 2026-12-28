/**
 * Mission 43: previews and players, the one lifecycle, the operations center and the client dashboard, against the
 * hermetic fixture backend (project "connected-fixtures"). Fixtures are synthetic; none of this is backend evidence.
 */
import { expect, test } from "@playwright/test";
import { contentPackageUrl } from "../src/lib/content-client";
import { splitReason } from "../src/lib/stored-reason";
import { T, automation, err, installM37, posts, type Call } from "./fixtures/m37-backend";
import { AUDIO, CID, CID2, RUN, SLIDE1, SLIDE2, detail, lifecycle, list, m41Gets, serveMedia, statusCounts, summary } from "./fixtures/m41-backend";

const q = (c: Call) => new URLSearchParams(c.search);
const TEXT = "4".repeat(64);
const captions = { duration_ms: null, height: null, kind: "subtitle", mime_type: "text/vtt", previewable: true, role: "captions", sha256: TEXT, slide_index: null, stage_key: "video_composition", synthetic: true, version: 1, width: null };

test.describe("content page", () => {
  test("slides: contact sheet, lightbox with keys, full page download; every address is same-origin", async ({ page }) => {
    const log = await installM37(page, m41Gets("editor"));
    const media = await serveMedia(page);
    await page.goto(`/content/${CID}`);
    await expect(page.getByTestId("contact-sheet-item")).toHaveCount(2);
    await page.getByTestId("contact-sheet-item").nth(1).click();
    await expect(page.getByTestId("content-slide-position")).toContainText("Slide 2 of 2");
    await page.getByTestId("viewer-open").click();
    const box = page.getByTestId("lightbox");
    await expect(box).toHaveAttribute("data-item", SLIDE2);
    await page.keyboard.press("ArrowLeft");
    await expect(box).toHaveAttribute("data-item", SLIDE1);
    await box.getByTestId("lightbox-next").click();
    await box.getByTestId("lightbox-next").click();
    await expect(box).toHaveAttribute("data-item", AUDIO); // the players are in the same viewer
    await expect(box.getByTestId("content-preview-audio")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(box).toHaveCount(0);
    await expect(page.getByTestId("content-package-download")).toHaveAttribute("href", `/api/sandbox/content/items/${CID}/package/download?version=1`);
    expect(media.length).toBeGreaterThan(0);
    expect(log.external).toEqual([]);
  });

  test("full screen is one press away, in the viewer that also closes with Escape", async ({ page }) => {
    await installM37(page, m41Gets("editor"));
    await serveMedia(page);
    await page.goto(`/content/${CID}`);
    await page.getByTestId("content-full-screen").click();
    await expect(page.getByTestId("lightbox")).toBeVisible();
    await expect.poll(() => page.evaluate(() => document.fullscreenElement?.getAttribute("data-testid"))).toBe("lightbox-frame");
    await page.getByTestId("lightbox-full").click();
    await expect.poll(() => page.evaluate(() => document.fullscreenElement === null)).toBe(true);
    await page.getByTestId("lightbox-close").click();
    await expect(page.getByTestId("lightbox")).toHaveCount(0);
  });

  test("publication history: every delivery with its state; a simulated one is never a publication", async ({ page }) => {
    const job = (job_id: string, state: string, over: Record<string, unknown>) => ({ job_id, platform: "youtube", state, synthetic: true, attempts: 1, last_code: null, planned_for: null, updated_at: T, ...over });
    const test = { key: "TEST_ONLY", label: "Test run, not published", text: "This job goes to a stand-in. Nothing reaches a platform." };
    const unknown = { key: "UNKNOWN", label: "Result not known", text: "It is not known whether this arrived. A person has to look at the channel." };
    const publication = { ...detail().publication, synthetic_deliveries: 1, jobs: [job("j1", "PUBLISHED", { progress: test }), job("j2", "RECONCILE_REQUIRED", { progress: unknown, synthetic: false, attempts: 2, last_code: "TIMEOUT", updated_at: null })] };
    await installM37(page, { ...m41Gets("editor"), [`content/items/${CID}`]: detail({ publication }) });
    await page.goto(`/content/${CID}`);
    const rows = page.getByTestId("content-publication-job");
    await expect(rows).toHaveCount(2);
    await expect(rows.nth(0)).toContainText("Test run, not published");
    await expect(rows.nth(0)).not.toContainText(/published on|delivered/i);
    await expect(rows.nth(1)).toContainText(/Result not known.*time not reported · 2 attempts/);
    await expect(page.getByTestId("content-publication")).toContainText("Not published.");
  });

  test("a file that cannot be loaded says so and can be tried again; captions open as text", async ({ page }) => {
    await installM37(page, { ...m41Gets("editor"), [`content/items/${CID}`]: detail({ assets: [...detail().assets, captions] }), [`content/items/${CID}/media/${TEXT}/text`]: { mime_type: "text/vtt", sha256: TEXT, synthetic: true, text: "WEBVTT fixture line", truncated: false } });
    await page.goto(`/content/${CID}`); // no media route: every file answers 404
    await expect(page.getByTestId("viewer-broken")).toContainText("could not be loaded");
    await page.locator(`[data-testid=content-asset][data-sha="${TEXT}"]`).getByTestId("content-asset-view").click();
    await expect(page.getByTestId("viewer-text")).toContainText("WEBVTT fixture line");
  });

  test("the lifecycle opens real outputs; unknown facts are not reported", async ({ page }) => {
    await installM37(page, m41Gets("editor"));
    await serveMedia(page);
    await page.goto(`/content/${CID}`);
    const life = page.getByTestId("lifecycle");
    await expect(life).toHaveAttribute("data-current", "awaiting_approval");
    await expect(life.getByTestId("lifecycle-phase")).toHaveCount(13);
    await expect(life).not.toContainText("%");
    await life.locator('[data-phase="generating"] button').click();
    await life.getByTestId("lifecycle-output").click();
    await expect(page.getByTestId("content-script-text")).toBeVisible();
    await life.locator('[data-phase="rendering"] button').first().click();
    await life.getByTestId("lifecycle-output").click();
    await expect(page.getByTestId("content-slide-position")).toContainText("Slide 2 of 2");
    await life.locator('[data-phase="published"] button').click();
    await expect(life.getByTestId("lifecycle-detail")).toContainText("not started");
    await expect(life.getByTestId("lifecycle-output")).toHaveCount(0);
    await expect(page.getByTestId("content-category")).toHaveText("not reported");
    await expect(page.getByTestId("content-generation")).toContainText("Simulated");
    await expect(page.getByTestId("content-agents")).toContainText("Script writer · Writes a script · needs review"); // names, not numbers
    await expect(page.getByTestId("content-agents")).not.toContainText(/[RC]-\d/);
    await expect(page.getByTestId("content-providers")).toContainText("Research: computed by rules");
    await expect(page.getByTestId("content-providers")).not.toContainText(/W\d{2}|mock/i);
    await expect(page.getByTestId("content-providers")).toContainText("Script generation: simulated"); // practice stays said in words
    await expect(page.getByTestId("content-rights")).toContainText("not reported: 1");
    await expect(page.getByTestId("content-link-execution")).toHaveAttribute("href", `/executions/production/${RUN}`);
  });

  test("a stopped item shows where and why; a viewer gets no agents, providers or references", async ({ page }) => {
    const gets = m41Gets("viewer");
    const d = detail();
    await installM37(page, {
      ...gets,
      [`content/items/${CID}`]: detail({ about: { ...d.about, internal: null }, links: { automation: null, execution: null, production_run: null } }),
      [`content/lifecycle/${CID}`]: lifecycle("generating", { stopped: "held", stopped_label: "Held" }),
    });
    await serveMedia(page);
    await page.goto(`/content/${CID}`);
    await expect(page.getByTestId("lifecycle-stopped")).toHaveText("Held");
    await expect(page.getByTestId("content-about")).toBeVisible();
    for (const id of ["content-research", "content-agents", "content-providers", "content-link-execution"]) await expect(page.getByTestId(id)).toHaveCount(0);
  });
});

test("what a program answered is a sentence for people; the stored text is folded, and only the platform team has it", async ({ page }) => {
  const raw = "HTTP 409 (expected (202,)) ILLEGAL_TRANSITION: entry fx-1 is PROPOSED, not APPROVED";
  const life = lifecycle("generating", { stopped: "held", stopped_label: "Held" });
  life.phases = life.phases.map((p) => (p.key === "generating" ? { ...p, note: raw } : p));
  for (const kind of ["admin", "editor"] as const) {
    await page.unrouteAll({ behavior: "ignoreErrors" });
    await installM37(page, { ...m41Gets(kind), [`content/lifecycle/${CID}`]: life });
    await serveMedia(page);
    await page.goto(kind === "admin" ? `/content/${CID}?tenant=fx-client-a` : `/content/${CID}`);
    await expect(page.getByTestId("lifecycle-note")).toHaveText("The plan of this piece was not approved when the work on it began.");
    const folded = page.getByTestId("lifecycle-detail").getByTestId("stored-reason-technical");
    if (kind === "editor") {
      await expect(folded).toHaveCount(0);
      await expect(page.locator("main")).not.toContainText("ILLEGAL_TRANSITION");
      continue;
    }
    await expect(folded.locator("code")).toBeHidden();
    await folded.getByText("For technicians").click();
    await expect(folded.locator("code")).toHaveText(raw);
  }
});

test("a stored reason: a plain sentence stays, a code goes, an answer of the server becomes a sentence", () => {
  expect(splitReason("HOLD for a person: no source")).toEqual({ said: "HOLD for a person: no source", technical: null });
  expect(splitReason("TOPIC_NEARLY_PLANNED: a piece on this stands already")).toEqual({ said: "A piece on this stands already", technical: "TOPIC_NEARLY_PLANNED: a piece on this stands already" });
  for (const raw of ["HTTP 500 upstream", "HTTP 422 (expected (200, 202)) SOME_CODE: field x", "SOME_CODE"]) expect(splitReason(raw)).toEqual({ said: "A step was refused, so the work stopped here.", technical: raw });
});

test.describe("lists", () => {
  test("grid view and the quick view with the item's own actions", async ({ page }) => {
    const log = await installM37(page, m41Gets("approver"), (c) =>
      c.path === `content/items/${CID}/approve` ? { body: { action: "approve", approval_decision: "GO", content_id: CID, item: detail(), new_version: null, outcome: "decided", production_run_id: null } } : undefined,
    );
    await serveMedia(page);
    await page.goto("/content");
    await expect(page.getByTestId("content-table")).toBeVisible();
    await page.getByTestId("view-grid").click();
    await expect(page.getByTestId("content-table")).toHaveCount(0);
    await expect(page.getByTestId("content-grid").getByTestId("content-row")).toHaveCount(1);
    await page.getByTestId("content-quick").click();
    const view = page.getByTestId("quick-view");
    await expect(view.getByTestId("lifecycle")).toBeVisible();
    await expect(view.getByTestId("contact-sheet-item")).toHaveCount(2);
    await view.getByTestId("content-action-approve-button").click();
    await page.getByTestId("content-approve-dialog").getByTestId("confirm-submit").click();
    await expect(view.getByTestId("content-action-done")).toContainText("Approved");
    expect(posts(log.calls, `content/items/${CID}/approve`)).toHaveLength(1);
    await page.keyboard.press("Escape");
    await expect(view).toHaveCount(0);
  });

  test("Esc in a dialog of the quick view closes that dialog only", async ({ page }) => {
    await installM37(page, m41Gets("approver"));
    await serveMedia(page);
    await page.goto("/content");
    await page.getByTestId("content-quick").click();
    await page.getByTestId("content-action-reject-button").click();
    await expect(page.getByTestId("content-reject-dialog")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("content-reject-dialog")).toHaveCount(0);
    await expect(page.getByTestId("quick-view")).toBeVisible();
  });

  test("a small screen shows the grid and the content page without sideways scrolling", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 800 });
    await installM37(page, m41Gets("editor"));
    await serveMedia(page);
    const wide = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    for (const path of ["/content", `/content/${CID}`, "/operations", "/"]) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await page.waitForLoadState("networkidle");
      expect(await wide(), path).toBeLessThanOrEqual(1);
    }
  });
});

test.describe("operations center", () => {
  const queue = (c: Call) => q(c).getAll("status").join(",");

  test("queues, pickers and usage; pausing an automation uses its own route", async ({ page }) => {
    const all = list([summary(), summary({ content_id: CID2, status: "failed", status_label: "Failed", title: "Failed fixture" })], { status_counts: statusCounts({ awaiting_approval: 1, failed: 1, held: 2, revision_required: 1 }) });
    const log = await installM37(page, { ...m41Gets("editor"), automations: { items: [automation({ status: "active" })], total: 1, limit: 8, offset: 0 } }, (c) => {
      if (c.path === "content/items") return { body: { ...all, items: queue(c) === "failed" ? [all.items[1]] : queue(c) === "published" ? [] : [all.items[0]] } };
      if (c.path === "media/library/usage") return { body: { brands: [], managed: { bytes: 0, files: 0 }, tenant_id: "fx-client-a", total: { bytes: null, files: 3 }, working: { bytes: null, files: 3 } } };
      if (c.path === "automations/fx-auto-1/status") return { body: { status: "paused" } };
      return undefined;
    });
    await serveMedia(page);
    await page.goto("/operations");
    await expect(page.getByTestId("operations-queue-review")).toContainText("1");
    await expect(page.getByTestId("operations-queue-quality")).toContainText("3");
    await page.getByTestId("operations-queue-failed").click();
    await expect(page.getByTestId("content-row")).toContainText("Failed fixture");
    await page.getByTestId("operations-queue-published").click();
    await expect(page.getByTestId("operations-empty")).toContainText("Nothing is published");
    await expect(page.getByTestId("operations-storage")).toContainText("3 (not reported)");
    await expect(page.getByTestId("operations-provider")).toBeVisible();
    await expect(page.getByTestId("operations-provider-link")).toHaveAttribute("href", "/plan"); // the services are a page of the platform
    await page.getByTestId("operations-brand").selectOption("fx-brand-b");
    await expect.poll(() => log.calls.filter((c) => c.path === "content/items").some((c) => q(c).get("brand_id") === "fx-brand-b" && queue(c) === "published")).toBe(true);
    await page.getByTestId("operations-automation-toggle").first().click();
    await page.getByTestId("confirm-submit").click();
    await expect(page.getByTestId("operations-automation-done")).toContainText("paused");
    expect(posts(log.calls, "automations/fx-auto-1/status").map((c) => (c.body as { status: string }).status)).toEqual(["paused"]);
    expect(log.calls.filter((c) => q(c).has("tenant_id"))).toEqual([]); // a client's team is pinned by the backend
  });

  test("a Super Admin picks a client, reads its queues and is offered no change", async ({ page }) => {
    const clients = [{ id: "fx-client-a", label: "Fixture Client A" }];
    const l = list([summary({ client_name: "Fixture Client A" })]);
    const log = await installM37(page, { ...m41Gets("admin"), "content/items": { ...l, facets: { ...l.facets, clients } } });
    await serveMedia(page);
    await page.goto("/operations");
    await expect(page.getByTestId("operations-choose-client")).toBeVisible();
    await page.getByTestId("operations-client").selectOption("fx-client-a");
    await expect(page.getByTestId("operations-automations")).toBeVisible();
    await expect(page.getByTestId("operations-automation-toggle")).toHaveCount(0);
    await expect(page.getByTestId("operations-generate")).toHaveCount(0);
    await page.getByTestId("content-quick").first().click();
    await expect(page.getByTestId("quick-view").getByTestId("lifecycle")).toBeVisible();
    for (const p of [`content/items/${CID}`, `content/lifecycle/${CID}`]) expect(log.calls.filter((c) => c.path === p).every((c) => q(c).get("tenant_id") === "fx-client-a")).toBe(true);
  });
});

test.describe("client dashboard", () => {
  test("review in place, automation progress, requests, scheduled and published", async ({ page }) => {
    const gets = m41Gets("viewer");
    const log = await installM37(page, {
      ...gets,
      "content/requests": { can_accept_with_automation: false, can_submit: false, items: [{ content_id: null, content_status: null, content_status_label: null, request_id: "fx-r", requested_by: "fx-colleague", state: "SUBMITTED", topic: "Fixture request" }], limit: 5, offset: 0, state_counts: [], total: 1 },
      "automations/runs": { items: [{ run_id: RUN, automation_id: "fx-auto-1", status: "running", trigger: "schedule", created_at: T }, { run_id: CID2, automation_id: "gone", status: "succeeded", trigger: "manual", created_at: T }], total: 2, limit: 5, offset: 0 },
    }, (c) =>
      c.path === "content/items" && q(c).get("status") === "scheduled"
        ? { body: list([["late", "2027-01-09T09:00:00.000Z"], ["no time", null], ["soon", "2027-01-02T09:00:00.000Z"]].map(([title, at], i) => summary({ content_id: `ar-00000000-0000-4000-8000-00000000000${i}`, title: String(title), status: "scheduled", scheduled_at: at }))) }
        : undefined);
    await serveMedia(page);
    await page.goto("/");
    await expect(page.getByTestId("activity-review").getByTestId("content-row")).toHaveCount(1);
    await expect(page.getByTestId("activity-run").first()).toContainText(`${automation().name}Started by its schedule`);
    await expect(page.getByTestId("activity-run").first()).toContainText("Running");
    await expect(page.getByTestId("activity-run").last()).toContainText("Started by hand"); // an automation nobody can name any more
    await expect(page.getByTestId("activity-scheduled").locator("li .cell-title a")).toHaveText(["soon", "late", "no time"]); // the nearest first
    await expect(page.getByTestId("activity-request")).toContainText("Waiting for an answer");
    await expect(page.getByTestId("activity-published")).toContainText("publishing is switched off");
    // an account that only reads is not given the list of brands: it is not asked for, and nothing is said about it
    expect(log.calls.filter((c) => c.path === "brands")).toEqual([]);
    await expect(page.locator("main")).not.toContainText("could not be read");
    await page.getByTestId("activity-review").getByTestId("content-quick").click();
    await expect(page.getByTestId("quick-view").getByTestId("content-preview-image")).toBeVisible();
  });

  // an administrator who is no approver looks; an approver is asked to decide
  for (const [who, button, strip] of [["viewer", "Look", "with your team"], ["editor", "Look at it", "wait for an approver"], ["approver", "Review and decide", "to decide"]] as const) {
    test(`what waits is offered for a decision only to those who may decide: ${who}`, async ({ page }) => {
      await installM37(page, m41Gets(who));
      await serveMedia(page);
      await page.goto("/");
      await expect(page.getByTestId("activity-review").getByTestId("content-quick")).toContainText(button);
      await expect(page.getByTestId("pulse-strip")).toContainText(strip);
    });
  }

  test("one section that fails does not hide the others", async ({ page }) => {
    await installM37(page, m41Gets("editor"), (c) => (c.path === "content/requests" ? err(503, "BACKEND_UNREACHABLE", "sandbox backend unreachable") : undefined));
    await serveMedia(page);
    await page.goto("/");
    await expect(page.getByTestId("activity-requests-state")).toContainText("BACKEND_UNREACHABLE");
    await expect(page.getByTestId("activity-review").getByTestId("content-row")).toHaveCount(1);
  });
});

test("a package address names a valid item only", () => {
  expect(contentPackageUrl("pr-1", null, 1)).toBeNull();
  expect(contentPackageUrl(CID, "a/b", 1)).toBeNull();
  expect(contentPackageUrl(CID, "fx-client-a", 2)).toBe(`/api/sandbox/content/items/${CID}/package/download?tenant_id=fx-client-a&version=2`);
});
