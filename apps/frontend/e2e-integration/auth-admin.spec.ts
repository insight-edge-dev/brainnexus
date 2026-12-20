import { expect, test, type Browser, type Page } from "@playwright/test";

/**
 * Batch 8 lane D — connected sign-in + tenant administration against the DEVELOPMENT-ONLY loopback OIDC provider
 * (`./dev.sh idp up`, backend env from `./dev.sh idp env`, memberships from `./dev.sh idp seed`).
 * Skips with a reason when the backend reports no identity provider or the configured IdP is not the dev provider.
 *
 * Flow: tenant admin signs in from /admin (tenant-wide) → operator signs in (tenant + brand) and starts a Central Brain
 * content request → the operator's own decision is refused (SELF_APPROVAL) → an independent MFA approver decides →
 * a suspended user is refused → the admin revokes the approver's sessions → logout. All identities are synthetic; the
 * sandbox records every decision SANDBOX_SYNTHETIC (and these memberships human=false), so nothing can satisfy a gate.
 */
const TENANT = "tenant-synthetic-1";
const BRAND = "brand-synthetic-a";
const PROPERTY = "property-synthetic-a1";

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

/** Same-origin fetch from the page, so the browser sets Origin (backend CSRF check for cookie sessions). */
async function api(page: Page, method: string, path: string, body?: unknown): Promise<{ status: number; json: Json }> {
  return page.evaluate(
    async ({ method, path, body }) => {
      const headers: Record<string, string> = { accept: "application/json" };
      if (body !== undefined) headers["content-type"] = "application/json";
      if (method === "POST") headers["idempotency-key"] = `e2e-${crypto.randomUUID()}`;
      const r = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), credentials: "include" });
      let json: Json = {};
      try {
        json = (await r.json()) as Json;
      } catch {
        json = {};
      }
      return { status: r.status, json };
    },
    { method, path, body },
  );
}

async function devIdpOrSkip(page: Page): Promise<void> {
  const st = await page.request.get("/api/auth/status");
  const status = st.ok() ? ((await st.json()) as Json) : {};
  test.skip(status.login_available !== true, "no identity provider configured (./dev.sh idp up + ./dev.sh idp env, restart backend)");
  const start = await page.request.post("/api/auth/login", { data: { redirect_uri: callback(page), tenant_id: TENANT, brand_id: null } });
  test.skip(!start.ok(), `login start refused (HTTP ${start.status()})`);
  const url = String(((await start.json()) as Json).authorization_url ?? "");
  const host = new URL(url).hostname;
  test.skip(host !== "127.0.0.1" && host !== "localhost", "the configured identity provider is not the loopback dev provider");
  const page1 = await page.request.get(url);
  test.skip(!(await page1.text()).includes("DEVELOPMENT ONLY"), "the configured identity provider is not the dev provider");
}

function callback(page: Page): string {
  return new URL("/auth/callback", page.url() && page.url() !== "about:blank" ? page.url() : (test.info().project.use.baseURL ?? "http://127.0.0.1:3100")).href;
}

/** API-started sign-in with a login_hint (the dev provider then redirects straight back to /auth/callback). */
async function signIn(page: Page, user: string, brand: string | null): Promise<string> {
  const r = await page.request.post("/api/auth/login", { data: { redirect_uri: callback(page), tenant_id: TENANT, brand_id: brand } });
  expect(r.ok()).toBeTruthy();
  const url = String(((await r.json()) as Json).authorization_url);
  await page.goto(`${url}&login_hint=${encodeURIComponent(user)}`);
  const cb = page.getByTestId("auth-callback");
  await expect(cb).not.toHaveAttribute("data-state", /idle|working/, { timeout: 20_000 });
  return (await cb.getAttribute("data-state")) ?? "";
}

async function newPage(browser: Browser, baseURL: string | undefined): Promise<Page> {
  const ctx = await browser.newContext({ baseURL });
  const page = await ctx.newPage();
  await loopbackOnly(page);
  await page.goto("/session");
  return page;
}

