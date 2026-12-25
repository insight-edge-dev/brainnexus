/**
 * Mission 44 (operator-approved beyond RC4): the Avatar & Voice Studio against the hermetic fixture backend: every area
 * loading, empty, failed, refused and out of date, and what the pages send. What the backend decides is proved by
 * test_m44_studio*_db; two clients on a live stack by e2e-integration/studio.spec.ts.
 */
import { expect, test, type Page } from "@playwright/test";
import { automation, CATALOG, CTX_ADMIN, CTX_EDITOR, CTX_VIEWER, DEFINITION, err, installM37, m37Gets, posts, VALID, type Call, type Reply } from "./fixtures/m37-backend";
import { age, byKind, CATALOGUE, COLLECTION, ESTIMATE, note, people, person, PREFS, PROPOSAL, SAID, studioGets, voice } from "./fixtures/studio";

const PX = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");
type Ctx = Parameters<typeof m37Gets>[0];
async function install(page: Page, ctx: Ctx, h?: (c: Call) => Reply, extra: Record<string, unknown> = {}) {
  const log = await installM37(page, { ...m37Gets(ctx), ...studioGets(), ...extra }, (c) => h?.(c) ?? (c.method === "GET" && c.path === "studio/people" ? { body: byKind(c.search) } : undefined));
  await page.route("**/api/sandbox/studio/people/**/preview/**", (r) => r.fulfill({ status: 200, contentType: "image/png", headers: { "x-preview-source": "stored", "x-preview-stored-at": "2026-12-21T10:00:00.000Z" }, body: PX }));
  return log;
}
const last = (calls: Call[], path: string) => new URLSearchParams(calls.filter((c) => c.path === path).at(-1)?.search);

test("presenters: the search, the filters and the pages are asked from the server; a picture names its age", async ({ page }) => {
  const many = people([person("look_a", "Look A"), person("look_b", "Look B", { selectable: false, blocked_by: [note("X", "A right is not recorded.")] })], { total: 12_307 });
  const log = await install(page, CTX_EDITOR, (c) => (c.method === "GET" && c.path === "studio/people" ? { body: many } : undefined));
  await page.goto("/avatar-studio");
  await expect(page).toHaveURL(/\/avatar-studio\/presenters/);
  await expect(page.getByTestId("avatar-total")).toContainText("12,307");
  await expect(page.getByTestId("person")).toHaveCount(2);
  await expect(page.locator('[data-person="look_a"] img')).toBeVisible();
  expect(Number(last(log.calls, "studio/people").get("limit"))).toBeLessThanOrEqual(100);
  await page.getByTestId("avatar-search").fill("busy");
  await expect.poll(() => last(log.calls, "studio/people").get("q")).toBe("busy");
  await page.getByTestId("avatar-filters").click();
  await page.getByTestId("avatar-filter-orientation").selectOption("portrait");
  await expect.poll(() => last(log.calls, "studio/people").get("orientation")).toBe("portrait");
  await page.getByTestId("avatar-pager").getByRole("button", { name: /next/i }).click();
  await expect.poll(() => Number(last(log.calls, "studio/people").get("offset"))).toBeGreaterThan(0);
  await expect(page.locator('[data-person="look_b"]')).toHaveAttribute("data-selectable", "false");
  expect(log.external).toEqual([]);
});

test("presenters: loading, nothing found, a failure with a second try, and a list that is out of date", async ({ page }) => {
  let mode: "wait" | "empty" | "error" | "stale" = "error";
  await install(page, CTX_EDITOR, (c) => {
    if (c.method !== "GET" || c.path !== "studio/people") return undefined;
    if (mode === "error") return err(503, "UNAVAILABLE", "the list cannot be read now");
    if (mode === "empty") return { body: people([]) };
    return { body: people([person("look_a", "Look A")], { lists: [age("heygen", true)] }) };
  });
  await page.goto("/avatar-studio/presenters");
  await expect(page.locator('[data-testid="avatar-list"][data-state="ERROR"]')).toContainText("the list cannot be read now");
  mode = "stale";
  await page.locator('[data-testid="avatar-list"][data-state="ERROR"]').getByRole("button", { name: /retry|try again/i }).click();
  await expect(page.getByTestId("person")).toHaveCount(1);
  await expect(page.getByTestId("list-age")).toContainText(/41 days old.*out of date/);
  mode = "empty";
  await page.getByTestId("avatar-search").fill("nobody");
  await expect(page.getByTestId("avatar-empty")).toBeVisible();
});

