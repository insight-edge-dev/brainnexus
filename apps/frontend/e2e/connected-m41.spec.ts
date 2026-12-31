/**
 * Mission 41 lane A connected pages against the hermetic fixture backend (project "connected-fixtures"): the two
 * portals (Super Admin and client; read-only client accounts), the Content Command Center list and item detail, the
 * Published Library and the overview. Response shapes follow the backend wire models (content_router.py). Fixtures
 * are synthetic; none of this is backend evidence (the backend side is test_m41_content_api.py and
 * test_m41_portal_access.py).
 */
import { expect, test } from "@playwright/test";
import { err, installM37, posts, type Call } from "./fixtures/m37-backend";
import { ADMIN_CLIENTS, AUDIO, CID, CID2, HASH, RUN, SLIDE1, SLIDE2, detail, list, m41Gets, published, serveMedia, statusCounts, summary } from "./fixtures/m41-backend";

const listQs = (calls: Call[], path = "content/items") => calls.filter((c) => c.method === "GET" && c.path === path).map((c) => new URLSearchParams(c.search));
const media = (id: string, sha: string, kind = "preview", q = "") => `/api/sandbox/content/items/${id}/media/${sha}/${kind}${q}`;

test.describe("Two portals (Mission 41 LA)", () => {
  test("client team: client navigation without platform administration; the overview counts real content", async ({ page }) => {
    const log = await installM37(page, m41Gets("editor"), (c) =>
      c.path.startsWith("platform/") ? err(403, "PLATFORM_ADMIN_REQUIRED", "platform administration needs a platform administrator") : undefined,
    );
    await page.goto("/");
    await expect(page.getByTestId("portal-label")).toHaveText("Client");
    const nav = page.getByRole("navigation", { name: "Primary" });
    await expect(nav).toHaveAttribute("data-portal", "client");
    // Mission 45: pages about one subject are one entry; their tabs stand above the page
    await expect(nav.getByRole("link", { name: "Content", exact: true })).toHaveAttribute("href", "/content");
    await expect(nav.locator('a[href="/content/published"]')).toHaveCount(0);
    expect(await nav.locator("[data-area]").evaluateAll((l) => l.map((x) => x.getAttribute("data-area")))).toEqual(["overview", "content", "performance", "universe", "updates", "settings"]);
    await expect(nav.locator('a[href="/platform"], a[href^="/platform/"]')).toHaveCount(0);
    // Mission 45: a start page of its own, not the platform's with parts taken away
    await expect(page.getByTestId("client-home")).toHaveAttribute("data-read-only", "false");
    await expect(page.getByTestId("command-home")).toHaveCount(0);
    await expect(page.getByTestId("figure-published")).toContainText("publishing is switched off");
    await expect(page.getByTestId("figure-reach")).toHaveAttribute("data-measured", "false");
    await expect(page.getByTestId("activity-review").getByTestId("content-row")).toHaveCount(1);
    await page.goto("/content");
    await expect(page.getByTestId("content-kpi-approval")).toContainText("1 open approval request(s)");
    await expect(page.getByTestId("content-kpi-scheduled")).toContainText("not published");
    await expect(page.getByTestId("content-kpi-published")).toContainText("live publishing is OFF");
    await expect(page.getByTestId("content-kpi-performance")).toContainText("not reported");
    await expect(page.getByTestId("content-clients")).toHaveCount(0); // per-client counts are Super Admin only
    expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
    // platform administration is not part of the client portal: the guard explains, and nothing of the page is asked for
    log.calls.length = 0;
    for (const path of ["/platform/clients", "/platform/readiness", "/platform/guardian/incidents"]) {
      await page.goto(path);
      await expect(page.getByTestId("portal-guard"), path).toContainText("Super Admin portal");
      await expect(page.getByTestId("portal-guard")).toHaveAttribute("data-mode", "block");
      await expect(page.getByTestId("access-denied")).toHaveCount(0);
      await expect(page.locator("main").getByRole("button")).toHaveCount(0);
    }
    expect(log.calls.filter((c) => /^(platform|youtube|whatsapp|providers|watchdog|guardian)\b/.test(c.path)).map((c) => c.path)).toEqual([]);
  });

  test("read-only client account: viewer navigation, a home without console endpoints, team pages explained, no actions", async ({ page }) => {
    const ro = (reason: string) => ({ allowed: false, reason });
    const viewerDetail = detail({
      actions: {
        ...detail().actions,
        approve: ro("Read-only client account: your team's approvers decide."),
        reject: ro("Read-only client account."),
        request_revision: ro("Read-only client account."),
      },
    });
    const log = await installM37(page, m41Gets("viewer", { [`content/items/${CID}`]: viewerDetail }));
    await page.goto("/");
    await expect(page.getByTestId("client-home")).toHaveAttribute("data-read-only", "true");
    await expect(page.getByTestId("portal-label")).toHaveText("Client · read-only");
    const nav = page.getByRole("navigation", { name: "Primary" });
    await expect(nav).toHaveAttribute("data-portal", "client_viewer");
    expect(await nav.locator("a").evaluateAll((as) => [...new Set(as.map((a) => a.getAttribute("href")))])).toEqual(["/", "/content", "/automations", "/executions", "/cockpit", "/universe", "/workspace", "/settings/content", "/avatar-studio", "/intelligence/company", "/activity", "/plan", "/session"]);
    await expect(page.getByTestId("pulse-strip")).toContainText("with your team");
    expect(log.calls.some((c) => c.path === "receipts" || c.path === "audit")).toBe(false); // console dashboard never mounted
    await page.goto("/approvals");
    await expect(page.getByTestId("portal-guard")).toContainText("read-only");
    await expect(page.getByTestId("portal-guard")).toHaveAttribute("data-mode", "block"); // no team controls rendered
    await expect(page.getByTestId("approval-row")).toHaveCount(0);
    await page.goto(`/content/${CID}`);
    await expect(page.getByTestId("content-detail")).toBeVisible();
    await expect(page.getByTestId("content-action-approve-button")).toBeDisabled();
    await expect(page.getByTestId("content-action-approve-reason")).toContainText("Read-only client account");
    await expect(page.getByTestId("content-costs")).toHaveCount(0);
    expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
  });

  test("read-only client account on a Super Admin page: the explanation alone, and no request for its records", async ({ page }) => {
    const log = await installM37(page, m41Gets("viewer"), (c) =>
      c.path.startsWith("platform/") ? err(403, "FORBIDDEN", "client principals are refused") : undefined,
    );
    await page.goto("/platform/clients");
    await expect(page.getByTestId("portal-guard")).toHaveAttribute("data-mode", "block"); // the portal has loaded
    expect(log.calls.filter((c) => c.path.startsWith("platform/"))).toEqual([]);
    await expect(page.getByTestId("onboard-open")).toHaveCount(0);
    await expect(page.getByTestId("clients-table")).toHaveCount(0);
  });

  test("Super Admin: platform navigation, every client's content with a client column, client filter and per-client counts", async ({ page }) => {
    const items = [
      summary({ client_name: "Fixture Client A" }),
      summary({ content_id: CID2, tenant_id: "fx-client-b", client_name: "Fixture Client B", status: "failed", status_label: "Failed", status_reason: "Stage 7 failed.", required_action: "Regenerate or retry.", thumbnail_sha256: null }),
    ];
    const facets = { ...list([]).facets, clients: [{ id: "fx-client-a", label: "Fixture Client A" }, { id: "fx-client-b", label: "Fixture Client B" }] };
    const log = await installM37(page, m41Gets("admin", { "content/items": list(items, { facets }) }));
    await serveMedia(page);
    await page.goto("/content");
    await expect(page.getByTestId("portal-label")).toHaveText("Owner");
    const nav = page.getByRole("navigation", { name: "Primary" });
    await expect(nav).toHaveAttribute("data-portal", "super_admin");
    await expect(nav.locator('.nav-sub a[href="/platform/clients"]')).toHaveCount(1);
    await expect(page.getByTestId("content-center")).toHaveAttribute("data-portal", "super_admin");
    await expect(page.getByTestId("content-client-row")).toHaveCount(ADMIN_CLIENTS.length);
    await expect(page.locator("[data-testid=content-client-row][data-tenant=fx-client-b] [data-testid=content-client-open]")).toHaveAttribute("href", "/content?client=fx-client-b");
    await expect(page.getByTestId("content-row")).toHaveCount(2);
    await expect(page.locator(`[data-testid=content-row][data-content-id="${CID}"] [data-testid=content-row-link]`)).toHaveAttribute("href", `/content/${CID}?tenant=fx-client-a`);
    await expect(page.locator(`[data-testid=content-row][data-content-id="${CID}"] img`)).toHaveAttribute("src", media(CID, SLIDE1, "preview", "?tenant_id=fx-client-a"));
    await page.getByTestId("content-filter-client").selectOption("fx-client-b");
    await expect.poll(() => listQs(log.calls).at(-1)?.get("tenant_id")).toBe("fx-client-b");
    await expect.poll(() => listQs(log.calls, "content/overview").at(-1)?.get("tenant_id")).toBe("fx-client-b");
    await expect(page.getByTestId("content-client-row")).toHaveCount(0); // one client chosen: its own counts only
    expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
  });

  test("a link from the overview preselects the filter (status, client) and the backend receives it", async ({ page }) => {
    const log = await installM37(page, m41Gets("editor"));
    await page.goto("/content?status=revision_required&status=failed&status=held&status=bogus");
    await expect(page.getByTestId("content-status-failed")).toHaveAttribute("aria-pressed", "true");
    await expect.poll(() => listQs(log.calls).at(-1)?.getAll("status")).toEqual(["revision_required", "failed", "held"]);
  });
});

