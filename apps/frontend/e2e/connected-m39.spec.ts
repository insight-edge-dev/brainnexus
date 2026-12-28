/**
 * Mission 39 lane G against the hermetic fixture backend (project "connected-fixtures"): channel connections (YouTube
 * OAuth start → SANDBOX MOCK consent → callback page → backend callback; scopes granted vs required; health,
 * refresh, revoke; capabilities; experimental WhatsApp gateway console), publishing history (AMBIGUOUS shown
 * honestly, human resolve only where allowed), YouTube analytics (nulls = not reported, proposals only), team
 * invitations + lifecycle, approval sign-offs ("1 of 2", financial reviewer, invalidation, revision), Super Admin
 * integration readiness, the 404 "not found" state, brand approval policy and Studio settings additions.
 * Every action must reach the BFF with the documented method, path and body; nothing leaves loopback; no OAuth state,
 * code or token is kept in browser storage. Fixtures are synthetic; none of this is backend evidence.
 */
import { expect, test, type Page } from "@playwright/test";
import { CTX_EDITOR, CTX_VIEWER, CTX_APPROVER, automation, err, installM37, posts, type Call } from "./fixtures/m37-backend";
import { JOBS, SIGNOFFS, U, WA_ACCOUNTS, WA_JOB, WA_LEASE, invitation, job, m39Gets, ytConn } from "./fixtures/m39-backend";

const START = (transport: "mock" | "real", url = "https://accounts.google.com/o/oauth2/v2/auth?client_id=sandbox-mock") => ({
  session_id: "fx-oauth-session-1",
  account_id: "fx-acc-yt3",
  purpose: "connect",
  state: "fxstate0123456789abcdef",
  code_challenge: "fxchallenge",
  code_challenge_method: "S256",
  scopes: [`${U}youtube.upload`, `${U}youtube.readonly`, `${U}yt-analytics.readonly`],
  redirect_uri: "http://127.0.0.1:3150/oauth/youtube/callback",
  expires_at: "2026-12-21T10:10:00.000Z",
  authorization_url: url,
  transport,
  synthetic: transport === "mock",
});

async function noOAuthInStorage(page: Page) {
  const dump = await page.evaluate(() => JSON.stringify({ l: { ...window.localStorage }, s: { ...window.sessionStorage }, c: document.cookie }));
  expect(dump).not.toContain("fxstate0123456789abcdef");
  expect(dump).not.toContain("fxmockcode");
  expect(dump).not.toMatch(/refresh_token|access_token/);
}

test.describe("Channel connections: YouTube", () => {
  test("lists channels with granted vs required scopes, capabilities and the WhatsApp gateway readiness", async ({ page }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR));
    await page.goto("/workspace?tab=connections");
    const yt = page.getByTestId("yt-connections");
    await expect(yt.getByTestId("yt-live-off")).toHaveText("Live uploads OFF");
    const a1 = yt.locator('[data-testid=yt-account][data-account="fx-acc-yt"]');
    await expect(a1).toHaveAttribute("data-status", "connected");
    await expect(a1.getByTestId("yt-transport")).toHaveText("SIMULATED transport");
    await expect(a1.locator('[data-testid=yt-scopes-row][data-scope="youtube.upload"]')).toHaveAttribute("data-granted", "true");
    await expect(a1.getByTestId("yt-scopes")).toHaveAttribute("data-complete", "true");
    const a2 = yt.locator('[data-testid=yt-account][data-account="fx-acc-yt2"]');
    await expect(a2).toHaveAttribute("data-status", "needs_reauth");
    await expect(a2.getByTestId("yt-channel")).toContainText("not reported");
    await expect(a2.getByTestId("yt-scopes-missing")).toContainText("youtube.upload");
    await expect(a2.getByTestId("yt-connect")).toHaveText("Reconnect channel");
    await expect(yt.locator('[data-testid=yt-account][data-account="fx-acc-yt3"]')).toHaveAttribute("data-status", "not_connected");
    // Only YouTube accounts are listed (Instagram/WhatsApp are not YouTube channels).
    await expect(yt.getByTestId("yt-account")).toHaveCount(3);
    await expect(page.locator('[data-testid=caps-row][data-platform="youtube"]')).toContainText("youtube_short");
    await expect(page.getByTestId("caps-disabled")).toContainText("instagram");
    // WhatsApp: experimental, disabled by default; the manual admin work order is the default path.
    await expect(page.getByTestId("wa-readiness")).toHaveAttribute("data-status", "EXPERIMENTAL_DISABLED_BY_DEFAULT");
    await expect(page.getByTestId("wa-default-path")).toHaveText("Order for a person");
    expect(log.external).toEqual([]);
    expect(log.calls.some((c) => c.path === "youtube/connections" && c.search.includes("brand_id=fx-brand-a"))).toBe(true);
  });

  test("connect (mock transport): start → SANDBOX MOCK consent → callback page posts state + code + redirect URI; nothing stored client-side", async ({ page, baseURL }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) => {
      if (c.method === "POST" && c.path === "youtube/accounts/fx-acc-yt3/oauth/start") return { status: 201, body: START("mock") };
      if (c.method === "POST" && c.path === "youtube/oauth/mock-consent") return { body: { code: "fxmockcode", state: "fxstate0123456789abcdef", synthetic: true } };
      if (c.method === "POST" && c.path === "youtube/oauth/callback") return { body: ytConn("fx-acc-yt3", { channel_title: "Fixture Third Channel", youtube_channel_id: "UCfixture000000000000003" }) };
      return undefined;
    });
    await page.goto("/workspace?tab=connections");
    const row = page.locator('[data-testid=yt-account][data-account="fx-acc-yt3"]');
    await row.getByTestId("yt-connect").click();
    await expect(row.getByTestId("yt-mock-consent")).toContainText("SIMULATED");
    const start = posts(log.calls, "youtube/accounts/fx-acc-yt3/oauth/start")[0];
    expect(start.body).toEqual({ redirect_uri: `${baseURL}/oauth/youtube/callback` });
    expect(start.headers["idempotency-key"]).toMatch(/^yt-oauth-start-/);
    await row.getByTestId("yt-mock-consent-go").click();
    await expect(page).toHaveURL(/\/oauth\/youtube\/callback$/);
    await expect(page.getByTestId("yt-cb-done")).toHaveAttribute("data-status", "connected");
    await expect(page.getByTestId("yt-cb-mock")).toHaveText("SIMULATED consent");
    await expect(page.getByTestId("yt-cb-channel")).toHaveText("Fixture Third Channel");
    await expect(page.getByTestId("yt-cb-scopes")).toHaveAttribute("data-complete", "true");
    expect(posts(log.calls, "youtube/oauth/mock-consent")[0].body).toEqual({ state: "fxstate0123456789abcdef" });
    const cb = posts(log.calls, "youtube/oauth/callback");
    expect(cb).toHaveLength(1);
    expect(cb[0].body).toEqual({ state: "fxstate0123456789abcdef", code: "fxmockcode", redirect_uri: `${baseURL}/oauth/youtube/callback` });
    await noOAuthInStorage(page);
    expect(log.external).toEqual([]);
  });

  test("real transport: a non-Google authorization URL is refused and never followed", async ({ page }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) => (c.method === "POST" && c.path.endsWith("/oauth/start") ? { status: 201, body: START("real", "https://evil.example.test/o/oauth2/v2/auth") } : undefined));
    await page.goto("/workspace?tab=connections");
    const row = page.locator('[data-testid=yt-account][data-account="fx-acc-yt3"]');
    await row.getByTestId("yt-connect").click();
    await expect(row.getByTestId("yt-action-error")).toContainText("not one of Google");
    await expect(page).toHaveURL(/\/workspace/);
    expect(log.external).toEqual([]);
  });

  test("start refused (redirect not allowlisted) is explained", async ({ page }) => {
    await installM37(page, m39Gets(CTX_EDITOR), (c) => (c.path.endsWith("/oauth/start") ? err(422, "REDIRECT_URI_NOT_ALLOWLISTED", "redirect URI is not allowlisted") : undefined));
    await page.goto("/workspace?tab=connections");
    await page.locator('[data-testid=yt-account][data-account="fx-acc-yt3"]').getByTestId("yt-connect").click();
    const e = page.getByTestId("yt-action-error");
    await expect(e).toHaveAttribute("data-code", "REDIRECT_URI_NOT_ALLOWLISTED");
    await expect(e).toContainText("not registered");
  });

  test("health, refresh and revoke (reason) reach the backend", async ({ page }) => {
    const health = { account_id: "fx-acc-yt", brand_id: "fx-brand-a", account_status: "connected_synthetic", connection: ytConn("fx-acc-yt"), healthy: false, readiness: "UNHEALTHY", live_enabled: false, blockers: [{ code: "ACCOUNT_NEEDS_REAUTH", detail: "grant expired" }], config: "NOT_READY", transport: "mock" };
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) => {
      if (c.method === "GET" && c.path === "youtube/accounts/fx-acc-yt/health") return { body: health };
      if (c.method === "POST" && c.path === "youtube/accounts/fx-acc-yt/refresh") return { body: { ...health, healthy: true, readiness: "SANDBOX_PUBLISH_READY", blockers: [] } };
      if (c.method === "POST" && c.path === "youtube/accounts/fx-acc-yt/revoke") return { body: ytConn("fx-acc-yt", { status: "revoked", paused_schedules: 2, provider_revocation: "REVOKED" }) };
      return undefined;
    });
    await page.goto("/workspace?tab=connections");
    const row = page.locator('[data-testid=yt-account][data-account="fx-acc-yt"]');
    await row.getByTestId("yt-health").click();
    await expect(row.getByTestId("yt-health-panel")).toHaveAttribute("data-readiness", "UNHEALTHY");
    await expect(row.getByTestId("yt-health-blockers")).toContainText("ACCOUNT_NEEDS_REAUTH");
    await row.getByTestId("yt-refresh").click();
    await expect(row.getByTestId("yt-action-done")).toContainText("SANDBOX_PUBLISH_READY");
    await row.getByTestId("yt-revoke").click();
    await expect(page.getByTestId("yt-revoke-dialog-submit")).toBeDisabled();
    await page.getByTestId("yt-revoke-dialog-reason").fill("channel handed back to the client");
    await page.getByTestId("yt-revoke-dialog-submit").click();
    await expect(row.getByTestId("yt-action-done")).toContainText("paused schedules: 2");
    expect(posts(log.calls, "youtube/accounts/fx-acc-yt/revoke")[0].body).toEqual({ reason: "channel handed back to the client" });
    expect(posts(log.calls, "youtube/accounts/fx-acc-yt/refresh")).toHaveLength(1);
  });

  test("a client viewer cannot connect, refresh or revoke (reason shown)", async ({ page }) => {
    await installM37(page, m39Gets(CTX_VIEWER));
    await page.goto("/workspace?tab=connections");
    const row = page.locator('[data-testid=yt-account][data-account="fx-acc-yt"]');
    await expect(row.getByTestId("yt-connect")).toBeDisabled();
    await expect(row.getByTestId("yt-refresh")).toBeDisabled();
    await expect(row.getByTestId("yt-revoke")).toBeDisabled();
    await expect(page.getByTestId("yt-role-note")).toContainText("needs this role: Administrator or Publisher. You have: Read-only.");
  });

  test("a 403 on the connection list renders 'not permitted', not a connection error", async ({ page }) => {
    await installM37(page, m39Gets(CTX_EDITOR), (c) => (c.path === "youtube/connections" ? err(403, "FORBIDDEN", "client principals are refused") : undefined));
    await page.goto("/workspace?tab=connections");
    await expect(page.getByTestId("yt-conns-state")).toHaveAttribute("data-state", "FORBIDDEN");
    await expect(page.getByTestId("connection-error")).toHaveCount(0);
  });
});

