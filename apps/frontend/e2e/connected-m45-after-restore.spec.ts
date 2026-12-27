/**
 * Mission 45 (TR19-02, T081, TR11-04): after a backup was put back a person compares what may have gone out already. Hermetic fixture
 * backend: nothing is sent or ordered. The rules are proved by test_m45_after_restore and test_m45_migration_0112.
 */
import { expect, test } from "@playwright/test";
import type { ClientSpendingOut, RestoredItem, RestoredList } from "../src/contracts/generated";
import { usable } from "./fixtures/a11y";
import { CTX_EDITOR, err, installM37, m37Gets } from "./fixtures/m37-backend";
import { m39Gets } from "./fixtures/m39-backend";

const T = "2026-12-28T04:00:00.000Z";
const id = (n: number) => `0f8b7c1e-1111-4222-8333-44445555666${n}`;
const item = (n: number, over: Partial<RestoredItem>): RestoredItem => ({
  hold_id: id(n), kind: "publication", ref: `ref-${n}`, brand_id: "fx-brand-a", brand_name: "Fixture Brand", platform: "youtube", account_name: "Fixture channel", handle: null, planned_for: null, file: null, attempts: 0,
  started_by: null, started_at: null, most_micro_usd: null, last_known_at: null, held_at: T, state: "waiting", compared: null, decided_by: null, decided_at: null, you_may_decide: true, ...over,
});
const list = (waiting: RestoredItem[], over: Partial<RestoredList> = {}): RestoredList => ({ checked: true, waiting, more: false, earlier: [], ...over });
const ALL = [item(1, { kind: "account", last_known_at: T }), item(2, { planned_for: T }), item(3, { kind: "orders", brand_id: null, brand_name: null, platform: null, account_name: null }), item(4, { kind: "paid_run", ref: id(9), started_at: T, most_micro_usd: 500_000 })];
const spending: ClientSpendingOut = {
  tenant_id: "fx-client-a", open: true, closed_because: null, may_approve: true, code_needed: false, command: "", budgets: [], standing: [], runs: [], automations: [],
  owner_limits: { provider_microcredits: 1, total_microcredits: 1, note: "" },
};

test("a publisher marks a post as posted already, with its number, and releases the account", async ({ page }) => {
  let now = list(ALL);
  let sure = false;
  const log = await installM37(page, m39Gets(CTX_EDITOR), (c) => {
    if (c.path === "after-restore") return { body: now };
    if (c.path === `after-restore/${id(2)}/decide`) {
      if (!sure) return (sure = true), err(409, "PLATFORM_REF_NOT_CONFIRMED", "x");
      return (now = list(ALL.filter((x) => x.hold_id !== id(2)))), { body: item(2, { state: "done" }) };
    }
    if (c.path === `after-restore/${id(1)}/decide`) return (now = list(ALL.slice(2))), { body: item(1, { kind: "account", state: "released" }) };
    return undefined;
  });
  await page.goto("/workspace?tab=publishing");
  const card = page.getByTestId("after-restore");
  await expect(card).toContainText("Nothing goes out until a person compared it with the channels.");
  await expect(card.getByTestId("restored-item")).toHaveCount(2); // orders belong to the page Spending
  await expect(card.locator('[data-kind="account"]').getByTestId("restored-done")).toHaveCount(0);
  await usable(page);
  await card.locator('[data-kind="publication"]').getByTestId("restored-done").click();
  const send = page.getByRole("button", { name: "It is done already" });
  await page.getByLabel("Where did you look, and what was there?").fill("the channel shows it since 5:10");
  await expect(send).toBeDisabled();
  await page.getByTestId("restored-ref").fill("abc123");
  await send.click();
  await expect(page.getByTestId("restored-error")).toContainText("The platform does not confirm this number");
  await send.click();
  await expect(card.getByTestId("restored-item")).toHaveCount(1);
  const sent = log.calls.filter((c) => c.method === "POST" && c.path.endsWith("/decide"));
  expect(sent.map((c) => c.body)).toEqual([1, 2].map(() => ({ decision: "done", compared: "the channel shows it since 5:10", platform_ref: "abc123" })));
  await card.getByTestId("restored-release").click();
  await page.getByLabel("Where did you look, and what was there?").fill("no later post on the channel");
  await page.getByRole("button", { name: "I compared it" }).click();
  await expect(card).toHaveCount(0);
});

test("the page Spending shows the orders, and says who compares them", async ({ page }) => {
  await installM37(page, { ...m37Gets(CTX_EDITOR), "client-spending": spending, "after-restore": list(ALL.map((x) => ({ ...x, you_may_decide: false }))) });
  await page.goto("/spending");
  const card = page.getByTestId("after-restore");
  await expect(card.getByTestId("restored-item")).toHaveCount(2);
  await expect(card).toContainText("All orders of this client");
  await expect(card).toContainText("0.50");
  await expect(card.getByTestId("restored-who").first()).toHaveText("A billing approver of this client compares this.");
  await expect(card.getByRole("button")).toHaveCount(0);
  await page.setViewportSize({ width: 390, height: 844 });
  await usable(page);
});

test("a restore that is not finished is named; without a restore nothing is shown", async ({ page }) => {
  let now = list([], { checked: false });
  await installM37(page, { ...m37Gets(CTX_EDITOR), "client-spending": spending }, (c) => (c.path === "after-restore" ? { body: now } : undefined));
  await page.goto("/spending");
  await expect(page.getByTestId("after-restore")).toContainText("The operator has to finish it; until then nothing goes out at all.");
  now = list([]);
  await page.reload();
  await expect(page.getByTestId("budgets-empty")).toBeVisible();
  await expect(page.getByTestId("after-restore")).toHaveCount(0);
});