test.describe("Content Command Center (Mission 41 LA)", () => {
  test("list: status chips, filters, search and paging send the backend query; scheduled is never shown as published", async ({ page }) => {
    const items = [summary(), summary({ content_id: CID2, status: "scheduled", status_label: "Scheduled", status_reason: "Prepared for 21 Dec 2026; not published (live publishing is OFF).", required_action: null, title: "Scheduled tip (fixture)", thumbnail_sha256: null })];
    const log = await installM37(page, m41Gets("editor"), (c) => {
      if (c.method !== "GET" || c.path !== "content/items") return undefined;
      const q = new URLSearchParams(c.search);
      if (q.getAll("status").includes("failed")) return { body: list([], { status_counts: statusCounts({}) }) };
      return { body: list(items, { total: 30, status_counts: statusCounts({ awaiting_approval: 1, scheduled: 1 }) }) };
    });
    await serveMedia(page);
    await page.goto("/content");
    await expect(page.getByTestId("content-row")).toHaveCount(2);
    const sched = page.locator(`[data-testid=content-row][data-content-id="${CID2}"]`);
    await expect(sched.getByTestId("content-row-status")).toHaveText("SCHEDULED");
    await expect(sched.getByTestId("content-row-status")).not.toHaveClass(/badge-ok/);
    await expect(sched).toContainText("not published");
    await expect(page.getByTestId("content-status-awaiting_approval")).toContainText("1");
    await expect(page.getByTestId("content-row").first().getByTestId("media-badge").first()).toHaveAttribute("data-origin", "TEST_FIXTURE");
    await expect(page.getByTestId("content-row-link").first()).toHaveAttribute("href", `/content/${CID}`);

    await expect(page.getByTestId("content-status-failed")).toHaveCount(0); // no piece is in this state
    await page.getByTestId("content-status-all").click();
    await page.getByTestId("content-status-failed").click();
    await expect(page.getByTestId("content-empty")).toContainText("Nothing matches these filters");
    expect(listQs(log.calls).at(-1)?.getAll("status")).toEqual(["failed"]);
    await page.getByTestId("content-filter-reset").click();
    await expect(page.getByTestId("content-row")).toHaveCount(2);

    await page.getByTestId("content-filter-brand").selectOption("fx-brand-b");
    await expect.poll(() => listQs(log.calls).at(-1)?.get("brand_id")).toBe("fx-brand-b");
    await page.getByTestId("content-filter-q").fill("budget");
    await page.getByTestId("content-filter-search").click();
    await expect.poll(() => listQs(log.calls).at(-1)?.get("q")).toBe("budget");
    await page.getByTestId("content-more-filters").locator("summary").click();
    await page.getByTestId("content-filter-from").fill("2026-12-01");
    await expect.poll(() => listQs(log.calls).at(-1)?.get("created_from")).toBe("2026-12-01");
    await page.getByTestId("content-pager-next").click();
    await expect.poll(() => listQs(log.calls).at(-1)?.get("offset")).toBe("25");
    const last = listQs(log.calls).at(-1)!;
    expect([last.get("brand_id"), last.get("q"), last.get("created_from"), last.get("limit")]).toEqual(["fx-brand-b", "budget", "2026-12-01", "25"]);
    expect(last.get("tenant_id")).toBeNull(); // a client's team never names a client: the backend pins it
    expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
  });

  test("detail: lifecycle, carousel and audio previews, script, timeline, quality, history; costs hidden; disabled reasons", async ({ page }) => {
    await installM37(page, m41Gets("approver"));
    const seen = await serveMedia(page);
    await page.goto(`/content/${CID}`);
    await expect(page.getByTestId("content-detail")).toHaveAttribute("data-status", "awaiting_approval");
    await expect(page.getByTestId("content-status-reason")).toContainText("independent human approval");
    await expect(page.getByTestId("content-required-action")).toContainText("An independent approver reviews version 1.");

    await expect(page.getByTestId("content-slide-position")).toHaveText("Slide 1 of 2");
    await expect(page.getByTestId("content-preview-image")).toHaveAttribute("src", media(CID, SLIDE1));
    await expect(page.getByTestId("content-slide-prev")).toBeDisabled();
    await page.getByTestId("content-slide-next").click();
    await expect(page.getByTestId("content-slide-position")).toHaveText("Slide 2 of 2");
    await expect(page.getByTestId("content-preview-image")).toHaveAttribute("src", media(CID, SLIDE2));
    await expect(page.getByTestId("content-slide-next")).toBeDisabled();
    const audio = page.locator(`[data-testid=content-asset][data-sha="${AUDIO}"]`);
    await audio.getByTestId("content-asset-view").click();
    await expect(page.getByTestId("content-preview-audio")).toHaveAttribute("src", media(CID, AUDIO));
    await expect(page.getByTestId("content-slide-position")).toContainText("Showing voice");
    await expect(audio.getByTestId("content-asset-download")).toHaveAttribute("href", media(CID, AUDIO, "download"));
    await expect(audio).toContainText("9.5 s");
    await expect(page.getByTestId("content-preview").getByTestId("media-badge").first()).toHaveAttribute("data-origin", "TEST_FIXTURE");
    expect(seen.some((u) => u.includes(`/media/${SLIDE1}/preview`))).toBe(true);

    await page.getByTestId("content-tab-script").click();
    await expect(page.getByTestId("content-script-text")).toHaveText("Fixture script: three budgeting rules.");
    await expect(page.getByTestId("content-script-caption")).toHaveText("Fixture caption");
    await expect(page.getByTestId("content-script-link")).toContainText("no page is registered for it");
    await expect(page.getByTestId("content-script-link").getByRole("link")).toHaveAttribute("href", "/policy");
    await page.getByTestId("content-tab-timeline").click();
    await expect(page.getByTestId("content-phase")).toHaveCount(4);
    await expect(page.locator("[data-testid=content-phase][data-phase=approval]")).toHaveAttribute("data-status", "WAITING");
    await expect(page.locator("[data-testid=content-phase][data-phase=publication]")).toContainText("live publishing is OFF");
    await page.getByTestId("content-tab-quality").click();
    await expect(page.getByTestId("content-quality-scores")).toContainText("Advisory scores");
    await expect(page.getByTestId("content-quality-checks")).toContainText("missing");
    await page.getByTestId("content-tab-history").click();
    await expect(page.getByTestId("content-history-empty")).toBeVisible();

    await expect(page.getByTestId("content-publication")).toContainText("Not published.");
    await expect(page.getByTestId("content-performance")).toContainText("Not reported");
    await expect(page.getByTestId("content-costs")).toHaveCount(0); // supplier costs never reach a client principal
    await expect(page.getByTestId("content-action-regenerate-button")).toBeDisabled();
    await expect(page.getByTestId("content-action-regenerate-reason")).toContainText("only when a version needs revision");
    await expect(page.getByTestId("content-action-resume")).toHaveCount(0); // nothing to resume while the approval waits
    await expect(page.getByTestId("content-action-retry")).toHaveCount(0); // not an automation run
  });

  test("approve sends the reviewed hash and version with an Idempotency-Key, then shows the backend's new state", async ({ page }) => {
    const after = detail({
      status: "approved", status_label: "Approved", status_reason: "Approved by fx-approver; the run continues to scheduling preparation.",
      selected_status: "approved", selected_status_label: "Approved", selected_status_reason: "Approved by fx-approver; the run continues to scheduling preparation.",
      required_action: "The requester resumes the run to prepare the schedule.", selected_required_action: "The requester resumes the run to prepare the schedule.",
      approval: { ...detail().approval, decision: "GO", approver_id: "fx-approver", note: "Looks right" },
      actions: { ...detail().actions, approve: { allowed: false, reason: "Already decided." }, reject: { allowed: false, reason: "Already decided." }, request_revision: { allowed: false, reason: "Already decided." } },
    });
    let decided = false;
    const log = await installM37(page, m41Gets("approver"), (c) => {
      if (c.method === "POST" && c.path === `content/items/${CID}/approve`) {
        decided = true;
        return { body: { action: "approve", approval_decision: "GO", content_id: CID, item: after, new_version: null, outcome: "DECIDED", production_run_id: RUN } };
      }
      if (c.method === "GET" && c.path === `content/items/${CID}` && decided) return { body: after };
      return undefined;
    });
    await serveMedia(page);
    await page.goto(`/content/${CID}`);
    await page.getByTestId("content-action-approve-button").click();
    await expect(page.getByTestId("content-approve-dialog")).toContainText("Approval never publishes anything");
    await page.getByTestId("content-approve-note").fill("Looks right");
    await page.getByTestId("confirm-submit").click();
    await expect(page.getByTestId("content-action-done")).toContainText("Approved in the rehearsal (GO)");
    await expect(page.getByTestId("content-detail")).toHaveAttribute("data-status", "approved");
    await expect(page.getByTestId("content-status")).toContainText("Scheduled is not published.");
    await expect(page.getByTestId("content-approval-decision")).toHaveText("Approved");
    await expect(page.getByTestId("content-action-approve-button")).toBeDisabled();
    const p = posts(log.calls, `content/items/${CID}/approve`);
    expect(p).toHaveLength(1);
    expect(p[0].body).toEqual({ asset_hash: HASH, content_version: 1, expected_version: 1, note: "Looks right", for_publication: false });
    expect(p[0].headers["idempotency-key"]).toMatch(/^content-approve-/);
    expect(p[0].search).toBe(""); // a client principal never names a client
  });

  test("a refused decision keeps the dialog open with the backend's code; a revision request needs feedback", async ({ page }) => {
    const log = await installM37(page, m41Gets("approver"), (c) =>
      c.method === "POST" && c.path === `content/items/${CID}/revision` ? err(409, "SELF_APPROVAL", "the requester cannot decide their own content") : undefined,
    );
    await serveMedia(page);
    await page.goto(`/content/${CID}`);
    await page.getByTestId("content-action-revision-button").click();
    const dlg = page.getByTestId("content-revision-dialog");
    await expect(dlg.getByTestId("content-revision-dialog-submit")).toBeDisabled(); // feedback is required
    await dlg.getByTestId("content-revision-dialog-reason").fill("Shorten the hook.");
    await dlg.getByTestId("content-revision-dialog-submit").click();
    await expect(dlg.getByTestId("content-revision-error")).toHaveAttribute("data-code", "SELF_APPROVAL");
    const p = posts(log.calls, `content/items/${CID}/revision`);
    expect(p).toHaveLength(1);
    expect(p[0].body).toEqual({ asset_hash: HASH, content_version: 1, expected_version: 1, feedback: "Shorten the hook." });
    await dlg.getByTestId("content-revision-dialog-cancel").click();
    await expect(page.getByTestId("content-revision-dialog")).toHaveCount(0);
    await expect(page.getByTestId("content-detail")).toHaveAttribute("data-status", "awaiting_approval");
  });

  test("an unknown or out-of-scope item reads as not found, never as someone else's content", async ({ page }) => {
    await installM37(page, m41Gets("editor"), (c) => (c.path === `content/items/${CID2}` ? err(404, "NOT_FOUND", "content item not found") : undefined));
    await page.goto(`/content/${CID2}`);
    await expect(page.getByTestId("not-found")).toBeVisible();
  });
});

