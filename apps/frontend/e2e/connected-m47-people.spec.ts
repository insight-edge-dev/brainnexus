/**
 * Mission 47 (PROPOSED ADR-0086; beyond RC4): people and roles from the pages alone. One action changes the application and the sign-in
 * service; the pages say when only one side is done. Hermetic fixture backend, invented people; the rules are proved by test_m47_people,
 * the way to a real Keycloak by tools/ci/idp_up_check.sh.
 */
import { expect, test } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { CTX_ADMIN, CTX_EDITOR, T, err, installM37, posts, summary } from "./fixtures/m37-backend";
import { m38Gets, member } from "./fixtures/m38-backend";

const OP = "clients/platform-operator", C = "clients/fx-client-a";
const ROLES = ["billing_approver", "brand_editor", "client_viewer", "financial_reviewer", "publisher", "sandbox_approver", "sandbox_reviewer", "tenant_admin"];
const service = (mail: boolean, over: Record<string, unknown> = {}) => ({ managed: true, mail, roles: ROLES, may_invite: true, ...over });
const said = (text: string, over: Record<string, unknown> = {}) => ({ done: true, text, one_time_password: null, ...over });
const invitation = (org: string, name: string, sign_in: unknown) => ({
  invitation_id: "fx-inv-new", tenant_id: org, actor_id: "rita.sample", display_name: name, kind: "internal", roles: ["financial_reviewer"], brand_id: null, account_ids: null, email_normalized: "rita@example.test",
  subject_binding: null, status: "pending", failed_attempts: 0, expires_at: "2026-12-31T10:00:00.000Z", created_by: "fx-admin", created_at: T, version: 1, replayed: false, token: "fixture-invitation-token", sign_in,
});
const DID = {
  items: [
    { seq: 9, at: T, by: "fx-admin", action: "team.member_suspended", person: "fx-writer", client: "fx-client-a", roles: null, reason: "left the company" },
    { seq: 8, at: T, by: "fx-admin", action: "team.member_invited", person: "rita.sample", client: null, roles: ["financial_reviewer"], reason: null },
  ],
  total: 2,
};
const superAdmin = (mail: boolean) => ({
  ...m38Gets(CTX_ADMIN),
  "admin/access": { actor_id: "fx-admin", tenant_id: "platform-operator", auth_method: "oidc", mfa: true, can_administer: false, reason: "ADMIN_ROLE_REQUIRED", assignable_roles: [] },
  "admin/platform-administrators": { items: [], requests: [], able_to_act: 2, wait_hours: 24 },
  "platform/clients": { items: [summary(1), summary(2)], total: 2 },
  [`${OP}/team`]: { items: [], total: 0 },
  [`${OP}/invitations`]: { items: [], total: 0 },
  [`${OP}/sign-in-service`]: service(mail),
  [`${OP}/people-activity`]: DID,
});

