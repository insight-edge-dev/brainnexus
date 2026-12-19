/** Offline Demo Mode checks for the W29 usage metering (/usage) and W30 credit ledger (/credits) consoles. */
import { expect, test, type Page } from "@playwright/test";
import { validateWire } from "../src/contracts/validate";
import * as USAGE_SAMPLES from "../src/mock/usage";

/** Abort and record any call to the sandbox API: offline pages must render from bundled samples only. */
async function noBackend(page: Page): Promise<string[]> {
  const calls: string[] = [];
  await page.route("**/api/sandbox/**", (route) => {
    calls.push(route.request().url());
    return route.abort();
  });
  return calls;
}

/** Fail any request that leaves loopback. */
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

const FORBIDDEN_CONTROL = /charge|bill|top.?up|activate|approve|resolve|pay|purchase|buy|publish/i;

for (const path of ["/usage", "/credits"] as const) {
  test.describe(`page ${path}`, () => {
    test("renders with the safety banner, SYNTHETIC labels, one h1 and no external request", async ({ page }) => {
      const external = await guardNetwork(page);
      await page.goto(path);
      const banner = page.getByRole("region", { name: "Safety status" });
      await expect(banner).toContainText("Production HOLD");
      await expect(banner).toContainText("Paid usage OFF");
      await expect(banner).toContainText(/Spend cap ₹0/);
      await expect(page.locator("h1")).toHaveCount(1);
      await expect(page.getByTestId("offline-sample-notice")).toBeVisible();
      await expect(page.getByTestId("synthetic-label").first()).toBeVisible();
      expect(external).toEqual([]);
    });

    test("no charge, bill, top-up, activate, approve or resolve control; every control is named", async ({ page }) => {
      const calls = await noBackend(page);
      await page.goto(path);
      await expect(page.getByTestId("offline-sample-notice")).toBeVisible();
      await expect(page.locator("main").getByRole("button", { name: FORBIDDEN_CONTROL })).toHaveCount(0);
      await expect(page.locator("main").getByRole("link", { name: FORBIDDEN_CONTROL })).toHaveCount(0);
      const main = page.locator("main");
      // Batch 5 lane D: the W29/W30 submission forms exist but cannot submit offline (no backend).
      for (const b of await main.locator('[data-testid$="-submit"]').all()) await expect(b).toBeDisabled();
      const controls = main.locator("button, a[href], select");
      const n = await controls.count();
      for (let i = 0; i < n; i++) {
        const name = ((await controls.nth(i).getAttribute("aria-label")) ?? (await controls.nth(i).textContent()) ?? "").trim();
        expect(name, `control #${i} on ${path} needs an accessible name`).not.toBe("");
      }
      expect(calls).toEqual([]);
    });
  });
}

test("usage (W29) offline: attribution, synthetic vs recorded, Unknown never 0, allocation and an OPEN discrepancy", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/usage");
  await expect(page.getByTestId("w29-controls")).toContainText("Missing quantity, rate or FX stays UNKNOWN (never 0)");
  await expect(page.getByTestId("w29-billing-owner")).toContainText("Billing owner");
  const rows = page.getByTestId("w29-record");
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(0).getByTestId("w29-attribution")).toContainText("A38 / V4C10");
  await expect(rows.nth(0)).toContainText("mock-llm");
  await expect(rows.nth(0).getByTestId("synthetic-label")).toBeVisible();
  // An unknown quantity is shown as Unknown, never as 0.
  const unknownQty = rows.nth(1).getByTestId("w29-quantity");
  await expect(unknownQty).toHaveText("Unknown");
  await expect(unknownQty).not.toContainText("0");
  await expect(rows.nth(1)).toContainText("Incomplete");
  // A recorded-export line is labelled Recorded; as an offline fixture it is also SYNTHETIC (Batch 5 lane D:
  // every offline fixture is synthetic and both labels are shown). Tenant-shared when it has no brand.
  await expect(rows.nth(2).getByTestId("recorded-label")).toHaveText("Recorded");
  await expect(rows.nth(2).getByTestId("synthetic-label")).toHaveCount(1);
  await expect(rows.nth(2)).toContainText("Tenant-shared");
  await expect(page.getByTestId("w29-rate-card")).toHaveCount(1);

  const runs = page.getByTestId("w29-run");
  await expect(runs).toHaveCount(2);
  const pending = runs.nth(0);
  await expect(pending.getByTestId("w29-total")).toHaveText("Unknown");
  await expect(pending.getByTestId("w29-share")).toContainText("Unknown");
  await expect(pending.getByTestId("w29-committed")).toContainText("spend committed: no");
  const esc = pending.getByTestId("w29-escalation");
  await expect(esc).toHaveCount(1);
  await expect(esc).toHaveAttribute("data-status", "OPEN");
  await expect(esc).toHaveAttribute("data-auto-resolved", "false");
  await expect(esc.getByTestId("w29-escalation-status")).toHaveText("OPEN");
  await expect(esc).toContainText("Routed to Billing owner");
  await expect(esc).toContainText("never auto-resolved");
  await expect(pending.getByTestId("approval-link")).toHaveAttribute("data-state", "PENDING");
  const held = runs.nth(1);
  await expect(held.getByTestId("run-stop-reason")).toBeVisible();
  await expect(held.getByTestId("approval-link")).toHaveAttribute("data-state", "none");
  await expect(page.getByRole("link", { name: "Spend & Usage" }).first()).toBeVisible();
  expect(calls).toEqual([]);
});

