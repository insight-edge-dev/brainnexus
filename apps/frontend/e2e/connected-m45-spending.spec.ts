/**
 * Mission 45 (PROPOSED ADR-0076, T23; beyond RC4): a person allows a budget, sees what is missing for a real piece, confirms its
 * exact highest cost, and decides what happens with a piece that stopped because a provider was away. Hermetic fixture
 * backend: nothing is ordered. The rules are proved by test_m45_client_spending_db and test_m45_provider_hold*.
 */
import { expect, test } from "@playwright/test";
import type { ClientSpendingOut, EngineCheck, PaidOffer, ProviderHoldOut, SpendingApproval } from "../src/contracts/generated";
import { CID, detail, m41Gets, portalMe, REAL } from "./fixtures/m41-backend";
import { studioGets } from "./fixtures/studio";
import { usable } from "./fixtures/a11y";
import { modeOf } from "../src/lib/spending-client";
import { CTX_EDITOR, err, installM37, m37Gets, type Call } from "./fixtures/m37-backend";

const T = "2026-12-27T10:00:00.000Z";
const RUN = "0f8b7c1e-1111-4222-8333-444455556666";
const COMMAND = "./dev.sh paid-starts code --client fx-client-a --person fx-editor";
const posts = (calls: Call[], end: string) => calls.filter((c) => c.method === "POST" && c.path.endsWith(end));

const budget = (over: Partial<SpendingApproval> = {}): SpendingApproval => ({
  seq: 7, brand_id: null, provider_id: "openai", automation_id: null, automation_name: null, period: "month", max_microcredits: 1_000_000, per_run_max_microcredits: 500_000, human_name: "Bela Biller",
  human_role: "billing_approver", reason: "first test", expires_at: T, created_at: T, state: "in_force", spent_microcredits: 200_000, reserved_microcredits: 0, unclear_microcredits: 0, held_microcredits: 0, left_microcredits: 800_000, ...over,
});
const overview = (over: Partial<ClientSpendingOut> = {}): ClientSpendingOut => ({
  tenant_id: "fx-client-a", open: true, closed_because: null, may_approve: true, code_needed: true, command: COMMAND, budgets: [], standing: [], runs: [], automations: [],
  owner_limits: { by_provider: { openai: 10_000_000, elevenlabs: 10_000_000, heygen: 10_000_000 }, total_microcredits: 40_000_000, note: "Nothing on this page raises them." }, ...over,
});
const offer = (over: Partial<PaidOffer> = {}): PaidOffer => ({
  possible: true, missing: [], format: "faceless_short", max_microcredits: 778_000, max_usd: "0.7780", by_provider: [{ provider_id: "openai", max_microcredits: 650_000, max_usd: "0.6500" }, { provider_id: "elevenlabs", max_microcredits: 128_000, max_usd: "0.1280" }],
  code_needed: true, command: COMMAND, ...over,
});

test("the dashboards say whether new pieces are simulated or can be real", () => {
  const says = (over: Partial<ClientSpendingOut>) => { const m = modeOf(overview(over)); return [m.real, m.text]; };
  expect(says({ open: false, closed_because: { code: "CLIENT_SPENDING_OFF", provider_id: null, detail: "real content is switched off here", who: "the operator" } })).toEqual([false, "New pieces are simulated and cost nothing. Real content is switched off here."]);
  expect(says({})[0]).toBe(false);
  expect(says({ budgets: [budget({ state: "used_up" })] })[0]).toBe(false);
  expect(says({ budgets: [budget()] })).toEqual([true, "A person starts a real piece by confirming its highest cost; every other piece is simulated."]);
  expect(says({ standing: [budget({ automation_id: "a" })] })[0]).toBe(false); // a standing approval spends within the budget
  expect(says({ budgets: [budget()], standing: [budget({ automation_id: "a" })] })[1]).toContain("1 automation makes real pieces within an approved amount.");
});

