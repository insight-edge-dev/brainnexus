import { expect, test, type Page } from "@playwright/test";

const PAGES = ["/", "/platforms", "/approvals", "/spend", "/evidence", "/think-tank", "/prompts", "/factory", "/security", "/cockpit", "/analytics", "/onboarding", "/pipeline", "/articles", "/recovery", "/usage", "/credits", "/research", "/providers", "/continuity", "/lifecycle", "/budget", "/readiness", "/media", "/session", "/memory", "/runs", "/production"] as const;

/** Fail any request that leaves loopback; record it so the test can assert none happened. */
async function guardNetwork(page: Page): Promise<string[]> {
  const external: string[] = [];
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.hostname === "127.0.0.1" || url.hostname === "localhost") return route.continue();
    external.push(url.href);
    return route.abort();
  });
  return external;
}

for (const path of PAGES) {
  test.describe(`page ${path}`, () => {
    test("safety banner visible with the safety values, and no amount of money", async ({ page }) => {
      const external = await guardNetwork(page);
      await page.goto(path);
      const banner = page.getByRole("region", { name: "Safety status" });
      await expect(banner).toBeVisible();
      await expect(banner).toContainText("Production HOLD");
      await expect(banner).toContainText("Live publishing OFF");
      await expect(banner).toContainText("Paid usage OFF");
      await expect(banner).not.toContainText(/₹|\$|USD/); // a fixed amount would say what nobody has counted
      expect(external).toEqual([]);
    });

    test("SYNTHETIC label present", async ({ page }) => {
      await page.goto(path);
      await expect(page.getByTestId("synthetic-label").first()).toBeVisible();
      await expect(page.getByText("PROTOTYPE — not the official baseline")).toBeVisible();
    });

    test("a11y basics: one h1, landmarks, named controls", async ({ page }) => {
      await page.goto(path);
      await expect(page.locator("h1")).toHaveCount(1);
      await expect(page.getByRole("banner")).toHaveCount(1);
      await expect(page.getByRole("main")).toHaveCount(1);
      await expect(page.getByRole("navigation", { name: "Primary" })).toHaveCount(1);
      await expect(page.getByRole("contentinfo")).toHaveCount(1);
      expect(await page.locator("html").getAttribute("lang")).toBe("en");
      const controls = page.locator("button, a[href], select, input, textarea, [role=button]");
      const n = await controls.count();
      expect(n).toBeGreaterThan(0);
      for (let i = 0; i < n; i++) {
        const c = controls.nth(i);
        const name = await c.evaluate((el) => {
          const aria = el.getAttribute("aria-label");
          if (aria && aria.trim()) return aria.trim();
          const labelledby = el.getAttribute("aria-labelledby");
          if (labelledby) return labelledby.split(/\s+/).map((id) => document.getElementById(id)?.textContent ?? "").join(" ").trim();
          const input = el as HTMLInputElement;
          if (input.labels && input.labels.length) return Array.from(input.labels).map((l) => l.textContent ?? "").join(" ").trim();
          return (el.textContent ?? "").trim();
        });
        expect(name, `control #${i} on ${path} needs an accessible name`).not.toBe("");
      }
    });

    test("keyboard: skip link reaches main", async ({ page }) => {
      await page.goto(path);
      await page.keyboard.press("Tab");
      await expect(page.getByRole("link", { name: "Skip to main content" })).toBeFocused();
      await page.keyboard.press("Enter");
      await expect(page.locator("main#main")).toBeFocused();
    });

    test("no enabled live-publish control", async ({ page }) => {
      await page.goto(path);
      const live = page.getByRole("button", { name: /live|publish/i });
      const n = await live.count();
      for (let i = 0; i < n; i++) await expect(live.nth(i)).toBeDisabled();
    });
  });
}

