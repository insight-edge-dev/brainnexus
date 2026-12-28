/**
 * Mission 47 (PROPOSED ADR-0080): what the AI agents did, the rules they check with, the people with a duty, and the switch of a brand. Fixture backend with two
 * invented clients: what the pages say and send. The rules themselves are proved by test_m47_ai_review_db, test_m47_release_reviews_db and test_m47_roles_db.
 */
import { expect, test } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { duties, governanceGets, lookMoney, piece, rule, rules, setting } from "./fixtures/ai-governance";
import { amendment } from "./fixtures/amendment";
import { CTX_ADMIN, CTX_EDITOR, err, installM37, m37Gets, posts, type Call } from "./fixtures/m37-backend";
import { CID, RUN, m41Gets } from "./fixtures/m41-backend";

const gets = () => ({ ...m37Gets(CTX_ADMIN), ...governanceGets(), "platform/amendments": amendment() });

test("the page says what each agent did and what is only a stand-in or has no record; an unfinished look at a version is asked again", async ({ page }) => {
  const log = await installM37(page, gets(), (c) => (c.method === "POST" ? { status: 201, body: governanceGets()["platform/ai-reviews/releases"] } : undefined));
  await page.goto("/platform/ai-governance");
  await expect(page.getByTestId("ai-team-counts")).toContainText("a person confirms it");
  await expect(page.getByTestId("ai-team-counts")).toContainText("did not agree about 1 piece");
  await expect(page.getByTestId("ai-agent-reviewer")).toContainText("4 records in 30 days, 1 of them held. 2 were made by a stand-in and are no real check.");
  await expect(page.getByTestId("ai-agent-incidents")).toContainText("Needs a look: Backups.");
  await expect(page.getByTestId("ai-agent-learning")).toContainText("No record yet");
  await page.getByTestId("ai-agent-incidents").getByText("What it may do").click();
  await expect(page.getByTestId("ai-agent-incidents")).toContainText("Fixed rules only");
  await expect(page.getByTestId("release-look-verifier")).toContainText("Waits for a person");
  await expect(page.getByTestId("release-look-security")).toContainText("Could not look");
  await usable(page, "the agents");
  await page.getByTestId("release-look-now").click();
  await expect(page.getByTestId("release-looks-done")).toBeVisible();
  expect(posts(log.calls, "platform/ai-reviews/releases/00000000-0000-4000-8000-0000000000c1/look")).toHaveLength(1);
});

test("rules are written for one client and approved for exactly the version that was read; financial rules need another person", async ({ page }) => {
  let now = rules();
  const log = await installM37(page, gets(), (c) => {
    if (c.path === "platform/content-rules") {
      if (c.method === "POST") now = rules(rule(), rule({ policy_id: "00000000-0000-4000-8000-0000000000a2", title: "Money", category: "financial", for_tenant: "fx-client-2", may_decide: false }));
      return { status: c.method === "POST" ? 201 : 200, body: now };
    }
    if (c.path.endsWith("/decisions")) return (now = rules(rule({ state: "approved", person_name: "Petra Policy", person_role: "Editor", reason: "read and compared", decided_at: rule().created_at, may_decide: false, may_end: true }))), { status: 201, body: now };
    return undefined;
  });
  await page.goto("/platform/ai-governance");
  await expect(page.getByTestId("guardian-content-rules")).toContainText("No rules yet");
  await page.getByTestId("rule-new").click();
  await page.getByTestId("rule-title").fill("Rules for the first client");
  await page.getByTestId("rule-language").selectOption("hi");
  await page.getByTestId("rule-tenant").fill("fx-client-1");
  await page.getByTestId("rule-forbidden").fill("चमत्कारी\n\nचमत्कारी");
  await usable(page, "writing rules");
  await page.getByTestId("rule-submit").click();
  await expect(page.getByTestId("content-rule")).toHaveCount(2);
  expect(posts(log.calls, "platform/content-rules")[0].body).toEqual({ for_tenant: "fx-client-1", for_brand: null, category: "general", language: "hi", title: "Rules for the first client", allowed: [], forbidden: ["चमत्कारी"], notice_required: false, action: "HOLD" });
  await expect(page.getByTestId("content-rule").nth(1)).toContainText("Another person approves these.");
  await expect(page.getByTestId("content-rule").nth(1).getByTestId("rule-approve")).toHaveCount(0);
  await page.getByTestId("rule-approve").click();
  await page.getByTestId("rule-name").fill("Petra Policy");
  await page.getByTestId("rule-role").fill("Editor");
  await page.getByTestId("rule-reason").fill("read and compared");
  await usable(page, "approving rules");
  await page.getByTestId("rule-decide").click();
  await expect(page.getByTestId("content-rule")).toHaveCount(1); // the list was read again
  await expect(page.getByTestId("content-rule")).toContainText("In force");
  expect(posts(log.calls, "platform/content-rules/00000000-0000-4000-8000-0000000000a1/decisions")[0].body).toEqual({ decision: "approved", policy_sha256: "b".repeat(64), person_name: "Petra Policy", person_role: "Editor", reason: "read and compared", days: null, qualification_stated: null, qualification_stated_by: null });
});