test.describe("OAuth callback page", () => {
  test("without state: nothing is sent", async ({ page }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR));
    await page.goto("/oauth/youtube/callback?code=abc");
    await expect(page.getByTestId("yt-cb-missing")).toBeVisible();
    expect(posts(log.calls, "youtube/oauth/callback")).toHaveLength(0);
    await expect(page).toHaveURL(/\/oauth\/youtube\/callback$/);
  });

  test("consent declined: the error is posted once, the refusal is shown and the URL is cleaned", async ({ page }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) => (c.path === "youtube/oauth/callback" ? err(400, "OAUTH_DENIED", "consent was declined") : undefined));
    await page.goto("/oauth/youtube/callback?state=fxstate0123456789abcdef&error=access_denied");
    await expect(page.getByTestId("yt-cb-error")).toHaveAttribute("data-code", "OAUTH_DENIED");
    await expect(page.getByTestId("yt-callback")).toContainText("Consent was declined");
    const cb = posts(log.calls, "youtube/oauth/callback");
    expect(cb).toHaveLength(1);
    expect((cb[0].body as Record<string, unknown>).error).toBe("access_denied");
    expect((cb[0].body as Record<string, unknown>).code).toBeUndefined();
    await expect(page).toHaveURL(/\/oauth\/youtube\/callback$/);
    await noOAuthInStorage(page);
  });
});