test("platforms: only WhatsApp/YouTube in planning scope; nothing live; website pending", async ({ page }) => {
  await page.goto("/platforms");
  const rows = page.getByTestId("platform-row");
  await expect(rows).toHaveCount(19);
  await expect(page.locator('[data-testid=platform-row][data-platform=whatsapp]')).toHaveCount(7);
  await expect(page.locator('[data-testid=platform-row][data-platform=youtube]')).toHaveCount(3);
  // Rows that are not WhatsApp/YouTube must be OFF or pending owner decision — never planning/enabled.
  const others = page.locator('[data-testid=platform-row]:not([data-platform=whatsapp]):not([data-platform=youtube])');
  const n = await others.count();
  expect(n).toBe(9);
  for (let i = 0; i < n; i++) {
    const state = await others.nth(i).getAttribute("data-state");
    expect(["OFF", "PENDING_OWNER_DECISION"]).toContain(state);
    await expect(others.nth(i)).not.toContainText(/enabled|planning scope/i);
  }
  for (const row of await page.locator('[data-testid=platform-row][data-platform=whatsapp], [data-testid=platform-row][data-platform=youtube]').all()) {
    await expect(row).toContainText(/Can be planned\s*Off/);
  }
  await expect(page.locator('[data-platform=website]')).toContainText("Waits for a decision");
  // Mission 43: live publishing has no endpoint, so the page states it and offers no control for it at all.
  await expect(page.getByTestId("live-publish-state")).toHaveCount(19);
  for (const s of await page.getByTestId("live-publish-state").all()) await expect(s).toHaveText("Off");
  await expect(page.getByRole("button", { name: /live|publish/i })).toHaveCount(0);
});

test("approvals: no named approver → every approve disabled; signal items HOLD", async ({ page }) => {
  await page.goto("/approvals");
  await expect(page.getByTestId("approver-status")).toContainText("not configured");
  const buttons = page.getByTestId("approve-button");
  await expect(buttons).toHaveCount(4);
  for (const b of await buttons.all()) await expect(b).toBeDisabled();
  const signal = page.locator("[data-testid=approval-row][data-kind=signal]");
  await expect(signal).toHaveCount(1);
  await expect(signal.getByTestId("hold-badge")).toHaveText("HOLD");
  await expect(signal.getByTestId("approve-button")).toBeDisabled();
  await expect(signal).toContainText("not approvable");
  await expect(page.locator("[data-testid=approval-row][data-kind=regulated]").getByText("REGULATED")).toBeVisible();
});

test("spend: cap 0 → all real provider calls denied; usage synthetic", async ({ page }) => {
  await page.goto("/spend");
  await expect(page.getByTestId("spend-cap")).toContainText("0 INR");
  await expect(page.getByTestId("real-calls")).toHaveText("ALL DENIED");
  const usage = page.getByRole("table");
  await expect(usage.getByTestId("synthetic-label")).toHaveCount(2);
});

test("dashboard: scope switcher keeps a valid snake_case scope", async ({ page }) => {
  await page.goto("/");
  const out = page.getByTestId("scope-output");
  await expect(out).toContainText('"tenant_id":"tenant-synthetic-1"');
  await expect(page.getByLabel("Property")).toBeDisabled();
  await page.getByLabel("Brand", { exact: true }).selectOption("brand-synthetic-a");
  await page.getByLabel("Property").selectOption("property-synthetic-a2");
  await expect(out).toContainText('"property_id":"property-synthetic-a2"');
  await expect(out).toContainText("— valid");
  await page.getByLabel("Tenant").selectOption("tenant-synthetic-2");
  await expect(out).toContainText('"brand_id":null,"property_id":null');
  await expect(page.getByText("Pending owner decision (not built)")).toBeVisible();
});

