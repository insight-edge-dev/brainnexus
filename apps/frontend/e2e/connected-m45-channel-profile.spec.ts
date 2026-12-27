/**
 * Mission 45: the profile of a channel. Fixture backend: these tests show what the page says and sends; who may write and decide, and
 * what is refused, is tested in the backend.
 */
import { expect, test, type Page } from "@playwright/test";
import { findings } from "./fixtures/a11y";
import { CTX_EDITOR, CTX_VIEWER, installM37, posts, type Call } from "./fixtures/m37-backend";
import { ACCOUNTS_M39, m39Gets } from "./fixtures/m39-backend";

const T = "2026-12-20T09:00:00.000Z";
const PATH = "accounts/fx-acc-yt/profile";
const person = (part: string, name: string, active = true) => ({ part, actor_id: `fx-${name.toLowerCase()}`, name, active });
const VERSION = {
  version: 1, description: "Short lessons about money.", links: ["https://fixture.test/"], platform_identity: "fixture-channel", state: "approved", written_by: "fx-asha", written_by_name: "Asha", written_at: T,
  decided_by_name: "Ravi", decided_at: T, decision_note: null, people: [person("looks_after", "Asha"), person("recovery_owner", "Ravi"), person("recovery_second", "Lena")],
};
const NEXT = { ...VERSION, version: 2, description: "A newer text about the channel.", state: "proposed", decided_by_name: null, decided_at: null };
const YES = { allowed: true, reason: null };
const EMPTY = {
  account_id: "fx-acc-yt", name: "Fixture channel", platform: "youtube", handle: "fx", brand_id: "fx-brand-a", version: 0, current: null, proposed: null, earlier: [], connected_as: null, identity_fits: null,
  people: ["Asha", "Ravi", "Lena"].map((name) => ({ actor_id: `fx-${name.toLowerCase()}`, name })), pages: [{ url: "https://fixture.test/", state: "healthy" }], actions: { write: YES, decide: { allowed: false, reason: "Nothing waits for a decision." } },
};

async function open(page: Page, view: unknown, handler?: (c: Call) => { body: unknown; status?: number } | undefined, ctx: unknown = CTX_EDITOR) {
  const log = await installM37(page, { ...m39Gets(ctx), accounts: ACCOUNTS_M39, [PATH]: view }, handler);
  await page.goto("/workspace?tab=connections");
  await expect(page.getByTestId("ws-connections")).toBeVisible();
  return log;
}

test("the first profile names two different people and only approved pages", async ({ page }) => {
  const log = await open(page, EMPTY, (c) => (c.method === "POST" && c.path === PATH ? { body: { ...EMPTY, version: 1, proposed: { ...NEXT, version: 1 } } } : undefined));
  await expect(page.getByTestId("ch-profile-none")).toContainText("nobody is named who can get it back");
  await page.getByTestId("ch-profile-write").click();
  const dialog = page.getByTestId("ch-profile-dialog");
  const save = dialog.getByRole("button", { name: "Save for the decision" });
  await dialog.getByTestId("ch-profile-text").fill("Short lessons about money.");
  await dialog.getByRole("checkbox", { name: /fixture\.test/ }).check();
  await dialog.getByTestId("ch-profile-looks_after").selectOption("fx-asha");
  await dialog.getByTestId("ch-profile-recovery_owner").selectOption("fx-ravi");
  await dialog.getByTestId("ch-profile-recovery_second").selectOption("fx-ravi");
  await expect(dialog.getByTestId("ch-profile-same")).toBeVisible();
  await expect(save).toBeDisabled();
  await dialog.getByTestId("ch-profile-recovery_second").selectOption("fx-lena");
  await save.click();
  await expect(dialog).toHaveCount(0);
  expect(posts(log.calls, PATH).map((c) => c.body)).toEqual([
    { expected_version: 0, description: "Short lessons about money.", links: ["https://fixture.test/"], platform_identity: null, looks_after: "fx-asha", recovery_owner: "fx-ravi", recovery_second: "fx-lena" },
  ]);
  expect(await findings(page)).toEqual([]);
});

test("the one in force stays beside the one that waits; a refusal says why", async ({ page }) => {
  const log = await open(page, { ...EMPTY, version: 2, current: VERSION, proposed: NEXT, actions: { write: YES, decide: YES } }, (c) => (c.method === "POST" ? { body: { ...EMPTY, version: 2, current: VERSION } } : undefined));
  await expect(page.getByTestId("ch-profile-current")).toContainText("In force");
  await expect(page.getByTestId("ch-profile-proposed")).toContainText("Waits for a decision");
  await expect(page.getByTestId("ch-profile-write")).toHaveCount(0);
  await page.getByTestId("ch-profile-refuse").click();
  const dialog = page.getByTestId("ch-profile-refuse-dialog");
  await expect(dialog.getByRole("button", { name: "Refuse it" })).toBeDisabled();
  await dialog.getByTestId("ch-profile-note").fill("Too general");
  await dialog.getByRole("button", { name: "Refuse it" }).click();
  await expect(dialog).toHaveCount(0);
  await page.getByTestId("ch-profile-approve").click();
  await expect.poll(() => posts(log.calls, `${PATH}/decision`).map((c) => c.body)).toEqual([
    { version: 2, approve: false, note: "Too general" },
    { version: 2, approve: true, note: null },
  ]);
});

test("who has left and another connected account are said; who may not decide reads why", async ({ page }) => {
  const why = "Somebody else has to decide about what you wrote.";
  await open(page, {
    ...EMPTY, version: 2, proposed: NEXT, current: { ...VERSION, people: [person("looks_after", "Asha"), person("recovery_owner", "Ravi", false), person("recovery_second", "Lena")] },
    connected_as: { identity: "UCother", title: "Another channel" }, identity_fits: false, actions: { write: YES, decide: { allowed: false, reason: why } },
  });
  await expect(page.getByTestId("ch-profile-gone")).toHaveCount(1);
  await expect(page.getByTestId("ch-profile-wrong")).toContainText("Another channel");
  await expect(page.getByTestId("ch-profile-approve")).toBeDisabled();
  await expect(page.getByTestId("ch-profile-decide-reason")).toContainText(why);
});

test("somebody who only looks at a client does not see the people of its channels", async ({ page }) => {
  const log = await open(page, EMPTY, undefined, CTX_VIEWER);
  await expect(page.getByTestId("channel-profiles")).toHaveCount(0);
  expect(log.calls.filter((c) => c.path === PATH)).toEqual([]);
});