test("switched off: the page says why and who can change it, and offers no form", async ({ page }) => {
  const why = { code: "CLIENT_SPENDING_OFF", provider_id: null, detail: "real AI content for clients is switched off on this installation", who: "the owner of this installation" };
  await installM37(page, { ...m37Gets(CTX_EDITOR), "client-spending": overview({ open: false, closed_because: why }) });
  await page.goto("/spending");
  await expect(page.getByTestId("spending-closed")).toContainText("Everything is simulated here now.");
  await expect(page.getByTestId("spending-closed-why")).toContainText("Who can change it: the owner of this installation");
  await expect(page.getByTestId("budgets-empty")).toBeVisible();
  await expect(page.getByTestId("budget-open")).toHaveCount(0);
});

for (const [width, height] of [[1440, 900], [390, 844]] as const)
  test(`at ${width} px a client reads its own limit, and only who approves spending reads the approvals`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    const failed: string[] = [];
    page.on("response", (r) => (r.status() >= 400 && /\/api\/sandbox\/(client-spending|media\/generations)/.test(r.url()) ? failed.push(r.url()) : undefined));
    const tests = {
      mode: "development", ready: true, available_here: true, closed_because: null, providers: [], total_limit_microcredits: 3_000_000, total_spent_microcredits: null, total_reserved_microcredits: null,
      total_remaining_microcredits: 1_250_000, stopped: null, label: "test", rate_verification: "OWNER_VERIFIED_INDEPENDENT_PENDING", counts_as_gate_evidence: false, read_at: T,
    };
    await installM37(page, {
      ...m37Gets(CTX_EDITOR), ...studioGets(), "portal/me": portalMe("editor"), "media/generations/test-mode": tests,
      "client-spending": overview({ may_approve: false, command: null, owner_limits: null, in_force: { budget: true, standing: 2 } }),
    });
    await page.goto("/avatar-studio/engines");
    const budget = page.getByTestId("test-mode").last();
    await expect(budget).toContainText("Limit");
    await expect(budget).toContainText("3.00");
    await expect(budget).toContainText("1.25");
    await expect(budget).not.toContainText(/Spent|Reserved|Prices:|undefined|null|NaN/);
    await expect(page.getByTestId("test-provider")).toHaveCount(0);
    await page.goto("/spending");
    await expect(page.getByTestId("spending-no-amounts")).toContainText("2 automations make real pieces within an approved amount.");
    await expect(page.getByRole("link", { name: "Plan and credits" }).last()).toHaveAttribute("href", "/plan");
    await expect(page.getByTestId("budgets-empty")).toHaveCount(0); // it does not say that there is none
    await expect(page.getByTestId("owner-limits")).toHaveCount(0);
    await expect(page.locator("main")).not.toContainText(/USD|undefined|null/);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    expect(failed).toEqual([]);
  });

test("while the account is not known yet the page says that it loads", async ({ page }) => {
  await installM37(page, { ...m37Gets(CTX_EDITOR), "client-spending": overview() });
  let go: () => void = () => undefined;
  const held = new Promise<void>((r) => (go = r));
  await page.route(/\/api\/sandbox\/context/, async (r) => (await held, r.fallback()));
  await page.goto("/spending");
  await expect(page.getByText("Loading the spending approvals…")).toBeVisible();
  await expect(page.getByTestId("budget-open")).toHaveCount(0);
  go();
  await expect(page.getByTestId("budget-open")).toBeVisible();
  await expect(page.getByText("Loading the spending approvals…")).toHaveCount(0);
});

test("a budget is allowed in the person's name and ended with a reason", async ({ page }) => {
  let now = overview();
  const log = await installM37(page, { ...m37Gets(CTX_EDITOR) }, (c) => {
    if (c.path === "client-spending") return { body: now };
    if (c.path === "client-spending/budgets") return (now = overview({ budgets: [budget()] })), { status: 201, body: budget() };
    if (c.path === "client-spending/7/end") return (now = overview({ budgets: [budget({ state: "ended" })] })), { body: budget({ state: "ended" }) };
    return undefined;
  });
  await page.goto("/spending");
  await page.getByTestId("budget-open").click();
  const send = page.getByTestId("budget-submit");
  await page.getByTestId("budget-most").fill("11");
  await page.getByTestId("budget-piece").fill("0.5");
  await page.getByTestId("budget-name").fill("Bela Biller");
  await page.getByTestId("budget-reason").fill("first test");
  await page.getByTestId("budget-code").fill("ABCD-EFGH-JKLM");
  await expect(page.getByTestId("budget-form")).toContainText("At most USD 10.00: the owner's limit.");
  await expect(send).toBeDisabled();
  await page.getByTestId("budget-most").fill("1");
  await expect(send).toHaveText("Allow USD 1.00 in my name");
  await send.click();
  await expect(page.getByTestId("budget-left")).toHaveText("USD 0.80 left");
  expect(posts(log.calls, "/budgets")[0].body).toMatchObject({ provider_id: "openai", period: "month", max_microcredits: 1_000_000, per_run_max_microcredits: 500_000, full_name: "Bela Biller", code: "ABCD-EFGH-JKLM" });
  await page.getByTestId("budget-end").click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("textbox").fill("the test is over");
  await dialog.getByRole("button", { name: "End it now" }).click();
  await expect(page.getByTestId("budget")).toHaveAttribute("data-state", "ended");
});