test("evidence (W04): sandbox definitions and permitted methods per platform; refused methods are labelled", async ({ page }) => {
  const backendCalls: string[] = [];
  await page.route("**/api/sandbox/**", (route) => {
    backendCalls.push(route.request().url());
    return route.abort();
  });
  await page.goto("/evidence");
  await expect(page.getByRole("link", { name: "Manual Evidence" })).toBeVisible();
  const defs = page.getByTestId("evidence-definitions");
  await expect(defs).toHaveAttribute("data-platform", "whatsapp");
  await expect(defs.getByTestId("synthetic-label")).toBeVisible();
  await expect(defs.getByTestId("evidence-metric")).toHaveCount(4);
  await expect(defs.getByTestId("evidence-method")).toHaveCount(2);
  await expect(defs.locator("[data-testid=evidence-method][data-method=native_ui_export]")).toHaveCount(0);
  await expect(page.getByTestId("evidence-obs-row")).toHaveCount(4);
  const method = page.getByTestId("evidence-method-select");
  await expect(method.locator("option[value=scrape]")).toHaveText(/refused: scraping is never permitted/);
  await expect(method.locator("option[value=api_export]")).toHaveText(/refused/);
  await expect(method.locator("option[value=independent_source]")).toHaveText(/held for a human/);
  await page.getByTestId("evidence-channel").selectOption("brand-synthetic-a-youtube-1");
  await expect(defs).toHaveAttribute("data-platform", "youtube");
  await expect(defs.getByTestId("evidence-metric")).toHaveCount(5);
  await expect(defs.getByTestId("evidence-method")).toHaveCount(3);
  await expect(defs.locator("[data-metric=impression_ctr]")).toContainText("ratio of parts");
  await expect(page.getByTestId("evidence-obs-row")).toHaveCount(5);
  await expect(page.getByText("Snapshots and runs are stored by the system")).toBeVisible();
  expect(backendCalls).toEqual([]);
});

test("evidence (W04): explicit review step; an empty value stays missing (never zero); offline files nothing", async ({ page }) => {
  const backendCalls: string[] = [];
  await page.route("**/api/sandbox/**", (route) => {
    backendCalls.push(route.request().url());
    return route.abort();
  });
  await page.goto("/evidence");
  const review = page.getByTestId("evidence-review");
  await expect(review).toBeDisabled(); // no source description yet
  await page.getByTestId("evidence-source").fill("Channel insights screen, read by the account owner");
  await expect(review).toBeEnabled();
  const views = page.locator("[data-testid=evidence-obs-row][data-metric=views]");
  await views.getByTestId("evidence-obs-value").fill("-5");
  await expect(review).toBeDisabled();
  await expect(page.getByText("A value must be a number of 0 or more")).toBeVisible();
  await views.getByTestId("evidence-obs-value").fill("1520");
  await review.click();
  const dialog = page.getByTestId("confirm-dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText("Native ui reading");
  await expect(dialog.getByTestId("evidence-review-obs")).toContainText("Post views: 1,520");
  await expect(dialog.getByTestId("evidence-review-obs")).toContainText("Followers: MISSING (not zero)");
  await expect(dialog).toContainText("never shown as live API data");
  await expect(dialog).toContainText("pending human approval");
  await dialog.getByTestId("confirm-cancel").click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByTestId("evidence-result")).toHaveCount(0);
  await page.getByTestId("evidence-method-select").selectOption("scrape");
  await review.click();
  await expect(dialog).toContainText("Scrape is refused: scraping is never permitted");
  await dialog.getByTestId("confirm-submit").click();
  await expect(dialog).toHaveCount(0);
  const result = page.getByTestId("evidence-result");
  await expect(result).toHaveAttribute("data-status", "NOT_FILED");
  await expect(result).toContainText("nothing was filed and no snapshot exists");
  expect(backendCalls).toEqual([]);
});

/** Offline Demo Mode must never call the backend: every sample is validated and rendered locally. */
async function noBackend(page: Page): Promise<string[]> {
  const calls: string[] = [];
  await page.route("**/api/sandbox/**", (route) => {
    calls.push(route.request().url());
    return route.abort();
  });
  return calls;
}