for (const width of [1440, 390])
  test(`the Super Admin invites a reviewer on People & Access; nothing is done on a server (${width})`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const log = await installM37(page, superAdmin(true), (c) =>
      c.method === "POST" && c.path === `${OP}/invitations` ? { status: 201, body: invitation("platform-operator", "Rita Sample", said("The person got an e-mail with a link to choose a password. It is valid for 24 hours.")) } : undefined);
    await page.goto("/admin");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("People & access");
    const form = page.getByTestId("inv-form");
    await expect(form).toContainText("Nothing has to be done anywhere else.");
    await expect(form.locator('[data-testid^="inv-role-"]')).toHaveCount(2); // the platform's organization has reviewers and billing approvers only
    await expect(form.getByTestId("inv-role-billing_approver")).toBeVisible();
    await expect(form).toContainText("settles orders whose cost is unclear");
    for (const id of ["inv-brand", "inv-accounts", "inv-subject", "inv-checked"]) await expect(form.getByTestId(id)).toHaveCount(0);
    await expect(page.getByTestId("team-add-form")).toHaveCount(0);
    await form.getByTestId("inv-actor").fill("rita.sample");
    await form.getByTestId("inv-name").fill("Rita Sample");
    await form.getByTestId("inv-email").fill("rita@example.test");
    await form.getByTestId("inv-role-financial_reviewer").check();
    await usable(page, `people and access ${width}`);
    await form.getByTestId("inv-create").click();
    await expect(page.getByTestId("inv-link")).toContainText("fixture-invitation-token");
    await expect(page.getByTestId("sign-in-outcome")).toContainText("got an e-mail with a link");
    await expect(page.getByTestId("one-time-password")).toHaveCount(0);
    expect(posts(log.calls, `${OP}/invitations`)[0].body).toEqual({ actor_id: "rita.sample", display_name: "Rita Sample", roles: ["financial_reviewer"], brand_id: null, email: "rita@example.test" });

    await expect(page.getByTestId("client-people-open").first()).toHaveAttribute("href", "/workspace?tenant=fx-client-1&tab=team");
    const did = page.getByTestId("people-activity-row");
    await expect(did.first()).toContainText("Suspended");
    await expect(did.first()).toContainText("left the company");
    await expect(did.nth(1)).toContainText("Financial reviewer");
    await expect(page.getByTestId("people-activity")).not.toContainText("team.member");
  });

test("without an e-mail service: the address is confirmed by hand, and the password is there once", async ({ page }) => {
  const log = await installM37(page, superAdmin(false), (c) =>
    c.method === "POST" && c.path === `${OP}/invitations`
      ? { status: 201, body: invitation("platform-operator", "Rita Sample", said("Give this password to the person yourself.", { one_time_password: "FixtureOnlyOnceAbcd2" })) }
      : undefined);
  await page.goto("/admin");
  await page.getByTestId("inv-actor").fill("rita.sample");
  await page.getByTestId("inv-name").fill("Rita Sample");
  await page.getByTestId("inv-email").fill("rita@example.test");
  await page.getByTestId("inv-role-financial_reviewer").check();
  await expect(page.getByTestId("inv-errors")).toContainText("check the address with the person");
  await expect(page.getByTestId("inv-create")).toBeDisabled();
  await page.getByTestId("inv-checked").check();
  await page.getByTestId("inv-create").click();
  await expect(page.getByTestId("one-time-password")).toHaveText("FixtureOnlyOnceAbcd2");
  await usable(page, "a password that works once");
  expect((posts(log.calls, `${OP}/invitations`)[0].body as { address_checked: boolean }).address_checked).toBe(true);
  await page.getByTestId("sign-in-outcome-hide").click();
  await expect(page.getByText("FixtureOnlyOnceAbcd2")).toHaveCount(0);
  await expect(page.getByTestId("inv-link")).toBeVisible(); // the link is still to be handed over
  expect(await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]))).not.toContain("FixtureOnlyOnce");
});

const clientAdmin = (svc: unknown) => ({
  ...m38Gets(CTX_EDITOR), [`${C}/team`]: { items: [member("fx-editor", ["tenant_admin"]), member("fx-writer", ["brand_editor"], { version: 4 })], total: 2 },
  [`${C}/invitations`]: { items: [], total: 0 }, [`${C}/sign-in-service`]: svc, [`${C}/people-activity`]: DID,
});