test.describe("Channel connections: WhatsApp experimental", () => {
  const row = (page: Page, id: string) => page.locator(`[data-testid=wa-account][data-account="${id}"]`);

  test("readiness route absent: experimental, disabled, the contract named, nothing connected", async ({ page }) => {
    const gets = m39Gets(CTX_EDITOR);
    delete gets["whatsapp/readiness"];
    await installM37(page, gets);
    await page.goto("/workspace?tab=connections");
    await expect(page.getByTestId("wa-disabled")).toBeVisible();
    await expect(page.getByTestId("wa-panel").getByTestId("api-unavailable-contract")).toHaveText("GET /sandbox/v1/whatsapp/readiness");
    await expect(page.getByTestId("wa-account")).toHaveCount(0);
  });

  test("readiness and accounts: manual default, only a backend 'connected' reads as connected; settings PUT body", async ({ page }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) =>
      c.method === "PUT" && c.path === "whatsapp/accounts/fx-acc-wa/settings" ? { body: { ...WA_ACCOUNTS.items[0], mode: "experimental", engine: "wwebjs", version: 2 } } : undefined,
    );
    await page.goto("/workspace?tab=connections");
    await expect(page.getByTestId("wa-credentials")).toHaveText("BN_WA_GATEWAY_SECRET: absent");
    await expect(page.getByTestId("wa-transport")).toContainText("SIMULATED");
    await expect(page.locator("main")).not.toContainText(/\bmock\b/);
    const manual = row(page, "fx-acc-wa");
    await expect(manual.getByTestId("wa-mode")).toContainText("Manual admin work order (default)");
    await expect(manual.getByTestId("wa-state")).toHaveText("Not connected · None");
    await expect(manual.getByTestId("wa-connect")).toBeDisabled(); // configure experimental mode first
    await expect(row(page, "fx-acc-wa2").getByTestId("wa-state")).toHaveText("Not connected · Qr pending");
    await expect(row(page, "fx-acc-wa3").getByTestId("wa-state")).toHaveText("Connected");
    await expect(page.locator("[data-testid=wa-state]", { hasText: /^Connected/ })).toHaveCount(1);
    await manual.getByTestId("wa-settings-open").click();
    await manual.getByTestId("wa-set-mode").selectOption("experimental");
    await expect(manual.getByTestId("wa-set-errors")).toContainText("Engine");
    await manual.getByTestId("wa-set-engine").selectOption("wwebjs");
    await manual.getByTestId("wa-set-test").check();
    await manual.getByTestId("wa-set-dest-type").selectOption("channel");
    await manual.getByTestId("wa-set-dest-id").fill("120363000000000009@g.us");
    await expect(manual.getByTestId("wa-set-errors")).toContainText("does not match its type");
    await manual.getByTestId("wa-set-dest-id").fill("120363000000000009@newsletter");
    await expect(manual.getByTestId("wa-set-errors")).toContainText("Reason");
    await manual.getByTestId("wa-set-reason").fill("test account for the live procedure");
    await manual.getByTestId("wa-set-save").click();
    await expect(manual.getByTestId("wa-action-done")).toContainText("experimental, engine wwebjs");
    expect(posts(log.calls, "whatsapp/accounts/fx-acc-wa/settings", "PUT")[0].body).toEqual({
      mode: "experimental",
      engine: "wwebjs",
      test_account: true,
      destination_id: "120363000000000009@newsletter",
      destination_type: "channel",
      reason: "test account for the live procedure",
    });
    expect(log.external).toEqual([]);
  });

  test("an unresolved ambiguous send is a HOLD: no engine switch is offered; the QR is shown from memory only and dropped at its expiry", async ({ page }) => {
    const qr = "SYNTHETIC-QR-fixture-0001";
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) =>
      c.method === "POST" && c.path === "whatsapp/accounts/fx-acc-wa2/qr"
        ? { body: { account_id: "fx-acc-wa2", qr, expires_at: new Date(Date.now() + 3000).toISOString().replace("Z", "123+00:00"), synthetic: true } }
        : undefined,
    );
    await page.goto("/workspace?tab=connections");
    const r = row(page, "fx-acc-wa2");
    await expect(r.getByTestId("wa-ambiguous")).toContainText("HOLD: 1 send(s)");
    await expect(r.getByTestId("wa-switch-open")).toHaveCount(0);
    await expect(r.getByTestId("wa-switch-blocked")).toContainText("never used to bypass an ambiguous send");
    await r.getByTestId("wa-qr-show").click();
    await expect(r.getByTestId("wa-qr-text")).toHaveText(qr);
    await expect(r.getByTestId("wa-qr")).toHaveCount(0); // not a PNG data URL: shown as text, never as an image
    await expect(r.getByTestId("wa-qr-ttl")).toContainText("never stored");
    const stored = await page.evaluate(() => JSON.stringify({ l: { ...window.localStorage }, s: { ...window.sessionStorage }, c: document.cookie }));
    expect(stored).not.toContain(qr);
    await expect(r.getByTestId("wa-qr-box")).toHaveCount(0, { timeout: 8000 }); // expired → dropped
    await expect(page.getByText(qr)).toHaveCount(0);
    expect(posts(log.calls, "whatsapp/accounts/fx-acc-wa2/qr")).toHaveLength(1);
  });

  test("connected engine: capabilities exactly as returned (never supported), FENCE_STALE explained, audited switch needs 10+ characters", async ({ page }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) =>
      c.method === "POST" && c.path === "whatsapp/accounts/fx-acc-wa3/lease/switch" ? { body: { ...WA_ACCOUNTS.items[2], engine: "baileys", connection_state: "none", lease: { ...WA_LEASE, fence: 4 } } } : undefined,
    );
    await page.goto("/workspace?tab=connections");
    const r = row(page, "fx-acc-wa3");
    await r.getByTestId("wa-details").click();
    await expect(r.getByTestId("wa-cap-row")).toHaveCount(3);
    await expect(r.locator('[data-testid=wa-cap-row][data-op="channel:send_text"] [data-testid=wa-cap-status]')).toHaveText("UNVERIFIED");
    await expect(r.locator('[data-testid=wa-cap-row][data-op="direct:send_text"] [data-testid=wa-cap-status]')).toHaveText("UNSUPPORTED");
    expect(await r.getByTestId("wa-cap-status").allTextContents()).not.toContain("SUPPORTED");
    await expect(r.locator("[data-testid=wa-ledger-row][data-code=FENCE_STALE]")).toContainText("fenced this holder out");
    await expect(r.locator("[data-testid=wa-ledger-row][data-state=AMBIGUOUS]")).toContainText("never resent before reconciliation");
    await expect(r.getByTestId("wa-event")).toContainText("engine.switched");
    await r.getByTestId("wa-switch-open").click();
    await page.getByTestId("wa-switch-engine").selectOption("baileys");
    await page.getByTestId("wa-switch-dialog-reason").fill("too short");
    await expect(page.getByTestId("wa-switch-dialog-submit")).toBeDisabled();
    await page.getByTestId("wa-switch-dialog-reason").fill("wwebjs session keeps crashing on the test phone");
    await page.getByTestId("wa-switch-dialog-submit").click();
    await expect(r.getByTestId("wa-action-done")).toContainText("fence is now 4");
    expect(posts(log.calls, "whatsapp/accounts/fx-acc-wa3/lease/switch")[0].body).toEqual({ engine: "baileys", reason: "wwebjs session keeps crashing on the test phone" });
  });

  test("an enforcement block: shown honestly, switch not offered, cleared only with a reason; AMBIGUOUS_SEND_UNRESOLVED explained", async ({ page }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) => {
      if (c.path === "whatsapp/accounts/fx-acc-wa4/enforcement/clear") return { body: { ...WA_ACCOUNTS.items[3], enforcement_code: null, blocked: null } };
      if (c.path === "whatsapp/accounts/fx-acc-wa2/connect") return err(409, "AMBIGUOUS_SEND_UNRESOLVED", "1 send(s) have an unknown outcome");
      return undefined;
    });
    await page.goto("/workspace?tab=connections");
    const r = row(page, "fx-acc-wa4");
    await expect(r.getByTestId("wa-blocked")).toHaveAttribute("data-code", "ENFORCEMENT_RESTRICTED");
    await expect(r.getByTestId("wa-switch-blocked")).toContainText("never used to evade it");
    await expect(r.getByTestId("wa-connect")).toBeDisabled();
    await r.getByTestId("wa-clear").click();
    await expect(page.getByTestId("wa-close-dialog-submit")).toBeDisabled();
    await page.getByTestId("wa-close-dialog-reason").fill("checked the phone: restriction lifted");
    await page.getByTestId("wa-close-dialog-submit").click();
    await expect(r.getByTestId("wa-action-done")).toContainText("cleared after human review");
    expect(posts(log.calls, "whatsapp/accounts/fx-acc-wa4/enforcement/clear")[0].body).toEqual({ reason: "checked the phone: restriction lifted" });
    const amb = row(page, "fx-acc-wa2");
    await amb.getByTestId("wa-connect").click();
    await expect(amb.getByTestId("wa-action-error")).toHaveAttribute("data-code", "AMBIGUOUS_SEND_UNRESOLVED");
    await expect(amb.getByTestId("wa-action-error")).toContainText("never a blind engine switch");
  });

  test("kill switches and revoke send their documented bodies", async ({ page }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) => {
      if (c.path === "whatsapp/kill-switch") return { body: { scope: (c.body as { scope: string }).scope, key: "fx", engaged: true, pushed_to_gateway: ["fx-acc-wa2"] } };
      if (c.path === "whatsapp/accounts/fx-acc-wa3/revoke") return { body: { ...WA_ACCOUNTS.items[2], connection_state: "revoked", mode: "manual", lease: null } };
      return undefined;
    });
    await page.goto("/workspace?tab=connections");
    await page.getByTestId("wa-kill-engage").click();
    await page.getByTestId("wa-kill-dialog-reason").fill("pause all WhatsApp activity");
    await page.getByTestId("wa-kill-dialog-submit").click();
    await expect(page.getByTestId("wa-kill-done")).toContainText("engaged");
    expect(posts(log.calls, "whatsapp/kill-switch")[0].body).toEqual({ scope: "tenant", engaged: true, reason: "pause all WhatsApp activity" });
    const r = row(page, "fx-acc-wa3");
    await r.getByTestId("wa-kill-account").click();
    await page.getByTestId("wa-close-dialog-reason").fill("one account only");
    await page.getByTestId("wa-close-dialog-submit").click();
    await expect(r.getByTestId("wa-action-done")).toContainText("Account kill switch engaged");
    expect(posts(log.calls, "whatsapp/kill-switch")[1].body).toEqual({ scope: "account", account_id: "fx-acc-wa3", engaged: true, reason: "one account only" });
    await r.getByTestId("wa-revoke").click();
    await page.getByTestId("wa-close-dialog-reason").fill("test phone returned");
    await page.getByTestId("wa-close-dialog-submit").click();
    await expect(r.getByTestId("wa-action-done")).toContainText("manual work order");
    expect(posts(log.calls, "whatsapp/accounts/fx-acc-wa3/revoke")[0].body).toEqual({ reason: "test phone returned" });
  });

  test("a non-admin (sandbox approver) cannot manage WhatsApp accounts; the reason is shown", async ({ page }) => {
    await installM37(page, m39Gets(CTX_APPROVER));
    await page.goto("/workspace?tab=connections");
    const r = row(page, "fx-acc-wa3");
    for (const b of ["wa-settings-open", "wa-qr-show", "wa-switch-open", "wa-revoke", "wa-kill-account", "wa-release"]) await expect(r.getByTestId(b)).toBeDisabled();
    await expect(page.getByTestId("wa-kill-engage")).toBeDisabled();
    await expect(page.getByTestId("wa-role-note")).toContainText("needs this role: Administrator. You have: Approver, Editor.");
    await expect(r.getByTestId("wa-status")).toBeEnabled(); // reading status is open to internal principals
  });

  test("manual work order: a human publisher records a synthetic placement receipt on the WhatsApp job", async ({ page }) => {
    const log = await installM37(page, { ...m39Gets(CTX_EDITOR), "publishing/jobs": { items: [WA_JOB] }, "publishing/jobs/fx-job-wa": WA_JOB, "publishing/jobs/fx-job-wa/history": { items: [] } }, (c) =>
      c.method === "POST" && c.path === "whatsapp/jobs/fx-job-wa/manual-receipt" ? { body: { job_id: "fx-job-wa", state: "MANUAL_RECEIPT_RECORDED", placement_url: "x", synthetic: true, next: "reconcile" } } : undefined,
    );
    await page.goto("/workspace?tab=publishing");
    await page.locator('[data-testid=pub-row][data-job="fx-job-wa"]').getByTestId("pub-open").click();
    const f = page.getByTestId("wa-receipt");
    await expect(f.getByTestId("wa-receipt-hash")).toContainText("test data: yes");
    await f.getByTestId("wa-receipt-url").fill("https://example.test/channel/abc");
    await expect(f.getByTestId("wa-receipt-errors")).toContainText("WhatsApp Channel update URL");
    await expect(f.getByTestId("wa-receipt-submit")).toBeDisabled();
    await f.getByTestId("wa-receipt-url").fill("https://whatsapp.com/channel/0029VaFixture00001/12");
    await f.getByTestId("wa-receipt-at").fill("2026-12-21T09:30");
    await f.getByTestId("wa-receipt-submit").click();
    await expect(f.getByTestId("wa-receipt-done")).toContainText("Reconcile the job");
    const body = posts(log.calls, "whatsapp/jobs/fx-job-wa/manual-receipt")[0].body as Record<string, unknown>;
    expect(body).toMatchObject({ placement_url: "https://whatsapp.com/channel/0029VaFixture00001/12", asset_sha256: WA_JOB.asset_sha256, synthetic: true, note: null });
    expect(String(body.observed_at)).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/);
  });

  test("a non-publisher cannot record a receipt (the reason is shown)", async ({ page }) => {
    await installM37(page, { ...m39Gets(CTX_APPROVER), "publishing/jobs": { items: [WA_JOB] }, "publishing/jobs/fx-job-wa": WA_JOB, "publishing/jobs/fx-job-wa/history": { items: [] } });
    await page.goto("/workspace?tab=publishing");
    await page.locator('[data-testid=pub-row][data-job="fx-job-wa"]').getByTestId("pub-open").click();
    await expect(page.getByTestId("wa-receipt-submit")).toBeDisabled();
    await expect(page.getByTestId("wa-receipt-role-note")).toContainText("needs this role: Publisher. You have: Approver, Editor.");
  });
});