test("think tank (W07): evidence-led proposal, dissent, alternatives, pending approval link; held session shows unreached steps", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/think-tank");
  await expect(page.getByRole("link", { name: "Creative Think Tank" })).toBeVisible();
  await expect(page.getByTestId("offline-sample-notice")).toBeVisible();
  await expect(page.getByTestId("connection-error")).toHaveCount(0);
  await expect(page.getByTestId("tt-pool-lens")).toHaveCount(6);
  const runs = page.getByTestId("think-tank-session");
  await expect(runs).toHaveCount(2);
  const pending = runs.nth(0);
  await expect(pending).toHaveAttribute("data-status", "AWAITING_APPROVAL");
  await expect(pending.locator("[data-kind=PENDING_APPROVAL]")).toBeVisible();
  await expect(pending.locator("[data-kind=SYNTHETIC]")).toBeVisible();
  await expect(pending.getByTestId("tt-outcome")).toHaveText("Evidence leader");
  await expect(pending.locator("[data-testid=tt-option-row][data-option-id=opt-2]")).toContainText("guaranteed-outcome");
  await expect(pending.getByTestId("tt-dissent")).toContainText("Audience");
  await expect(pending).not.toContainText(/\b[AO]\d{2}\b/);
  await expect(pending.getByTestId("tt-alternatives")).toContainText("opt-3");
  await expect(pending.getByTestId("execution-step")).toHaveCount(6);
  await expect(pending.getByTestId("execution-steps")).toContainText("Step 1");
  const link = pending.getByTestId("approval-link");
  await expect(link).toHaveAttribute("data-state", "PENDING");
  await expect(link.getByRole("link", { name: "Open Approvals" })).toHaveAttribute("href", "/approvals");
  await expect(link).toContainText("This page cannot approve");
  const held = runs.nth(1);
  await expect(held.locator("[data-kind=HELD]")).toBeVisible();
  await expect(held.getByTestId("run-stop-reason")).toContainText("no compliant");
  await expect(held.locator("[data-testid=execution-step][data-status=NOT_RUN]")).toHaveCount(3);
  await expect(held.getByTestId("approval-link")).toHaveAttribute("data-state", "none");
  await expect(page.getByTestId("tt-submit")).toBeDisabled(); // offline: nothing can be submitted
  await expect(page.getByRole("button", { name: /approve/i })).toHaveCount(0);
  expect(calls).toEqual([]);
});

test("prompts (W21): held-out comparison, rollback target, release pending a human; rollback is offline-disabled", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/prompts");
  await expect(page.getByTestId("offline-sample-notice")).toBeVisible();
  const runs = page.getByTestId("w21-run");
  await expect(runs).toHaveCount(2);
  const pending = runs.nth(0);
  await expect(pending.getByTestId("w21-recommendation")).toContainText(/promote/i);
  await expect(pending.getByTestId("w21-scorecard")).toContainText("Cases kept aside (the same for both versions)");
  await expect(pending.getByTestId("w21-scorecard")).toContainText("never proof for a release");
  await expect(pending.getByTestId("w21-rollback-target")).toHaveText("A14/C018@2.0.0+registry.sample");
  await expect(pending).toContainText("Only the approval of another person puts it in use");
  await expect(pending.getByTestId("approval-link")).toHaveAttribute("data-state", "PENDING");
  await expect(runs.nth(1).getByTestId("w21-scorecard")).toContainText("No comparison was made");
  await expect(page.getByTestId("w21-target-row")).toHaveCount(2); // each instruction with the version in use
  await expect(page.getByTestId("w21-target-row").first()).toContainText("Fixed rules only");
  const reg = page.getByTestId("w21-registry");
  await expect(reg.getByTestId("w21-active")).toContainText("A14/C018@2.0.0+registry.sample");
  await expect(reg.locator("[data-testid=w21-release-row][data-state=PENDING_APPROVAL]")).toContainText("Decide in Approvals");
  await expect(reg.getByTestId("w21-rollback-button")).toHaveCount(0); // only an APPROVED release can be rolled back
  expect(calls).toEqual([]);
});

test("factory (W22): capacity diagnosis and a candidate marked proposal — not active", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/factory");
  await expect(page.getByTestId("offline-sample-notice")).toBeVisible();
  await expect(page.getByTestId("kpi-w22-executable")).toContainText("37 / 65");
  const run = page.getByTestId("w22-run");
  await expect(run).toHaveCount(1);
  await expect(run.getByTestId("w22-diagnosis")).toContainText("Sustained saturation");
  await expect(run.getByTestId("w22-diagnosis")).toContainText("workers 2 → 4");
  await expect(run.getByTestId("w22-candidate")).toContainText("Proposal — not active");
  await expect(run.locator("[data-kind=NOT_ACTIVE]")).toBeVisible();
  await expect(run).toContainText("activated: no");
  await expect(run.getByTestId("w22-measured")).toContainText("Queue age minutes");
  await expect(run.getByTestId("w22-checks")).toContainText("PASS Independence");
  await expect(run.getByTestId("approval-link")).toHaveAttribute("data-state", "PENDING");
  expect(calls).toEqual([]);
});

