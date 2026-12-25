import { expect, test, type Page } from "@playwright/test";

/**
 * Mission 41 lane F (operator-approved beyond RC4; sandbox, pre-T00): the client side of the three-client product
 * journey against the live local sandbox stack (Connected Sandbox Mode, the default dev principal only: a client team
 * member of tenant-synthetic-1). Read-only: nothing is created, decided, collected, published or spent.
 *
 * Every page check compares what the page renders with what the backend answered to the same principal through the
 * BFF, so an empty sandbox cannot make a check pass by accident: a check that needs records the sandbox does not hold
 * is skipped with its reason, never passed. The backend journey itself (three clients, Super Admin, workers, the
 * isolation matrix) is proven by apps/backend/src/brain_nexus/tests/test_m41_e2e_three_client_journey.py and
 * test_m41_isolation_matrix.py; this spec proves the console shows those records honestly. Run centrally after the
 * merge (the lane has no live stack).
 */
const TENANT = "tenant-synthetic-1";
const OTHER_TENANT = "tenant-synthetic-2";
const UUID = "00000000-0000-4000-8000-00000000f41f"; // well formed, never issued

type Json = Record<string, unknown>;

// Probed once per worker: without the live stack (or with another default principal) every check is skipped with the
// reason, never passed.
let unavailable: string | null | undefined;

test.beforeEach(async ({ request }) => {
  if (unavailable === undefined) {
    try {
      const r = await request.get("/api/sandbox/portal/me", { timeout: 15_000 });
      if (r.status() === 200) {
        const me = (await r.json()) as Json;
        unavailable =
          me.portal === "client" && me.tenant_id === TENANT ? null : `the default dev principal is not a client team member of ${TENANT} (portal ${String(me.portal)}, tenant ${String(me.tenant_id)})`;
      } else {
        const body = (await r.json().catch(() => ({}))) as Json;
        unavailable = `the sandbox backend is not available through the BFF (HTTP ${r.status()} ${String(body.error_code ?? "")})`;
      }
    } catch (e) {
      unavailable = `the live sandbox stack is not reachable (${String((e as Error).message).split("\n")[0]}); start it with ./dev.sh up`;
    }
  }
  test.skip(unavailable !== null, unavailable ?? "");
});

async function loopbackOnly(page: Page): Promise<string[]> {
  const external: string[] = [];
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.hostname === "127.0.0.1" || url.hostname === "localhost") return route.continue();
    external.push(url.href);
    return route.abort();
  });
  return external;
}

async function getJson(page: Page, path: string): Promise<{ status: number; body: Json }> {
  const r = await page.request.get(`/api/sandbox/${path}`);
  return { status: r.status(), body: (await r.json()) as Json };
}

/**
 * The organization and brand the page's scope bar selected (the page's own data uses exactly these). Waits until the
 * brand is chosen or the page says that no brand is in scope (`<area>-no-brand`); "" then.
 */
async function pageScope(page: Page, area: string): Promise<{ tenant: string; brand: string }> {
  const tenant = page.getByTestId(`${area}-scope-tenant`);
  const brand = page.getByTestId(`${area}-scope-brand`);
  const none = page.getByTestId(`${area}-no-brand`);
  await expect(tenant).toBeVisible({ timeout: 20_000 });
  await expect(tenant).not.toHaveValue("", { timeout: 20_000 });
  await expect.poll(async () => (await brand.inputValue()) !== "" || (await none.count()) > 0, { timeout: 20_000 }).toBe(true);
  return { tenant: await tenant.inputValue(), brand: (await none.count()) > 0 ? "" : await brand.inputValue() };
}

test("portal: the journey's client pages are in the navigation, platform administration is not", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/");
  await expect(page.getByTestId("portal-label")).toContainText("Client portal", { timeout: 15_000 });
  const nav = page.getByRole("navigation", { name: "Primary" });
  await expect(nav).toHaveAttribute("data-portal", "client");
  for (const href of ["/content", "/content/published", "/intelligence", "/workspace/niches", "/intelligence/knowledge", "/intelligence/why", "/learning", "/automations"]) {
    await expect(nav.locator(`a[href="${href}"]`), href).toHaveCount(1);
  }
  await expect(nav.locator('a[href="/platform"], a[href^="/platform/"]')).toHaveCount(0);
  const me = await getJson(page, "portal/me");
  expect(me.status).toBe(200);
  expect([me.body.portal, me.body.tenant_id, me.body.platform_role]).toEqual(["client", TENANT, null]);
  expect(me.body.permissions as string[]).not.toContain("content.read_all_clients");
  expect(external).toEqual([]);
});