test("a duty is given by a named person; a refusal is said in words, and nothing counts before part 5", async ({ page }) => {
  let refuse = true;
  let now = duties();
  const log = await installM37(page, gets(), (c) => {
    if (c.path === "platform/standing-roles") return { body: now };
    if (c.path !== "platform/standing-roles/builder") return undefined;
    if (refuse) return (refuse = false), err(409, "ROLE_CONFLICT", "no");
    return (now = duties({ state: "active", account: "fx-tester", person_name: "Tilda Tester", since: rule().created_at, looked_at: rule().created_at })), { status: 201, body: now };
  });
  await page.goto("/platform/ai-governance");
  await expect(page.getByTestId("duties-count")).toContainText("Prepared, not in use");
  await page.getByTestId("duty-appoint-builder").click();
  await page.getByTestId("duty-account").selectOption("fx-tester");
  await page.getByTestId("duty-person").fill("Tilda Tester");
  await page.getByTestId("duty-own").fill("Ada Admin");
  await expect(page.getByTestId("duty-submit")).toBeDisabled();
  await page.getByTestId("duty-accept").check();
  await usable(page, "giving a duty");
  await page.getByTestId("duty-submit").click();
  await expect(page.getByTestId("duties-error")).toContainText("These two duties belong to two different people.");
  await page.getByTestId("duty-submit").click();
  await expect(page.getByTestId("duty-builder")).toContainText("Tilda Tester (fx-tester)");
  expect(posts(log.calls, "platform/standing-roles/builder")[1].body).toEqual({ action: "appoint", account: "fx-tester", person_name: "Tilda Tester", own_name: "Ada Admin", accept: true });
});

test("a named person allows the money for the looks at a version within the most for one version, and ends it with a reason", async ({ page }) => {
  let now = lookMoney({ closed_because: "nobody opened real AI content here" });
  const log = await installM37(page, gets(), (c) => {
    if (c.path === "platform/ai-reviews/money" && c.method === "POST") now = lookMoney({ state: "allowed", ready: true, month_microcredits: 20_000_000, release_microcredits: 1_500_000, person_name: "Ada Admin", since: rule().created_at });
    else if (c.path === "platform/ai-reviews/money/end") now = lookMoney({ state: "ended", person_name: "Ada Admin", since: rule().created_at });
    else if (c.path !== "platform/ai-reviews/money") return undefined;
    return { status: c.method === "POST" ? 201 : 200, body: now };
  });
  await page.goto("/platform/ai-governance");
  await expect(page.getByTestId("look-money-now")).toContainText("Nobody allowed it");
  await expect(page.getByTestId("look-money-closed")).toContainText("nobody opened real AI content here");
  await expect(page.getByTestId("look-money-end")).toHaveCount(0);
  await page.getByTestId("look-money-allow").click();
  await page.getByTestId("look-money-month").fill("20");
  await page.getByTestId("look-money-one").fill("4");
  await page.getByTestId("look-money-name").fill("Ada Admin");
  await page.getByTestId("look-money-reason").fill("each version is looked at");
  await expect(page.getByTestId("look-money-form")).toContainText("One version may cost at most USD 3.00.");
  await expect(page.getByTestId("look-money-submit")).toBeDisabled();
  await page.getByTestId("look-money-one").fill("1.50");
  await usable(page, "money for the looks");
  await page.getByTestId("look-money-submit").click();
  await expect(page.getByTestId("look-money-now")).toContainText("USD 20.00 a month, at most USD 1.50 for one version.");
  expect(posts(log.calls, "platform/ai-reviews/money")[0].body).toEqual({ month_microcredits: 20_000_000, release_microcredits: 1_500_000, full_name: "Ada Admin", reason: "each version is looked at", code: null });
  await page.getByTestId("look-money-end").click();
  await page.getByTestId("look-money-end-reason").fill("no longer needed");
  await page.getByTestId("look-money-end-submit").click();
  await expect(page.getByTestId("look-money-now")).toContainText("Ended");
  expect(posts(log.calls, "platform/ai-reviews/money/end")[0].body).toEqual({ reason: "no longer needed" });
});