test("without the right a person sees the budgets and cannot allow or end one", async ({ page }) => {
  await installM37(page, { ...m37Gets(CTX_EDITOR), "client-spending": overview({ may_approve: false, budgets: [budget({ state: "used_up", left_microcredits: 0 })] }) });
  await page.goto("/spending");
  await expect(page.getByTestId("budget")).toContainText("USD 0.00 left");
  await expect(page.getByTestId("spending-role")).toBeVisible();
  await expect(page.getByTestId("budget-open")).toHaveCount(0);
  await expect(page.getByTestId("budget-end")).toHaveCount(0);
});

const hold = (over: Partial<ProviderHoldOut> = {}): ProviderHoldOut => ({
  provider_id: "elevenlabs", provider: "ElevenLabs", code: "RETRIES_EXHAUSTED", since: T, answered_since: null, may_decide: true, decision: null, piece: null,
  held: [{ part: "voice", unit_id: "u1", provider_id: "elevenlabs", because: "unavailable" }, { part: "voice", unit_id: "u2", provider_id: "elevenlabs", because: "not_ordered" }],
  kept: [{ part: "script", count: 1 }, { part: "picture", count: 3 }], others: [{ engine: "heygen", label: "HeyGen voice", provider_id: "heygen" }], ...over,
});
const graph = (provider_hold: ProviderHoldOut) => ({
  attempt: 1, automation_id: null, brand_id: "fx-brand-a", client_view: false, content_id: CID, correlation_id: null, costs_visible: false, created_at: T, current: [], duration_ms: 10, edges: [], error_code: null, files: [],
  id: RUN, kind: "production", media_status: REAL, moving: false, next: [], nodes: [], origin: "real_provider", parent: null, production_run_id: RUN, revision: "r1", stalled: false, started_by: null, state: "held", tenant_id: "fx-client-a",
  test_run: false, timeline: [], title: "Fixture run", totals: null, updated_at: T, workflow: null, provider_hold,
});