test("voices: a favourite is stored for this client and nobody is preselected", async ({ page }) => {
  const log = await install(page, CTX_EDITOR, (c) => (c.method === "PUT" && c.path === "studio/favourites" ? { body: { provider_id: "elevenlabs", kind: "voice", person_id: "v_a", favourite: true } } : undefined));
  await page.goto("/avatar-studio/voices");
  await expect(page.getByTestId("person")).toHaveCount(2);
  await page.locator('[data-person="v_a"]').getByTestId("favourite").click();
  await expect.poll(() => posts(log.calls, "studio/favourites", "PUT").length).toBe(1);
  expect(posts(log.calls, "studio/favourites", "PUT")[0].body).toMatchObject({ kind: "voice", person_id: "v_a", favourite: true });
});

test("preferences: the inherited value and its level are visible; a change needs a reason and the version it was read at", async ({ page }) => {
  let conflict = true;
  const log = await install(page, CTX_EDITOR, (c) => {
    if (c.method !== "PUT" || c.path !== "studio/preferences") return undefined;
    if (conflict) return err(409, "VERSION_CONFLICT", "somebody changed these settings");
    return { body: { ...PREFS, version: 4 } };
  });
  await page.goto("/avatar-studio/preferences");
  await expect(page.getByTestId("pref-avatar-value")).toContainText("Look B");
  await expect(page.getByTestId("pref-avatar-origin")).toContainText("Platform");
  await expect(page.getByTestId("pref-quality-select")).toBeDisabled();
  await page.getByTestId("pref-voice_en-inherit").click();
  await page.getByTestId("preferences-save").click();
  await page.getByTestId("preferences-reason-reason").fill("Back to the platform voice");
  await page.getByTestId("preferences-reason-submit").click();
  await expect(page.getByText(/changed these settings|somebody else/i).first()).toBeVisible();
  conflict = false;
  expect(posts(log.calls, "studio/preferences", "PUT")[0].body).toEqual({ expected_version: 3, reason: "Back to the platform voice", changes: { voice_en: null } });
});

test("a viewer reads the studio and changes nothing; pages of the Super Admin stay closed", async ({ page }) => {
  const log = await install(page, CTX_VIEWER);
  await page.goto("/avatar-studio/preferences");
  await expect(page.getByTestId("preferences")).toBeVisible();
  await expect(page.getByTestId("preferences-save")).toHaveCount(0);
  await expect(page.getByTestId("studio-tabs")).not.toContainText(/Provider lists|Voice Library/);
  for (const s of ["lists", "voice-library"]) {
    await page.goto(`/avatar-studio/${s}`);
    await expect(page.getByTestId("studio-not-yours")).toBeVisible();
  }
  expect(log.calls.filter((c) => /catalogue|library-voices/.test(c.path))).toEqual([]);
  expect(log.calls.filter((c) => c.method !== "GET" && c.path.startsWith("studio/"))).toEqual([]);
});

test("the backend's refusal is shown in words, not as an empty list", async ({ page }) => {
  await install(page, CTX_EDITOR, (c) => (c.method === "GET" && (c.path === "studio/people" || c.path === "studio/rights") ? err(403, "FORBIDDEN", "not open to your role") : undefined));
  await page.goto("/avatar-studio/presenters");
  await expect(page.locator('[data-testid="avatar-list"][data-state="ERROR"]')).toContainText("not open to your role");
  await page.goto("/avatar-studio/rights");
  await expect(page.locator('[data-testid="rights-list"][data-state="ERROR"]')).toContainText("not open to your role");
});

test("plan: the reasons, and a cost that is never shown as zero when it is not known", async ({ page }) => {
  const log = await install(page, CTX_EDITOR, (c) => (c.path === "studio/recommend" ? { body: PROPOSAL } : c.path === "studio/estimate" ? { body: ESTIMATE } : undefined));
  await page.goto("/avatar-studio/plan");
  await page.getByTestId("plan-work").click();
  await expect(page.getByTestId("proposal")).toContainText("Look B");
  await expect(page.getByTestId("proposal")).toContainText("Named in the client settings");
  await expect(page.getByTestId("estimate-expected")).toHaveText("at least USD 1.50");
  await expect(page.getByTestId("estimate-highest")).toHaveText("not known");
  await expect(page.locator('[data-testid="estimate-line"][data-status="NOT_KNOWN"]')).toContainText("not known");
  await expect(page.locator('[data-testid="estimate-line"][data-status="STARTING_PRICE"]')).toContainText("from USD 0.05 per second");
  await expect(page.getByTestId("estimate")).not.toContainText("USD 0.00");
  await expect(page.getByTestId("estimate-needed")).toContainText("The provider plan is not confirmed.");
  expect(log.calls.filter((c) => c.path === "studio/selections" && c.method === "POST")).toEqual([]); // asking stores nothing
});

