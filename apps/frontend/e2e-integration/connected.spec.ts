import { expect, test, type Page } from "@playwright/test";

/** Connected Sandbox Mode against the live local FastAPI backend (synthetic data). */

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

test("connected mode indicator and backend health on dashboard", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/");
  await expect(page.getByTestId("mode-indicator")).toContainText("Connected Sandbox Mode");
  await expect(page.getByTestId("offline-demo-indicator")).toHaveCount(0);
  await expect(page.getByTestId("loading-state")).toHaveCount(0, { timeout: 15_000 });
  const error = page.getByTestId("connection-error");
  expect(await error.count()).toBe(0);
  await expect(page.getByTestId("backend-health")).toContainText("database ok");
  await expect(page.getByTestId("backend-health")).toContainText("Temporal");
  await expect(page.getByTestId("actor-context")).toContainText("sandbox-operator");
  await expect(page.getByTestId("scope-validation")).toContainText("Access checked by the server");
  await expect(page.getByTestId("brand-list")).toContainText("Brand A (synthetic)");
  await expect(page.getByTestId("approvals-waiting")).toContainText(/\d+ waits? for a decision/);
  expect(external).toEqual([]);
});

test("connected platforms come from /sandbox/v1/channels (19 rows, live OFF)", async ({ page }) => {
  await page.goto("/platforms");
  await expect(page.getByTestId("mode-indicator")).toContainText("Connected Sandbox Mode");
  await expect(page.getByTestId("platform-row")).toHaveCount(19, { timeout: 15_000 });
  await expect(page.locator("[data-testid=platform-row][data-platform=whatsapp]")).toHaveCount(7);
  await expect(page.locator("[data-testid=platform-row][data-platform=youtube]")).toHaveCount(3);
  const live = page.getByTestId("live-publish-state"); // Mission 43: a statement on every row, no button that does nothing
  await expect(live).toHaveCount(19);
  for (const b of await live.all()) await expect(b).toHaveText(/Live OFF/);
});

test("connected approvals come from /sandbox/v1/approvals with HOLD signal", async ({ page }) => {
  await page.goto("/approvals");
  await expect(page.getByTestId("approval-row").first()).toBeVisible({ timeout: 15_000 });
  // The seeded queue has 3 items; drafts created in Content Studio add more.
  expect(await page.getByTestId("approval-row").count()).toBeGreaterThanOrEqual(3);
  // Mission 44: newest first, 25 on a page; the seeded signal is the oldest of the queue
  const signal = page.locator("[data-testid=approval-row][data-kind=signal]");
  const older = page.getByTestId("approvals-older");
  for (let i = 0; i < 40 && (await signal.count()) === 0 && (await older.isEnabled()); i++) {
    const first = await page.getByTestId("approval-row").first().innerText();
    await older.click();
    await expect.poll(async () => (await page.getByTestId("approval-row").first().innerText()) !== first, { timeout: 15_000 }).toBe(true);
  }
  await expect(signal).toHaveCount(1);
  await expect(signal.getByTestId("hold-badge")).toHaveText("HOLD");
  await expect(signal.getByTestId("approve-button")).toBeDisabled();
  await expect(signal.getByTestId("reject-button")).toBeDisabled();
  await expect(signal).toContainText("not approvable");
  // Decided items can never be decided again.
  for (const b of await page.locator("[data-testid=approval-row]:not([data-decision=PENDING]) [data-testid=approve-button]").all()) {
    await expect(b).toBeDisabled();
  }
});

test("sandbox approval needs explicit confirmation; cancel changes nothing", async ({ page }) => {
  await page.goto("/approvals");
  const pending = page.locator("[data-testid=approval-row][data-decision=PENDING][data-own=false]:not([data-kind=signal])");
  await expect(page.getByTestId("approval-row").first()).toBeVisible({ timeout: 15_000 });
  test.skip((await pending.count()) === 0, "no pending non-signal approval authored by someone else in the sandbox");
  const before = await page.locator("[data-testid=approval-row][data-decision=PENDING]").count();
  await pending.first().getByTestId("approve-button").click();
  const dialog = page.getByTestId("confirm-dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText("sandbox decision");
  await dialog.getByTestId("confirm-cancel").click();
  await expect(dialog).toHaveCount(0);
  await expect(page.locator("[data-testid=approval-row][data-decision=PENDING]")).toHaveCount(before);
  await expect(page.getByTestId("decision-result")).toHaveCount(0);
});

// Batch 4 lane A: separation of duties is enforced by the backend (SELF_APPROVAL for every subject); the console
// mirrors it so the author never gets an enabled approve/reject control for their own submission.
test("approvals: the author's own pending items cannot be decided by the author (R16-02)", async ({ page }) => {
  await page.goto("/approvals");
  await expect(page.getByTestId("approval-row").first()).toBeVisible({ timeout: 15_000 });
  const own = page.locator("[data-testid=approval-row][data-decision=PENDING][data-own=true]:not([data-kind=signal])");
  test.skip((await own.count()) === 0, "no pending approval authored by the current principal");
  for (const row of (await own.all()).slice(0, 5)) {
    await expect(row.getByTestId("approve-button")).toBeDisabled();
    await expect(row.getByTestId("reject-button")).toBeDisabled();
    await expect(row).toContainText("another approver decides about it");
  }
});

test("shell: primary navigation, no entry leads nowhere, live health indicator", async ({ page }) => {
  await page.goto("/");
  const nav = page.getByRole("navigation", { name: "Primary" });
  await nav.getByText("Team tools").click(); // Mission 44: the technical pages are folded away for the people of a client
  for (const name of ["Overview", "Content Studio", "Content Calendar", "Platforms & Channels", "Workflows", "Approvals", "Policy & Rights", "Context Handoffs", "Spend & Usage", "System Health"]) {
    await expect(nav.getByRole("link", { name })).toBeVisible();
  }
  // Batch 4: Analytics is implemented (/analytics), so it is a link now. Batch 6 lane G: Brand Memory is implemented
  // (/memory, read-only views of /sandbox/v1/memory/*).
  await expect(nav.getByRole("link", { name: "Analytics" })).toHaveAttribute("href", "/analytics");
  await expect(nav.getByRole("link", { name: "Brand Memory" })).toHaveAttribute("href", "/memory");
  // Mission 44: a client's menu has the real settings page and no entry that leads nowhere
  await expect(nav.getByRole("link", { name: "Content Settings" })).toHaveAttribute("href", "/settings/content");
  await expect(nav.locator(".is-planned")).toHaveCount(0);
  await expect(page.getByTestId("health-indicator")).toContainText("All systems operational", { timeout: 15_000 });
  await expect(page.getByTestId("operator-profile")).toContainText("sandbox-operator");
  for (const t of ["Production HOLD", "Live publishing OFF", "Paid usage OFF", "Spend cap ₹0", "Test files marked TEST FIXTURE", "Sandbox prototype"]) {
    await expect(page.getByTestId("safety-banner")).toContainText(t);
  }
});

test("dashboard sections render from live data", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("kpi-grid")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("pipeline")).toContainText("Publishing");
  await expect(page.getByTestId("platform-card-whatsapp")).toContainText("Configured");
  await expect(page.getByTestId("platform-card-youtube")).toBeVisible();
  await expect(page.getByTestId("approval-preview")).toBeVisible();
  await expect(page.getByTestId("recent-activity")).toBeVisible();
});

