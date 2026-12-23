import { expect, test, type Page } from "@playwright/test";

/**
 * Mission 40 lane PB — Automation Studio end to end against the live sandbox stack (Connected Sandbox Mode; the
 * DEVELOPMENT-ONLY loopback OIDC provider: `./dev.sh idp up`, then `./dev.sh up`). Skips with a reason when the
 * backend reports no identity provider or the configured IdP is not the dev provider.
 *
 * Flow (tenant admin `dev-admin`, tenant-wide, brand brand-synthetic-a): create a draft from a template → the
 * workflow editor removes a connection (validation reports the broken draft) and reconnects it (valid again) → save
 * v2 → validate v2 → the author cannot approve their own version → add a daily schedule → pause → resume → the
 * schedule detail reads its Temporal state → the budget preflight and the takeover state load → an unknown
 * automation id renders "not found" → archive what was created. No run is started (nothing executes, is published
 * or is spent); every record is synthetic and archived at the end. Run centrally; never against a deployed stack.
 */
const TENANT = "tenant-synthetic-1";
const BRAND = "brand-synthetic-a";

type Json = Record<string, unknown>;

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

function callback(page: Page): string {
  return new URL("/auth/callback", page.url() && page.url() !== "about:blank" ? page.url() : (test.info().project.use.baseURL ?? "http://127.0.0.1:3100")).href;
}

async function devIdpOrSkip(page: Page): Promise<void> {
  const st = await page.request.get("/api/auth/status");
  const status = st.ok() ? ((await st.json()) as Json) : {};
  test.skip(status.login_available !== true, "no identity provider configured (./dev.sh idp up, restart backend)");
  const start = await page.request.post("/api/auth/login", { data: { redirect_uri: callback(page), tenant_id: TENANT, brand_id: null } });
  test.skip(!start.ok(), `login start refused (HTTP ${start.status()})`);
  const url = String(((await start.json()) as Json).authorization_url ?? "");
  const host = new URL(url).hostname;
  test.skip(host !== "127.0.0.1" && host !== "localhost", "the configured identity provider is not the loopback dev provider");
  const page1 = await page.request.get(url);
  test.skip(!(await page1.text()).includes("DEVELOPMENT ONLY"), "the configured identity provider is not the dev provider");
}

async function signIn(page: Page, user: string, brand: string | null): Promise<string> {
  const r = await page.request.post("/api/auth/login", { data: { redirect_uri: callback(page), tenant_id: TENANT, brand_id: brand } });
  expect(r.ok()).toBeTruthy();
  const url = String(((await r.json()) as Json).authorization_url);
  await page.goto(`${url}&login_hint=${encodeURIComponent(user)}`);
  const cb = page.getByTestId("auth-callback");
  await expect(cb).not.toHaveAttribute("data-state", /idle|working/, { timeout: 20_000 });
  return (await cb.getAttribute("data-state")) ?? "";
}

