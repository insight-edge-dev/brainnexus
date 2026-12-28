/** Mission 47: the Super Admin opens and closes a platform; the accounts say what is really there and are paused, let go on and set up on the page. */
import { expect, test } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { CTX_ADMIN, CTX_EDITOR, account, installM37, posts } from "./fixtures/m37-backend";
import { m38Gets } from "./fixtures/m38-backend";
import { m41Gets } from "./fixtures/m41-backend";
import { m39Gets } from "./fixtures/m39-backend";

const T = "2026-12-28T10:00:00.000Z";
const none = { open: true, version: 0, reason: null, set_by: null, created_at: null };
const shut = { open: false, version: 0, reason: null, set_by: null, created_at: null };
const view = (youtube: Record<string, unknown>, client: Record<string, unknown> | null, history: unknown[] = []) => ({
  tenant_id: client ? "fx-client-a" : null,
  history,
  items: [
    { platform: "youtube", label: "YouTube", can_open: true, needs: null, installation: youtube, client, open: youtube.open && (client ? client.open : true) },
    { platform: "telegram", label: "Telegram", can_open: false, needs: "A connection to Telegram. It needs a bot.", installation: shut, client: client ? shut : null, open: false },
  ],
});
const CLIENTS = { items: [{ tenant_id: "fx-client-a", name: "Fixture Client A", display_name: "Fixture Client A", status: "active" }], total: 1, limit: 100, offset: 0 };

test("the Super Admin closes YouTube for everybody with a reason; what has no connection cannot be opened", async ({ page }) => {
  let now = view(none, null);
  const log = await installM37(page, { ...m41Gets("admin"), channels: { items: [] }, "platform/clients": CLIENTS }, (c) => {
    if (c.path === "platforms/switches") return { body: c.search.includes("client=fx-client-a") ? view(none, none) : now };
    if (c.path === "platforms/switches/youtube") {
      now = view({ open: false, version: 1, reason: "the platform asks for a check", set_by: "fx-admin", created_at: T }, null,
        [{ level: "installation", platform: "youtube", version: 1, open: false, reason: "the platform asks for a check", set_by: "fx-admin", created_at: T }]);
      return { body: now };
    }
    return undefined;
  });
  await page.goto("/platforms");
  const card = page.getByTestId("platform-switches");
  const youtube = card.locator('[data-platform="youtube"]');
  await expect(youtube).toHaveAttribute("data-open", "true");
  await expect(card.locator('[data-platform="telegram"]')).toContainText("It stays closed. Missing: A connection to Telegram.");
  await expect(card.locator('[data-platform="telegram"]').getByRole("button")).toHaveCount(0);
  await usable(page, "the platforms of the Super Admin");
  await youtube.getByTestId("switch-set").click();
  await expect(page.getByTestId("switch-dialog")).toContainText("also an upload that is running now stops");
  await expect(page.getByTestId("switch-dialog-submit")).toBeDisabled();
  await page.getByTestId("switch-dialog-reason").fill("the platform asks for a check");
  await page.getByTestId("switch-dialog-submit").click();
  await expect(card.getByTestId("switch-done")).toContainText("YouTube is closed for everybody now.");
  await expect(youtube).toHaveAttribute("data-open", "false");
  await expect(youtube).toContainText("by fx-admin");
  await expect(youtube.getByTestId("switch-set")).toHaveText("Open for everybody…");
  expect(posts(log.calls, "platforms/switches/youtube")[0].body).toEqual({ tenant_id: null, open: false, reason: "the platform asks for a check", expected_version: 0 });
  await card.getByTestId("switch-client").selectOption("fx-client-a");
  await expect(youtube.getByTestId("switch-set")).toHaveText("Close for Fixture Client A…");
});

test("a client never sees the switch, and its accounts say what is really there", async ({ page }) => {
  const as = (id: string, state: string, text: string, over = {}) => ({ ...account(id, "youtube", "draft", "ENABLED_PLANNING"), connection_state: state, connection_text: text, ...over });
  const items = [
    as("fx-real", "connected", "Connected. The permission is renewed by itself; YouTube does not say when it ends."),
    as("fx-lost", "needs_sign_in", "The permission ended. The owner of the channel has to sign in again."),
    as("fx-shut", "closed", "YouTube is closed at the moment. Nothing goes out there until it is opened again.", { platform_state: "CLOSED" }),
    account("fx-test", "youtube", "connected_synthetic", "ENABLED_PLANNING"),
    account("fx-wa", "whatsapp", "connected_synthetic", "ENABLED_PLANNING"),
  ];
  const log = await installM37(page, { ...m41Gets("editor"), accounts: { items, total: 5, limit: 100, offset: 0 } });
  await page.goto("/platforms");
  await expect(page.getByTestId("client-channels").getByTestId("channel-state")).toHaveText(["Connected", "Needs a new sign-in", "Closed at the moment", "Connected for testing", "Posted by hand"]);
  await expect(page.getByTestId("client-channels")).toContainText("nothing reaches the channel");
  await expect(page.getByTestId("platform-switches")).toHaveCount(0);
  expect(log.calls.some((c) => c.path.startsWith("platforms/switches"))).toBe(false);
});