test("dev IdP: admin sign-in, operator action, independent MFA approval, admin revoke, logout", async ({ browser, baseURL }) => {
  test.setTimeout(180_000);
  const admin = await newPage(browser, baseURL);
  await devIdpOrSkip(admin);

  // 1) tenant admin signs in from /admin (tenant selection: tenant-wide, no brand), through the dev IdP's user list
  await admin.goto("/admin");
  await expect(admin.getByTestId("admin-signin")).toBeEnabled({ timeout: 15_000 });
  await admin.getByTestId("admin-signin").click();
  await admin.locator("a[data-user=dev-admin]").click();
  await expect(admin.getByTestId("auth-callback")).toHaveAttribute("data-state", "done", { timeout: 20_000 });
  const me = (await (await admin.request.get("/api/auth/session")).json()) as Json;
  expect(me.roles).toEqual(["tenant_admin"]);
  expect(me.mfa).toBe(true);
  await admin.goto("/admin");
  await expect(admin.getByTestId("admin-page")).toHaveAttribute("data-can-administer", "yes", { timeout: 15_000 });
  await expect(admin.locator("[data-testid=admin-membership-row][data-actor=dev-operator]")).toBeVisible({ timeout: 15_000 });
  // no self-administration: the admin's own row is locked
  await expect(admin.locator("[data-testid=admin-membership-row][data-actor=dev-tenant-admin] [data-testid=admin-remove]")).toBeDisabled();

  // 2) operator (tenant + brand) starts a Central Brain content request
  const op = await newPage(browser, baseURL);
  expect(await signIn(op, "dev-operator", BRAND)).toBe("done");
  const channels = await api(op, "GET", "/api/sandbox/channels?limit=100");
  expect(channels.status).toBe(200);
  const ch = (channels.json.items as Json[]).find((c) => c.brand_id === BRAND && c.platform === "whatsapp");
  expect(ch, "a synthetic WhatsApp channel for the brand").toBeTruthy();
  const created = await api(op, "POST", "/api/sandbox/content-requests", {
    brand_id: BRAND, property_id: PROPERTY, platform: "whatsapp", channel_id: ch!.channel_id,
    brief: "Create educational WhatsApp content explaining basic risk management in forex trading (synthetic e2e)", format: "text", engine: "central_brain",
  });
  expect([200, 201, 202]).toContain(created.status);
  const requestId = String(created.json.request_id);
  let approvalId = "";
  let assetHash: unknown = null;
  await expect
    .poll(async () => {
      const r = await api(op, "GET", `/api/sandbox/content-requests/${requestId}`);
      const a = (r.json.approval ?? null) as Json | null;
      approvalId = a ? String(a.approval_id ?? "") : "";
      assetHash = a?.asset_hash ?? null;
      return approvalId && assetHash ? approvalId : "";
    }, { timeout: 90_000, intervals: [1_000, 2_000, 3_000] })
    .not.toBe("");
  // the persistent sandbox holds more than one page of approvals: follow next_cursor
  let item: Json | undefined;
  for (let cursor: string | null = null, n = 0; !item && n < 50; n++) {
    const res: { json: Json } = await api(op, "GET", `/api/sandbox/approvals?limit=100${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`);
    item = (res.json.items as Json[]).find((a) => a.approval_id === approvalId);
    cursor = (res.json.next_cursor as string | null) ?? null;
    if (!cursor) break;
  }
  expect(item?.decision).toBe("PENDING");
  const decision = { decision: "approve", asset_hash: assetHash };

  // 3) the operator cannot approve their own request (R16-02), even holding the approver role with MFA
  const self = await api(op, "POST", `/api/sandbox/approvals/${approvalId}/decision`, decision);
  expect(self.status).toBe(409);
  expect(self.json.error_code).toBe("SELF_APPROVAL");

  // 4) a suspended user and an approver without MFA are refused at sign-in
  const sus = await newPage(browser, baseURL);
  expect(await signIn(sus, "dev-suspended", BRAND)).toBe("error");
  await expect(sus.getByTestId("auth-callback")).toContainText("ACCOUNT_SUSPENDED");
  expect(await signIn(sus, "dev-approver-nomfa", BRAND)).toBe("error");

  // 5) an independent approver with MFA decides
  const ap = await newPage(browser, baseURL);
  expect(await signIn(ap, "dev-approver", BRAND)).toBe("done");
  const go = await api(ap, "POST", `/api/sandbox/approvals/${approvalId}/decision`, decision);
  expect(go.status).toBe(200);
  expect(go.json.decision).toBe("GO");
  expect(go.json.approver_id).toBe("dev-approver");

  // 6) the admin revokes every session of the approver; the approver is signed out
  await admin.goto("/admin");
  const row = admin.locator("[data-testid=admin-session-row][data-actor=dev-approver]").first();
  await expect(row).toBeVisible({ timeout: 15_000 });
  await row.getByTestId("admin-revoke-actor").click();
  await expect(admin.getByTestId("admin-session-result")).toContainText("session(s) revoked");
  expect((await ap.request.get("/api/auth/session")).status()).toBe(401);
  await expect(admin.locator("[data-testid=admin-denial-row][data-reason=ACCOUNT_SUSPENDED]").first()).toBeVisible();

  // 7) logout: operator via the API, admin via the page
  expect((await api(op, "POST", "/api/auth/logout", {})).json.revoked).toBe(true);
  expect((await op.request.get("/api/auth/session")).status()).toBe(401);
  await admin.getByTestId("admin-signout").click();
  await expect.poll(async () => (await admin.request.get("/api/auth/session")).status(), { timeout: 10_000 }).toBe(401);
});

test("/admin without an identity-provider session shows disabled actions with a reason", async ({ page }) => {
  const external = await loopbackOnly(page);
  await page.goto("/admin");
  await expect(page.getByTestId("admin-page")).toHaveAttribute("data-can-administer", "no", { timeout: 15_000 });
  await expect(page.getByTestId("admin-memberships")).toContainText(/identity-provider session|Signed out|sign in/i);
  await expect(page.getByTestId("admin-grant-submit")).toBeDisabled();
  expect(external).toEqual([]);
});