test("Super Admin surfaces are refused by the backend for a client principal, and the pages show that answer", async ({ page }) => {
  const external = await loopbackOnly(page);
  for (const path of ["platform/taxonomy/nodes", "platform/taxonomy/authorizations", "platform/knowledge/shared", "platform/knowledge/promotions", "platform/clients"]) {
    const r = await getJson(page, path);
    expect([path, r.status, r.body.error_code]).toEqual([path, 403, "PLATFORM_ADMIN_REQUIRED"]);
  }
  for (const route of ["/platform/taxonomy", "/platform/knowledge"]) {
    await page.goto(route);
    await expect(page.getByTestId("portal-guard"), route).toHaveAttribute("data-mode", "explain", { timeout: 15_000 });
    await expect(page.getByTestId("access-denied"), route).toContainText("PLATFORM_ADMIN_REQUIRED", { timeout: 15_000 });
  }
  expect(external).toEqual([]);
});

test("cross-client isolation through the BFF: another client's or brand's records are refused or not found", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/");
  const ctx = await getJson(page, "context");
  expect(ctx.status).toBe(200);
  const scopes = ctx.body.scopes as { tenant_id: string; brand_id: string | null }[];
  expect(scopes.length).toBeGreaterThan(0);
  expect(scopes.every((s) => s.tenant_id === TENANT)).toBe(true);
  // another client organisation: every Mission 41 surface answers SCOPE_DENIED before reading anything
  for (const path of [
    `content/items?tenant_id=${OTHER_TENANT}`,
    `content/published?tenant_id=${OTHER_TENANT}`,
    `clients/${OTHER_TENANT}`,
    `clients/${OTHER_TENANT}/taxonomy`,
    `clients/${OTHER_TENANT}/client-intelligence`,
    `clients/${OTHER_TENANT}/shared-knowledge`,
    `clients/${OTHER_TENANT}/promotions`,
    `clients/${OTHER_TENANT}/knowledge-sources`,
    `automations?tenant_id=${OTHER_TENANT}`,
  ]) {
    const r = await getJson(page, path);
    expect([path, r.status, r.body.error_code]).toEqual([path, 403, "SCOPE_DENIED"]);
  }
  // ids that were never issued (or belong to someone else) read "not found", with no record in the answer
  for (const path of [`content/items/pr-${UUID}`, `content/items/ar-${UUID}`, `automations/runs/${UUID}`]) {
    const r = await getJson(page, path);
    expect([path, r.status]).toEqual([path, 404]);
    expect(Object.keys(r.body).sort()).toEqual(["correlation_id", "details", "error_code", "message", "retryable"]);
  }
  const brand = scopes.find((s) => s.brand_id)?.brand_id ?? (((await getJson(page, "brands?limit=100")).body.items ?? []) as { brand_id: string }[])[0]?.brand_id;
  test.skip(!brand, "no brand in the default principal's scope (the brand-level checks need one)");
  const why = await getJson(page, `category-knowledge/executions/${UUID}/why?brand_id=${brand}&tenant_id=${TENANT}`);
  expect([why.status, why.body.error_code]).toEqual([404, "NOT_FOUND"]);
  const learning = await getJson(page, `learning/proposals?scope_level=brand&tenant_id=${OTHER_TENANT}&brand_id=${brand}`);
  expect([learning.status, learning.body.error_code]).toEqual([403, "SCOPE_DENIED"]);
  if (scopes.every((s) => s.brand_id)) {
    // a brand-scoped member never reaches another brand of its own client either
    const otherBrand = await getJson(page, `category-knowledge/executions/${UUID}/why?brand_id=${brand}-not-mine&tenant_id=${TENANT}`);
    expect([otherBrand.status, otherBrand.body.error_code]).toEqual([403, "SCOPE_DENIED"]);
  }
  expect(external).toEqual([]);
});

