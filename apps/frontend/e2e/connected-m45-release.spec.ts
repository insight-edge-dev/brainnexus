/**
 * Mission 45: the people of a release, their checks and its trial. Fixture backend: what the page says and sends; the rules are
 * tested in apps/backend (test_m45_releases.py).
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { CTX_ADMIN, err, installM37, m37Gets, posts, type Handler } from "./fixtures/m37-backend";

const T = "2026-12-26T09:00:00.000Z";
const ID = "00000000-0000-4000-8000-0000000000f1";
const RELEASE = {
  release_id: ID, name: "Fixture release", scope_tenant: "fx-client-1", scope_brand: "fx-brand-a", scope_property: "fx-shop", platform: "youtube", builder: "fx-builder", qa: "fx-admin", human: "fx-owner", expires_at: "2027-02-01T00:00:00.000Z", state: "open",
  manifest_sha256: null, created_by: "fx-other", created_at: T, started_at: null, ended_at: null, decisions: [], events: [{ event: "recorded", detail: {}, actor: "fx-other", at: T }],
  missing: [{ code: "P0_OPEN", text: "the last launch check found a serious failure: the test of the separation of clients failed. fx-builder built this release and corrects it", href: "/executions/workflow/fx-check" }, { code: "T19", text: "the check on the test server is not passed for this build" }, { code: "NOT_A_SERVER", text: "a trial runs only on a server, not on this computer" }],
};
const ORIGIN = { state: "NO_MANIFEST", text: "this installation was started without a release manifest", manifest: null, signed_at: null, key_id: null, release: "5.0.2-RC4", one_number: null as boolean | null,
  numbers: [{ part: "server", release: "5.0.2-RC4", text: "the program that answers this page" }, { part: "specification", release: null, text: "the frozen specification: not compared, this installation has no valid manifest" }, { part: "open_work", release: null, text: "the list of open work: not compared, this installation has no valid manifest" }] as { part: string; release: string | null; text: string }[] };

async function open(page: Page, item: Record<string, unknown> | null, handler?: Handler) {
  const log = await installM37(page, { ...m37Gets(CTX_ADMIN), "platform/release": ORIGIN, "platform/releases": { me: "fx-admin", items: item ? [item] : [] } }, handler);
  await page.goto("/platform/release");
  await expect(page.getByTestId("guardian-releases")).toBeVisible();
  return log;
}

test("one release number: a part that was not compared says so; pages of another release are named", async ({ page }) => {
  await open(page, null);
  const card = page.getByTestId("release-numbers");
  await expect(card).toHaveAttribute("data-one", "null");
  await expect(card).toContainText("Not everything compared");
  await expect(page.getByTestId("release-number-open_work")).toHaveText("the list of open work: not compared, this installation has no valid manifest");
  const all = ORIGIN.numbers.map((n) => ({ ...n, release: "5.0.2-RC4" }));
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await installM37(page, { ...m37Gets(CTX_ADMIN), "platform/release": { ...ORIGIN, one_number: true, numbers: all }, "platform/releases": { me: "fx-admin", items: [] } });
  await page.reload();
  await expect(card).toContainText("The same everywhere");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await installM37(page, { ...m37Gets(CTX_ADMIN), "platform/release": { ...ORIGIN, release: "9.9.9", one_number: true, numbers: all }, "platform/releases": { me: "fx-admin", items: [] } });
  await page.reload();
  await expect(card).toHaveAttribute("data-one", "false");
  await expect(card).toContainText("The pages belong to another release than the server");
});

test("without a release the page says what must happen first; three different people are required", async ({ page }) => {
  const log = await open(page, null, (c) => (c.path === "platform/releases" && c.method === "POST" ? { status: 201, body: RELEASE } : undefined));
  await expect(page.getByTestId("guardian-releases")).toContainText("No release recorded");
  await page.getByTestId("release-add").click();
  await page.getByTestId("release-in-tenant").selectOption({ label: "Fixture Client 1" });
  for (const [k, v] of [["brand", "fx-brand-a"], ["property", "fx-shop"], ["builder", "fx-builder"], ["qa", "fx-admin"], ["human", "FX-Builder"], ["until", "2027-02-01"]]) await page.getByTestId(`release-in-${k}`).fill(v);
  await page.getByTestId("release-people-reason").fill("Fixture release");
  await expect(page.getByTestId("release-same")).toBeVisible();
  await expect(page.getByTestId("release-people-submit")).toBeDisabled();
  await page.getByTestId("release-in-human").fill("fx-owner");
  await page.getByTestId("release-people-submit").click();
  await expect(page.getByTestId("release-record-done")).toContainText("Recorded: Fixture release.");
  expect(posts(log.calls, "platform/releases")[0].body).toMatchObject({ scope_tenant: "fx-client-1", scope_property: "fx-shop", platform: "youtube", builder: "fx-builder", qa: "fx-admin", human: "fx-owner" });
});

test("the named person decides with a report; its content stays on the computer; what is missing is listed", async ({ page }) => {
  let first = true;
  const path = `platform/releases/${ID}/decisions`;
  const log = await open(page, RELEASE, (c) => (c.path === path ? (first ? ((first = false), err(409, "NO_MANIFEST", "no manifest")) : { status: 201, body: RELEASE }) : undefined));
  await expect(page.getByTestId("release-missing")).toContainText("only on a server");
  await expect(page.getByTestId("release-missing")).toContainText("the test of the separation of clients failed. fx-builder built this release");
  await expect(page.getByRole("link", { name: "Open the check" })).toHaveAttribute("href", "/executions/workflow/fx-check?tenant=fx-client-1");
  await expect(page.getByTestId("release-T47")).toHaveCount(0); // that check belongs to another person
  await expect(page.getByTestId("release-start")).toHaveCount(0);
  await page.getByTestId("release-T19").click();
  await page.getByTestId("release-decision-reason").fill("The whole list was run");
  await page.getByTestId("release-GO").check();
  await expect(page.getByTestId("release-decision-submit")).toBeDisabled();
  await page.getByTestId("release-proof").setInputFiles({ name: "report.txt", mimeType: "text/plain", buffer: Buffer.from("abc") });
  await page.getByTestId("release-decision-submit").click();
  await expect(page.getByTestId("release-decision-error")).toContainText("does not know its own build");
  await page.getByTestId("release-decision-submit").click();
  await expect(page.getByTestId("release-record-done")).toContainText("recorded as passed");
  expect(posts(log.calls, path)[1].body).toEqual({ gate: "T19", decision: "GO", evidence_name: "report.txt", evidence_sha256: "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", intent: "The whole list was run" });
});

test("the independent person cannot start a trial while something is missing", async ({ page }) => {
  await open(page, { ...RELEASE, qa: "fx-tester", human: "fx-admin" });
  await expect(page.getByTestId("release-start")).toBeDisabled();
  await expect(page.getByTestId("release-T47")).toBeEnabled();
});

test("on trial: what was seen is recorded with its place, and taking it back is one step for every administrator", async ({ page }) => {
  const log = await open(page, { ...RELEASE, qa: "fx-tester", state: "canary", missing: [], started_at: T, manifest_sha256: "a".repeat(64) }, (c) => (c.path.startsWith(`platform/releases/${ID}/`) ? { body: RELEASE } : undefined));
  await expect(page.getByTestId("release-passed")).toHaveCount(0); // only the person of the first check confirms it
  await page.getByTestId("release-observe").click();
  await page.getByTestId("release-step-reason").fill("One private video arrived");
  await expect(page.getByTestId("release-step-submit")).toBeDisabled();
  await page.getByTestId("release-evidence").fill("publication history, receipt 12");
  await page.getByTestId("release-step-submit").click();
  await expect(page.getByTestId("release-record-done")).toBeVisible();
  await page.getByTestId("release-rolled_back").click();
  await page.getByTestId("release-step-reason").fill("The picture was wrong");
  await page.getByTestId("release-step-submit").click();
  await expect.poll(() => posts(log.calls, `platform/releases/${ID}/finish`).length).toBe(1);
  expect(posts(log.calls, `platform/releases/${ID}/finish`)[0].body).toEqual({ result: "rolled_back", reason: "The picture was wrong" });
  expect(posts(log.calls, `platform/releases/${ID}/observations`)[0].body).toEqual({ what: "One private video arrived", evidence: "publication history, receipt 12" });
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `at ${width}`).toBeLessThanOrEqual(1);
  }
  await usable(page, "release");
});