test("security (W23): vault fingerprints only, isolation verdicts, containment plan not applied, denied attempt held", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/security");
  await expect(page.getByTestId("offline-sample-notice")).toBeVisible();
  const row = page.getByTestId("w23-credential-row");
  await expect(row).toHaveCount(1);
  await expect(row).toHaveAttribute("data-state", "ACTIVE");
  await expect(row).toContainText("ref-sample0001");
  await expect(page.locator("body")).not.toContainText("vault://");
  await expect(page.locator("[data-testid=w23-operation][data-grantable=false]")).toContainText("never granted");
  const runs = page.getByTestId("w23-run");
  await expect(runs).toHaveCount(2);
  const leak = runs.nth(0);
  await expect(leak.getByTestId("w23-isolation")).toContainText("10 / 10 passed");
  const plan = leak.getByTestId("w23-containment");
  await expect(plan).toContainText("Plan — not applied");
  await expect(plan).toContainText("applied: no");
  await expect(leak.getByTestId("approval-link")).toHaveAttribute("data-state", "PENDING");
  const denied = runs.nth(1);
  await expect(denied.locator("[data-kind=HELD]")).toBeVisible();
  await expect(denied.getByTestId("w23-grant")).toContainText("denied attempt logged");
  await expect(denied.getByTestId("approval-link")).toHaveAttribute("data-state", "none");
  expect(calls).toEqual([]);
});

test("cockpit (W19) offline: demonstration only, no invented measures, the report control is non-operative", async ({ page }) => {
  const external = await guardNetwork(page);
  await page.goto("/cockpit");
  await expect(page.getByTestId("cockpit-demo")).toBeVisible();
  await expect(page.getByTestId("cockpit-demo")).toContainText("never invents any");
  await expect(page.getByTestId("cockpit-measures")).toHaveCount(0);
  await expect(page.getByTestId("cockpit-prepare-button")).toBeDisabled();
  expect(external).toEqual([]);
});

// ---- W01 / W06 / W11 / W24 consoles and the W21 / W22 / W23 forms (Batch 3, Lane D) -------------------
test("onboarding (W01) offline: gates, readiness checklist, missing baseline stays missing, held run has no approval", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/onboarding");
  await expect(page.getByRole("link", { name: "Brand Onboarding" })).toBeVisible();
  await expect(page.getByTestId("offline-sample-notice")).toBeVisible();
  await expect(page.getByTestId("connection-error")).toHaveCount(0);
  await expect(page.getByTestId("w01-gate-step")).toHaveCount(6);
  const runs = page.getByTestId("w01-run");
  await expect(runs).toHaveCount(2);
  const pending = runs.nth(0);
  await expect(pending).toHaveAttribute("data-status", "AWAITING_APPROVAL");
  await expect(pending.locator("[data-kind=PENDING_APPROVAL]")).toBeVisible();
  await expect(pending.locator("[data-kind=NOT_ACTIVE]")).toBeVisible();
  await expect(pending.getByTestId("w01-objectives")).toContainText("baseline MISSING");
  await expect(pending.locator("[data-testid=w01-check][data-status=MISSING]")).toContainText("NOT_RUN");
  await expect(pending).toContainText("memory written: no");
  await expect(pending.getByTestId("approval-link")).toHaveAttribute("data-state", "PENDING");
  const held = runs.nth(1);
  await expect(held.locator("[data-kind=HELD]")).toBeVisible();
  await expect(held.getByTestId("w01-isolation")).toContainText("FAIL");
  await expect(held.getByTestId("approval-link")).toHaveAttribute("data-state", "none");
  await expect(page.getByTestId("w01-submit")).toBeDisabled();
  await expect(page.getByRole("button", { name: /approve/i })).toHaveCount(0);
  expect(calls).toEqual([]);
});