test("Content Command Center: the rows are this client's own backend records, labelled synthetic where the backend says so", async ({ page }) => {
  test.setTimeout(90_000);
  const external = await loopbackOnly(page);
  await page.goto("/content");
  await expect(page.getByTestId("content-table").or(page.getByTestId("content-empty"))).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId("connection-error")).toHaveCount(0);
  const list = await getJson(page, "content/items?limit=100");
  expect(list.status).toBe(200);
  const items = list.body.items as { content_id: string; tenant_id: string; status: string; synthetic: boolean }[];
  expect(items.every((i) => i.tenant_id === TENANT)).toBe(true); // the backend's scope, not a frontend filter
  test.skip(items.length === 0, "no content item for the default principal's client in the sandbox yet (start a production run first)");
  const byId = new Map(items.map((i) => [i.content_id, i]));
  const rows = page.getByTestId("content-row");
  await expect(rows.first()).toBeVisible({ timeout: 20_000 });
  const ids = await rows.evaluateAll((els) => els.map((e) => e.getAttribute("data-content-id") ?? ""));
  expect(ids.length).toBeGreaterThan(0);
  expect(ids.length).toBeLessThanOrEqual(25);
  for (const id of ids) {
    const it = byId.get(id);
    expect(it, `row ${id} is a record of this client`).toBeTruthy();
    const row = page.locator(`[data-testid=content-row][data-content-id="${id}"]`);
    if (it!.synthetic) await expect(row.locator(".badge", { hasText: /^synthetic$/ }).first(), id).toBeVisible();
  }
  // scheduled is never shown as published; nothing is published while live publishing is OFF
  for (const r of await page.locator("[data-testid=content-row][data-status=scheduled] [data-testid=content-row-status]").all()) await expect(r).not.toHaveClass(/badge-ok/);
  const pub = await getJson(page, "content/published");
  expect([pub.status, pub.body.live_publishing]).toEqual([200, "OFF"]);
  expect(external).toEqual([]);
});

test("Knowledge levels: the brand's niche selection is shown exactly as the backend holds it (or the backend's refusal)", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/intelligence/knowledge");
  const { tenant, brand } = await pageScope(page, "knowledge");
  expect(tenant).toBe(TENANT);
  test.skip(!brand, "no brand in the default principal's scope");
  const tax = await getJson(page, `clients/${tenant}/taxonomy`);
  const niches = await getJson(page, `clients/${tenant}/brands/${brand}/niches`);
  const refused = [tax, niches].find((r) => r.status !== 200);
  if (refused) {
    // the page shows the backend's own refusal for this principal, never data
    expect(refused.status).toBe(403);
    await expect(page.getByTestId("access-denied")).toContainText(String(refused.body.error_code), { timeout: 15_000 });
    await expect(page.getByTestId("knowledge-niches")).toHaveCount(0);
  } else {
    const selections = niches.body.selections as { node: { path_label?: string } | null; is_primary: boolean; usable: boolean }[];
    const shown = page.getByTestId("knowledge-niches");
    await expect(shown).toBeVisible({ timeout: 15_000 });
    if (selections.length === 0) {
      await expect(shown).toContainText("none selected (category knowledge does not reach this brand)");
    } else {
      await expect(shown.locator(".pill")).toHaveCount(selections.length);
      for (const s of selections) await expect(shown).toContainText(s.node?.path_label ?? "node not reported");
    }
    for (const level of ["shared", "client", "brand"]) await expect(page.getByTestId(`level-card-${level}`)).toBeVisible();
  }
  await expect(page.getByTestId("ld-label")).toContainText("real collectors, provider calls and publishing stay disabled");
  expect(external).toEqual([]);
});

test("Why this topic: the brand's latest execution shows the backend's references and rationale; an unknown id is not found", async ({ page }) => {
  test.setTimeout(90_000);
  const external = await loopbackOnly(page);
  await page.goto("/intelligence/why");
  const { tenant, brand } = await pageScope(page, "why");
  test.skip(!brand, "no brand in the default principal's scope");
  const runs = await getJson(page, "brain/executions?limit=50");
  test.skip(runs.status !== 200, `the execution list is not available to the default principal (HTTP ${runs.status})`);
  const latest = (runs.body.items as { execution_id: string; brand_id: string | null }[]).find((r) => r.brand_id === brand);
  test.skip(!latest, `no Central Brain execution for ${brand} in the sandbox yet (start a production run first)`);
  const id = latest!.execution_id;
  const why = await getJson(page, `category-knowledge/executions/${id}/why?brand_id=${brand}&tenant_id=${tenant}`);
  expect(why.status).toBe(200);
  const refs = why.body.references as { level: string; usage: string; title: string | null; synthetic: boolean }[];
  expect(refs.filter((r) => r.level === "shared").every((r) => r.title === null)).toBe(true); // never another client's text
  await page.goto(`/intelligence/why?execution_id=${id}`);
  const panel = page.getByTestId("why-panel");
  await expect(panel).toHaveAttribute("data-state", "OK", { timeout: 20_000 });
  await expect(panel).toHaveAttribute("data-references", String(refs.length));
  await expect(page.getByTestId("why-rationale")).toContainText(String(why.body.rationale_method));
  await expect(page.getByTestId("why-rationale")).toContainText(String(why.body.rationale).slice(0, 60));
  await expect(page.getByTestId("why-ref")).toHaveCount(refs.length);
  const levels = [...new Set(refs.map((r) => r.level))];
  await expect(page.getByTestId("why-group")).toHaveCount(levels.length);
  for (const lv of levels) {
    await expect(page.locator(`[data-testid=why-group][data-level=${lv}] [data-testid=why-ref]`)).toHaveCount(refs.filter((r) => r.level === lv).length);
  }
  if (why.body.selected) await expect(page.getByTestId("why-selected")).toBeVisible();
  else await expect(page.getByTestId("why-selected")).toHaveCount(0);
  await page.goto(`/intelligence/why?execution_id=${UUID}`);
  await expect(page.getByTestId("why-panel")).toHaveAttribute("data-state", "NOT_FOUND", { timeout: 20_000 });
  expect(external).toEqual([]);
});