test.describe("Publishing history", () => {
  test("AMBIGUOUS is shown honestly; resolve only where the backend allows; resolve body", async ({ page }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) =>
      c.method === "POST" && c.path === "publishing/jobs/fx-job-amb/resolve" ? { body: job("fx-job-amb", "PUBLISHED", { platform_ref: "fxvideo0002" }) } : c.method === "POST" && c.path === "publishing/jobs/fx-job-amb/reconcile" ? { body: JOBS.items[1] } : undefined,
    );
    await page.goto("/workspace?tab=publishing");
    await expect(page.getByTestId("pub-row")).toHaveCount(3);
    const amb = page.locator('[data-testid=pub-row][data-job="fx-job-amb"]');
    await expect(amb.getByTestId("pub-state")).toHaveText("Outcome unknown · reconcile");
    await amb.getByTestId("pub-open").click();
    const d = page.getByTestId("pub-detail");
    await expect(d.getByTestId("pub-ambiguous")).toContainText("never retried blindly");
    await expect(d.getByTestId("pub-execute")).toBeDisabled();
    await expect(d.getByTestId("pub-cancel")).toBeDisabled();
    await expect(d.getByTestId("pub-event")).toHaveCount(2);
    await d.getByTestId("pub-reconcile").click();
    await expect(d.getByTestId("pub-action-done")).toContainText("Reconcile required");
    await d.getByTestId("pub-resolve").click();
    await expect(page.getByTestId("pub-resolve-dialog-submit")).toBeDisabled();
    await page.getByTestId("pub-resolve-yes").check();
    await page.getByTestId("pub-resolve-ref").fill("fxvideo0002");
    await page.getByTestId("pub-resolve-dialog-reason").fill("checked the channel: the short is live");
    await page.getByTestId("pub-resolve-dialog-submit").click();
    await expect(d.getByTestId("pub-action-done")).toContainText("Published");
    expect(posts(log.calls, "publishing/jobs/fx-job-amb/resolve")[0].body).toEqual({ published: true, platform_ref: "fxvideo0002", reason: "checked the channel: the short is live" });
    expect(posts(log.calls, "publishing/jobs/fx-job-amb/reconcile")).toHaveLength(1);
    expect(log.external).toEqual([]);
  });

  test("a send that does not come back is marked as unknown with a reason; refusals keep their words", async ({ page }) => {
    let state: "DELIVERING" | "RECONCILE_REQUIRED" = "DELIVERING";
    let refuse = true;
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) => {
      if (c.method === "GET" && c.path === "publishing/jobs/fx-job-amb") return { body: job("fx-job-amb", state, { last_code: state === "DELIVERING" ? null : "MARKED_UNKNOWN" }) };
      if (c.method === "POST" && c.path === "publishing/jobs/fx-job-amb/hold") {
        state = "RECONCILE_REQUIRED";
        return { body: job("fx-job-amb", state, { last_code: "MARKED_UNKNOWN" }) };
      }
      if (c.method === "POST" && c.path === "publishing/jobs/fx-job-amb/resolve" && refuse) {
        refuse = false;
        return err(409, "SAME_PERSON", "another person must confirm that nothing was published: you started this send");
      }
      return undefined;
    });
    await page.goto("/workspace?tab=publishing");
    await page.locator('[data-testid=pub-row][data-job="fx-job-amb"]').getByTestId("pub-open").click();
    const d = page.getByTestId("pub-detail");
    await expect(d.getByTestId("pub-resolve")).toBeDisabled();
    await d.getByTestId("pub-unknown").click();
    await expect(page.getByTestId("pub-unknown-dialog-submit")).toBeDisabled();
    await page.getByTestId("pub-unknown-dialog-reason").fill("the upload has not moved for an hour");
    await page.getByTestId("pub-unknown-dialog-submit").click();
    await expect(d.getByTestId("pub-action-done")).toContainText("Marked as unknown: the job is now Reconcile required");
    await expect(d.getByTestId("pub-last-code")).toContainText("Check the channel before anything is sent again");
    await expect(d.getByTestId("pub-unknown")).toHaveCount(0);
    expect(posts(log.calls, "publishing/jobs/fx-job-amb/hold")[0].body).toEqual({ reason: "the upload has not moved for an hour" });
    await d.getByTestId("pub-resolve").click();
    await page.getByTestId("pub-resolve-no").check();
    await page.getByTestId("pub-resolve-dialog-reason").fill("looked at the channel: nothing there");
    await page.getByTestId("pub-resolve-dialog-submit").click();
    await expect(d.getByTestId("pub-action-error")).toContainText(/another person/i);
  });

  test("a published job: synthetic receipt, no resolve/cancel/execute; filters reach the query", async ({ page }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR));
    await page.goto("/workspace?tab=publishing");
    await page.locator('[data-testid=pub-row][data-job="fx-job-pub"]').getByTestId("pub-open").click();
    const d = page.getByTestId("pub-detail");
    await expect(d.getByTestId("pub-receipt")).toContainText("test data · fx-delivery-1");
    await expect(d.getByTestId("pub-platform-ref")).toHaveText("fxvideo0001");
    for (const b of ["pub-resolve", "pub-cancel", "pub-execute", "pub-reconcile"]) await expect(d.getByTestId(b)).toBeDisabled();
    await expect(d.getByTestId("pub-history-empty")).toBeVisible();
    await page.getByTestId("pub-filter-state").selectOption("HELD");
    await expect.poll(() => log.calls.some((c: Call) => c.path === "publishing/jobs" && c.search.includes("state=HELD") && c.search.includes("brand_id=fx-brand-a"))).toBe(true);
  });

  test("a client viewer cannot resolve or cancel (reason shown); a structured 404 job is 'not found'", async ({ page }) => {
    await installM37(page, { ...m39Gets(CTX_VIEWER) }, (c) => (c.path === "publishing/jobs/fx-job-held" || c.path === "publishing/jobs/fx-job-held/history" ? err(404, "NOT_FOUND", "publication job not found") : undefined));
    await page.goto("/workspace?tab=publishing");
    await page.locator('[data-testid=pub-row][data-job="fx-job-amb"]').getByTestId("pub-open").click();
    await expect(page.getByTestId("pub-resolve")).toBeDisabled();
    await expect(page.getByTestId("pub-role-note")).toContainText("needs this role: Publisher. You have: Read-only.");
    await page.locator('[data-testid=pub-row][data-job="fx-job-held"]').getByTestId("pub-open").click();
    await expect(page.getByTestId("pub-job-state")).toHaveAttribute("data-state", "NOT_FOUND");
  });
});

