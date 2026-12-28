/**
 * Mission 47 (PROPOSED ADR-0082; beyond RC4): the page Releases. One release, one confirmation, then the installed program does the work.
 * Hermetic fixture backend with invented people: nothing is installed. The rules are proved by test_m47_release_center_db and the walk on a separate machine.
 */
import { expect, test, type Page } from "@playwright/test";
import type { ReleaseCenterOut } from "../src/contracts/generated";
import { usable } from "./fixtures/a11y";
import { CTX_ADMIN, err, installM37, m37Gets, type Call, type Reply } from "./fixtures/m37-backend";
import { candidate, NEW, releases, run } from "./fixtures/releases";

const T = "2026-12-28T10:00:00.000Z";
const sent = (calls: Call[]) => calls.filter((c) => c.method === "POST" && c.path.startsWith("release-center")).map((c) => [c.path.replace("release-center/", ""), c.body]);

/** `answer`: what a POST changes. */
async function open(page: Page, first: ReleaseCenterOut, answer: (c: Call) => ReleaseCenterOut | Reply = () => first) {
  let now = first;
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => {
    if (!c.path.startsWith("release-center")) return undefined;
    if (c.method === "GET") return { body: now };
    const a = answer(c);
    if (!a || "body" in a) return a;
    return (now = a), { status: 201, body: now };
  });
  await page.goto("/platform/releases");
  return log;
}

test("one release, one confirmation: the page says what it changes, sends one order and then follows the server", async ({ page }) => {
  const log = await open(page, releases(), () => releases({ releases: [candidate({ state: "running", conditions: [], may_install: false, may_refuse: false })], runs: [run()] }));
  await expect(page.getByTestId("release-state")).toHaveText("Held");
  await expect(page.getByTestId("release-kinds")).toContainText("Database");
  await expect(page.getByTestId("release-open")).toContainText("Nobody has ordered this release.");
  await expect(page.getByTestId("release-fits").locator("summary")).toHaveText("2 points fit");
  await expect(page.getByTestId("releases-people")).toHaveText("A person orders each release here.");
  await expect(page.getByTestId("releases-allow-open")).toHaveCount(0); // without the amendment nobody can allow it
  await usable(page, "a release that waits for a person");
  await page.getByTestId("release-install").click();
  const ask = page.getByTestId("release-confirm");
  await expect(ask).toContainText("Install this release now. I looked at what it changes.");
  await expect(ask).toContainText("what people enter during the trial is set aside");
  expect(sent(log.calls)).toEqual([]); // opening the question orders nothing
  await usable(page, "the one confirmation");
  await page.getByTestId("release-confirm-submit").click();
  await expect(page.getByTestId("release-run")).toContainText("Ordered by Olga Owner.");
  await expect(page.getByTestId("release-run-steps")).toContainText("A backup was made, opened and compared");
  await expect(page.getByTestId("release-install")).toHaveCount(0);
  expect(sent(log.calls)).toEqual([[`releases/${candidate().candidate_id}/decision`, { decision: "go", accept: true, reason: null }]]);
});

test("the server says no: the reason stands in the question, in words, and nothing is claimed", async ({ page }) => {
  await open(page, releases({ environment: "production", releases: [candidate({ may_check: true })] }), () => err(409, "RELEASE_OWN_WORK", "you worked on this release yourself"));
  await page.getByTestId("release-check").click();
  await expect(page.getByTestId("release-confirm")).toContainText("I used exactly this release on the test server, and it worked.");
  await page.getByTestId("release-confirm-submit").click();
  await expect(page.getByTestId("release-decision-error")).toContainText("You worked on this release yourself. Another person checks and orders it.");
  await page.getByTestId("release-confirm-cancel").click();
  await expect(page.getByTestId("release-confirm")).toHaveCount(0);
  await expect(page.getByTestId("release-decision-done")).toHaveCount(0);
});

test("a release that lacks a proof offers no installation; it can be refused for good", async ({ page }) => {
  const held = candidate({ may_install: false, conditions: [{ id: "rehearsal_update", group: "checks", title: "Installation, update and way back on a separate machine", state: "missing", text: "This check did not run for this release." }] });
  const log = await open(page, releases({ releases: [held] }), () => releases({ releases: [{ ...held, may_refuse: false }] }));
  await expect(page.getByTestId("release-open")).toContainText("This check did not run for this release.");
  await expect(page.getByTestId("release-install")).toHaveCount(0);
  await page.getByTestId("release-refuse").click();
  await page.getByTestId("release-confirm-submit").click();
  await expect(page.getByTestId("release-decision-done")).toContainText("Refused.");
  expect(sent(log.calls)[0][1]).toEqual({ decision: "refused", accept: true, reason: null });
});

