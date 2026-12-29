/**
 * Mission 48 (PROPOSED ADR-0088; beyond RC4): the two people of a release are appointed on the team page of a client, by the Super Admin alone.
 * Hermetic fixture backend, invented people; the rules themselves are proved by test_m48_release_roles.
 */
import { expect, test } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { CTX_ADMIN, CTX_EDITOR, T, installM37, posts, summary } from "./fixtures/m37-backend";
import { m38Gets, member } from "./fixtures/m38-backend";

const C = "clients/fx-client-a";
const ROLES = ["billing_approver", "brand_editor", "client_viewer", "financial_reviewer", "publisher", "release_human", "release_reviewer", "sandbox_approver", "sandbox_reviewer", "tenant_admin"];
const service = { managed: true, mail: true, roles: ROLES, may_invite: true };
const team = {
  [`${C}/team`]: { items: [member("fx-writer", ["brand_editor"], { version: 4 })], total: 1 },
  [`${C}/invitations`]: { items: [], total: 0 }, [`${C}/sign-in-service`]: service, [`${C}/people-activity`]: { items: [], total: 0 },
};

for (const width of [1440, 390])
  test(`the Super Admin appoints the reviewer of a client's publications (${width})`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    const log = await installM37(page, { ...m38Gets(CTX_ADMIN), "platform/clients": { items: [{ ...summary(1), tenant_id: "fx-client-a" }], total: 1 }, ...team }, (c) =>
      c.method === "POST" && c.path === `${C}/invitations`
        ? { status: 201, body: { invitation_id: "fx-inv-rel", tenant_id: "fx-client-a", actor_id: "rae.sample", display_name: "Rae Sample", kind: "internal", roles: ["release_reviewer"], brand_id: null, account_ids: null,
            email_normalized: "rae@example.test", subject_binding: null, status: "pending", failed_attempts: 0, expires_at: "2026-12-31T10:00:00.000Z", created_by: "fx-admin", created_at: T, version: 1, replayed: false,
            token: "fixture-invitation-token", sign_in: { done: true, text: "The person got an e-mail with a link to choose a password.", one_time_password: null } } }
        : undefined);
    await page.goto("/workspace?tenant=fx-client-a&tab=team");
    const form = page.getByTestId("inv-form");
    await expect(form.locator("label", { has: page.getByTestId("inv-role-release_reviewer") })).toContainText("Release reviewer");
    await expect(form.locator("label", { has: page.getByTestId("inv-role-release_human") })).toContainText("Release approver");
    await expect(form).toContainText("two different people, and neither of them made it");
    await form.getByTestId("inv-actor").fill("rae.sample");
    await form.getByTestId("inv-name").fill("Rae Sample");
    await form.getByTestId("inv-email").fill("rae@example.test");
    // never both, and never together with the administration of the client
    await form.getByTestId("inv-role-release_reviewer").check();
    await form.getByTestId("inv-role-release_human").check();
    await expect(form.getByTestId("inv-errors")).toContainText("two different people: choose one of the two roles");
    await expect(form.getByTestId("inv-create")).toBeDisabled();
    await form.getByTestId("inv-role-release_human").uncheck();
    await form.getByTestId("inv-role-tenant_admin").check();
    await expect(form.getByTestId("inv-errors")).toContainText("An administrator cannot review or release publications");
    await form.getByTestId("inv-role-tenant_admin").uncheck();
    await usable(page, `release roles ${width}`);
    await form.getByTestId("inv-create").click();
    await expect(page.getByTestId("inv-link")).toContainText("fixture-invitation-token");
    expect(posts(log.calls, `${C}/invitations`)[0].body).toEqual({ actor_id: "rae.sample", display_name: "Rae Sample", roles: ["release_reviewer"], brand_id: null, email: "rae@example.test" });
  });

test("an administrator of the client is not offered these roles, and can still take one away", async ({ page }) => {
  const log = await installM37(page, { ...m38Gets(CTX_EDITOR), ...team, [`${C}/team`]: { items: [member("fx-editor", ["tenant_admin"]), member("fx-rae", ["release_reviewer"], { version: 2 })], total: 2 } }, (c) =>
    c.method === "POST" && c.path === `${C}/team/fx-rae/roles`
      ? { body: { actor_id: "fx-rae", roles: ["publisher"], version: 3, revoked_sessions: 1, sign_in: { done: true, text: "The sign-in service follows the change.", one_time_password: null } } } : undefined);
  await page.goto("/workspace?tab=team");
  for (const r of ["release_reviewer", "release_human"]) await expect(page.getByTestId(`inv-role-${r}`)).toHaveCount(0);
  const row = page.locator('[data-testid="team-row"][data-actor="fx-rae"]');
  await expect(row).toContainText("Release reviewer");
  await row.getByTestId("team-edit").click();
  const form = page.getByTestId("team-edit-form");
  await expect(form.getByTestId("team-role-release_human")).toHaveCount(0);
  await form.getByTestId("team-role-release_reviewer").uncheck();
  await form.getByTestId("team-role-publisher").check();
  await form.getByTestId("team-save").click();
  await expect(page.getByTestId("sign-in-outcome")).toHaveAttribute("data-done", "yes");
  expect(posts(log.calls, `${C}/team/fx-rae/roles`)[0].body).toEqual({ roles: ["publisher"], expected_version: 2 });
});