test.describe("YouTube analytics", () => {
  test("compare: nulls are 'not reported'; proposals are PROPOSED only; ingest posts both periods", async ({ page }) => {
    const snap = { snapshot_id: "fx-snap-2", account_id: "fx-acc-yt", level: "channel", video_id: null, source: "analytics_api", period_start: "2026-11-23", period_end: "2026-12-20", metrics: {}, availability: {}, synthetic: true, content_sha256: "1".repeat(64), revision: 1, superseded: false, fetched_at: "2026-12-22T08:00:00.000Z", state: "current" };
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) => (c.method === "POST" && c.path === "youtube/accounts/fx-acc-yt/analytics/ingest" ? { status: 201, body: snap } : undefined));
    await page.goto("/workspace?tab=analytics");
    const panel = page.getByTestId("yt-analytics");
    await expect(panel.locator('[data-testid=yta-metric][data-metric="views"] [data-testid=yta-delta]')).toHaveText("+200 (+20.0%)");
    await expect(panel.locator('[data-testid=yta-metric][data-metric="average_view_duration_seconds"] [data-testid=yta-previous]')).toHaveText("not reported");
    await expect(panel.locator('[data-testid=yta-metric][data-metric="shares"] [data-testid=yta-current]')).toHaveText("not reported");
    await expect(panel.getByTestId("yta-compare-coverage")).toContainText("previous period has no snapshot (not reported)");
    await expect(panel.getByTestId("yta-proposal")).toContainText("PROPOSED");
    await expect(panel.getByTestId("yta-proposals")).toContainText("applied: false");
    await expect(panel.getByTestId("yta-not-reported")).toContainText("Shares");
    await panel.getByTestId("yta-ingest").click();
    await expect(panel.getByTestId("yta-action-done")).toContainText("(test data)");
    const ing = posts(log.calls, "youtube/accounts/fx-acc-yt/analytics/ingest");
    expect(ing).toHaveLength(2);
    const b0 = ing[0].body as { start: string; end: string };
    const b1 = ing[1].body as { start: string; end: string };
    expect(b0.start).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(Date.parse(b1.end) < Date.parse(b0.start)).toBe(true);
    const cmp = log.calls.find((c) => c.path === "youtube/accounts/fx-acc-yt/analytics/compare");
    expect(cmp?.search).toMatch(/current_start=.*current_end=.*previous_start=.*previous_end=/);
  });
});