test("the stop needs one press and no reason; only a person opens it again", async ({ page }) => {
  const stopped = releases({ stopped: { by: "Olga Owner", at: T, reason: "Stopped on the page." }, may_stop: false, may_reopen: true });
  const log = await open(page, releases(), (c) => (c.path.endsWith("/stop") ? stopped : releases()));
  await page.getByTestId("releases-stop").click();
  await expect(page.getByTestId("releases-stopped")).toContainText("Olga Owner");
  await usable(page, "stopped releases");
  await page.getByTestId("releases-reopen").click();
  await page.getByTestId("release-confirm-submit").click();
  await expect(page.getByTestId("releases-stopped")).toHaveCount(0);
  expect(sent(log.calls)).toEqual([["stop", { reason: null }], ["reopen", { reason: null }]]);
});

test("with the amendment in force a person sets the limits; no end date is needed and nothing is ticked before", async ({ page }) => {
  const off = releases({ accepted: true, state: "off", why: ["Nobody has allowed automatic releases on this server."], may_grant: true });
  const log = await open(page, off, () => releases({
    accepted: true, state: "on", may_grant: true, may_end: true,
    policy: { seq: 1, kinds: ["routine", "database"], first_production: false, timezone: "Asia/Kolkata", weekdays: [1, 2, 3, 4, 5], from_minute: 540, to_minute: 1020, per_week: 5, trial_minutes: 30, expires_at: null, human_name: "Olga Owner", at: T },
  }));
  await expect(page.getByTestId("releases-mode")).toHaveText("Off");
  await page.getByTestId("releases-allow-open").click();
  await expect(page.getByTestId("allow-accept")).not.toBeChecked();
  await expect(page.getByTestId("allow-first")).not.toBeChecked();
  await expect(page.getByTestId("allow-database")).not.toBeChecked();
  await expect(page.getByTestId("allow-submit")).toBeDisabled();
  await page.getByTestId("allow-database").check();
  await page.getByTestId("allow-from").fill("09:00");
  await page.getByTestId("allow-to").fill("17:00");
  await page.getByTestId("allow-zone").fill("Asia/Kolkata");
  await page.getByTestId("allow-accept").check();
  await usable(page, "the authorization of releases");
  await page.getByTestId("allow-submit").click();
  await expect(page.getByTestId("releases-mode")).toHaveText("On");
  await expect(page.getByTestId("releases-policy")).toContainText("09:00 to 17:00 (Asia/Kolkata)");
  await expect(page.getByTestId("releases-policy")).toContainText("when a person ends it");
  expect(sent(log.calls)).toEqual([["authorization", { kinds: ["routine", "database"], first_production: false, timezone: "Asia/Kolkata", weekdays: [1, 2, 3, 4, 5], from_minute: 540, to_minute: 1020, per_week: 5, trial_minutes: 30, days: null, accept: true }]]);
});

test("a return is shown as one, a rehearsal says so, and a broken way back asks for a person", async ({ page }) => {
  await open(page, releases({
    releases: [candidate({ state: "needs_person", conditions: [], may_install: false, may_refuse: false })], may_reopen: true, may_stop: false,
    runs: [run({ state: "needs_person" }), run({ run_id: "6f1c1c1e-0000-4000-8000-000000000003", commit: "e".repeat(40), state: "went_back", real: false, events: [{ text: "The release before runs again", at: T, detail: "" }] })],
  }));
  await expect(page.getByTestId("release-run")).toContainText("The server could not go back by itself.");
  await expect(page.getByTestId("release-ended")).toContainText("Went back to the release before");
  await expect(page.getByTestId("release-ended")).toContainText("rehearsal");
  await expect(page.getByTestId("releases-reopen")).toHaveText("I looked at the server");
  await usable(page, "a server that needs a person");
});

test("a development computer has nothing to install", async ({ page }) => {
  await open(page, releases({ server: false, environment: null, releases: [], may_stop: false }));
  await expect(page.getByText("On this computer nothing is installed by itself.")).toBeVisible();
  await expect(page.getByTestId("releases-stop")).toHaveCount(0);
  await expect(page.getByText(NEW.slice(0, 12))).toHaveCount(0);
});