test("workflows and system health pages load from the backend", async ({ page }) => {
  await page.goto("/workflows");
  await expect(page.getByRole("heading", { name: "Agent roster" })).toBeVisible({ timeout: 15_000 });
  await page.goto("/health");
  await expect(page.getByTestId("health-services")).toContainText("database ok", { timeout: 15_000 });
  await expect(page.getByRole("heading", { name: "Audit chain" })).toBeVisible();
});

test("content studio runs the sandbox workflow and queues an approval", async ({ page }) => {
  test.setTimeout(90_000);
  await page.goto("/studio");
  await expect(page.getByTestId("generate-button")).toBeVisible({ timeout: 15_000 });
  const channel = page.getByLabel("Authorized channel");
  const options = await channel.locator("option").allTextContents();
  expect(options.length).toBe(10);
  for (const o of options) expect(o).toMatch(/^(WhatsApp|YouTube) channel \d$/);
  await page.getByLabel("Content topic").fill("Integration test topic (synthetic)");
  await page.getByLabel("Content brief").fill("Short synthetic brief for the sandbox workflow.");
  await page.getByTestId("generate-button").click();
  const result = page.getByTestId("studio-result");
  await expect(result).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("studio-draft")).not.toBeEmpty();
  await expect(page.getByTestId("studio-steps")).toContainText("Generate draft");
  await expect(result).toContainText("Submitted to the approval queue");
});

test("content studio runs Central Brain V1 (opt-in) and stops at human approval", async ({ page }) => {
  test.setTimeout(90_000);
  await page.goto("/studio");
  await expect(page.getByTestId("generate-button")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("engine-select").selectOption("central_brain");
  await page.getByLabel("Content topic").fill("Forex risk management");
  await page
    .getByLabel("Content brief")
    .fill("Create educational WhatsApp content explaining basic risk management in forex trading");
  await page.getByTestId("generate-button").click();
  const result = page.getByTestId("studio-result");
  await expect(result).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("studio-brain-info")).toContainText("W12");
  const steps = page.getByTestId("studio-steps");
  for (const s of ["Editorial brief", "Generate draft", "Adapt for channel", "Claims and compliance"]) {
    await expect(steps).toContainText(s);
  }
  await expect(page.getByTestId("studio-draft")).toContainText("Not financial advice");
  await expect(result).toContainText("Submitted to the approval queue");
});

test("content studio plans a YouTube Short with Central Brain W09 (manifest only) and stops at approval", async ({ page }) => {
  test.setTimeout(90_000);
  await page.goto("/studio");
  await expect(page.getByTestId("generate-button")).toBeVisible({ timeout: 15_000 });
  await page.getByLabel("Authorized channel").selectOption({ label: "YouTube channel 1" });
  await page.getByTestId("engine-select").selectOption("central_brain");
  await page.getByLabel("Content topic").fill("Forex risk management");
  await page.getByLabel("Content brief").fill("Create an educational YouTube short explaining basic risk management in forex trading");
  await page.getByTestId("generate-button").click();
  const result = page.getByTestId("studio-result");
  await expect(result).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("studio-brain-info")).toContainText("W09");
  const steps = page.getByTestId("studio-steps");
  for (const s of ["Short script", "Storyboard", "Shorts cut", "Captions qa", "Cover variants", "Metadata candidate", "Creative qa"]) {
    await expect(steps).toContainText(s);
  }
  const pkg = page.getByTestId("studio-short-package");
  await expect(pkg).toContainText("not rendered");
  await expect(pkg).toContainText("Render manifest");
  await expect(page.getByTestId("studio-draft")).toContainText("Not financial advice");
  await expect(result).toContainText("Submitted to the approval queue");
});

test("content studio plans a W08 long-form video: holds when knowledge is thin, never invents (W08)", async ({ page }) => {
  test.setTimeout(90_000);
  await page.goto("/studio");
  await expect(page.getByTestId("generate-button")).toBeVisible({ timeout: 15_000 });
  await page.getByLabel("Authorized channel").selectOption({ label: "YouTube channel 1" });
  await page.getByTestId("engine-select").selectOption("central_brain");
  await page.getByLabel("Content format").selectOption("long_video");
  await page.getByLabel("Content topic").fill("Forex risk management");
  await page.getByLabel("Content brief").fill("Create an educational YouTube video explaining basic risk management in forex trading");
  await page.getByTestId("generate-button").click();
  const result = page.getByTestId("studio-result");
  await expect(result).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("studio-brain-info")).toContainText("W08");
  await expect(page.getByTestId("studio-steps")).toContainText("Chapter script");
  // The 5-item seed pack is too thin for three chapters: the script step holds. A brand with fuller
  // approved knowledge reaches the approval queue with a chapter list instead. Both are honest outcomes.
  await expect(result).toContainText(/nothing is invented|Submitted to the approval queue/);
  if (await page.getByTestId("studio-long-package").count()) {
    await expect(page.getByTestId("studio-chapters")).toContainText("0:00");
    await expect(page.getByTestId("studio-long-package")).toContainText("not rendered");
  }
});

test("content studio plans a W10 WhatsApp carousel (specifications only) and stops at approval", async ({ page }) => {
  test.setTimeout(90_000);
  await page.goto("/studio");
  await expect(page.getByTestId("generate-button")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("engine-select").selectOption("central_brain");
  await page.getByLabel("Content format").selectOption("carousel");
  await page.getByLabel("Content topic").fill("Forex risk management");
  await page.getByLabel("Content brief").fill("Create educational WhatsApp content explaining basic risk management in forex trading");
  await page.getByTestId("generate-button").click();
  const result = page.getByTestId("studio-result");
  await expect(result).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("studio-brain-info")).toContainText("W10");
  const steps = page.getByTestId("studio-steps");
  for (const s of ["Visual concept", "Copy deck", "Design spec", "Accessibility qa", "Adapt for channel", "Claims and compliance"]) {
    await expect(steps).toContainText(s);
  }
  const pkg = page.getByTestId("creative-package");
  await expect(pkg).toContainText("specifications only, not rendered");
  await expect(page.getByTestId("creative-wireframe").first()).toBeVisible();
  await expect(page.getByTestId("studio-draft")).toContainText("Not financial advice");
  await expect(result).toContainText("Submitted to the approval queue");
});

test("policy page: an entitlement request is held and writes no policy version (W26)", async ({ page }) => {
  // Runs against the persistent sandbox DB, where policy versions are append-only: this test only takes the
  // HELD path (enabling a platform is never applied), so it never adds a version.
  test.setTimeout(60_000);
  const external = await loopbackOnly(page);
  await page.goto("/policy");
  await expect(page.getByTestId("policy-current")).toBeVisible({ timeout: 15_000 });
  const before = (await page.getByTestId("kpi-policy-version").textContent()) ?? ""; // same text form as toHaveText
  await page.getByTestId("policy-summary").fill("Request to enable YouTube publishing");
  await page.getByTestId("policy-source").fill("manual:e2e-entitlement-request");
  await page.getByTestId("policy-rule-kind").first().selectOption("platform_enabled");
  await page.getByTestId("policy-rule-platform").first().selectOption("youtube");
  await page.getByTestId("policy-submit").click();
  const result = page.getByTestId("policy-result");
  await expect(result).toHaveAttribute("data-status", "HELD", { timeout: 45_000 });
  await expect(result).toContainText("entitlement");
  await expect(result).toContainText("No policy version was written");
  await expect(page.getByTestId("kpi-policy-version")).toHaveText(before);
  expect(external).toEqual([]);
});