test.describe("Team: invitations and lifecycle", () => {
  test("create shows the token once (then hidden); revoke sends expected_version + reason", async ({ page }) => {
    const created = { ...invitation("fx-inv-3", "pending"), actor_id: "fx-new-approver", display_name: "New Approver", token: "bninv1.fixture-token-shown-once" };
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) => {
      if (c.method === "POST" && c.path === "clients/fx-client-a/invitations") return { status: 201, body: created };
      if (c.method === "POST" && c.path === "clients/fx-client-a/invitations/fx-inv-1/revoke") return { body: invitation("fx-inv-1", "revoked", { version: 4 }) };
      return undefined;
    });
    await page.goto("/workspace?tab=team");
    await expect(page.getByTestId("inv-row")).toHaveCount(2);
    await expect(page.locator('[data-testid=inv-row][data-invitation="fx-inv-2"] [data-testid=inv-revoke]')).toBeDisabled();
    await page.getByTestId("inv-actor").fill("fx-new-approver");
    await page.getByTestId("inv-name").fill("New Approver");
    await expect(page.getByTestId("inv-errors")).toContainText("Roles");
    await page.getByTestId("inv-role-sandbox_approver").check();
    await page.getByTestId("inv-role-financial_reviewer").check();
    await expect(page.getByTestId("inv-errors")).toContainText("Identity");
    await page.getByTestId("inv-email").fill("approver@example.test");
    await page.getByTestId("inv-brand").selectOption("fx-brand-a");
    await page.getByTestId("inv-accounts").fill("fx-acc-yt, fx-acc-wa");
    await page.getByTestId("inv-ttl").fill("999");
    await expect(page.getByTestId("inv-errors")).toContainText("Expiry");
    await page.getByTestId("inv-ttl").fill("48");
    await page.getByTestId("inv-create").click();
    await expect(page.getByTestId("inv-token")).toHaveText("bninv1.fixture-token-shown-once");
    expect(posts(log.calls, "clients/fx-client-a/invitations")[0].body).toEqual({
      actor_id: "fx-new-approver",
      display_name: "New Approver",
      roles: ["sandbox_approver", "financial_reviewer"],
      brand_id: "fx-brand-a",
      account_ids: ["fx-acc-yt", "fx-acc-wa"],
      email: "approver@example.test",
      expires_in_hours: 48,
    });
    const stored = await page.evaluate(() => JSON.stringify({ ...window.localStorage, ...window.sessionStorage }));
    expect(stored).not.toContain("bninv1");
    await page.getByTestId("inv-token-dismiss").click();
    await expect(page.getByTestId("inv-token")).toHaveCount(0);
    await page.locator('[data-testid=inv-row][data-invitation="fx-inv-1"] [data-testid=inv-revoke]').click();
    await page.getByTestId("inv-revoke-dialog-reason").fill("sent to the wrong person");
    await page.getByTestId("inv-revoke-dialog-submit").click();
    await expect(page.getByTestId("inv-action-done")).toContainText("revoked");
    expect(posts(log.calls, "clients/fx-client-a/invitations/fx-inv-1/revoke")[0].body).toEqual({ expected_version: 3, reason: "sent to the wrong person" });
  });

  test("suspend sends {to, expected_version, reason}; LAST_ADMIN is explained; history loads", async ({ page }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) => {
      if (c.path === "clients/fx-client-a/team/fx-writer/lifecycle") return { body: { actor_id: "fx-writer", status: "suspended", version: 5 } };
      if (c.path === "clients/fx-client-a/team/fx-editor/lifecycle") return err(409, "LAST_ADMIN", "the last active tenant_admin cannot be suspended");
      return undefined;
    });
    await page.goto("/workspace?tab=team");
    const writer = page.locator('[data-testid=team-row][data-actor="fx-writer"]');
    await expect(writer.getByTestId("team-scope")).toContainText("all accounts in scope");
    await writer.getByTestId("team-lc-suspended").click();
    await page.getByTestId("team-lc-dialog-reason").fill("on leave this month");
    await page.getByTestId("team-lc-dialog-submit").click();
    await expect(writer.getByTestId("team-lc-done")).toContainText("suspended");
    expect(posts(log.calls, "clients/fx-client-a/team/fx-writer/lifecycle")[0].body).toEqual({ to: "suspended", expected_version: 4, reason: "on leave this month" });
    const editor = page.locator('[data-testid=team-row][data-actor="fx-editor"]');
    await editor.getByTestId("team-lc-suspended").click();
    await page.getByTestId("team-lc-dialog-reason").fill("testing the last admin guard");
    await page.getByTestId("team-lc-dialog-submit").click();
    await expect(editor.getByTestId("team-lc-error")).toHaveAttribute("data-code", "LAST_ADMIN");
    await expect(editor.getByTestId("team-lc-error")).toContainText("last active administrator");
    await expect(page.getByTestId("team-lc-dialog")).toHaveCount(0); // closed so the refusal is visible in the row
    await writer.getByTestId("team-history").click();
    await expect(writer.getByTestId("team-event")).toContainText("invitation accepted");
    // A removed (terminal) member offers no lifecycle action.
    await expect(page.locator('[data-testid=team-row][data-actor="fx-old"] [data-testid=team-lc-removed]')).toHaveCount(1);
  });

  test("account scope edit sends account_ids with expected_version", async ({ page }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) => (c.method === "PATCH" && c.path === "clients/fx-client-a/team/fx-writer" ? { body: { actor_id: "fx-writer", version: 5 } } : undefined));
    await page.goto("/workspace?tab=team");
    await page.locator('[data-testid=team-row][data-actor="fx-writer"]').getByTestId("team-edit").click();
    await page.getByTestId("team-accounts").fill("fx-acc-yt bad id!");
    await expect(page.getByTestId("team-errors")).toContainText('"id!" is not the ID of an account');
    await page.getByTestId("team-accounts").fill("fx-acc-yt");
    await page.getByTestId("team-save").click();
    await expect(page.getByTestId("team-action-done")).toContainText("saved");
    expect(posts(log.calls, "clients/fx-client-a/team/fx-writer", "PATCH")[0].body).toEqual({ expected_version: 4, account_ids: ["fx-acc-yt"] });
  });

  test("a client viewer cannot invite (reason shown)", async ({ page }) => {
    await installM37(page, m39Gets(CTX_VIEWER));
    await page.goto("/workspace?tab=team");
    await expect(page.getByTestId("team-role-note")).toContainText("You have: Read-only.");
    await expect(page.getByTestId("inv-create")).toHaveCount(0); // D-41: the list is not theirs to read, so nothing is offered
  });
});

