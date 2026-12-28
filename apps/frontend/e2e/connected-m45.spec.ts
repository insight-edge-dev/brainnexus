/**
 * Mission 45 dashboards against the hermetic fixture backend: platform administrators, a plan change with its limits, a seen
 * incident, and what the Super Admin reads instead of the client's own actions. Synthetic fixtures, no backend evidence.
 */
import { expect, test } from "@playwright/test";
import { baseFixtures } from "./fixtures/connected-backend";
import { CTX_ADMIN, CTX_EDITOR, PLANS, T, client, err, installM37, posts, summary } from "./fixtures/m37-backend";
import { m38Gets } from "./fixtures/m38-backend";

const person = (n: string, over: Record<string, unknown> = {}) => ({
  membership_id: `fx-m-${n}`, actor_id: `fx-${n}`, added_by: "deploy-identity", added_at: T, last_sign_in_at: T, account_status: "active", open_sessions: 2, you: false, ...over,
});
const request = (over: Record<string, unknown> = {}) => ({
  request_id: "fx-req-1", actor_id: "fx-mira", person_name: "Mira Example", requested_by: "Olaf Sample", reason: "holiday cover", requested_at: T, expires_at: "2026-12-28T10:00:00.000Z",
  state: "open", closed_by: null, closed_in: null, closed_note: null, closed_at: null, server_confirmation_from: "2026-12-22T10:00:00.000Z", for_you: false, ...over,
});
const admins = (over: Record<string, unknown> = {}) => ({ items: [person("admin", { you: true }), person("second")], requests: [request()], able_to_act: 2, wait_hours: 24, ...over });
const ACCESS = { actor_id: "fx-admin", tenant_id: "platform-operator", auth_method: "oidc", mfa: true, can_administer: false, reason: "ADMIN_ROLE_REQUIRED", assignable_roles: [] };
const adminGets = (list: unknown = admins()) => ({ ...m38Gets(CTX_ADMIN), "admin/access": ACCESS, "admin/platform-administrators": list });

test.describe("platform administrators", () => {
  test("confirm a request, end another one's sessions, remove another one; never oneself", async ({ page }) => {
    const log = await installM37(page, adminGets(), (c) => {
      if (c.method !== "POST" || !c.path.startsWith("admin/platform-administrators/")) return undefined;
      return { body: c.path.endsWith("/sessions/end") ? { revoked_sessions: 2 } : admins() };
    });
    await page.goto("/admin");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("People & access");
    for (const gone of ["admin-memberships", "admin-sessions", "admin-denials", "padmins-only-one"]) await expect(page.getByTestId(gone)).toHaveCount(0);
    const me = page.locator('[data-testid="padmin-row"][data-actor="fx-admin"]');
    await expect(me.getByRole("button")).toHaveCount(0);
    await expect(me.getByRole("link", { name: /Session/ })).toHaveAttribute("href", "/session");

    await expect(page.getByTestId("padmin-request")).toContainText("Asked by Olaf Sample");
    await page.getByTestId("padmin-confirm").click();
    await expect(page.getByTestId("padmin-dialog")).toContainText("Make Mira Example a platform administrator?");
    await page.getByTestId("padmin-dialog-reason").fill("yes");
    await expect(page.getByTestId("padmin-dialog-submit")).toBeDisabled();
    await page.getByTestId("padmin-dialog-reason").fill("spoke with Mira by phone");
    await page.getByTestId("padmin-dialog-submit").click();
    await expect(page.getByTestId("padmins-done")).toContainText("Mira Example is a platform administrator now");
    expect(posts(log.calls, "admin/platform-administrators/requests/fx-req-1/decision")[0].body).toEqual({ decision: "confirm", note: "spoke with Mira by phone" });

    const other = page.locator('[data-testid="padmin-row"][data-actor="fx-second"]');
    await other.getByTestId("padmin-end").click();
    await page.getByTestId("padmin-dialog-reason").fill("stolen laptop");
    await page.getByTestId("padmin-dialog-submit").click();
    await expect(page.getByTestId("padmins-done")).toContainText("2 open sessions of fx-second ended");
    expect(posts(log.calls, "admin/platform-administrators/fx-m-second/sessions/end")[0].body).toEqual({ reason: "stolen laptop" });

    await other.getByTestId("padmin-remove").click();
    await page.getByTestId("padmin-dialog-reason").fill("left the company");
    await page.getByTestId("padmin-dialog-submit").click();
    await expect(page.getByTestId("padmins-done")).toContainText("no longer a platform administrator");
  });

  test("the last administrator: a warning, and the backend's refusal in plain words", async ({ page }) => {
    await installM37(page, adminGets(admins({ able_to_act: 1, requests: [request({ for_you: true })] })), (c) =>
      c.method === "POST" && c.path.endsWith("/remove") ? err(409, "LAST_PLATFORM_ADMIN", "the last platform administrator") : undefined);
    await page.goto("/admin");
    await expect(page.getByTestId("padmins-only-one")).toContainText("Add a second administrator now");
    await expect(page.getByTestId("padmin-confirm")).toHaveCount(0);
    await expect(page.getByTestId("padmin-request-own")).toBeVisible();
    await page.getByTestId("padmin-remove").click();
    await page.getByTestId("padmin-dialog-reason").fill("no longer needed");
    await page.getByTestId("padmin-dialog-submit").click();
    await expect(page.getByTestId("padmins-error")).toContainText("Add another one first");
  });

  test("without a sign-in the page says what is missing; a client's administrator keeps their own page", async ({ page }) => {
    await installM37(page, { ...m38Gets(CTX_ADMIN), "admin/access": { ...ACCESS, auth_method: "dev_token", mfa: false } }, (c) =>
      c.path === "admin/platform-administrators" ? err(403, "ADMIN_SESSION_REQUIRED", "a session is needed") : undefined);
    await page.goto("/admin");
    await expect(page.locator('[data-testid="padmins-error"][data-code="ADMIN_SESSION_REQUIRED"]')).toContainText("signed in with a personal account");
    await expect(page.getByTestId("padmins-table")).toHaveCount(0);
    const log = await installM37(page, { ...m38Gets(CTX_EDITOR), "admin/access": { ...ACCESS, tenant_id: "fx-client-a" } });
    await page.goto("/admin");
    await expect(page.getByTestId("admin-memberships")).toBeVisible();
    await expect(page.getByTestId("platform-admins")).toHaveCount(0);
    expect(log.calls.some((c) => c.path === "admin/platform-administrators")).toBe(false);
  });
});