test("handoffs page: an unknown subject is held before any task record is written (W20)", async ({ page }) => {
  // Runs against the persistent sandbox DB, where task records are append-only: this test only takes the
  // HELD path (missing mandatory context, R09-02), so it never adds a record or an approval.
  test.setTimeout(60_000);
  const external = await loopbackOnly(page);
  await page.goto("/handoffs");
  await expect(page.getByTestId("handoff-form")).toBeVisible({ timeout: 15_000 });
  const before = (await page.getByTestId("kpi-handoffs-pending").textContent()) ?? ""; // same text form as toHaveText
  await page.getByTestId("handoff-kind").selectOption("execution");
  await page.getByTestId("handoff-subject").fill("00000000-0000-4000-8000-000000000000");
  await page.getByTestId("handoff-purpose").fill("e2e: hand off a run that does not exist");
  await page.getByTestId("handoff-submit").click();
  const result = page.getByTestId("handoff-result");
  await expect(result).toHaveAttribute("data-status", "HELD", { timeout: 45_000 });
  await expect(result).toContainText("R09-02");
  await expect(result).toContainText("No task record was written");
  await expect(page.getByTestId("kpi-handoffs-pending")).toHaveText(before);
  expect(external).toEqual([]);
});

async function openEvidenceForBrandAWhatsApp(page: Page) {
  await page.goto("/evidence");
  await expect(page.getByTestId("evidence-form")).toBeVisible({ timeout: 15_000 });
  const brand = page.getByTestId("evidence-brand");
  if (await brand.count()) {
    await brand.selectOption("brand-synthetic-a");
    await expect(page.getByTestId("evidence-form")).toBeVisible({ timeout: 15_000 });
  }
  await page.getByTestId("evidence-channel").selectOption("brand-synthetic-a-whatsapp-1");
  await expect(page.getByTestId("evidence-definitions")).toHaveAttribute("data-platform", "whatsapp", { timeout: 15_000 });
}

test("evidence page: a scrape claim is blocked at step 1 and writes no snapshot or approval (W04)", async ({ page }) => {
  // HELD path only: nothing is added to the persistent sandbox DB's approval queue.
  test.setTimeout(60_000);
  const external = await loopbackOnly(page);
  await openEvidenceForBrandAWhatsApp(page);
  const before = (await page.getByTestId("kpi-evidence-pending").textContent()) ?? ""; // same text form as toHaveText
  await page.getByTestId("evidence-method-select").selectOption("scrape");
  await page.getByTestId("evidence-source").fill("e2e: scraped page (must be refused)");
  await page.locator("[data-testid=evidence-obs-row][data-metric=views]").getByTestId("evidence-obs-value").fill("100");
  await page.getByTestId("evidence-review").click();
  const dialog = page.getByTestId("confirm-dialog");
  await expect(dialog).toContainText("scraping is never permitted");
  await dialog.getByTestId("confirm-submit").click();
  const result = page.getByTestId("evidence-result");
  await expect(result).toHaveAttribute("data-status", "HELD", { timeout: 45_000 });
  await expect(result).toHaveAttribute("data-decision", "BLOCK");
  await expect(result).toContainText("scraping");
  await expect(result).toContainText("No snapshot or approval was written");
  await expect(page.getByTestId("kpi-evidence-pending")).toHaveText(before);
  expect(external).toEqual([]);
});

test("evidence page: a manual WhatsApp reading becomes a snapshot pending human approval, labelled manual (W04)", async ({ page }) => {
  // Adds one PENDING sandbox approval of a synthetic snapshot (like the Content Studio tests); nothing is published.
  test.setTimeout(60_000);
  const external = await loopbackOnly(page);
  await openEvidenceForBrandAWhatsApp(page);
  await page.getByTestId("evidence-method-select").selectOption("native_ui_reading");
  await page.getByTestId("evidence-source").fill("e2e: channel insights screen, read by the account owner");
  await page.locator("[data-testid=evidence-obs-row][data-metric=views]").getByTestId("evidence-obs-value").fill("1520");
  // followers, posts_published and reactions stay empty: filed as missing, never zero
  await page.getByTestId("evidence-review").click();
  const dialog = page.getByTestId("confirm-dialog");
  await expect(dialog.getByTestId("evidence-review-obs")).toContainText("Followers: MISSING (not zero)");
  await dialog.getByTestId("confirm-submit").click();
  const result = page.getByTestId("evidence-result");
  await expect(result).toHaveAttribute("data-status", "AWAITING_APPROVAL", { timeout: 45_000 });
  await expect(result).toHaveAttribute("data-decision", "ALLOW");
  await expect(result).toContainText("Pending human approval");
  await expect(result).toContainText("not live API data");
  await expect(result).toContainText("Nothing was fetched, scraped or published");
  await expect(result.locator("[data-testid=evidence-entry][data-status=COVERED_MANUAL]")).toHaveCount(1);
  await expect(result.locator("[data-testid=evidence-entry][data-status=MISSING]").first()).toContainText("MISSING (not zero)");
  await expect(result.getByRole("link", { name: /Approvals/ })).toBeVisible();
  await expect(page.locator("[data-testid=evidence-row][data-status=AWAITING_APPROVAL]").first()).toBeVisible({ timeout: 15_000 });
  expect(external).toEqual([]);
});

test("connected spend page shows cap 0 and synthetic provider rows", async ({ page }) => {
  await page.goto("/spend");
  await expect(page.getByTestId("spend-cap")).toContainText("0 INR", { timeout: 15_000 });
  await expect(page.getByTestId("real-calls")).toHaveText("ALL DENIED");
  await expect(page.getByTestId("provider-row")).toHaveCount(2);
  await expect(page.getByRole("table").getByTestId("synthetic-label")).toHaveCount(2);
});

test("content calendar loads real channels, config and entries (publishing blocked)", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/calendar");
  await expect(page.getByTestId("config-row")).toHaveCount(10, { timeout: 15_000 });
  await expect(page.locator("[data-testid=config-row][data-platform=whatsapp]")).toHaveCount(7);
  await expect(page.locator("[data-testid=config-row][data-platform=youtube]")).toHaveCount(3);
  expect(await page.getByTestId("calendar-channel-row").count()).toBeLessThanOrEqual(10); // Mission 44: empty channels are folded
  await page.getByTestId("calendar-all").check();
  await expect(page.getByTestId("calendar-channel-row")).toHaveCount(10);
  await expect(page.getByTestId("kpi-prepared")).toContainText("Prepared — not published");
  await expect(page.locator("main")).toContainText("A prepared schedule is never sent");
  await expect(page.getByTestId("live-publish-control")).toHaveCount(0);
  await expect(page.getByTestId("connection-error")).toHaveCount(0);
  // No entry is ever labelled as published.
  for (const b of await page.getByTestId("calendar-entry").all()) {
    expect((await b.getAttribute("data-status")) ?? "").not.toMatch(/PUBLISHED/);
  }
  expect(external).toEqual([]);
});