test("a connected account is paused and goes on; a WhatsApp channel is set up without a key", async ({ page }) => {
  const live = { ...account("fx-real", "youtube", "draft", "ENABLED_PLANNING"), connection_state: "connected", connection_text: "Connected.", next_statuses: ["archived", "disabled", "suspended"] };
  const paused = { ...live, status: "suspended", version: 2, connection_state: "paused", connection_text: "Paused. The connection stays.", next_statuses: ["archived", "disabled", "draft"] };
  let mine: Record<string, unknown> = live;
  const log = await installM37(page, m38Gets(CTX_EDITOR), (c) => {
    if (c.path === "accounts" && c.method === "GET") return { body: { items: [mine, account("fx-wa", "whatsapp", "draft", "ENABLED_PLANNING")], total: 2, limit: 25, offset: 0 } };
    if (c.path === "accounts/fx-real/status") return { body: (mine = (c.body as { status: string }).status === "suspended" ? paused : { ...live, version: 3 }) };
    if (c.path === "accounts/fx-wa/status") return { body: account("fx-wa", "whatsapp", "connected_synthetic", "ENABLED_PLANNING", 2) };
    return undefined;
  });
  await page.goto("/workspace?tab=accounts");
  const real = page.locator('[data-account="fx-real"]');
  await expect(real.getByTestId("acc-connection")).toHaveAttribute("data-state", "connected");
  await expect(real.getByTestId("acc-connect")).toHaveCount(0);
  await real.getByTestId("acc-pause").click();
  await expect(page.getByTestId("acc-transition-dialog")).toContainText("nobody has to sign in again");
  await page.getByTestId("acc-transition-dialog-reason").fill("the channel rests this week");
  await page.getByTestId("acc-transition-dialog-submit").click();
  await expect(real.getByTestId("acc-connection")).toContainText("Paused");
  await real.getByTestId("acc-go-on").click();
  await page.getByTestId("acc-transition-dialog-reason").fill("it goes on");
  await page.getByTestId("acc-transition-dialog-submit").click();
  await expect(real.getByTestId("acc-connection")).toHaveAttribute("data-state", "connected");
  expect(posts(log.calls, "accounts/fx-real/status").map((c) => (c.body as { status: string }).status)).toEqual(["suspended", "draft"]);
  await page.locator('[data-account="fx-wa"]').getByTestId("acc-by-hand").click();
  await expect(page.getByTestId("acc-transition-dialog")).toContainText("no key is needed");
  await page.getByTestId("acc-transition-dialog-reason").fill("the shop posts itself");
  await page.getByTestId("acc-transition-dialog-submit").click();
  await expect(page.getByTestId("acc-status-done")).toContainText("posted by hand");
  await page.getByTestId("acc-platform").selectOption("youtube");
  await expect(page.getByTestId("acc-cred")).toBeVisible();
});

test("the Super Admin starts the sign-in for the channel of a client, and the answer goes to that client", async ({ page }) => {
  const S = "s".repeat(43);
  const base = m39Gets(CTX_ADMIN) as Record<string, unknown>;
  const log = await installM37(page, { ...base, "platform/clients": CLIENTS, "clients/fx-client-a": { ...(base["clients/fx-client-a"] as object) } }, (c) => {
    if (c.path.endsWith("/oauth/start")) return { body: { account_id: "fx-acc-yt3", authorization_url: "https://accounts.google.com/x", code_challenge: "c", code_challenge_method: "S256", expires_at: T, purpose: "connect", redirect_uri: "http://localhost/oauth/youtube/callback", scopes: [], session_id: "fx-s", state: S, synthetic: true, transport: "mock" } };
    if (c.path === "youtube/oauth/mock-consent") return { body: { state: S, code: "fx-code", synthetic: true } };
    if (c.path === "youtube/oauth/callback") return { body: { ...((base["youtube/connections"] as { items: object[] }).items[0]), account_id: "fx-acc-yt3" } };
    return undefined;
  });
  await page.goto("/workspace?tab=connections&tenant=fx-client-a&brand=fx-brand-a");
  const row = page.locator('[data-testid=yt-account][data-account="fx-acc-yt3"]');
  await row.getByTestId("yt-connect").click();
  await row.getByTestId("yt-mock-consent-go").click();
  await expect(page.getByTestId("yt-cb-done")).toBeVisible();
  for (const path of ["youtube/accounts/fx-acc-yt3/oauth/start", "youtube/oauth/mock-consent", "youtube/oauth/callback"])
    expect(new URLSearchParams(posts(log.calls, path)[0].search).get("tenant_id"), path).toBe("fx-client-a");
  expect(log.external).toEqual([]);
});
