/**
 * Mission 45: the Content Command Center from the idea to what was learned (hermetic fixtures, connected-fixtures project):
 * the steps, the gallery, filters that stay in the address, the archive, a planned time taken back and the sources of a piece.
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { CID, CID2, board, detail, list, m41Gets, serveMedia, summary } from "./fixtures/m41-backend";
import { installM37, posts } from "./fixtures/m37-backend";
import { EMPTY_VIEW, hasMore, isFiltered, viewFrom, viewQuery } from "../src/lib/content-view";

const IDEA = { brand_id: "fx-brand-a", brand_name: "Fixture Brand A", client_name: null, created_at: "2026-12-21T10:00:00.000Z", format_label: "Static creative", request_id: "7b0f7d4e-58a8-4a59-9c5e-2f6b2c1f9a10", requested_by: "fx-asker", tenant_id: "fx-client-a", topic: "What is a stop loss (fixture)", wanted_by: "2026-12-30" };
const HELD = summary({ content_id: CID2, media_kind: "video", phase: "rendering", phase_label: "Rendering", status: "held", status_label: "Held", status_reason: "the voice is missing", required_action: null, stopped_label: "Held", title: "Held film (fixture)" });
const yes = { allowed: true, reason: null };
const no = (reason: string) => ({ allowed: false, reason });
const acts = (over: Record<string, unknown>) => ({ ...detail().actions, archive: yes, restore: no("The piece is not in the archive."), cancel_schedule: { ...no("Nothing is scheduled for this version."), intent_id: null }, ...over });
const sent = (calls: { path: string; search: string }[], path: string) => calls.filter((c) => c.path === path).map((c) => new URLSearchParams(c.search));
const fits = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);

test("the address keeps view and filters, and refuses what is no filter", () => {
  const v = viewFrom({ view: "steps", brand: "b1", status: ["failed", "nonsense"], step: "planning", from: "2026-12-01", to: "tomorrow", archived: "1", client: "a b" });
  expect(v).toEqual({ ...EMPTY_VIEW, view: "steps", brand: "b1", status: ["failed"], step: "planning", from: "2026-12-01", archived: true });
  expect(viewFrom(Object.fromEntries(new URLSearchParams(viewQuery(v).slice(1))))).toEqual(v);
  expect(viewQuery(EMPTY_VIEW)).toBe("");
  expect([isFiltered(EMPTY_VIEW), isFiltered({ ...EMPTY_VIEW, client: "c" }), isFiltered(v), hasMore(v), hasMore(EMPTY_VIEW)]).toEqual([false, false, true, true, false]);
});

test("the steps show ideas and pieces where they stand; a step opens its list, and a reload keeps the view", async ({ page }) => {
  const log = await installM37(page, m41Gets("editor", { "content/board": board({ rendering: [HELD], awaiting_approval: [summary()] }, { ideas: [IDEA], ideas_count: 1, columns: board({ rendering: [HELD], awaiting_approval: [summary()] }).columns.map((c) => (c.phase === "awaiting_approval" ? { ...c, count: 9 } : c)) }) }));
  await serveMedia(page);
  await page.goto("/content");
  await page.getByTestId("view-steps").click();
  await expect(page.getByTestId("content-mode")).toHaveText(/^Simulated content.*switched off on this installation/);
  await expect(page.getByTestId("step-requested")).toContainText("1");
  await expect(page.getByTestId("step-learning")).toContainText("0");
  await expect(page.getByTestId("step-idea")).toContainText("Nobody has started it yet");
  const film = page.getByTestId("step-block-rendering");
  await expect(film.getByTestId("step-card-stopped")).toHaveText("Held");
  await expect(film.getByTestId("play-mark")).toHaveCount(1);
  await expect(page).toHaveURL(/view=steps/);
  await page.getByTestId("step-rendering").click();
  await expect(page.getByTestId("step-block-awaiting_approval")).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId("step-block-rendering")).toBeVisible();
  await expect(page.getByTestId("step-block-awaiting_approval")).toHaveCount(0);
  await page.getByTestId("step-rendering").click();
  await page.getByTestId("step-block-awaiting_approval").getByTestId("step-all").click();
  await expect(page.getByTestId("content-table")).toBeVisible();
  expect(sent(log.calls, "content/items").at(-1)?.get("phase")).toBe("awaiting_approval");
  await page.getByTestId("content-step-chip").click();
  await expect.poll(() => sent(log.calls, "content/items").at(-1)?.get("phase")).toBeNull();
});

test("filters act on the steps too and survive a reload; the archive is a list of its own", async ({ page }) => {
  const log = await installM37(page, m41Gets("editor", { "content/items": list([summary()], { archived_count: 3 }), "content/board": board({}, { archived_count: 3 }) }));
  await page.goto("/content?view=steps&brand=fx-brand-b&language=hi");
  await expect(page.getByTestId("content-filter-language")).toHaveValue("hi"); // a folded filter that acts is shown
  await expect(page.getByTestId("content-empty")).toContainText("Nothing matches these filters");
  expect(sent(log.calls, "content/board").at(-1)?.toString()).toBe("brand_id=fx-brand-b&language=hi");
  await page.getByTestId("content-archived-toggle").click();
  await expect(page.getByRole("heading", { name: "Archived content" })).toBeVisible();
  expect(sent(log.calls, "content/items").at(-1)?.get("archived")).toBe("true");
  await page.reload();
  await expect(page.getByRole("heading", { name: "Archived content" })).toBeVisible();
  await page.getByTestId("content-filter-reset").click();
  await expect(page.getByRole("heading", { name: "Archived content" })).toHaveCount(0);
  await expect(page).toHaveURL(/\/content$/);
});

test("a piece is put into the archive with a reason and brought back; a refusal is no success", async ({ page }) => {
  let archived = false;
  let refuse = true;
  const now = () => detail(archived
    ? { archived: true, archived_at: "2026-12-27T01:00:00.000Z", archived_by: "fx-editor", archive_reason: "Replaced by a newer one", actions: acts({ archive: no("The piece is already in the archive."), restore: yes }) }
    : { actions: acts({}) });
  const log = await installM37(page, m41Gets("editor"), (c) => {
    if (c.method === "GET" && c.path === `content/items/${CID}`) return { body: now() };
    const what = c.path.replace(`content/items/${CID}/`, "");
    if (c.method !== "POST" || !["archive", "restore"].includes(what)) return undefined;
    if (refuse) {
      refuse = false;
      return { status: 409, body: { error_code: "ARCHIVE_NOT_POSSIBLE", message: "Its run is still at work.", retryable: false, correlation_id: "fx" } };
    }
    archived = what === "archive";
    return { body: { action: what, approval_decision: null, content_id: CID, item: now(), new_version: null, outcome: archived ? "ARCHIVED" : "RESTORED", production_run_id: null } };
  });
  await serveMedia(page);
  await page.goto(`/content/${CID}`);
  await page.getByTestId("content-action-archive-button").click();
  const dialog = page.getByTestId("content-archive-dialog");
  await dialog.locator("textarea").fill("Replaced by a newer one");
  await dialog.getByTestId(/-submit$/).click();
  await expect(dialog).toContainText("Its run is still at work.");
  await expect(page.getByTestId("content-keeping-done")).toHaveCount(0);
  await dialog.getByTestId(/-submit$/).click();
  await expect(page.getByTestId("content-keeping-done")).toContainText("in the archive");
  await expect(page.getByTestId("content-archived")).toContainText("Replaced by a newer one");
  expect(posts(log.calls, `content/items/${CID}/archive`).at(-1)?.body).toEqual({ expected_version: 1, reason: "Replaced by a newer one" });
  await page.getByTestId("content-action-restore-button").click();
  await page.getByTestId("content-restore-dialog").getByTestId("confirm-submit").click();
  await expect(page.getByTestId("content-archived")).toHaveCount(0);
});

test("a planned time is taken back with a reason; without the right the page says why", async ({ page }) => {
  const schedule = { cancel_reason: null, channel_id: "fx-channel-ig", intent_id: "fx-intent-1", local_time: "10:00", manual_only: true, publish_state: "HELD", scheduled_at: "2026-12-30T04:30:00.000Z", state: "PREPARED", timezone: "Asia/Kolkata", platform: "instagram", created_at: "2026-12-21T10:00:00.000Z", updated_at: null };
  let allowed = true;
  const log = await installM37(page, m41Gets("editor"), (c) => {
    if (c.method === "GET" && c.path === `content/items/${CID}`) return { body: detail({ schedule, actions: acts({ cancel_schedule: { ...(allowed ? yes : no("Needs the role Publisher or Editor.")), intent_id: "fx-intent-1" } }) }) };
    return c.path === "calendar/schedules/fx-intent-1/cancel" ? { body: { ...schedule, state: "CANCELLED" } } : undefined;
  });
  await serveMedia(page);
  await page.goto(`/content/${CID}`);
  await page.getByTestId("content-action-unschedule-button").click();
  const dialog = page.getByTestId("content-unschedule-dialog");
  await dialog.locator("textarea").fill("The price changes");
  await dialog.getByTestId(/-submit$/).click();
  await expect(page.getByTestId("content-keeping-done")).toContainText("The approval stays");
  expect(posts(log.calls, "calendar/schedules/fx-intent-1/cancel")[0].body).toEqual({ reason: "The price changes" });
  allowed = false;
  await page.reload();
  await expect(page.getByTestId("content-action-unschedule-button")).toBeDisabled();
  await expect(page.getByTestId("content-action-unschedule-reason")).toContainText("Publisher or Editor");
});

test("a piece names its sources; a client viewer sees only how many there were", async ({ page }) => {
  const about = detail().about;
  const src = { category: null, freshness: "stale", item_id: "memory-1", level: "brand", permission: "client_owned", source: "Price list", source_kind: "client_document", supports_claims: true, synthetic: true, title: "Fees of the plan", usage: "cited", used_at: "2026-12-21T10:00:00.000Z", used_by: ["C09"] };
  await installM37(page, m41Gets("editor", { [`content/items/${CID}`]: detail({ about: { ...about, internal: { ...about.internal, research: [src] } } }) }));
  await serveMedia(page);
  await page.goto(`/content/${CID}`);
  await page.getByTestId("content-tab-sources").click();
  const row = page.getByTestId("content-sources-table-row");
  for (const t of ["Fees of the plan", "Price list", "practice data", "A statement rests on it", "out of date", "this brand"]) await expect(row).toContainText(t);
  // beside the actions the list is narrow: every row is a card there, the time is whole, and no usual word of the source is broken
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(row.locator("td").last()).toHaveText("21 Dec 2026, 10:00 UTC");
  expect(await row.locator("th").evaluate((e) => e.getBoundingClientRect().width)).toBeGreaterThan(200);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await installM37(page, m41Gets("viewer", { [`content/items/${CID}`]: detail({ about: { ...about, internal: null } }) }));
  await serveMedia(page);
  await page.goto(`/content/${CID}`);
  await page.getByTestId("content-tab-sources").click();
  await expect(page.getByTestId("content-sources-count")).toHaveText("2 sources were used.");
  await expect(page.getByTestId("content-sources-table")).toHaveCount(0);
});

for (const width of [1440, 390]) {
  test(`sources, quality and passport are whole at ${width}, in plain words and with the tags`, async ({ page }) => {
    const about = detail().about;
    const long = "Risk management means deciding in advance how much of an account may be lost on a single trade";
    const src = { category: null, freshness: "unknown", item_id: "memory-1", level: "shared", permission: "client_owned", source: "Fixture platform source", source_kind: "client_document", supports_claims: true, synthetic: true, title: long, usage: "provided", used_at: "2026-12-21T10:00:00.000Z" };
    const quality = {
      ...(detail().quality as Record<string, unknown>), package_complete: false, package_missing: ["metadata_tags"], package_failing: ["design_quality"], holds: [{ reason: "The picture stands still.", stage_index: 14, stage_key: "video_composition", status: "HELD" }],
      checks: [
        { detail: "not written yet", group: "metadata", key: "metadata_tags", ok: false, present: false, required: true },
        { detail: `60 of 100 points; must be solved: ${long}`, group: "quality", key: "design_quality", ok: false, present: true, required: true },
      ],
    };
    const component = (key: string, label: string, summary: string) => ({ key, label, present: true, summary, sha256: "a1b2c3d4".repeat(8) });
    const passport = {
      approval: null, can_record: false, changed: [], content_id: CID, finished: true, history: [], is_recorded: false, offers: [], passport_sha256: "b".repeat(64), publications: [], recorded_version: null, why_not: null, checks: [],
      components: [component("words", "Words", long), component("claims", "Statements and their proof", `3 statements. ${long}`)],
    };
    await page.setViewportSize({ width, height: 900 });
    await installM37(page, m41Gets("editor", {
      [`content/items/${CID}`]: detail({ quality, about: { ...about, internal: { ...about.internal, research: [src] } } }), [`content/items/${CID}/passport`]: passport,
    }));
    await serveMedia(page);
    await page.goto(`/content/${CID}`);
    for (const [tab, table, says] of [
      ["sources", "content-sources-table", ["May prove a statement", "21 Dec 2026, 10:00 UTC"]],
      ["quality", "content-quality-checks", ["Tags", "Look of the piece", "60 of 100 points"]],
      ["passport", "passport-components", ["Statements and their proof", "a1b2c3d4"]],
    ] as const) {
      await page.getByTestId(`content-tab-${tab}`).click();
      const t = page.getByTestId(table);
      for (const x of says) await expect(t).toContainText(x);
      await expect(t.locator("td").last()).toBeVisible();
      // no table of the page is wider than its box, and no value stands outside of it
      expect(await page.locator(".table-wrap").evaluateAll((all) => all.map((e) => e.scrollWidth - e.clientWidth).filter((n) => n > 1)), tab).toEqual([]);
      expect(await t.evaluate((e) => {
        const box = e.closest(".table-wrap")!.getBoundingClientRect();
        return [...e.querySelectorAll("tbody th, tbody td, tbody td > *")].filter((c) => c.getBoundingClientRect().right > box.right + 1).length;
      }), tab).toBe(0);
      expect(await fits(page), tab).toBe(true);
      if (tab === "quality") {
        await expect(page.getByTestId("content-quality-package")).toHaveText("no");
        await expect(page.getByTestId("content-quality-status")).toHaveText("Done");
        for (const raw of ["metadata_tags", "design_quality", "[14]", "HELD", "Deterministic"]) await expect(page.getByTestId("content-quality")).not.toContainText(raw);
      }
      await page.screenshot({ path: test.info().outputPath(`${tab}-${width}.png`), fullPage: true });
    }
    await page.getByTestId("content-tab-script").click();
    await expect(page.getByTestId("content-script")).toContainText("budgeting");
  });
}

for (const [w, hgt] of [[1920, 1080], [1440, 900], [1366, 768], [1024, 768], [768, 1024], [390, 844]] as const) {
  test(`steps, gallery and list fit ${w} x ${hgt}`, async ({ page }) => {
    await page.setViewportSize({ width: w, height: hgt });
    await installM37(page, m41Gets("editor", { "content/items": list([summary(), HELD]), "content/board": board({ rendering: [HELD], awaiting_approval: [summary()] }, { ideas: [IDEA], ideas_count: 1 }) }));
    await serveMedia(page);
    for (const [view, seen] of [["steps", "content-steps"], ["grid", "content-grid"], ["list", "content-table"]] as const) {
      await page.goto(`/content?view=${view}`);
      await expect(page.getByTestId(seen)).toBeVisible();
      expect(await fits(page), `${view} is wider than the screen`).toBe(true);
      if (w === 1366) await usable(page, `content, ${view}`);
    }
  });
}

test("a piece about nearly the same subject goes on only when a person says what it is for", async ({ page }) => {
  const why = 'Nearly the same subject is already planned on this channel: "Risk basics". Nothing was written yet.';
  const held = detail({ status: "held", selected_reason_text: why, actions: acts({ regenerate: yes, needs_purpose: true }) });
  const log = await installM37(page, m41Gets("editor"), (c) => {
    if (c.method === "GET" && c.path === `content/items/${CID}`) return { body: held };
    if (c.path !== `content/items/${CID}/regenerate`) return undefined;
    return { body: { action: "regenerate", approval_decision: null, content_id: CID, item: held, new_version: 2, outcome: "REGENERATED", production_run_id: "1f8b7c1e-1111-4222-8333-444455556666" } };
  });
  await serveMedia(page);
  await page.goto(`/content/${CID}`);
  await expect(page.getByTestId("content-needs-purpose")).toContainText("say what it is for");
  await expect(page.getByTestId("real-look")).toHaveCount(0); // nothing is bought before that
  await page.getByTestId("content-action-regenerate-button").click();
  const go = page.getByTestId("content-regenerate-dialog").getByRole("button", { name: "Start the new version" });
  await expect(go).toBeDisabled();
  await page.getByTestId("content-regenerate-purpose").fill("For people who start next week");
  await go.click();
  await expect.poll(() => posts(log.calls, `content/items/${CID}/regenerate`).map((c) => (c.body as { other_purpose?: string }).other_purpose)).toEqual(["For people who start next week"]);
});

test("the next version is free by default; a real one shows its highest cost and needs a confirmation", async ({ page }) => {
  let version = 1;
  const now = () => detail({ version, status: version === 1 ? "revision_required" : "generating", actions: acts({ expected_version: version, regenerate: version === 1 ? yes : no("Regeneration is offered when a version needs revision, failed or is held.") }) });
  const log = await installM37(page, m41Gets("editor"), (c) => {
    if (c.method === "GET" && c.path === `content/items/${CID}`) return { body: now() };
    if (c.path === `content/items/${CID}/regenerate/offer`)
      return { body: { possible: true, missing: [], format: "square", max_microcredits: 210_000, max_usd: "0.2100", by_provider: [{ provider_id: "openai", max_microcredits: 210_000, max_usd: "0.2100" }], code_needed: true, command: "./dev.sh paid-starts code" } };
    if (c.path !== `content/items/${CID}/regenerate`) return undefined;
    version = 2;
    return { body: { action: "regenerate", approval_decision: null, content_id: CID, item: now(), new_version: 2, outcome: "REGENERATED", production_run_id: "1f8b7c1e-1111-4222-8333-444455556666" } };
  });
  await serveMedia(page);
  await page.goto(`/content/${CID}`);
  await page.getByTestId("content-action-regenerate-button").click();
  await expect(page.getByTestId("content-regenerate-dialog")).toContainText("costs nothing");
  await page.getByTestId("content-regenerate-dialog").getByRole("button", { name: "Cancel" }).click();
  await page.getByTestId("real-look").click();
  await expect(page.getByTestId("real-most")).toHaveText("USD 0.2100");
  await page.getByTestId("real-start").click();
  await page.getByTestId("real-code").fill("ABCD-EFGH-JKLM");
  expect(posts(log.calls, `content/items/${CID}/regenerate`)).toEqual([]);
  await page.getByTestId("real-confirm-yes").click();
  await expect(page.getByTestId("content-action-done")).toContainText("Version 2 was started");
  await expect(page.getByTestId("real-run")).toHaveCount(0);
  const calls = posts(log.calls, `content/items/${CID}/regenerate`);
  expect(calls.map((c) => c.body)).toEqual([{ expected_version: 1, paid: { confirm: true, max_microcredits: 210_000, code: "ABCD-EFGH-JKLM" } }]);
});