test("content calendar proposes a W05 plan and shows the honest outcome", async ({ page }) => {
  await page.goto("/calendar");
  await expect(page.getByTestId("config-row")).toHaveCount(10, { timeout: 15_000 });
  await expect(page.getByTestId("plan-button")).toBeDisabled(); // this brand has two pages: a person says for which the plan is
  await page.getByTestId("plan-page").selectOption("property-synthetic-a1");
  await page.getByTestId("plan-button").click();
  const outcome = page.getByTestId("calendar-outcome");
  await expect(outcome).toBeVisible({ timeout: 60_000 });
  await expect(outcome).toHaveAttribute("data-workflow", "W05"); // the page itself names no code
  // First run proposes entries pending one human approval; once every slot or topic is taken the
  // planner HOLDs instead of inventing topics. Both are honest outcomes on a persistent sandbox.
  const text = (await outcome.innerText()).toUpperCase();
  expect(text.includes("AWAITING APPROVAL") || text.includes("HELD")).toBe(true);
  if (text.includes("AWAITING APPROVAL")) {
    await expect(outcome).toContainText("entries proposed");
    const proposed = page.locator("[data-testid=calendar-entry][data-status=PROPOSED]");
    await expect(proposed.first()).toBeVisible({ timeout: 15_000 });
    await proposed.first().click();
    await expect(page.getByTestId("calendar-detail")).toHaveAttribute("data-status", "PROPOSED");
    await expect(page.getByTestId("calendar-detail")).toContainText("Waiting for the portfolio approval");
    await expect(page.getByTestId("generate-button")).toHaveCount(0); // drafting needs the approval first
  }
});

test("backend unavailable shows visible connection error with retry (no mock fallback)", async ({ page }) => {
  await page.route("**/api/sandbox/**", (route) => route.abort());
  await page.goto("/platforms");
  await expect(page.getByTestId("connection-error")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("connection-error")).toContainText("Connection error");
  await expect(page.getByTestId("retry-button")).toBeVisible();
  // No mock rows are shown when the backend call fails.
  await expect(page.getByTestId("platform-row")).toHaveCount(0);
  await page.unroute("**/api/sandbox/**");
  await page.getByTestId("retry-button").click();
  await expect(page.getByTestId("platform-row")).toHaveCount(19, { timeout: 15_000 });
});

test("backend token is not exposed in the browser DOM or page source", async ({ page }) => {
  const token = process.env.BN_SANDBOX_API_TOKEN;
  test.skip(!token, "BN_SANDBOX_API_TOKEN not passed to the test process");
  const res = await page.goto("/");
  const html = (await res?.text()) ?? "";
  const dom = await page.locator("body").innerHTML();
  expect(html.includes(token!)).toBe(false);
  expect(dom.includes(token!)).toBe(false);
});

// ---- W07 / W21 / W22 / W23 operational consoles (Batch 2, Lane F) ----------------------------------
for (const [path, ready] of [
  ["/think-tank", "think-tank-pool"],
  ["/prompts", "kpi-w21-pending"],
  ["/factory", "w22-roles"],
  ["/security", "w23-controls"],
] as const) {
  test(`${path}: loads from the backend, every response passes the wire contract, no offline samples`, async ({ page }) => {
    const external = await loopbackOnly(page);
    await page.goto(path);
    await expect(page.getByTestId("mode-indicator")).toContainText("Connected Sandbox Mode");
    await expect(page.getByTestId(ready)).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId("connection-error")).toHaveCount(0); // a WIRE_CONTRACT violation renders this
    await expect(page.getByTestId("offline-sample-notice")).toHaveCount(0);
    await expect(page.locator("body")).not.toContainText("vault://"); // references are shown as fingerprints only
    await expect(page.getByRole("button", { name: /approve/i })).toHaveCount(0); // decisions only in Approvals
    for (const link of await page.getByTestId("approval-link").all()) {
      const state = await link.getAttribute("data-state");
      if (state === "PENDING") await expect(link.getByRole("link", { name: "Open Approvals" })).toHaveAttribute("href", "/approvals");
    }
    expect(external).toEqual([]);
  });
}

test("think tank: a session with only a guaranteed-results option is held and creates no approval (W07)", async ({ page }) => {
  await page.goto("/think-tank");
  await expect(page.getByTestId("think-tank-form")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("tt-question").fill("e2e: should the next campaign promise results?");
  await page.getByTestId("tt-criterion").fill("compliant direction");
  await page.getByTestId("tt-option-1-title").fill("Guaranteed results challenge");
  await page.getByTestId("tt-option-1-summary").fill("A guaranteed system that always wins (must be blocked)");
  await page.getByTestId("tt-submit").click();
  const result = page.getByTestId("tt-result");
  await expect(result).toBeVisible({ timeout: 60_000 });
  await expect(result).toHaveAttribute("data-status", "HELD");
  await expect(result).toContainText("No approval was created");
  const held = page.locator("[data-testid=think-tank-session][data-status=HELD]").first();
  await expect(held).toBeVisible({ timeout: 15_000 });
  await expect(held.getByTestId("approval-link")).toHaveAttribute("data-state", "none");
  await expect(held.getByTestId("execution-step").first()).toContainText("Step 1");
});

// ---- W19 decision cockpit (Batch 2, Lane D) -------------------------------------------------------------
test("cockpit: scoped measures from recorded rows, cards only link to human decisions (W19)", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/cockpit");
  await expect(page.getByTestId("mode-indicator")).toContainText("Connected Sandbox Mode");
  await expect(page.getByTestId("cockpit-measures")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("connection-error")).toHaveCount(0); // a WIRE_CONTRACT violation renders this
  await expect(page.getByTestId("cockpit-demo")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /approve/i })).toHaveCount(0); // decisions only in Approvals
  await expect(page.getByTestId("cockpit-prepare-button")).toBeEnabled();
  expect(external).toEqual([]);
});

// ---- W01 / W06 / W11 / W24 consoles and the W21 / W22 / W23 forms (Batch 3, Lane D) ---------------------
for (const [path, ready] of [
  ["/onboarding", "w01-gates"],
  ["/pipeline", "w06-form"],
  ["/articles", "w11-rules"],
  ["/recovery", "w24-controls"],
] as const) {
  test(`${path}: loads from the backend, every response passes the wire contract, no offline samples`, async ({ page }) => {
    const external = await loopbackOnly(page);
    await page.goto(path);
    await expect(page.getByTestId("mode-indicator")).toContainText("Connected Sandbox Mode");
    await expect(page.getByTestId(ready)).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId("connection-error")).toHaveCount(0); // a WIRE_CONTRACT violation renders this
    await expect(page.getByTestId("offline-sample-notice")).toHaveCount(0);
    await expect(page.locator("body")).not.toContainText("vault://");
    await expect(page.getByRole("button", { name: /approve|activate/i })).toHaveCount(0); // decisions only in Approvals
    for (const link of await page.getByTestId("approval-link").all()) {
      const state = await link.getAttribute("data-state");
      if (state === "PENDING") await expect(link.getByRole("link", { name: "Open Approvals" })).toHaveAttribute("href", "/approvals");
    }
    expect(external).toEqual([]);
  });
}

/** A submitted run is shown exactly as returned: pending a human other than the requester, or stopped with no approval. */
async function expectHonestOutcome(page: Page, testId: string) {
  const result = page.getByTestId(testId);
  await expect(result).toBeVisible({ timeout: 60_000 });
  const link = result.getByTestId("approval-link");
  const state = await link.getAttribute("data-state");
  expect(["PENDING", "none"]).toContain(state);
  if (state === "PENDING") {
    await expect(result).toHaveAttribute("data-status", "AWAITING_APPROVAL");
    await expect(link.getByRole("link", { name: "Open Approvals" })).toHaveAttribute("href", "/approvals");
    await expect(result.getByTestId("requester-notice")).toContainText("SELF_APPROVAL");
  } else {
    await expect(result).toContainText("No approval was created");
  }
  await expect(page.getByRole("button", { name: /approve|activate/i })).toHaveCount(0);
  return result.getAttribute("data-execution-id");
}