test.describe("Approvals: independent sign-offs", () => {
  test("dual-independent progress '1 of 2', financial reviewer required, invalidated sign-off and revision", async ({ page }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) => (c.method === "POST" && c.path === "approvals/fx-approval-0001/revision" ? { body: { approval_id: "fx-approval-0001", content_version: 3, decision: "PENDING" } } : undefined));
    await page.goto("/approvals");
    await page.getByRole("button", { name: /Details for .*Fixture pending draft/ }).click();
    const so = page.getByTestId("signoffs");
    await expect(so.getByTestId("signoffs-progress")).toHaveText("1 of 2");
    await expect(so.getByTestId("signoffs-progress")).toHaveAttribute("data-satisfied", "false");
    await expect(so.getByTestId("signoffs-policy")).toContainText("Dual independent");
    await expect(so.getByTestId("signoffs-financial")).toContainText("a financial reviewer still has to sign");
    await expect(so.getByTestId("signoffs-missing")).toContainText("1 more independent approver");
    await expect(so.getByTestId("signoffs-auth")).toHaveAttribute("data-authorized", "false");
    await expect(so.locator("[data-testid=signoff-row][data-valid=false]")).toContainText("content changed: signed v1, current v2");
    await expect(so.locator("[data-testid=signoff-row][data-valid=true]")).toHaveCount(1);
    await expect(so.getByTestId("signoffs-invalidated-note")).toBeVisible();
    await expect(so.getByTestId("revision-open")).toBeDisabled();
    await so.getByTestId("revision-hash").fill("5".repeat(64));
    await so.getByTestId("revision-open").click();
    await page.getByTestId("revision-dialog-reason").fill("corrected a figure in the script");
    await page.getByTestId("revision-dialog-submit").click();
    await expect(so.getByTestId("revision-done")).toContainText("earlier sign-offs no longer count");
    expect(posts(log.calls, "approvals/fx-approval-0001/revision")[0].body).toEqual({ asset_hash: "5".repeat(64), expected_content_version: 2, reason: "corrected a figure in the script" });
    await expect(page.getByTestId("connection-error")).toHaveCount(0); // the microsecond timestamps pass (narrow exemption)
  });

  test("regulated content approved without its financial review: a person asks for it, the piece is not made again", async ({ page }) => {
    const old = { ...SIGNOFFS, decision: "GO", requirement: { ...SIGNOFFS.requirement, policy: "single_independent", min_signers: 1, financial_review_required: false, client_regulated: false, satisfied: true, missing: [], publication_missing: ["the sign-off of a financial reviewer"] } };
    const path = "approvals/fx-approval-0001/financial-review";
    const log = await installM37(page, { ...m39Gets(CTX_EDITOR), "approvals/fx-approval-0001/signoffs": old }, (c) => (c.method === "POST" && c.path === path ? { body: { approval_id: "fx-approval-0001", decision: "PENDING", previous_decision: "GO", content_version: 2, signatures_kept: true, synthetic: true } } : undefined));
    await page.goto("/approvals");
    await page.getByRole("button", { name: /Details for .*Fixture pending draft/ }).click();
    const box = page.getByTestId("missing-review");
    await expect(box).toContainText("cannot be released without the sign-off of a financial reviewer");
    await box.getByTestId("missing-review-open").click();
    await page.getByTestId("missing-review-dialog-reason").fill("The release needs it");
    await page.getByTestId("missing-review-dialog-submit").click();
    await expect(page.getByTestId("revision-done")).toContainText("open again and waits for a financial reviewer");
    expect(posts(log.calls, path)[0].body).toEqual({ expected_content_version: 2, reason: "The release needs it" });
  });

  test("somebody limited to one property reads why another person decides, and has no decision to press", async ({ page }) => {
    const gets = m39Gets(CTX_APPROVER), list = gets.approvals as { items: object[] };
    await installM37(page, { ...gets, approvals: { ...list, deciding: { may_decide: true, people: 2, roles: ["sandbox_approver", "financial_reviewer"] }, items: list.items.map((i, n) => (n ? i : { ...i, why_not: "OTHER_PROPERTY", why_not_publish: "OTHER_PROPERTY" })) } });
    for (const [width, height] of [[1440, 900], [390, 844]] as const) {
      await page.setViewportSize({ width, height });
      await page.goto("/approvals");
      const row = page.getByRole("row", { name: /Fixture pending draft/ });
      await expect(row).toContainText("You work for one property, and this is not only about that property: somebody who works for the whole brand decides about it");
      await expect(row.getByTestId("approve-button")).toBeDisabled();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
    }
  });

  test("somebody limited to one property reads why they cannot ask for the review or record a change", async ({ page }) => {
    const said = "you work for one property, and this approval is not only about that property: somebody who works for the whole brand decides about it";
    const old = { ...SIGNOFFS, not_yours: said, decision: "GO", requirement: { ...SIGNOFFS.requirement, policy: "single_independent", min_signers: 1, financial_review_required: false, client_regulated: false, satisfied: true, missing: [], publication_missing: ["the sign-off of a financial reviewer"] } };
    await installM37(page, { ...m39Gets(CTX_EDITOR), "approvals/fx-approval-0001/signoffs": old });
    await page.goto("/approvals");
    await page.getByRole("button", { name: /Details for .*Fixture pending draft/ }).click();
    await expect(page.getByTestId("missing-review-role-note")).toContainText("You work for one property");
    await expect(page.getByTestId("missing-review-open")).toBeDisabled();
    await expect(page.getByTestId("revision-role-note")).toContainText("You work for one property");
    await expect(page.getByTestId("revision-hash")).toBeDisabled();
  });

  test("a first sign-off under a dual policy reads 'still pending', never 'Rejected'", async ({ page }) => {
    const gets = m39Gets(CTX_APPROVER), list = gets.approvals as { items: object[] };
    await installM37(page, { ...gets, approvals: { ...list, deciding: { may_decide: true, people: 2, roles: ["sandbox_approver", "financial_reviewer"] }, items: list.items.map((i, n) => (n ? i : { ...i, why_not: null })) } }, (c) =>
      c.method === "POST" && c.path === "approvals/fx-approval-0001/decision" ? { body: { approval_id: "fx-approval-0001", approver_id: "fx-approver", decision: "PENDING", capacity: "content", receipt: null, signoff_id: "fx-so-3", synthetic: true } } : undefined,
    );
    await page.goto("/approvals");
    await page.getByRole("row", { name: /Fixture pending draft/ }).getByTestId("approve-button").click();
    await page.getByTestId("confirm-submit").click();
    await expect(page.getByTestId("decision-partial")).toContainText("still pending");
    await expect(page.getByTestId("decision-result")).not.toContainText("Rejected");
  });
});