test("a piece held by a provider that is away: another engine is refused with the reason, waiting leads to a confirmed new try", async ({ page }) => {
  let now = hold();
  let newer = true;
  const piece = { brand_id: "fx-brand-a", pipeline: "shorts" as const, topic: "Leverage in practice", language: "en" as const };
  const answers: PaidOffer[] = [offer({ possible: false, missing: [{ code: "CLIENT_BUDGET_MISSING", provider_id: "openai", detail: "OpenAI: nobody has approved a budget for this client", who: "the Super Admin" }] }), offer()];
  const log = await installM37(page, m41Gets("editor"), (c) => {
    if (c.path === `executions/production/${RUN}/graph`) return { body: graph(now) };
    if (c.path === `executions/production/${RUN}/provider-choice`) {
      if ((c.body as { choice: string }).choice === "other_engine") return err(409, "ENGINE_NOT_APPROVED", "the Super Admin has not opened this engine for the client");
      return (now = hold({ decision: { choice: "wait", engine: null, by: "fx-editor", at: T, checks: [] }, piece })), { body: now };
    }
    if (c.path === `content/items/${CID}` && c.method === "GET") return { body: detail({ production_run_id: newer ? "another-run" : RUN, version: 3 }) };
    if (c.path === `content/items/${CID}/regenerate/offer`) return { body: answers.shift() ?? offer() };
    if (c.path === `content/items/${CID}/regenerate`) return { body: { production_run_id: "1f8b7c1e-1111-4222-8333-444455556666" } };
    return undefined;
  });
  await page.goto(`/executions/production/${RUN}`);
  await expect(page.getByTestId("hold-parts")).toHaveText("This piece is held because ElevenLabs is unavailable. Missing because of it: 1 voice. Not ordered any more: 1 voice.");
  await expect(page.getByTestId("hold-meanwhile")).toContainText("Already made and kept: 1 script, 3 pictures.");
  await expect(page.getByTestId("real-run")).toHaveCount(0);
  await page.getByTestId("hold-use-heygen").click();
  await expect(page.getByTestId("provider-hold")).toContainText("the Super Admin has not opened this engine for the client");
  await page.getByTestId("hold-wait").click();
  await expect(page.getByTestId("hold-decision")).toContainText("Decision: wait for ElevenLabs (by fx-editor");
  // somebody made a newer version in the meantime: this page replaces nothing
  await page.getByTestId("real-look").click();
  await expect(page.getByTestId("provider-hold")).toContainText("This piece has a newer version (3)");
  newer = false;
  // nothing can be confirmed while something is missing
  await page.getByTestId("real-look").click();
  await expect(page.getByTestId("real-missing-list")).toContainText("Who can change it: the Super Admin");
  await expect(page.getByTestId("real-start")).toHaveCount(0);
  await page.getByTestId("real-look").click();
  await expect(page.getByTestId("real-most")).toHaveText("USD 0.7780");
  await page.getByTestId("real-start").click();
  await expect(page.getByTestId("real-confirm-yes")).toBeDisabled();
  await page.getByTestId("real-code").fill("ABCD-EFGH-JKLM");
  expect(posts(log.calls, `content/items/${CID}/regenerate`)).toEqual([]);
  await page.getByTestId("real-confirm-yes").click();
  await expect(page.getByTestId("real-open-run")).toBeVisible();
  const sent = posts(log.calls, `content/items/${CID}/regenerate`); // the next version of the same piece, no second piece
  expect(sent).toHaveLength(1);
  expect(sent[0].body).toEqual({ expected_version: 1, paid: { confirm: true, max_microcredits: 778_000, code: "ABCD-EFGH-JKLM" } });
});

test("when the script is missing, a person can choose our own rules and sees what was checked", async ({ page }) => {
  const others = [{ engine: "own_script", label: "our own script rules", provider_id: "local" }];
  const away = hold({ provider_id: "openai", provider: "OpenAI", held: [{ part: "script", unit_id: null, provider_id: "openai", because: "unavailable" }], kept: [], others });
  const checks: EngineCheck[] = [{ check: "words", ok: true, detail: "whole approved sentences of the brand fill this format" }, { check: "price", ok: true, detail: "it costs nothing and uses no provider's account" }];
  let g = graph(away);
  await installM37(page, { ...m41Gets("editor") }, (c) => {
    if (c.path === `executions/production/${RUN}/graph`) return { body: g };
    if (c.path !== `executions/production/${RUN}/provider-choice`) return undefined;
    g = graph({ ...away, decision: { choice: "other_engine", engine: "own_script", by: "fx-editor", at: "2027-01-05T10:00:00.000Z", checks } });
    return { body: g.provider_hold };
  });
  await page.goto(`/executions/production/${RUN}`);
  await page.getByTestId("hold-use-own_script").click();
  await expect(page.getByTestId("hold-decision")).toContainText("Decision: go on with our own script rules");
  await expect(page.getByTestId("hold-checks")).toContainText("Checked: it costs nothing");
  await usable(page, "a run whose script is missing");
});

test("a person without the right sees the hold and no choice", async ({ page }) => {
  await installM37(page, { ...m41Gets("editor"), [`executions/production/${RUN}/graph`]: graph(hold({ may_decide: false })) });
  await page.goto(`/executions/production/${RUN}`);
  await expect(page.getByTestId("provider-hold")).toContainText("An editor, publisher or administrator of the client decides");
  await expect(page.getByTestId("hold-wait")).toHaveCount(0);
  await usable(page, "a run that waits for a provider");
});