test.describe("Published Library (Mission 41 LA)", () => {
  test("nothing published: an honest empty state that says what exists instead", async ({ page }) => {
    await installM37(page, m41Gets("editor"));
    await page.goto("/content/published");
    await expect(page.getByTestId("published-empty")).toContainText("Live publishing is switched off");
    await expect(page.getByTestId("published-not-publications")).toContainText("2 prepared schedule(s)");
    await expect(page.getByTestId("published-not-publications")).toContainText("1 test receipt(s)");
    await expect(page.getByTestId("published-table")).toHaveCount(0);
    await expect(page.getByTestId("published-filter-client")).toHaveCount(0);
  });

  test("verified publications are listed with their platform reference; a Super Admin filters by client", async ({ page }) => {
    const row = { account_id: "fx-acc-ig", approval_id: "fx-approval-c1", asset_sha256: HASH, brand_id: "fx-brand-a", format: "instagram_carousel", job_id: "fx-job-1", platform: "instagram", platform_ref: "fx-platform-ref-1", published_at: "2026-12-21T10:00:00.000Z", tenant_id: "fx-client-1" };
    const log = await installM37(page, m41Gets("admin", { "content/published": published({ items: [row], total: 1 }) }));
    await page.goto("/content/published");
    await expect(page.getByTestId("published-row")).toHaveCount(1);
    await expect(page.getByTestId("published-row")).toContainText("fx-platform-ref-1");
    await expect(page.getByTestId("published-row")).toContainText("fx-client-1"); // the client column is Super Admin only
    await page.getByTestId("published-filter-client").selectOption("fx-client-2");
    await expect.poll(() => listQs(log.calls, "content/published").at(-1)?.get("tenant_id")).toBe("fx-client-2");
  });
});