test("Learning Center: the brand's proposals and flags are the backend's; fine-tuning and cross-client learning stay OFF", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/learning");
  const { tenant, brand } = await pageScope(page, "learning");
  test.skip(!brand, "no brand in the default principal's scope");
  const bench = await getJson(page, "learning/benchmark");
  expect([bench.status, bench.body.counts_as_evidence, bench.body.synthetic]).toEqual([200, false, true]);
  await expect(page.getByTestId("learning-benchmark-evidence")).toHaveText("NO", { timeout: 15_000 });
  const list = await getJson(page, `learning/proposals?scope_level=brand&tenant_id=${tenant}&brand_id=${brand}`);
  if (list.status !== 200) {
    expect(list.status).toBe(403);
    await expect(page.getByTestId("access-denied")).toContainText(String(list.body.error_code), { timeout: 15_000 });
  } else {
    expect([list.body.fine_tuning, list.body.cross_client_learning]).toEqual([false, false]);
    await expect(page.getByTestId("learning-fine-tuning")).toContainText("OFF", { timeout: 15_000 });
    await expect(page.getByTestId("learning-cross-client")).toContainText("OFF");
    const proposals = list.body.proposals as { proposal_id: string; status: string }[];
    if (proposals.length === 0) await expect(page.getByTestId("learning-empty")).toBeVisible();
    else {
      await expect(page.getByTestId("learning-row")).toHaveCount(proposals.length);
      for (const s of new Set(proposals.map((p) => p.status))) {
        await expect(page.locator(`[data-testid=learning-row][data-status=${s}]`)).toHaveCount(proposals.filter((p) => p.status === s).length);
      }
    }
  }
  expect(external).toEqual([]);
});

test("Intelligence Hub: opportunities as the backend scores them; the brand's own coverage reads 'not reported', never zero", async ({ page }) => {
  test.setTimeout(90_000);
  const external = await loopbackOnly(page);
  await page.goto("/intelligence");
  await expect(page.getByTestId("intelligence-toolbar").or(page.getByTestId("connection-error"))).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId("connection-error")).toHaveCount(0);
  // the hub shows the first brand the backend lists for this principal (pickBrand): the same brand here
  const brands = await getJson(page, "brands?limit=100");
  expect(brands.status).toBe(200);
  const brand = ((brands.body.items ?? []) as { brand_id: string }[])[0]?.brand_id;
  test.skip(!brand, "no brand in the default principal's scope");
  const opp = await getJson(page, `intelligence/opportunities?brand_id=${brand}&window_days=14`);
  expect(opp.status).toBe(200);
  await page.getByTestId("tab-opportunities").click();
  const panel = page.getByTestId("opportunities-panel");
  await expect(panel).toBeVisible({ timeout: 15_000 });
  const list = opp.body.opportunities as { label: string; own_count: number | null; synthetic: boolean }[];
  if (opp.body.own_coverage_basis === "not_reported") {
    await expect(panel).toContainText("own coverage is not reported", { timeout: 15_000 });
    expect(list.every((o) => o.own_count === null)).toBe(true); // missing data is "not reported", never zero
  }
  if (list.length === 0) await expect(panel).toContainText("No third-party research in this window.", { timeout: 15_000 });
  else {
    await expect(panel.getByTestId("opportunity")).toHaveCount(list.length, { timeout: 15_000 });
    for (const o of list) await expect(panel).toContainText(o.label);
    if (list.some((o) => o.synthetic)) await expect(panel.locator("h2")).toContainText(/synthetic/i);
  }
  expect(external).toEqual([]);
});
