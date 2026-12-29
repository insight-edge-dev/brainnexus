/** Mission 44 release: what a person sees on a server before anyone is signed in (every backend read answers 401). */
import { expect, test, type Page } from "@playwright/test";

const TOKEN = "bninv1.abcDEF_-0123456789";
async function signedOut(page: Page) {
  const posts: { path: string; body: Record<string, unknown> }[] = [];
  await page.route("**/api/**", async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname.replace("/api/", "");
    const json = (body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (req.method() === "POST") posts.push({ path, body: req.postDataJSON() });
    if (path === "auth/status") return json({ oidc: "CONFIGURED", reason: null, login_available: true, rp_logout_available: false, session_cookie: "__Host-bn_session", dev_tokens_allowed: false });
    if (path === "auth/login" || path === "auth/invitation/start") return json({ authorization_url: "https://idp.example/authorize?x=1", state: "s".repeat(32), expires_in_s: 600 });
    if (path === "auth/invitation/complete" || path === "auth/callback") return json({ error_code: "FORBIDDEN", reason: "EMAIL_MISMATCH", message: "the signed-in identity does not match this invitation" }, 403);
    return json({ error_code: "UNAUTHENTICATED", message: "Sign in required.", correlation_id: "c", retryable: false, details: null }, 401);
  });
  await page.route("https://idp.example/**", (r) => r.fulfill({ contentType: "text/html", body: "<h1>identity provider</h1>" }));
  return posts;
}

test("a signed-out person finds the way in from any page and lands at the identity provider", async ({ page }) => {
  const posts = await signedOut(page);
  await page.goto("/content");
  await page.getByTestId("go-sign-in").first().click();
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fcontent$/);
  await expect(page.getByTestId("connection-error")).toHaveCount(0);
  await expect(page.getByTestId("sign-in-go")).toBeDisabled();
  await page.getByTestId("sign-in-client").fill("acme");
  await page.getByTestId("sign-in-go").click();
  await expect(page).toHaveURL(/^https:\/\/idp\.example\//);
  expect(posts).toContainEqual({ path: "auth/login", body: { redirect_uri: expect.stringMatching(/\/auth\/callback$/), tenant_id: "acme", brand_id: null } });
});

test("the platform administrator has a button, and /session offers a sign-in too", async ({ page }) => {
  const posts = await signedOut(page);
  await page.goto("/session");
  await expect(page.getByTestId("session")).toHaveAttribute("data-state", "SIGNED_OUT");
  await page.getByLabel("Client to sign in to").fill("acme");
  await expect(page.getByTestId("auth-sign-in")).toBeEnabled();
  await page.getByTestId("auth-sign-in-platform").click(); // also before anybody is signed in
  await expect(page).toHaveURL(/^https:\/\/idp\.example\//);
  expect(posts.at(-1)?.body).toMatchObject({ tenant_id: "platform-operator", brand_id: null });
  await page.goto("/sign-in");
  await page.getByTestId("sign-in-platform").click();
  await expect(page).toHaveURL(/^https:\/\/idp\.example\//);
  expect(posts.at(-1)?.body.tenant_id).toBe("platform-operator");
});

test("a person of single brands chooses one of their own after the sign-in", async ({ page }) => {
  const posts = await signedOut(page);
  await page.route("**/api/auth/callback", (r) =>
    r.fulfill({ status: 403, contentType: "application/json", body: JSON.stringify({ error_code: "FORBIDDEN", reason: "BRAND_REQUIRED", message: "choose one of your brands", brands: [{ brand_id: "acme-bread", name: "Acme Bread" }, { brand_id: "acme-tea", name: "Acme Tea" }] }) }),
  );
  await page.goto("/sign-in?client=acme&next=/content");
  await page.getByRole("link", { name: "Continue to the identity provider" }).click();
  await expect(page).toHaveURL(/^https:\/\/idp\.example\//);
  await page.goto(`/auth/callback?code=the-code&state=${"s".repeat(32)}`);
  const choose = page.getByTestId("choose-brand");
  await expect(choose).toContainText("the sign-in needs the brand");
  await expect(page.getByTestId("auth-callback")).not.toContainText("no access");
  await expect(choose).toContainText("may ask you once more");
  await choose.getByRole("button", { name: "Acme Tea" }).click();
  await expect(page).toHaveURL(/^https:\/\/idp\.example\//); // straight on, without a page in between
  expect(posts.at(-1)).toMatchObject({ path: "auth/login", body: { tenant_id: "acme", brand_id: "acme-tea" } });
  await page.goto("/sign-in");
  expect(await page.evaluate(() => window.sessionStorage.getItem("bn.after-sign-in"))).toBe("/content"); // the page asked for at first
});

test("an invited person accepts: the token leaves the address bar, and the callback hands it over once", async ({ page }) => {
  const posts = await signedOut(page);
  await page.goto(`/invitation#client=acme&token=${TOKEN}`);
  await expect(page.getByTestId("invitation")).toHaveAttribute("data-state", "ready");
  expect(page.url()).not.toContain("bninv1");
  await page.getByTestId("invitation-accept").click();
  await expect(page).toHaveURL(/^https:\/\/idp\.example\//);
  await page.goto(`/auth/callback?code=the-code&state=${"s".repeat(32)}`);
  await expect(page.getByTestId("auth-callback")).toContainText("EMAIL_MISMATCH");
  const redirect_uri = expect.stringMatching(/\/auth\/callback$/);
  expect(posts.filter((p) => p.path.startsWith("auth/"))).toEqual([
    { path: "auth/invitation/start", body: { tenant_id: "acme", redirect_uri } },
    { path: "auth/invitation/complete", body: { code: "the-code", state: "s".repeat(32), redirect_uri, tenant_id: "acme", token: TOKEN } },
  ]);
  expect(await page.evaluate(() => JSON.stringify({ ...window.sessionStorage, ...window.localStorage }))).not.toContain("bninv1");
  await page.goto("/invitation#client=acme");
  await expect(page.getByTestId("invitation")).toHaveAttribute("data-state", "incomplete");
});

test("the state of the services is asked again right after the sign-in, and a missing sign-in is not an outage", async ({ page }) => {
  await signedOut(page);
  let signedIn = false;
  const at = new Date().toISOString();
  await page.route("**/api/auth/callback", (r) => {
    signedIn = true;
    return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ session_id: "s-1", actor_id: "owner", scope: { tenant_id: "platform-operator", brand_id: null, property_id: null }, roles: ["platform_admin"], auth_method: "oidc", mfa: false, created_at: at, last_seen_at: at }) });
  });
  await page.route("**/api/sandbox/system/health", async (r) => {
    if (!signedIn) return r.fallback(); // 401, as from the server
    return r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ status: "ok", service: "application", synthetic: true, checked_at: at, database: null, temporal: null, objectstore: null, worker_heartbeat: null, watchdog_last_seen: null, production: "HOLD", live_publishing: false, paid_usage: false, spend_cap_minor: 0 }) });
  });
  await page.goto("/session");
  await expect(page.getByTestId("health-indicator")).toContainText("Not signed in");
  await page.goto(`/auth/callback?code=the-code&state=${"s".repeat(32)}`);
  await expect(page.getByTestId("auth-callback")).toContainText("Signed in as");
  await expect(page.getByTestId("health-indicator")).toContainText("Services answer", { timeout: 5_000 }); // long before the next round of the clock (30 s)
});