test("a piece shows what each agent said, in words; another client's piece without a check says so", async ({ page }) => {
  const log = await installM37(page, { ...m41Gets("editor"), [`ai-review/pieces/${RUN}`]: piece(RUN) });
  await page.goto(`/content/${CID}`);
  await page.getByTestId("content-tab-passport").click();
  await expect(page.getByTestId("piece-review")).toHaveAttribute("data-next", "person");
  await expect(page.getByTestId("piece-review")).toContainText("The first piece on a new place waits for a person.");
  await expect(page.getByTestId("piece-review-COMPLIANCE")).toContainText("12% profit");
  await expect(page.getByTestId("piece-review")).toContainText("This is not an approval for publishing.");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await installM37(page, { ...m41Gets("editor"), [`ai-review/pieces/${RUN}`]: { ...piece(RUN), checked: false, mode: "OFF", why: [], makers: [], checks: [] } });
  await page.reload();
  await page.getByTestId("content-tab-passport").click();
  await expect(page.getByTestId("piece-review-none")).toHaveText("The check by AI agents is off for this brand.");
  expect(log.external).toEqual([]);
});

test("a spoken routine piece asks for one person who listened, and says why", async ({ page }) => {
  const unheard = "The piece speaks, and nobody has listened to it yet.";
  const ear = { needed: true, may: true, statement: "I listened to it from start to end.", asset_sha256: "a".repeat(64), heard: false, person_name: null, at: null };
  let now = piece(RUN, { mode: "ROUTINE", why: [unheard], listening: { ...ear, may: false } });
  const log = await installM37(page, m41Gets("editor"), (c) => {
    if (c.path === `ai-review/pieces/${RUN}/listened`) now = piece(RUN, { mode: "ROUTINE", goes_on: "routine", why: [], listening: { ...ear, needed: false, heard: true, person_name: "Lena Listener", at: rule().created_at } });
    else if (c.path !== `ai-review/pieces/${RUN}`) return undefined;
    return { status: c.method === "POST" ? 201 : 200, body: now };
  });
  await page.goto(`/content/${CID}`);
  await page.getByTestId("content-tab-passport").click();
  await expect(page.getByTestId("listening-form")).toContainText("It cannot hear whether a name or a figure is said right.");
  await expect(page.getByTestId("listening-submit")).toHaveCount(0);  // whoever made it, or may not approve, only reads who does it
  now = piece(RUN, { mode: "ROUTINE", why: [unheard], listening: ear });
  await page.reload();
  await page.getByTestId("content-tab-passport").click();
  await expect(page.getByTestId("listening-submit")).toBeDisabled();
  await page.getByTestId("listening-name").fill("Lena Listener");
  await page.getByTestId("listening-accept").check();
  await usable(page, "listening to a piece");
  await page.getByTestId("listening-submit").click();
  await expect(page.getByTestId("listening-done")).toContainText("Lena Listener listened to it");
  await expect(page.getByTestId("piece-review")).toHaveAttribute("data-next", "routine");
  expect(posts(log.calls, `ai-review/pieces/${RUN}/listened`)[0].body).toEqual({ asset_sha256: "a".repeat(64), person_name: "Lena Listener", accept: true });
  expect(log.external).toEqual([]);
});

test("a brand lets routine pieces go on only in the name of a person who confirmed the sentence", async ({ page }) => {
  let now = setting();
  const path = "ai-review/brands/fx-brand-a";
  const log = await installM37(page, m37Gets(CTX_EDITOR), (c: Call) => {
    if (c.path !== path) return undefined;
    if (c.method === "POST") now = setting({ mode: "ROUTINE", last: { mode: "ROUTINE", person_name: "Olga Owner", since: rule().created_at, until: null } });
    return { status: c.method === "POST" ? 201 : 200, body: now };
  });
  await page.goto("/automations/fx-auto-1");
  await expect(page.getByTestId("review-mode")).toHaveAttribute("data-mode", "OFF");
  await page.getByTestId("review-mode-ROUTINE").check();
  await page.getByTestId("review-mode-name").fill("Olga Owner");
  await expect(page.getByTestId("review-mode-submit")).toBeDisabled();
  await expect(page.getByTestId("review-mode-form")).toContainText("Routine pieces of this brand may go on after a clean check.");
  await page.getByTestId("review-mode-accept").check();
  await page.getByTestId("review-mode-submit").click();
  await expect(page.getByTestId("review-mode")).toContainText("Set by Olga Owner");
  expect(posts(log.calls, path)[0].body).toEqual({ mode: "ROUTINE", person_name: "Olga Owner", accept: true, days: null });
});