test("pipeline (W06) offline: step trace with blocked step 8, scheduling locked until a human GO, held redraft", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/pipeline");
  await expect(page.getByTestId("offline-sample-notice")).toBeVisible();
  const runs = page.getByTestId("w06-run");
  await expect(runs).toHaveCount(2);
  const pending = runs.nth(0);
  await expect(pending.getByTestId("execution-step")).toHaveCount(8);
  await expect(pending.locator("[data-testid=execution-step][data-status=BLOCKED]")).toHaveCount(1);
  await expect(pending.getByTestId("w06-schedule-state")).toHaveAttribute("data-state", "WAITING");
  await expect(pending.getByTestId("w06-schedule-button")).toHaveCount(0);
  await expect(pending.getByTestId("approval-link")).toHaveAttribute("data-state", "PENDING");
  await expect(pending).toContainText("never estimated");
  const held = runs.nth(1);
  await expect(held.getByTestId("run-stop-reason")).toContainText("critical unsupported claim");
  await expect(held.getByTestId("w06-returned-claims")).toContainText("cl-sample-1");
  await expect(held.getByTestId("approval-link")).toHaveAttribute("data-state", "none");
  await expect(page.getByTestId("w06-submit")).toBeDisabled();
  expect(calls).toEqual([]);
});

test("articles (W11) offline: indexing never assumed, website publishing disabled, held for thin knowledge", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/articles");
  await expect(page.getByTestId("offline-sample-notice")).toBeVisible();
  await expect(page.getByTestId("w11-rules")).toContainText("Website publishing disabled");
  await expect(page.getByTestId("w11-not-run")).toContainText("Not checked: Crawlability");
  const runs = page.getByTestId("w11-run");
  await expect(runs).toHaveCount(2);
  await expect(runs.nth(0).getByTestId("w11-indexing")).toContainText("Not assumed");
  await expect(runs.nth(0).getByTestId("w11-opening")).toContainText("what does it mean");
  await expect(runs.nth(0).getByTestId("w11-closing")).toContainText("begin with Sample subject");
  await expect(runs.nth(1).getByTestId("w11-opening")).toHaveText("—");
  await expect(runs.nth(0).getByTestId("w11-sections")).toContainText("kn-sample-1");
  await expect(runs.nth(0)).toContainText("WhatsApp: “New learning resource: sample article.” It needs its own check and approval");
  await expect(runs.nth(0)).not.toContainText(/[{}]|channel_id/);
  await expect(runs.nth(0).getByTestId("approval-link")).toHaveAttribute("data-state", "PENDING");
  await expect(runs.nth(1).locator("[data-kind=HELD]")).toBeVisible();
  await expect(runs.nth(1).getByTestId("approval-link")).toHaveAttribute("data-state", "none");
  await expect(page.getByTestId("w11-submit")).toBeDisabled();
  expect(calls).toEqual([]);
});

test("recovery (W24) offline: disposition and reconciliation shown, resume locked until a human GO, nothing applied", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/recovery");
  await expect(page.getByTestId("offline-sample-notice")).toBeVisible();
  await expect(page.getByTestId("w24-backoff")).toContainText("deterministic half-jitter");
  const runs = page.getByTestId("w24-run");
  await expect(runs).toHaveCount(2);
  const pending = runs.nth(0);
  await expect(pending.getByTestId("w24-disposition")).toContainText("Retry proposed");
  await expect(pending.getByTestId("w24-resume-state")).toHaveAttribute("data-state", "WAITING");
  await expect(pending.getByTestId("w24-resume-button")).toHaveCount(0);
  await expect(pending).toContainText("plan carried out: no");
  const held = runs.nth(1);
  await expect(held.getByTestId("w24-reconcile")).toContainText("Unknown side effect hold");
  await expect(held.getByTestId("approval-link")).toHaveAttribute("data-state", "none");
  await expect(page.getByTestId("w24-submit")).toBeDisabled();
  expect(calls).toEqual([]);
});

for (const [path, form, submit] of [
  ["/prompts", "w21-form", "w21-submit"],
  ["/factory", "w22-form", "w22-submit"],
  ["/security", "w23-form", "w23-submit"],
] as const) {
  test(`${path} offline: the submission form is visible but cannot submit; no approve control`, async ({ page }) => {
    const calls = await noBackend(page);
    await page.goto(path);
    await expect(page.getByTestId(form)).toBeVisible();
    await expect(page.getByTestId(form)).toContainText("not possible in the offline demonstration");
    await expect(page.getByTestId(submit)).toBeDisabled();
    await expect(page.getByRole("button", { name: /approve|activate/i })).toHaveCount(0);
    await expect(page.locator("body")).not.toContainText("vault://");
    expect(calls).toEqual([]);
  });
}