test("onboarding: a W01 run is submitted through the BFF and ends pending a human or held (W01)", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/onboarding");
  await expect(page.getByTestId("w01-form")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("w01-submit")).toBeDisabled(); // client-side validation mirrors the backend
  await page.getByTestId("w01-niche").fill("e2e sample niche");
  await page.getByTestId("w01-description").fill("e2e: onboarding proposal for the synthetic brand");
  await page.getByTestId("w01-obj-1-metric").fill("weekly prepared drafts");
  await page.getByTestId("w01-obj-1-target").fill("3");
  await page.getByTestId("w01-obj-1-unit").fill("drafts");
  await page.getByTestId("w01-obj-1-horizon").fill("30");
  await expect(page.getByTestId("w01-submit")).toBeEnabled();
  await page.getByTestId("w01-submit").click();
  const id = await expectHonestOutcome(page, "w01-result");
  await expect(page.locator(`[data-testid=w01-run][data-execution-id="${id}"]`)).toBeVisible({ timeout: 15_000 });
  await expect(page.locator(`[data-testid=w01-run][data-execution-id="${id}"]`)).toContainText("memory written: no");
  expect(external).toEqual([]);
});

test("articles: a W11 request without approved knowledge is shown honestly, never published (W11)", async ({ page }) => {
  await page.goto("/articles");
  await expect(page.getByTestId("w11-form")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("w11-title").fill("e2e resource specification");
  await page.getByTestId("w11-purpose").fill("e2e: explain a topic that no existing article covers");
  await page.getByTestId("w11-audience").fill("synthetic audience");
  await page.getByTestId("w11-keyword").fill("sample topic");
  await page.getByTestId("w11-submit").click();
  const id = await expectHonestOutcome(page, "w11-result");
  const card = page.locator(`[data-testid=w11-run][data-execution-id="${id}"]`);
  await expect(card).toBeVisible({ timeout: 15_000 });
  await expect(card.getByTestId("w11-indexing")).toContainText("website publishing disabled");
});

test("pipeline: an unknown calendar entry is refused with a visible error and no run (W06)", async ({ page }) => {
  await page.goto("/pipeline");
  await expect(page.getByTestId("w06-form")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("w06-entry").fill("e2e-no-such-entry");
  await page.getByTestId("w06-submit").click();
  await expect(page.getByTestId("w06-form")).toContainText("NOT_FOUND", { timeout: 30_000 });
  await expect(page.getByTestId("w06-result")).toHaveCount(0);
  // Scheduling preparation is offered only on a run a human approved (GO).
  for (const run of await page.getByTestId("w06-run").all()) {
    const state = await run.getByTestId("w06-schedule-state").getAttribute("data-state");
    if (state !== "APPROVED") await expect(run.getByTestId("w06-schedule-button")).toHaveCount(0);
  }
});

test("recovery: client validation blocks a malformed subject; a well-formed unknown subject is not resumed (W24)", async ({ page }) => {
  await page.goto("/recovery");
  await expect(page.getByTestId("w24-form")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("w24-subject").fill("not-a-uuid");
  await expect(page.getByTestId("w24-submit")).toBeDisabled();
  await expect(page.getByTestId("w24-form-errors")).toContainText("Subject execution ID");
  await page.getByTestId("w24-subject").fill("00000000-0000-4000-8000-00000000e2e0");
  await expect(page.getByTestId("w24-submit")).toBeEnabled();
  await page.getByTestId("w24-submit").click();
  // Either the backend refuses the unknown subject (error notice) or it records a run with no approval.
  const outcome = page.getByTestId("w24-result").or(page.getByTestId("w24-form").locator(".notice.bad"));
  await expect(outcome.first()).toBeVisible({ timeout: 60_000 });
  if (await page.getByTestId("w24-result").count()) {
    await expect(page.getByTestId("w24-result").getByTestId("approval-link")).toHaveAttribute("data-state", "none");
  }
  await expect(page.getByTestId("w24-resume-button")).toHaveCount(await page.locator("[data-testid=w24-resume-state][data-state=APPROVED]").count());
});

test("security: a W23 event asking for publish is denied and logged; the vault reference is never echoed (W23)", async ({ page }) => {
  await page.goto("/security");
  await expect(page.getByTestId("w23-form")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("w23-event").selectOption("access_change");
  // The connector field is a free-text input until /channels has loaded; wait for the channel select (race fix).
  await expect(page.locator('select[data-testid="w23-connector"]')).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("w23-connector").selectOption("property-synthetic-a1"); // a real channel of the brand (from /channels)
  await page.getByTestId("w23-grantee").fill("A29");
  await page.getByRole("checkbox", { name: /^Publish/ }).check();
  await page.getByTestId("w23-description").fill("e2e: request publish access (must be refused)");
  await page.getByTestId("w23-submit").click();
  const id = await expectHonestOutcome(page, "w23-result");
  expect(id).toBeTruthy();
  await expect(page.locator("body")).not.toContainText("vault://");
});

for (const [path, form, submit] of [
  ["/prompts", "w21-form", "w21-submit"],
  ["/factory", "w22-form", "w22-submit"],
] as const) {
  test(`${path}: the submission form validates client-side before anything is sent`, async ({ page }) => {
    await page.goto(path);
    await expect(page.getByTestId(form)).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId(submit)).toBeDisabled();
    await expect(page.getByTestId(`${form}-errors`)).toBeVisible();
    await expect(page.getByRole("button", { name: /approve|activate/i })).toHaveCount(0);
  });
}

// Batch 5 lane D ---------------------------------------------------------------------------------------------
test("research: a synthetic W03 signal submission ends PENDING a human or HELD with an honest reason (W03)", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/research");
  await expect(page.getByTestId("research-connectors")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("research-connectors")).toHaveAttribute("data-real-enabled", "false");
  for (const r of await page.locator('[data-testid="research-connector"][data-kind="real"]').all()) await expect(r).toHaveAttribute("data-admitted", "false");
  const tag = Date.now().toString(36);
  await page.getByTestId("w03-signals").locator('input[data-field="signal_id"]').first().fill(`sig-e2e-${tag}`);
  await expect(page.getByTestId("w03-submit")).toBeEnabled();
  await page.getByTestId("w03-submit").click();
  const result = page.getByTestId("w03-result");
  await expect(result).toBeVisible({ timeout: 60_000 });
  expect(["AWAITING_APPROVAL", "HELD"]).toContain(await result.getAttribute("data-status"));
  if ((await result.getAttribute("data-status")) === "HELD") {
    expect(["CONFLICTING_EVIDENCE", "PENDING_EVIDENCE", "NO_CANDIDATE_SIGNAL"]).toContain(await page.getByTestId("w03-result-detail").getAttribute("data-failure-code"));
  }
  await expect(page.getByRole("button", { name: /approve|publish|enable|dispatch/i })).toHaveCount(0);
  expect(external).toEqual([]);
});

test("research: a W02 backfill with no authorization basis is HELD SOURCE_NOT_AUTHORIZED and routed to W04 (W02)", async ({ page }) => {
  await page.goto("/research");
  await expect(page.getByTestId("w02-form")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("w02-sources").locator('select[data-field="authorization"]').first().selectOption("none");
  await page.getByTestId("w02-submit").click();
  const result = page.getByTestId("w02-result");
  await expect(result).toBeVisible({ timeout: 60_000 });
  await expect(result).toHaveAttribute("data-status", "HELD");
  await expect(page.getByTestId("w02-result-detail")).toHaveAttribute("data-failure-code", "SOURCE_NOT_AUTHORIZED");
  await expect(page.getByTestId("w02-result-detail")).toContainText("W04");
});

test("usage: a synthetic W29 usage line is recorded; a non-synthetic non-zero line is blocked client-side (W29)", async ({ page }) => {
  await page.goto("/usage");
  await expect(page.getByTestId("w29-record-form")).toBeVisible({ timeout: 15_000 });
  const form = page.getByTestId("w29-record-form");
  await form.getByLabel("Request id").fill(`req-e2e-${Date.now().toString(36)}`);
  await page.getByTestId("w29-record-submit").click();
  const result = page.getByTestId("w29-record-result");
  await expect(result).toBeVisible({ timeout: 30_000 });
  await expect(result).toHaveAttribute("data-synthetic", "true");
  await page.getByTestId("w29-form-source").selectOption("RECORDED_EXPORT");
  await page.getByTestId("w29-form-synthetic").uncheck();
  await expect(page.getByTestId("w29-record-submit")).toBeDisabled();
  await expect(page.getByTestId("w29-record-form-errors")).toContainText("REAL_SPEND_DENIED");
  await expect(page.locator("main").getByRole("button", { name: /charge|bill|top.?up|activate|approve|pay|purchase/i })).toHaveCount(0);
});

test("providers: read-only readiness shows real execution DISABLED, or an honest not-available state", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/providers");
  const ready = page.getByTestId("real-execution").or(page.getByTestId("providers-unavailable"));
  await expect(ready.first()).toBeVisible({ timeout: 15_000 });
  if (await page.getByTestId("real-execution").count()) {
    await expect(page.getByTestId("real-execution")).toHaveAttribute("data-state", "DISABLED");
    // Every REAL provider has approved cap 0; a mock cap is synthetic sandbox credits and must be labelled SYNTHETIC.
    const real = page.locator('[data-testid="provider-row"][data-kind="real"]');
    expect(await real.count()).toBeGreaterThan(0);
    for (const r of await real.all()) await expect(r.getByTestId("provider-cap")).toHaveAttribute("data-state", "ZERO");
    for (const r of await page.locator('[data-testid="provider-row"][data-kind="mock"]').all())
      await expect(r.getByTestId("provider-cap")).toHaveAttribute("data-state", "SYNTHETIC");
  }
  await expect(page.locator("main").locator("button:not(:has-text('Refresh')), input, select, textarea")).toHaveCount(0);
  expect(external).toEqual([]);
});

// ---- Batch 7 lane G: authenticated shell, workflow run tracking, Central Brain plan, approver MFA notice, media ----

test("shell: sign-in state comes from /auth/v1/session; signed out shows the Sign-in status link, never a token", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/");
  const profile = page.getByTestId("operator-profile");
  await expect(profile).not.toHaveAttribute("data-signin", "CHECKING", { timeout: 15_000 });
  const state = await profile.getAttribute("data-signin");
  expect(["SIGNED_IN", "SIGNED_OUT", "UNAVAILABLE"]).toContain(state);
  if (state === "SIGNED_IN") {
    await expect(page.getByTestId("shell-sign-out")).toBeEnabled();
    await expect(profile).toContainText("signed in");
  } else {
    await expect(page.getByTestId("shell-sign-out")).toHaveCount(0);
    await expect(page.getByTestId("shell-signin-status")).toHaveAttribute("href", "/session");
    // The sandbox dev principal is still shown from /sandbox/v1/context.
    await expect(profile).toContainText("sandbox-operator");
  }
  expect(await page.content()).not.toMatch(/access_token|id_token/i);
  expect(external).toEqual([]);
});

test("session: the auth panel reads /auth/v1/status and /auth/v1/session (signed out or signed in, never an error)", async ({ page }) => {
  await page.goto("/session");
  await expect(page.getByTestId("session-auth")).toBeVisible({ timeout: 15_000 });
  const s = page.getByTestId("auth-session");
  await expect(s).toBeVisible({ timeout: 15_000 });
  expect(["SIGNED_IN", "SIGNED_OUT", "UNAVAILABLE"]).toContain(await s.getAttribute("data-state"));
  if ((await s.getAttribute("data-state")) === "SIGNED_IN") {
    expect(["VERIFIED", "NOT_VERIFIED", "UNKNOWN"]).toContain(await page.getByTestId("auth-mfa").getAttribute("data-state"));
    await expect(page.getByTestId("auth-sign-out")).toBeEnabled();
  } else {
    await expect(page.getByTestId("auth-sign-out")).toBeDisabled();
  }
});

test("approvals: an approver MFA / sign-in notice is shown from the browser session", async ({ page }) => {
  await page.goto("/approvals");
  await expect(page.getByTestId("approval-row").first()).toBeVisible({ timeout: 15_000 });
  const n = page.getByTestId("approver-mfa-notice");
  await expect(n).toBeVisible({ timeout: 15_000 });
  expect(["SIGNED_OUT", "UNAVAILABLE", "VERIFIED", "NOT_VERIFIED", "UNKNOWN"]).toContain(await n.getAttribute("data-state"));
});

test("runs: /runs lists Central Brain executions and W13/W15/W31-W34 runs from the backend (no connection error)", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/runs");
  await expect(page.getByTestId("runs")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("connection-error")).toHaveCount(0);
  await expect(page.getByTestId("runs-brain")).toBeVisible();
  for (const wf of ["W13", "W15", "W31", "W32", "W33", "W34"]) {
    await page.getByTestId("evidence-workflow-select").selectOption(wf);
    await expect(page.getByTestId("evidence-form")).toHaveAttribute("data-workflow", wf);
    await expect(page.getByTestId("evidence-run").or(page.getByTestId("evidence-empty")).first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId("connection-error")).toHaveCount(0);
  }
  expect(external).toEqual([]);
});