test("Super Admin lists: their age, a reading that stopped, and reading stays off until a person switches it on with a reason", async ({ page }) => {
  const log = await install(page, CTX_ADMIN, (c) => (c.method === "PUT" && c.path === "studio/catalogue/switch" ? { body: { ...CATALOGUE.switch, on: true } } : undefined));
  await page.goto("/avatar-studio/lists");
  await expect(page.getByTestId("lists")).toContainText("12,307");
  await expect(page.getByTestId("lists")).toContainText("Out of date");
  await expect(page.getByTestId("sync-heygen")).toBeDisabled();
  await page.getByTestId("switch-reading").click();
  expect(posts(log.calls, "studio/catalogue/switch", "PUT")).toEqual([]);
  await page.getByTestId("switch-reason-reason").fill("Read the free lists once");
  await page.getByTestId("switch-reason-submit").click();
  await expect.poll(() => posts(log.calls, "studio/catalogue/switch", "PUT").map((c) => c.body)).toEqual([{ on: true, reason: "Read the free lists once" }]);
});

test("Voice Library: a voice is added only after the person types the confirmation", async ({ page }) => {
  const log = await install(page, CTX_ADMIN, (c) => (c.method === "POST" && c.path === "studio/library-voices/lib_1/add" ? err(409, "READING_IS_OFF", "Reading is switched off.") : undefined));
  await page.goto("/avatar-studio/voice-library");
  await expect(page.getByTestId("library-list").last()).toContainText("Stored entries only");
  await page.getByTestId("library-add-open").click();
  await expect(page.getByTestId("library-add-confirm")).toBeDisabled();
  await page.getByTestId("library-add-typed").fill("yes");
  await expect(page.getByTestId("library-add-confirm")).toBeDisabled();
  expect(posts(log.calls, "studio/library-voices/lib_1/add")).toEqual([]);
});

test("collections and rights: empty, filled, and only the Super Admin makes one", async ({ page }) => {
  let items: unknown[] = [];
  const log = await install(page, CTX_ADMIN, (c) => (c.method === "GET" && c.path === "studio/collections" ? { body: { items } } : c.method === "POST" && c.path === "studio/collections" ? { status: 201, body: COLLECTION } : undefined));
  await page.goto("/avatar-studio/collections");
  await expect(page.getByTestId("collections-empty")).toBeVisible();
  items = [COLLECTION];
  await page.getByTestId("collection-new").click();
  await page.getByTestId("collection-name").fill("Business presenters");
  await page.getByTestId("collection-save").click();
  await expect(page.getByTestId("collection")).toContainText("Business presenters");
  expect(posts(log.calls, "studio/collections")[0].body).toMatchObject({ name: "Business presenters" });
});

test("engines: a starting price says from, an unknown one says not known", async ({ page }) => {
  await install(page, CTX_EDITOR);
  await page.goto("/avatar-studio/engines");
  await expect(page.getByTestId("engine").filter({ hasText: "Avatar VI" })).toContainText("from USD 0.05 per second, final price not confirmed");
  await expect(page.getByTestId("engine").filter({ hasText: "Clip engine" })).toContainText("not known");
  await expect(page.getByTestId("model")).toContainText("USD 0.08 per 1,000 characters");
});

test("phone width: no page of the studio scrolls sideways, and the tabs work from the keyboard", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await install(page, CTX_EDITOR);
  for (const s of ["presenters", "voices", "preferences", "plan", "rights", "collections", "engines"]) {
    await page.goto(`/avatar-studio/${s}`);
    await expect(page.getByTestId("studio-tabs")).toBeVisible();
    await page.waitForTimeout(400);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), s).toBeLessThanOrEqual(0);
  }
  await page.getByTestId("studio-tabs").getByRole("link").first().focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/presenters/);
});