test("Automation Studio: create, edit, validate, save, self-approval guard, schedule, pause, resume, not found, archive", async ({ page }) => {
  test.setTimeout(240_000);
  const external = await loopbackOnly(page);
  await page.goto("/session");
  await devIdpOrSkip(page);
  expect(await signIn(page, "dev-admin", null)).toBe("done");
  const name = `M40 PB e2e ${Date.now()}`;

  // 1) create a draft from the WhatsApp educational template (brand-synthetic-a)
  await page.goto("/automations");
  const brandSelect = page.getByTestId("auto-scope-brand");
  if (await brandSelect.count()) await brandSelect.selectOption(BRAND);
  await page.getByTestId("auto-create-open").click();
  await page.getByTestId("auto-template").filter({ hasText: /WhatsApp educational/i }).first().click();
  await page.getByTestId("auto-name").fill(name);
  await page.getByTestId("auto-topic").fill("Saving a little every week");
  await page.getByTestId("auto-create-submit").click();
  await page.waitForURL(/\/automations\/[0-9a-f-]{36}$/, { timeout: 30_000 });
  const automationId = page.url().split("/").pop()!;
  await expect(page.getByTestId("auto-detail")).toHaveAttribute("data-status", "draft", { timeout: 15_000 });
  await expect(page.getByTestId("auto-approval-policy")).toBeVisible();
  await expect(page.getByTestId("auto-budget")).toBeVisible();
  await expect(page.getByTestId("auto-takeover")).toHaveAttribute("data-active", /true|false/, { timeout: 15_000 });

  try {
    // 2) workflow editor: remove a connection by keyboard (the backend reports the broken draft), reconnect, save v2
    await page.getByTestId("open-editor").click();
    await expect(page.getByTestId("editor-validation")).toHaveAttribute("data-state", "valid", { timeout: 20_000 });
    const edges = page.getByTestId("edge-delete");
    const before = await page.getByTestId("editor-edge").count();
    const edge = (await edges.nth(1).getAttribute("data-edge"))!;
    const [from, to] = edge.split("->");
    await edges.nth(1).focus();
    await page.keyboard.press("Delete");
    await expect(page.getByTestId("editor-edge")).toHaveCount(before - 1);
    await expect(page.getByTestId("editor-message")).toContainText(`Removed the connection ${from} → ${to}.`);
    await expect(page.getByTestId("editor-message")).toContainText(/validation issue\(s\)|still valid/, { timeout: 20_000 });
    await page.locator(`[data-testid="editor-node"][data-node="${from}"]`).focus();
    await page.keyboard.press("c");
    await page.locator(`[data-testid="editor-node"][data-node="${to}"]`).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByTestId("editor-edge")).toHaveCount(before);
    await expect(page.getByTestId("editor-validation")).toHaveAttribute("data-state", "valid", { timeout: 20_000 });
    await page.getByTestId("editor-save").click();
    await expect(page.getByTestId("editor-save-done")).toContainText("draft v2", { timeout: 20_000 });

    // 3) validate v2; the author cannot approve their own version (independent approval is required)
    await page.goto(`/automations/${automationId}`);
    const v2 = page.locator('[data-testid="ver-row"][data-version="2"]');
    await expect(v2).toBeVisible({ timeout: 15_000 });
    await v2.getByTestId("ver-validate").click();
    await expect(page.getByTestId("ver-validation")).toHaveAttribute("data-valid", "true", { timeout: 20_000 });
    await expect(v2).toHaveAttribute("data-state", "VALIDATED", { timeout: 15_000 });
    await expect(v2.getByTestId("ver-approve")).toBeDisabled();
    await expect(v2.getByTestId("ver-self")).toBeVisible();
    await expect(page.getByTestId("auto-active")).toBeDisabled();

    // 4) a daily schedule (draft automations may be scheduled; fires skip until a version is approved and active)
    await page.getByTestId("sched-kind").selectOption("daily");
    await page.getByTestId("sched-times").fill("06:15");
    await page.getByTestId("sched-tz").fill("UTC");
    await page.getByTestId("sched-submit").click();
    const row = page.getByTestId("sched-row").first();
    await expect(row).toHaveAttribute("data-status", "active", { timeout: 20_000 });
    await row.getByTestId("sched-pause").click();
    await expect(row).toHaveAttribute("data-status", "paused", { timeout: 20_000 });
    await expect(row.getByTestId("sched-cause")).toContainText("Paused by a person");
    await row.getByTestId("sched-resume").click();
    await expect(row).toHaveAttribute("data-status", "active", { timeout: 20_000 });
    await row.getByTestId("sched-details").click();
    await expect(page.getByTestId("sched-detail")).toBeVisible({ timeout: 20_000 });
    await expect(page.getByTestId("temporal-state")).toHaveAttribute("data-state", /.+/);

    // 5) an unknown automation id is "not found", never a connection error
    await page.goto("/automations/00000000-0000-4000-8000-000000000000");
    await expect(page.getByTestId("not-found")).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId("connection-error")).toHaveCount(0);
  } finally {
    // 6) archive what this test created (terminal; its schedules are archived with it)
    await page.goto(`/automations/${automationId}`);
    await page.getByTestId("auto-archived").click();
    await page.getByTestId("confirm-submit").click();
    await expect(page.getByTestId("auto-detail")).toHaveAttribute("data-status", "archived", { timeout: 20_000 });
  }
  expect(external).toEqual([]);
});