test.describe("People & access as a client's administrator", () => {
  const OWN = { ...ACCESS, tenant_id: "fx-client-a", can_administer: true, reason: null, assignable_roles: ["brand_editor", "client_viewer"] };
  for (const width of [1440, 390])
    test(`the form says what is still needed, and a list that fails says so (${width})`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      let down = true;
      const log = await installM37(page, { ...m38Gets(CTX_EDITOR), "admin/access": OWN, "admin/memberships": { items: [] }, "admin/denials": { items: [] } }, (c) =>
        c.path.startsWith("admin/sessions") ? (down ? err(503, "UNAVAILABLE", "try again later") : { status: 200, body: { items: [] } }) : undefined);
      await page.goto("/admin");
      const form = page.getByTestId("admin-grant-form");
      await expect(form.getByTestId("admin-grant-missing")).toContainText("the identifier, the name, at least one role");
      await expect(form.getByTestId("admin-grant-submit")).toBeDisabled();
      await expect(form.getByLabel("Identifier from the sign-in service")).toHaveClass(/input/);
      const card = await page.getByTestId("admin-memberships").boundingBox();
      const field = await form.getByLabel("Name in the records").boundingBox();
      expect(field!.x - card!.x).toBeGreaterThanOrEqual(12);
      await form.getByLabel("Identifier from the sign-in service").fill("somebody");
      await form.getByLabel("Name in the records").fill("some-body");
      await form.locator('[data-role="brand_editor"]').check();
      await expect(form.getByTestId("admin-grant-submit")).toBeEnabled();
      await expect(page.getByTestId("admin-sessions-error")).toContainText("could not be loaded");
      down = false;
      await page.getByTestId("admin-sessions-error").getByRole("button", { name: "Try again" }).click();
      await expect(page.getByTestId("admin-sessions")).toContainText("Nobody is signed in");
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
      expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
    });
});

const PREVIEW = {
  tenant_id: "fx-client-a", old_plan_id: "fx-plan-std", new_plan_id: "fx-plan-big", new_plan_name: "Fixture Big", client_version: 3, limits_version: 4, changes: 2,
  limits: [
    { limit: "max_brands", old: 5, new: 9, in_use: 1, too_low: false },
    { limit: "max_accounts", old: 20, new: 1, in_use: 2, too_low: true },
    { limit: "max_automations", old: 10, new: 10, in_use: 1, too_low: false },
    { limit: "max_concurrent_runs", old: 2, new: 2, in_use: null, too_low: false },
  ],
};
const planGets = () => ({
  ...m38Gets(CTX_ADMIN),
  "platform/plans": { items: [...PLANS.items, { ...PLANS.items[0], plan_id: "fx-plan-big", name: "Fixture Big" }] },
  "platform/clients/fx-client-a/plan-preview": PREVIEW,
});