test("runs: a W34 run starts through the BFF and ends pending a human or HELD; nothing applied (W34)", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/runs");
  await expect(page.getByTestId("evidence-form")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("evidence-workflow-select").selectOption("W34");
  await page.getByTestId("evidence-note").fill("e2e: W34 certification checklist preparation");
  await expect(page.getByTestId("evidence-submit")).toBeEnabled();
  await page.getByTestId("evidence-submit").click();
  const id = await expectHonestOutcome(page, "evidence-result");
  const run = page.locator(`[data-testid=evidence-run][data-execution-id="${id}"]`);
  await expect(run).toBeVisible({ timeout: 15_000 });
  for (const f of await run.getByTestId("evidence-effect").all()) await expect(f).toHaveAttribute("data-value", "false");
  expect(external).toEqual([]);
});

test("runs: a Central Brain execution shows its plan, step outcomes and held reasons", async ({ page }) => {
  await page.goto("/runs");
  await expect(page.getByTestId("runs-brain")).toBeVisible({ timeout: 15_000 });
  const rows = page.getByTestId("runs-brain-toggle"); // the production of a piece leads to the piece instead
  test.skip((await rows.count()) === 0, "no Central Brain execution for the selected brand yet");
  await rows.first().click();
  const ex = page.getByTestId("brain-execution");
  await expect(ex).toBeVisible({ timeout: 15_000 });
  await expect(ex.getByTestId("brain-plan").or(ex.getByTestId("brain-plan-empty"))).toBeVisible();
  await expect(ex.getByTestId("brain-held-reasons")).toBeVisible();
});