test("credits (W30) offline: synthetic wallet, ledger, reservations, reconciliation and a non-commercial price book", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/credits");
  const wallet = page.getByTestId("w30-wallet");
  await expect(wallet).toContainText("Synthetic test credits");
  await expect(wallet).toContainText("Not money");
  await expect(wallet.getByTestId("w30-balances")).toContainText("600,000 µcr");
  await expect(wallet).not.toContainText("₹");
  await expect(page.getByTestId("w30-reconciliation")).toHaveAttribute("data-state", "BALANCED");
  await expect(page.getByTestId("w30-reconciliation")).toContainText("Auto-fixed");
  const entries = page.getByTestId("w30-entry");
  await expect(entries).toHaveCount(4);
  await expect(page.locator('[data-testid="w30-entry"][data-kind="settle"]')).toHaveCount(1);
  await expect(page.locator('[data-testid="w30-reservation"][data-state="SETTLED"]')).toHaveCount(1);
  await expect(page.locator('[data-testid="w30-reservation"][data-state="RESERVED"]')).toContainText("open");

  const book = page.getByTestId("w30-price-book");
  await expect(book).toHaveAttribute("data-audience", "internal");
  await expect(book.getByTestId("w30-credit-definition")).toContainText("NONE: sandbox test unit, not money");
  await expect(book.getByTestId("w30-credit-definition")).toContainText("Commercial");
  const pendingOwner = page.locator('[data-testid="w30-price-entry"][data-rate-status="PENDING_OWNER"]');
  await expect(pendingOwner.getByTestId("w30-rate")).toHaveText("Pending owner");
  await expect(pendingOwner.getByTestId("w30-rate")).not.toContainText("0");
  await expect(pendingOwner.getByTestId("w30-supplier-cost")).toHaveText("");
  const synthetic = page.locator('[data-testid="w30-price-entry"][data-rate-status="SYNTHETIC"]');
  await expect(synthetic.getByTestId("w30-rate")).toHaveText("20 µcr");
  await expect(synthetic).toContainText("NOT net profit");

  const runs = page.getByTestId("w30-run");
  await expect(runs).toHaveCount(2);
  await expect(runs.nth(0).getByTestId("w30-billed")).toContainText("billed: no");
  await expect(runs.nth(0).getByTestId("approval-link")).toHaveAttribute("data-state", "PENDING");
  await expect(runs.nth(1).getByTestId("run-stop-reason")).toBeVisible();
  expect(calls).toEqual([]);
});

test.describe("usage and credit offline samples", () => {
  test("every sample passes the wire validator and stays synthetic", () => {
    for (const [name, sample] of Object.entries(USAGE_SAMPLES)) {
      expect(validateWire(sample), name).toEqual({ ok: true });
      expect((sample as { synthetic?: unknown }).synthetic, `${name} is synthetic`).toBe(true);
    }
  });

  test("unknown values use the UNKNOWN sentinel, never 0; non-synthetic usage has zero quantity", () => {
    const recs = USAGE_SAMPLES.MOCK_USAGE_RECORDS.items;
    expect(recs.some((r) => r.quantity === "UNKNOWN")).toBe(true);
    for (const r of recs.filter((x) => !x.synthetic)) expect(Number(r.quantity)).toBe(0);
    const run = USAGE_SAMPLES.MOCK_USAGE_RUNS.items[0];
    expect(run.total_inr).toBe("UNKNOWN");
    expect(run.spend_committed).toBe(false);
    for (const e of run.escalations ?? []) {
      expect(e.status).toBe("OPEN");
      expect(e.auto_resolved).toBe(false);
    }
  });

  test("ledger samples reconcile to the wallet and the price book is never commercial", () => {
    const w = USAGE_SAMPLES.MOCK_CREDIT_WALLET;
    const sum = (k: "granted_delta" | "available_delta" | "reserved_delta" | "consumed_delta") =>
      USAGE_SAMPLES.MOCK_CREDIT_LEDGER.items.reduce((n, e) => n + e[k], 0);
    expect(sum("granted_delta")).toBe(w.granted_microcredits);
    expect(sum("available_delta")).toBe(w.available_microcredits);
    expect(sum("reserved_delta")).toBe(w.reserved_microcredits);
    expect(sum("consumed_delta")).toBe(w.consumed_microcredits);
    const pb = USAGE_SAMPLES.MOCK_CREDIT_PRICE_BOOK;
    expect(pb.credit_definition.commercial).toBe(false);
    expect(pb.credit_definition.monetary_value).toBeNull();
    for (const e of pb.items) {
      expect(["SYNTHETIC", "PENDING_OWNER"]).toContain(e.rate_status);
      if (e.rate_status === "PENDING_OWNER") expect(e.rate_microcredits).toBeNull();
    }
    for (const r of USAGE_SAMPLES.MOCK_CREDIT_RUNS.items) {
      expect(r.billed).toBe(false);
      expect(r.activated).toBe(false);
    }
  });
});