test.describe("a client's plan", () => {
  test("old and new limits are shown, and only the confirmed numbers are sent", async ({ page }) => {
    let n = 0;
    const after = { ...client(), plan_id: "fx-plan-big", version: 4, entitlements: { ...client().entitlements, max_brands: 9, max_accounts: 1, version: 5 } };
    const log = await installM37(page, planGets(), (c) => {
      if (c.method !== "POST" || c.path !== "platform/clients/fx-client-a/plan") return undefined;
      n += 1;
      return n === 1 ? err(409, "PLAN_LIMITS_CHANGED", "read them again") : { body: after };
    });
    await page.goto("/platform/clients/fx-client-a");
    await expect(page.getByTestId("plan-now")).toHaveText("Fixture Standard");
    await expect(page.getByTestId("plan-continue")).toHaveCount(0);
    await page.getByTestId("plan-pick").selectOption("fx-plan-big");
    await expect(page.getByTestId("plan-preview").locator('[data-limit="max_brands"]')).toContainText(/5\s*9\s*1/);
    await expect(page.getByTestId("plan-preview").locator('[data-changed="yes"]')).toHaveCount(2);
    await expect(page.getByTestId("plan-preview-too-low")).toContainText("accounts");
    expect(posts(log.calls, "platform/clients/fx-client-a/plan")).toHaveLength(0);
    for (const outcome of ["error", "done"]) {
      await page.getByTestId("plan-continue").click();
      await expect(page.getByTestId("plan-dialog-limits")).toBeVisible();
      await page.getByTestId("plan-dialog-reason").fill("bought the big plan");
      await page.getByTestId("plan-dialog-submit").click();
      await expect(page.getByTestId(`plan-${outcome}`)).toBeVisible();
    }
    expect(posts(log.calls, "platform/clients/fx-client-a/plan")[1].body).toEqual({
      plan_id: "fx-plan-big", confirmed_limits: { max_brands: 9, max_accounts: 1, max_automations: 10, max_concurrent_runs: 2 },
      expected_client_version: 3, expected_limits_version: 4, reason: "bought the big plan",
    });
    await expect(page.getByTestId("limit-max_brands")).toHaveValue("9"); // the limits form does not put the old ones back
  });
});

test.describe("a seen incident", () => {
  const gets = (ctx: unknown) => ({ ...baseFixtures(), context: ctx, "platform/incidents/acknowledgements": { items: [] } });

  test("a platform administrator records it with a reason; the page says what it means and how it is closed", async ({ page }) => {
    let seen = false;
    const ack = { incident_id: "fx-incident-0001", service_id: "fx-backend-api", kind: "STALE_HEARTBEAT", opened_at: T, service_recovered: true, reason: "test server was off", acknowledged_by: "fx-admin", acknowledged_at: T };
    const log = await installM37(page, gets(CTX_ADMIN), (c) => {
      if (c.path !== "platform/incidents/acknowledgements") return undefined;
      if (c.method === "POST") seen = true;
      return { status: c.method === "POST" ? 201 : 200, body: { items: seen ? [ack] : [] } };
    });
    await page.goto("/health");
    await expect(page.getByTestId("watchdog-meaning")).toContainText("does not mean that something is broken now");
    await page.getByTestId("incident-acknowledge").click();
    await page.getByTestId("incident-dialog-reason").fill("test server was off");
    await page.getByTestId("incident-dialog-submit").click();
    await expect(page.getByTestId("incident-seen")).toContainText("seen by fx-admin");
    await expect(page.getByTestId("incident-acknowledge")).toHaveCount(0);
    await expect(page.getByTestId("watchdog-incident")).toContainText("not acknowledged at the watchdog"); // still its own state
    expect(posts(log.calls, "platform/incidents/acknowledgements")[0].body).toEqual({ incident_id: "fx-incident-0001", reason: "test server was off" });
  });

  test("other people see the incident but no action, and nothing is asked for them", async ({ page }) => {
    const log = await installM37(page, gets(CTX_EDITOR));
    await page.goto("/health");
    await expect(page.getByTestId("watchdog-incident")).toHaveCount(1);
    await expect(page.getByTestId("incident-acknowledge")).toHaveCount(0);
    expect(log.calls.some((c) => c.path.startsWith("platform/incidents"))).toBe(false);
  });
});

test("the Super Admin reads who connects channels, and gets no button for it", async ({ page }) => {
  await installM37(page, { ...m38Gets(CTX_ADMIN), "platform/clients": { items: [{ ...summary(1), tenant_id: "fx-client-a" }], total: 1, limit: 100, offset: 0 } });
  await page.goto("/workspace?tab=connections&tenant=fx-client-a");
  await expect(page.getByTestId("yt-foreign-tenant")).toContainText("Only the client's own people connect its channels.");
  await expect(page.getByTestId("yt-connections")).toHaveCount(0);
  await expect(page.getByTestId("wa-panel")).toHaveCount(0);
});