test("content studio: a Central Brain result opens its plan with step outcomes", async ({ page }) => {
  test.setTimeout(90_000);
  await page.goto("/studio");
  await expect(page.getByTestId("generate-button")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("engine-select").selectOption("central_brain");
  // A V1-supported educational objective (an unsupported one is correctly DENIED before planning: INTENT_UNSUPPORTED).
  await page.getByLabel("Content topic").fill("Saving habits");
  await page.getByLabel("Content brief").fill("Create educational WhatsApp content explaining basic saving habits");
  await page.getByTestId("generate-button").click();
  await expect(page.getByTestId("studio-result")).toBeVisible({ timeout: 60_000 });
  await page.getByTestId("studio-brain-plan-toggle").click();
  const ex = page.getByTestId("studio-brain-plan").getByTestId("brain-execution");
  await expect(ex).toBeVisible({ timeout: 15_000 });
  expect(await ex.getByTestId("brain-plan-step").count()).toBeGreaterThan(0);
  // Outcome values are the backend ResultStatus (DRAFT, NEEDS_REVIEW, HELD, FAILED, COMPLETED); at least one step ran.
  await expect(ex.locator("[data-testid=brain-plan-step]:not([data-outcome=NOT_RUN])").first()).toBeVisible();
});

test("media: an asset preview renders only for a reported image/video type, otherwise an honest state", async ({ page }) => {
  // Batch 8 lane F: isolated fixture. The test first renders its own synthetic static creative through the BFF
  // (POST /creative/render/static, local Pillow render, publish BLOCKED) and then previews exactly that stored asset,
  // so it no longer depends on whatever the shared sandbox store happens to hold.
  test.setTimeout(90_000);
  const external = await loopbackOnly(page);
  await page.goto("/media");
  await expect(page.getByTestId("media-library-state")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("media-render")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("render-action").selectOption("static");
  await page.getByTestId("render-headline").fill(`Preview fixture ${Date.now()} (synthetic)`);
  const submit = page.getByTestId("render-submit");
  if (await submit.isDisabled()) test.skip(true, `rendering unavailable: ${await page.getByTestId("render-disabled-reason").textContent()}`);
  await submit.click();
  const r = page.getByTestId("render-result");
  await expect(r).toBeVisible({ timeout: 60_000 });
  expect(await r.getAttribute("data-status")).toMatch(/^RENDERED/);
  const sha = await r.getByTestId("render-asset").first().getAttribute("data-sha");
  expect(sha).toMatch(/^[0-9a-f]{64}$/);
  const row = page.locator(`[data-testid=media-asset][data-sha="${sha}"]`);
  await expect(row).toBeVisible({ timeout: 15_000 });
  await row.getByTestId("media-asset-toggle").click();
  await row.getByTestId("asset-preview-load").click();
  const p = row.getByTestId("asset-preview");
  await expect(p).not.toHaveAttribute("data-state", "NOT_CHECKED", { timeout: 15_000 });
  // the fixture is a stored PNG/JPEG whose served type equals the recorded MIME: it must preview as an image
  await expect(p).toHaveAttribute("data-state", "AVAILABLE");
  await expect(p).toHaveAttribute("data-kind", "image");
  await expect(p.getByTestId("asset-preview-image")).toBeVisible();
  await expect(p.getByTestId("asset-download")).toBeVisible();
  await expect(p.locator("video")).toHaveCount(0);
  expect(external).toEqual([]);
});

test("media: a static creative renders locally, previews and downloads, and stays publish BLOCKED (not provider-generated)", async ({ page }) => {
  test.setTimeout(90_000);
  const external = await loopbackOnly(page);
  await page.goto("/media");
  await expect(page.getByTestId("media-render")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("render-action").selectOption("static");
  await page.getByTestId("render-headline").fill("Integration render (synthetic)");
  const submit = page.getByTestId("render-submit");
  // The skip message is read only when the button is disabled: the reason element exists only then.
  if (await submit.isDisabled()) test.skip(true, `rendering unavailable: ${await page.getByTestId("render-disabled-reason").textContent()}`);
  await submit.click();
  const r = page.getByTestId("render-result");
  await expect(r).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("render-publish")).toHaveText("BLOCKED");
  await expect(r).toContainText("no provider generated any image, video or voice");
  if ((await r.getAttribute("data-status"))?.startsWith("RENDERED")) {
    const a = r.getByTestId("render-asset").first();
    await expect(a).toHaveAttribute("data-publish", "BLOCKED");
    await expect(a.getByTestId("render-download")).toBeVisible();
    if (/^image\/(png|jpeg)$/.test((await a.getAttribute("data-mime")) ?? "")) await expect(a.getByTestId("render-preview-image")).toBeVisible();
  }
  expect(external).toEqual([]);
});

// ---- Batch 9 lane 5 (written in the lane, run by main) ----------------------------------------------------------

test("media (B9-5): a voiceover is prepared (speech task not sent), its WAV placeholder previews inline via /preview", async ({ page, request }) => {
  test.setTimeout(90_000);
  const external = await loopbackOnly(page);
  await page.goto("/media");
  await expect(page.getByTestId("media-render")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("render-action").selectOption("voiceover");
  await page.getByTestId("render-voiceover-script").fill("First synthetic line.\nSecond synthetic line.");
  const submit = page.getByTestId("render-submit");
  if (await submit.isDisabled()) test.skip(true, `voiceover unavailable: ${await page.getByTestId("render-disabled-reason").textContent()}`);
  await submit.click();
  const r = page.getByTestId("render-result");
  await expect(r).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("render-publish")).toHaveText("BLOCKED");
  expect(await r.getAttribute("data-status")).toMatch(/^RENDERED/);
  const wav = r.locator("[data-testid=render-asset][data-mime='audio/wav']").first();
  await expect(wav).toBeVisible();
  await expect(wav.getByTestId("render-preview-audio")).toBeVisible();
  const src = await wav.getByTestId("render-preview-audio").getAttribute("src");
  expect(src).toMatch(/^\/api\/sandbox\/creative\/assets\/[0-9a-f]{64}\/preview\?brand_id=/);
  const res = await request.get(src as string);
  expect(res.status()).toBe(200);
  expect(res.headers()["content-type"]).toBe("audio/wav");
  expect(res.headers()["x-content-type-options"]).toBe("nosniff");
  expect(external).toEqual([]);
});

test("media (B9-5): an asset's lifecycle shows state + publish eligibility; soft delete then restore are decided by the backend", async ({ page }) => {
  test.setTimeout(90_000);
  const external = await loopbackOnly(page);
  await page.goto("/media");
  await expect(page.getByTestId("media-render")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("render-action").selectOption("static");
  await page.getByTestId("render-headline").fill(`Lifecycle fixture ${Date.now()} (synthetic)`);
  const submit = page.getByTestId("render-submit");
  if (await submit.isDisabled()) test.skip(true, `rendering unavailable: ${await page.getByTestId("render-disabled-reason").textContent()}`);
  await submit.click();
  const r = page.getByTestId("render-result");
  await expect(r).toBeVisible({ timeout: 60_000 });
  const sha = await r.getByTestId("render-asset").first().getAttribute("data-sha");
  const row = page.locator(`[data-testid=media-asset][data-sha="${sha}"]`);
  await expect(row).toBeVisible({ timeout: 15_000 });
  await row.getByTestId("media-asset-toggle").click();
  await row.getByTestId("asset-lifecycle-load").click();
  const lc = row.getByTestId("asset-lifecycle");
  await expect(lc).toHaveAttribute("data-state", "ACTIVE", { timeout: 15_000 });
  await expect(lc.getByTestId("asset-lifecycle-publish")).toHaveAttribute("data-status", /^(BLOCKED|NEEDS_HUMAN_APPROVAL)$/);
  await lc.getByTestId("asset-lifecycle-reason").fill("integration fixture (synthetic)");
  await lc.getByTestId("asset-lifecycle-soft_delete").click();
  await expect(lc).toHaveAttribute("data-state", "SOFT_DELETED", { timeout: 15_000 });
  await lc.getByTestId("asset-lifecycle-restore").click();
  await expect(lc).toHaveAttribute("data-state", "ACTIVE", { timeout: 15_000 });
  expect(external).toEqual([]);
});

test("providers (B9-5): staging readiness is read-only, real execution DISABLED, cap 0, or an honest unavailable/forbidden state", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/providers");
  const st = page.getByTestId("staging-readiness-state");
  const ready = page.getByTestId("staging-readiness");
  await expect(st.or(ready)).toBeVisible({ timeout: 15_000 });
  if (await ready.count()) {
    await expect(ready).toHaveAttribute("data-real", "DISABLED");
    await expect(page.getByTestId("staging-cap")).toContainText(/^0 µcr/);
    await expect(page.getByTestId("staging")).not.toContainText(/usd_per|sk-[A-Za-z0-9]/);
  } else {
    expect(await st.getAttribute("data-state")).not.toBe("ERROR");
  }
  await expect(page.getByTestId("staging").getByRole("button", { name: /authori[sz]e|enable|activate|run evaluation|shutdown|resume/i })).toHaveCount(0);
  expect(external).toEqual([]);
});

test("production (B9-5): a whatsapp mock run starts through the BFF, shows 19 stages and waits for approval or a documented hold, never PUBLISHED", async ({ page }) => {
  test.setTimeout(240_000);
  const external = await loopbackOnly(page);
  await page.goto("/production");
  await expect(page.getByTestId("production-start")).toBeVisible({ timeout: 15_000 });
  const submit = page.getByTestId("production-submit");
  if (await submit.isDisabled()) test.skip(true, `production runs unavailable: ${await page.getByTestId("production-disabled-reason").textContent()}`);
  await page.getByTestId("production-pipeline").selectOption("whatsapp");
  await page.getByTestId("production-ai-mode").selectOption("mock");
  await expect(page.getByTestId("production-ai-mode").locator("option[value=real]")).toBeDisabled();
  // a topic may be active once per channel and the sandbox DB persists, so each run plans its own topic
  await page.getByTestId("production-topic").fill(`Risk management basics for forex beginners, lesson ${Date.now() % 1_000_000}`);
  await submit.click();
  const run = page.getByTestId("production-latest").getByTestId("production-run");
  await expect(run).toBeVisible({ timeout: 200_000 });
  // Mission 44: the request is accepted at once and a worker carries the run out; the page follows it
  await expect(run).not.toHaveAttribute("data-status", /^(QUEUED|RUNNING)$/, { timeout: 200_000 });
  const status = (await run.getAttribute("data-status")) ?? "";
  expect(status).not.toMatch(/PUBLISHED/);
  expect(["AWAITING_APPROVAL", "COMPLETED_WITH_HOLDS", "AWAITING_EVIDENCE", "AWAITING_REVIEW"]).toContain(status);
  await expect(run.getByTestId("production-stage")).toHaveCount(19);
  await expect(run.getByTestId("production-published")).toHaveText("no");
  await expect(run.getByTestId("production-ai")).toHaveAttribute("data-effective", /^(mock|deterministic)$/);
  await expect(run.locator("[data-testid=production-stage][data-provenance=real]")).toHaveCount(0);
  if (status === "AWAITING_APPROVAL") await expect(run.getByTestId("production-waiting").getByRole("link", { name: "Approvals" })).toBeVisible();
  else await expect(run.locator("[data-testid=production-stage][data-status=HELD], [data-testid=production-stage][data-status=WAITING]").first()).toBeVisible();
  // the requester may press Advance; the backend decides (an approval still pending keeps the run waiting)
  expect(external).toEqual([]);
});

// Mission 38 closure: platform pages against the real backend. The default connected principal is not a platform
// admin, so the backend must refuse (PLATFORM_ADMIN_REQUIRED) and the page must say "not permitted"; it must never
// show tenant data, a connection error, or a sample in its place.
for (const path of ["/platform", "/platform/clients", "/platform/plans"]) {
  test(`mission 38: ${path} for a non-platform-admin principal is refused by the backend and shown as not permitted`, async ({ page }) => {
    test.setTimeout(60_000);
    const external = await loopbackOnly(page);
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    await expect(page.locator("main h1").first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId("connection-error")).toHaveCount(0);
    const refused = await page.request.get("/api/sandbox/platform/clients");
    expect([refused.status(), (await refused.json()).error_code]).toEqual([403, "PLATFORM_ADMIN_REQUIRED"]);
    await expect(page.getByTestId("portal-guard")).toHaveAttribute("data-mode", "block");
    expect(external).toEqual([]);
  });
}

test("dev principal (B9-5): the BFF lists labels only, never a token", async ({ request }) => {
  const r = await request.get("/api/dev-principal");
  expect(r.ok()).toBe(true);
  const text = await r.text();
  const token = process.env.BN_SANDBOX_API_TOKEN;
  if (token) expect(text).not.toContain(token);
  const j = JSON.parse(text) as { labels: string[] };
  expect(j.labels).toContain("default");
});

// Final mission: every page with a final-mission panel loads against the real backend without a connection or
// wire-contract error (platforms connectors fm-5, media tools fm-4, production activity fm-3, registries, usage forms).
const ALL_PAGES = ["/", "/studio", "/calendar", "/production", "/media", "/demo", "/platforms", "/workflows", "/runs",
  "/onboarding", "/pipeline", "/articles", "/research", "/recovery", "/continuity", "/lifecycle", "/approvals", "/policy",
  "/handoffs", "/evidence", "/think-tank", "/prompts", "/factory", "/security", "/memory", "/cockpit", "/analytics",
  "/budget", "/spend", "/usage", "/credits", "/providers", "/readiness", "/health", "/session", "/admin",
  // Mission 38 closure: the Mission 37/38 Studio and multi-client pages were only covered against fixture backends;
  // the connected run had been served a stale build without them. Same checks against the real backend.
  "/automations", "/workspace",
  // Mission 39 lane G: pages and workspace tabs whose backend routes exist (YouTube, publishing engine, invitations,
  // member lifecycle, providers, workers). A section the principal may not read renders "not permitted" inline, never
  // a connection error. The OAuth callback page without a state sends nothing.
  "/platform/readiness", "/workspace?tab=connections", "/workspace?tab=publishing", "/workspace?tab=team",
  "/workspace?tab=analytics", "/oauth/youtube/callback"];
for (const path of ALL_PAGES) {
  test(`final mission: ${path} loads its panels from the backend with no connection or wire-contract error`, async ({ page }) => {
    test.setTimeout(60_000);
    const external = await loopbackOnly(page);
    const wire: string[] = [];
    page.on("console", (m) => { if (/WIRE_CONTRACT|snake_case\/UTC wire contract/.test(m.text())) wire.push(m.text()); });
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    await expect(page.locator("main h1").first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId("connection-error")).toHaveCount(0);
    await expect(page.locator("main")).not.toContainText("violates the snake_case/UTC wire contract");
    expect(wire).toEqual([]);
    expect(external).toEqual([]);
  });
}
