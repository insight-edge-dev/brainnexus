import { expect, test, type Page } from "@playwright/test";

const PAGES = ["/", "/platforms", "/approvals", "/spend", "/evidence"] as const;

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
    test("safety banner visible with all four safety values", async ({ page }) => {
      const external = await guardNetwork(page);
      await page.goto(path);
      const banner = page.getByRole("region", { name: "Safety status" });
      await expect(banner).toBeVisible();
      await expect(banner).toContainText("Production HOLD");
      await expect(banner).toContainText("Live publishing OFF");
      await expect(banner).toContainText("Paid usage OFF");
      await expect(banner).toContainText(/Spend cap ₹0/);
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
    await expect(row).toContainText("Planning scope / live OFF");
  }
  await expect(page.locator('[data-platform=website]')).toContainText("Pending owner decision");
  const live = page.getByTestId("live-publish-control");
  await expect(live).toHaveCount(19);
  for (const b of await live.all()) await expect(b).toBeDisabled();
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
  await page.getByLabel("Brand").selectOption("brand-synthetic-a");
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
  await expect(page.getByText("Snapshots and runs are stored by the local backend")).toBeVisible();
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