test("workflow editor: the Select avatar step shows who is inherited and takes a presenter from the same picker", async ({ page }) => {
  const step = {
    ...CATALOG.nodes.find((n) => n.type === "research")!, type: "select_avatar", category: "intelligence", label: "Select avatar", accepts: ["research", "script_generation"],
    config_schema: { type: "object", additionalProperties: false, properties: { mode: { anyOf: [{ type: "string", enum: ["manual", "automatic"] }, { type: "null" }], default: null }, avatar_id: { anyOf: [{ type: "string", maxLength: 128 }, { type: "null" }], default: null } } },
  };
  const definition = { ...DEFINITION, nodes: [...DEFINITION.nodes, { id: "select_avatar_9", type: "select_avatar", config: {}, position: { x: 480, y: 320 } }], edges: [...DEFINITION.edges, { from: "script_generation_2", to: "select_avatar_9" }] };
  await install(page, CTX_EDITOR, (c) => (c.path === "automations/validate" ? { body: VALID } : c.method === "GET" && c.path === "studio/people/heygen/avatar/look_a" ? { body: person("look_a", "Look A") } : undefined), {
    "automations/catalog": { ...CATALOG, nodes: [...CATALOG.nodes, step] },
    "automations/fx-auto-1": automation({ latest_definition: definition }),
  });
  await page.goto("/automations/fx-auto-1/editor");
  await page.locator('.react-flow__node[data-id="select_avatar_9"]').click();
  const panel = page.getByTestId("step-settings");
  await expect(panel).toContainText("Look B"); // the client's inherited presenter
  await panel.getByTestId("cfg-mode").selectOption("manual"); // opens the picker at once
  await page.getByTestId("pick-dialog").locator('[data-person="look_a"]').getByTestId("person-pick").click();
  await expect(panel.getByTestId("step-person")).toContainText("Look A");
  await expect(panel).not.toContainText("look_a"); // a name, never the provider's identifier
});

test("a voice the provider ends carries a warning in the list and in the preference", async ({ page }) => {
  const base = voice("v_a", "Voice A");
  const ending = { ...base, voice: { ...(base.voice as unknown as Record<string, unknown>), ends_on: "2099-12-31" } };
  await install(page, CTX_EDITOR, (c) => (c.method !== "GET" ? undefined : c.path === "studio/people" ? { body: people([ending, voice("v_b", "Voice B")]) } : c.path === "studio/people/elevenlabs/voice/v_a" ? { body: ending } : undefined));
  await page.goto("/avatar-studio/voices");
  await expect(page.locator('[data-person="v_a"]').getByTestId("voice-ends")).toContainText("ends this voice on 31 Dec 2099");
  await expect(page.locator('[data-person="v_b"]').getByTestId("voice-ends")).toHaveCount(0);
  await page.goto("/avatar-studio/preferences");
  await expect(page.getByTestId("pref-voice_en").getByTestId("voice-ends")).toContainText("ends this voice on 31 Dec 2099");
});

test("the voice: pace and delivery are ordinary settings; a brand's pronunciations are added and removed by its administrator only", async ({ page }, info) => {
  const log = await install(page, CTX_EDITOR, (c) => (c.method === "POST" && c.path.startsWith("studio/pronunciations") ? { status: c.path.endsWith("/end") ? 200 : 201, body: SAID } : undefined));
  await page.goto("/avatar-studio/preferences");
  await page.getByTestId("pref-pace-select").selectOption({ label: "A little slower" });
  await page.getByTestId("pref-delivery-select").selectOption({ label: "Calm and even" });
  await expect(page.getByTestId("preferences-bar")).toContainText("2 changes not saved");
  const list = page.getByTestId("pronunciations");
  await expect(list.getByTestId("pronunciation")).toContainText("S I P");
  await list.getByTestId("pronunciation-written").fill("NAV");
  await list.getByTestId("pronunciation-spoken").fill("N A V");
  await list.getByTestId("pronunciation-language").selectOption("en");
  await list.getByTestId("pronunciation-add").click();
  await expect(list).toContainText("NAV” was saved");
  expect(posts(log.calls, "studio/pronunciations")[0].body).toEqual({ written: "NAV", spoken: "N A V", language: "en" });
  await list.getByRole("button", { name: "Remove SIP" }).click();
  await expect.poll(() => log.calls.filter((c) => c.method === "POST" && c.path.endsWith("/end")).length).toBe(1);
  await page.screenshot({ path: info.outputPath("voice.png"), fullPage: true });
});

test("a viewer reads the pronunciations and has nothing to change there", async ({ page }) => {
  await install(page, CTX_VIEWER, undefined, { "studio/pronunciations": { ...SAID, may_change: false } });
  await page.goto("/avatar-studio/preferences");
  await expect(page.getByTestId("pronunciation")).toContainText("SIP");
  await expect(page.getByTestId("pronunciation-add")).toHaveCount(0);
  await expect(page.getByTestId("pronunciation-end")).toHaveCount(0);
});