test("a client's administrator changes a role: when only one side is done the page says so and repeats it", async ({ page }) => {
  const log = await installM37(page, clientAdmin(service(true)), (c) => {
    if (c.method !== "POST") return undefined;
    if (c.path === `${C}/team/fx-writer/roles`) return { body: { actor_id: "fx-writer", roles: ["publisher"], version: 5, revoked_sessions: 1, sign_in: said("The sign-in service does not answer.", { done: false }) } };
    if (c.path === `${C}/team/fx-writer/sign-in`) return { body: said("The sign-in service follows the change.") };
    return undefined;
  });
  await page.goto("/workspace?tab=team");
  const row = page.locator('[data-testid="team-row"][data-actor="fx-writer"]');
  await expect(row.getByTestId("sign-in-look")).toBeVisible();
  await expect(page.getByTestId("team-add-form")).toHaveCount(0); // people come by invitation
  await expect(row.getByTestId("team-disable")).toHaveCount(0); // Suspend does it, with a reason
  await row.getByTestId("team-edit").click();
  const form = page.getByTestId("team-edit-form");
  await expect(form.getByTestId("team-role-billing_approver")).toHaveCount(0); // only the Super Admin gives this one
  await expect(page.getByTestId("inv-role-billing_approver")).toHaveCount(0);
  await form.getByTestId("team-role-brand_editor").uncheck();
  await form.getByTestId("team-role-publisher").check();
  await form.getByTestId("team-save").click();
  const outcome = page.getByTestId("sign-in-outcome");
  await expect(outcome).toHaveAttribute("data-done", "no");
  await expect(outcome).toContainText("not yet at the sign-in service for Fixture fx-writer");
  await usable(page, "a change that is half done");
  await outcome.getByTestId("sign-in-repeat-now").click();
  await expect(outcome).toHaveAttribute("data-done", "yes");
  expect(posts(log.calls, `${C}/team/fx-writer/roles`)[0].body).toEqual({ roles: ["publisher"], expected_version: 4 });
  expect(posts(log.calls, `${C}/team/fx-writer/sign-in`)[0].body).toEqual({ action: "repeat" });
  expect(log.calls.some((c) => c.method === "PATCH")).toBe(false);
});

test("the Super Admin gives the role of a billing approver on the team page of a client", async ({ page }) => {
  await installM37(page, { ...superAdmin(true), "platform/clients": { items: [{ ...summary(1), tenant_id: "fx-client-a" }], total: 1 }, [`${C}/team`]: { items: [member("fx-writer", ["brand_editor"])], total: 1 }, [`${C}/invitations`]: { items: [], total: 0 }, [`${C}/sign-in-service`]: service(true), [`${C}/people-activity`]: DID });
  await page.goto("/workspace?tenant=fx-client-a&tab=team");
  await expect(page.getByTestId("inv-role-billing_approver")).toBeVisible();
  await page.getByTestId("team-edit").click();
  await expect(page.getByTestId("team-role-billing_approver")).toBeVisible();
});

test("a billing approver of a client settles its unclear orders under Spending approvals", async ({ page }) => {
  const id = "00000000-0000-4000-8000-000000000904", path = `guardian/open-orders/${id}/settle`;
  const order = { request_id: id, tenant_id: "fx-client-a", client_name: "Fixture client", brand_id: "fx-brand-a", brand_name: "Fixture brand", provider_id: "heygen", operation: "video", model_id: "fixture-film", sent_at: T, since: T, needs_person: true, charged: "unknown", provider_ref: null, reserved_micro_usd: 2_000_000, why: "The answer was not clear.", you_may_settle: true };
  const asked: string[] = [];
  const spending = { tenant_id: "fx-client-a", open: false, closed_because: null, may_approve: false, code_needed: false, command: null, budgets: [], standing: [], runs: [], automations: [], owner_limits: null };
  const gets = (roles: string[]) => ({ ...m38Gets({ ...CTX_EDITOR, roles }), "client-spending": spending, "guardian/open-orders": { answer_limit_minutes: 15, items: [order] } });
  const log = await installM37(page, gets(["billing_approver"]), (c) => (c.path === path ? { body: { request_id: id, settled: true, charged_micro_usd: 0 } } : undefined));
  await page.goto("/spending");
  await expect(page.getByTestId("open-order")).toContainText("Fixture client");
  await usable(page, "unclear orders for a billing approver");
  await page.getByTestId("open-order-settle").click();
  await page.getByTestId("settle-no").check();
  await page.getByTestId("settle-dialog-reason").fill("Bill of December, not on it");
  await page.getByTestId("settle-dialog-submit").click();
  await expect(page.getByTestId("settle-done")).toContainText("nothing was charged");
  expect(posts(log.calls, path)[0].body).toEqual({ tenant_id: "fx-client-a", charged_usd: null, evidence: "Bill of December, not on it" });
  await page.goto("about:blank"); // the approver's own page reads its list again after settling: that is not counted below
  page.on("request", (r) => (r.url().includes("open-orders") ? asked.push(r.url()) : undefined));
  await installM37(page, gets(["publisher"]));
  await page.goto("/spending");
  await expect(page.getByTestId("budgets-empty")).toBeVisible();
  await expect(page.getByTestId("open-order")).toHaveCount(0);
  expect(asked).toEqual([]);
});