test.describe("Super Admin: integration readiness", () => {
  test("providers, YouTube, ElevenLabs, WhatsApp and infrastructure show NOT READY reasons", async ({ page }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR));
    await page.goto("/platform/readiness");
    await expect(page.getByTestId("ir-safety")).toContainText("Live publishing OFF");
    await expect(page.locator('[data-testid=ir-provider][data-provider="openai"]')).toHaveAttribute("data-ready", "false");
    await expect(page.locator('[data-testid=ir-provider][data-provider="openai"] [data-testid=ir-provider-reasons]')).toContainText("adapter disabled");
    await expect(page.locator('[data-testid=ir-provider][data-provider="elevenlabs"]')).toContainText("not registered in the provider gateway (not reported)");
    const el = page.getByTestId("ir-el");
    await expect(el).toHaveAttribute("data-ready", "false");
    await expect(el).toContainText("NOT READY");
    await expect(el.locator("[data-testid=ir-el-check][data-status=FAIL]")).toHaveCount(2);
    await expect(el.locator("[data-testid=ir-el-check][data-status=NOT_CHECKED]")).toHaveCount(1);
    await expect(el.getByTestId("ir-el-missing")).toContainText("VOICE_CONSENT_MISSING");
    await expect(el.getByTestId("ir-el-voices")).toHaveText("Voices: EN fx-voice-en · HI fx-voice-hi");
    await expect(el.getByTestId("ir-el-next").locator("li").first()).toContainText("put the key in .env"); // ordered by `order`
    await expect(page.getByTestId("ir-wa")).toHaveAttribute("data-status", "EXPERIMENTAL_DISABLED_BY_DEFAULT");
    await expect(page.getByTestId("ir-wa-credentials")).toHaveText("BN_WA_GATEWAY_SECRET: absent");
    await expect(page.getByTestId("ir-presenter-blockers")).toContainText("CONSENT_REGISTRY_ABSENT");
    await expect(page.getByTestId("ir-yt-status")).toHaveAttribute("data-status", "NOT_READY");
    await expect(page.getByTestId("ir-yt-reasons")).toContainText("GOOGLE_CLIENT_ID_ABSENT");
    await expect(page.getByTestId("ir-yt-credentials")).toContainText("GOOGLE_CLIENT_SECRET: absent");
    await expect(page.getByTestId("ir-yt-credentials")).toContainText("YOUTUBE_API_KEY: present");
    await expect(page.getByTestId("ir-yt-quota")).toContainText("1,700");
    await expect(page.getByTestId("ir-workers")).toContainText("General worker: not reported");
    await expect(page.getByTestId("ir-health")).toContainText("HOLD");
    await expect(page.getByTestId("connection-error")).toHaveCount(0);
    expect(log.external).toEqual([]);
  });

  test("a 403 on one section is 'not permitted' while the others render", async ({ page }) => {
    await installM37(page, m39Gets(CTX_EDITOR), (c) => (c.path === "providers" ? err(403, "FORBIDDEN", "client principals are refused") : undefined));
    await page.goto("/platform/readiness");
    await expect(page.getByTestId("ir-prov-state")).toHaveAttribute("data-state", "FORBIDDEN");
    await expect(page.getByTestId("ir-yt-status")).toBeVisible();
  });
});

test.describe("404 renders 'not found'", () => {
  test("an unknown automation run is 'not found', with no Retry and no connection error", async ({ page }) => {
    await installM37(page, m39Gets(CTX_EDITOR));
    await page.goto("/automations/fx-auto-1/runs/fx-run-gone");
    await expect(page.getByTestId("not-found")).toContainText("Not found");
    await expect(page.getByTestId("connection-error")).toHaveCount(0);
    await expect(page.getByTestId("retry-button")).toHaveCount(0);
  });
});

test.describe("Brand settings and Studio additions", () => {
  test("brand approval policy and brand voice are sent as brand settings", async ({ page }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) => (c.method === "PATCH" && c.path === "clients/fx-client-a/brands/fx-brand-a" ? { body: { brand_id: "fx-brand-a", name: "Fixture Brand A", status: "active", settings: {}, version: 3 } } : undefined));
    await page.goto("/workspace?tab=brand");
    await page.getByTestId("brand-setting-approval_policy").selectOption("dual_independent");
    await page.getByTestId("brand-setting-brand_voice").fill("calm, plain-spoken");
    await page.getByTestId("brand-save").click();
    await expect(page.getByTestId("brand-done")).toContainText("version 3");
    expect(posts(log.calls, "clients/fx-client-a/brands/fx-brand-a", "PATCH")[0].body).toEqual({ expected_version: 2, settings: { brand_voice: "calm, plain-spoken", approval_policy: "dual_independent" } });
  });

  test("brand and automation settings confirmations stay after the reload onto the saved version", async ({ page }) => {
    let brandVersion = 2;
    let latest = 2;
    await installM37(page, m39Gets(CTX_EDITOR), (c) => {
      const brand = { brand_id: "fx-brand-a", name: "Fixture Brand A", status: "active", settings: {} };
      if (c.path === "clients/fx-client-a/brands/fx-brand-a") {
        if (c.method === "PATCH") brandVersion = 3;
        return { body: { ...brand, version: brandVersion } };
      }
      if (c.method === "POST" && c.path === "automations/fx-auto-1/versions") {
        latest = 3;
        return { status: 201, body: automation({ latest_version: latest }) };
      }
      if (c.method === "GET" && c.path === "automations/fx-auto-1") return { body: automation({ latest_version: latest }) };
      return undefined;
    });
    await page.goto("/workspace?tab=brand");
    await page.getByTestId("brand-setting-brand_voice").fill("calm, plain-spoken");
    await page.getByTestId("brand-save").click();
    await expect(page.getByTestId("brand-settings")).toContainText("version 3");
    await expect(page.getByTestId("brand-done")).toContainText("version 3");
    await page.getByTestId("brand-setting-brand_voice").fill("warm");
    await expect(page.getByTestId("brand-done")).toHaveCount(0); // a new edit is not saved
    await page.goto("/automations/fx-auto-1");
    await page.getByTestId("settings-edit").click();
    await page.getByTestId("settings-topics").fill("Emergency funds\nSIP basics");
    await page.getByTestId("settings-save").click();
    await expect(page.getByTestId("auto-settings")).toContainText("Settings (v3)");
    await expect(page.getByTestId("settings-done")).toContainText("draft v3");
  });

  test("Studio: topic rotation, runs per day and dual approval reach the new version; mandatory content stage stays locked", async ({ page }) => {
    const log = await installM37(page, m39Gets(CTX_EDITOR), (c) => (c.method === "POST" && c.path === "automations/fx-auto-1/versions" ? { status: 201, body: automation({ latest_version: 3 }) } : undefined));
    await page.goto("/automations/fx-auto-1");
    await page.getByTestId("settings-edit").click();
    await expect(page.getByTestId("settings-voice-gap")).toContainText("comes from the voice preferences");
    await expect(page.getByTestId("settings-stage-content")).toBeDisabled();
    await page.getByTestId("settings-topics").fill("Emergency funds\nEmergency funds");
    await expect(page.getByTestId("settings-errors")).toContainText("topics must be different");
    await page.getByTestId("settings-topics").fill("Emergency funds\nSIP basics");
    await page.getByTestId("settings-runs-per-day").fill("200");
    await expect(page.getByTestId("settings-errors")).toContainText("1 to 96");
    await page.getByTestId("settings-runs-per-day").fill("4");
    await page.getByTestId("settings-approvers").selectOption("2");
    await expect(page.getByTestId("settings-approvers")).toContainText("Dual independent");
    await page.getByTestId("settings-save").click();
    await expect(page.getByTestId("settings-done")).toContainText("draft v3");
    const s = (posts(log.calls, "automations/fx-auto-1/versions")[0].body as { definition: { settings: Record<string, unknown>; nodes: { type: string }[] } }).definition;
    expect(s.settings.topic_rotation).toEqual(["Emergency funds", "SIP basics"]);
    expect(s.settings.budget_limits).toEqual({ max_runs_per_day: 4 });
    expect(s.settings.approval_requirements).toEqual({ stages: ["content"], min_approvers: 2 });
    // The mandatory controls are still in the saved definition.
    for (const t of ["financial_claim_validation", "quality_assurance", "human_approval"]) expect(s.nodes.some((n) => n.type === t)).toBe(true);
  });
});