test("a lost phone: only after speaking with the person; one's own sign-in is never changed here", async ({ page }) => {
  const state = { managed: true, mail: true, account: "ready", second_step: true, fits: true, may_repair: false, may_renew: true, text: "Can sign in." };
  const log = await installM37(page, { ...clientAdmin(service(true)), [`${C}/team/fx-writer/sign-in`]: state, [`${C}/team/fx-editor/sign-in`]: state }, (c) =>
    c.method === "POST" && c.path === `${C}/team/fx-writer/sign-in` ? { body: said("The old password and the old authenticator no longer work. The person got an e-mail with a link, valid for 24 hours.") } : undefined);
  await page.goto("/workspace?tab=team");
  const row = page.locator('[data-testid="team-row"][data-actor="fx-writer"]');
  await row.getByTestId("sign-in-look").click();
  await expect(row.getByTestId("sign-in-state")).toContainText("with an authenticator app");
  await row.getByTestId("sign-in-renew").click();
  await expect(page.getByTestId("confirm-submit")).toBeDisabled();
  await usable(page, "a new sign-in");
  await page.getByTestId("sign-in-said").check();
  await page.getByTestId("confirm-submit").click();
  await expect(page.getByTestId("sign-in-outcome")).toContainText("no longer work");
  expect(posts(log.calls, `${C}/team/fx-writer/sign-in`)[0].body).toEqual({ action: "renew", spoke_with_person: true });
  const mine = page.locator('[data-testid="team-row"][data-actor="fx-editor"]');
  await mine.getByTestId("sign-in-look").click();
  await expect(mine.getByTestId("sign-in-state")).toBeVisible();
  await expect(mine.getByTestId("sign-in-renew")).toHaveCount(0);
});

test("a client's administrator on a server without e-mail reads who can invite; a refusal is said in words", async ({ page }) => {
  await installM37(page, clientAdmin(service(false, { may_invite: false })));
  await page.goto("/workspace?tab=team");
  await expect(page.getByTestId("inv-form")).toContainText("only the platform administrator can invite people");
  await page.getByTestId("inv-actor").fill("nia.sample");
  await page.getByTestId("inv-name").fill("Nia Sample");
  await page.getByTestId("inv-email").fill("nia@example.test");
  await page.getByTestId("inv-role-publisher").check();
  await expect(page.getByTestId("inv-create")).toBeDisabled();
  await installM37(page, clientAdmin(service(true)), (c) => (c.method === "POST" && c.path === `${C}/invitations` ? err(503, "SIGN_IN_SERVICE_DOWN", "The sign-in service does not answer. Nothing was done. Try again in a few minutes.") : undefined));
  await page.goto("/workspace?tab=team");
  await page.getByTestId("inv-actor").fill("nia.sample");
  await page.getByTestId("inv-name").fill("Nia Sample");
  await page.getByTestId("inv-email").fill("nia@example.test");
  await page.getByTestId("inv-role-publisher").check();
  await page.getByTestId("inv-create").click();
  await expect(page.getByTestId("inv-action-error")).toContainText("Nothing was done");
});
