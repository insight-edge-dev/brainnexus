/**
 * Mission 45, T16/T17: the launch of a client, a property step by step, access per person and downloads, against a small
 * stateful fixture. Synthetic; the rules themselves are proved by the backend tests (test_m45_properties, test_m45_access).
 */
import { expect, test, type Page } from "@playwright/test";
import { CTX_ADMIN, CTX_EDITOR, CTX_VIEWER, T, account, client, err, installM37, posts, summary, type Call, type Reply } from "./fixtures/m37-backend";
import { usable } from "./fixtures/a11y";
import { m38Gets, member } from "./fixtures/m38-backend";
import { who } from "./fixtures/work";

const C = "clients/fx-client-a";
const ALL = ["identity", "languages", "goals", "rights", "approvers", "functions"];
type Prop = Record<string, unknown> & { property_id: string; version: number; status: string };

function property(id: string, over: Record<string, unknown> = {}): Prop {
  return {
    property_id: id, tenant_id: "fx-client-a", brand_id: "fx-brand-a", brand_name: "Fixture Brand A", name: `Page ${id}`, slug: id, kind: "branded", presence: "website", risk_class: "GENERAL",
    status: "draft", version: 1, identity: {}, languages: [], regions: [], goals: [], approvers: [], rights: { basis: "unknown" }, carried_over: false, requested_by: null, requested_at: null, activated_by: null, activated_at: null,
    switches: { research: false, content: false, publishing: false, analytics: false, seo: false, website: false, cta: false }, destinations: [], routes: [], history: [], switch_request: null, created_at: T, updated_at: T,
    may: { edit: true, propose_destination: true, decide_destination: true, request: true, activate: false, confirm_switches: false }, ...over,
  };
}

function missingOf(p: Prop): string[] {
  const i = p.identity as Record<string, string>;
  return ALL.filter((k) =>
    k === "identity" ? !i.description : k === "languages" ? !(p.languages as string[]).length : k === "goals" ? !(p.goals as { owner?: string; due_on?: string }[]).length || (p.goals as { owner?: string; due_on?: string }[]).some((g) => !g.owner || !g.due_on) : k === "rights" ? (p.rights as { basis: string }).basis === "unknown" : k === "approvers" ? !(p.approvers as string[]).length : !Object.values(p.switches as Record<string, boolean>).some(Boolean));
}

/** Keeps the properties; answers what the launch pages ask. */
function world(start: Prop[], mayEdit = true) {
  const props = new Map(start.map((p) => [p.property_id, p]));
  const save = (p: Prop, change: Record<string, unknown>) => {
    const n = { ...p, ...change, version: p.version + 1 } as Prop;
    props.set(n.property_id, n);
    return { body: n };
  };
  const answer = (c: Call): Reply => {
    if (c.path === `${C}/launch`)
      return { body: { tenant_id: "fx-client-a", client_name: "Fixture Client A", client_status: "active", max_brands: 5, may_edit: mayEdit, brands: client().brands.map((b) => ({ brand_id: b.brand_id, name: b.name, status: b.status })), properties: [...props.values()].map((p) => ({ ...p, missing: missingOf(p) })) } };
    const create = /^clients\/fx-client-a\/brands\/([^/]+)\/properties$/.exec(c.path);
    if (create && c.method === "POST") {
      const p = property("fx-prop-new", { brand_id: create[1], ...(c.body as object) });
      props.set(p.property_id, p);
      return { status: 201, body: p };
    }
    const m = /^clients\/fx-client-a\/properties\/([^/]+)(\/.*)?$/.exec(c.path);
    const p = m && props.get(m[1]);
    if (!m || !p) return undefined;
    const b = c.body as Record<string, unknown>;
    if (c.method !== "GET" && b.expected_version !== undefined && b.expected_version !== p.version) return err(409, "VERSION_CONFLICT", "changed in the meantime");
    if (!m[2] && c.method === "GET") return { body: p };
    if (m[2] === "/dry-run") {
      const missing = missingOf(p);
      return { body: { property_id: p.property_id, to_confirm: (p.identity as Record<string, string>).disclosure?.includes("partnership") ? "The sentence about who runs it says: “In partnership with Northwind”. It cannot be compared with the record." : null, ready: !missing.length, client_active: true, checks: ALL.map((k) => ({ key: k, label: `Point ${k}`, ok: !missing.includes(k), detail: `Detail of ${k}.` })), functions: [{ function: "content", label: "Content production", wanted: (p.switches as Record<string, boolean>).content, would_run: false, result: "It would be open for work after the activation." }], routes: [] } };
    }
    if (!m[2]) return save(p, Object.fromEntries(Object.entries(b).filter(([k]) => k !== "expected_version")));
    if (m[2] === "/switches/decision") return save(p, { switch_request: null, switches: { ...(p.switches as object), ...(b.decision === "confirm" ? Object.fromEntries((p.switch_request as { functions: string[] }).functions.map((f) => [f, true])) : {}) } });
    if (m[2] === "/switches" && p.status === "active") {
      const want = Object.entries(b.switches as Record<string, boolean>);
      const on = want.filter(([, x]) => x).map(([f]) => f);
      return save(p, { switches: { ...(p.switches as object), ...Object.fromEntries(want.filter(([, x]) => !x)) }, switch_request: on.length ? { functions: on, reason: b.reason, asked_by: "fx-editor", asked_at: T } : null });
    }
    if (m[2] === "/switches") return save(p, { switches: { ...(p.switches as object), ...(b.switches as object) } });
    if (m[2] === "/status") return save(p, b.step === "request" ? { status: "requested", requested_by: "fx-editor", requested_at: T, may_decide: false, why_not: "OWN_WORK", may: { ...(p.may as object), request: false, activate: false } } : { status: b.step === "activate" ? "active" : b.step === "pause" ? "paused" : "archived" });
    if (m[2] === "/destinations") return save(p, { destinations: [{ destination_id: "fx-d1", ...b, state: "proposed", proposed_by: "fx-editor", may_decide: false, why_not: "OWN_WORK", decided_by: null, note: null, version: 1, covers: "This page only. A page below it, or another address behind the question mark, needs its own approval." }], people: [{ actor_id: "fx-editor", name: "Esha Editor" }] });
    return undefined;
  };
  return { props, answer };
}

const gets = (ctx: unknown = CTX_EDITOR) => ({ ...m38Gets(ctx), "work/assignments": who("task", "launch:fx-p1"), [`${C}/team`]: { items: [member("fx-editor", ["tenant_admin"]), member("fx-approver", ["sandbox_approver"])], total: 2 }, [`${C}/invitations`]: { items: [], total: 0 }, accounts: { items: [account("fx-acc-yt", "youtube", "connected_synthetic", "ENABLED_PLANNING")], total: 1, limit: 100, offset: 0 } });
const next = (page: Page) => page.getByTestId("step-save").click();

test.describe("launching a client", () => {
  test("whoever is faster than the reading of the record saves the next step all the same", async ({ page }) => {
    const w = world([property("fx-p1")]);
    const log = await installM37(page, gets(), w.answer);
    await page.goto("/onboarding");
    await page.getByTestId("p-description").fill("Plain help with a first budget");
    await page.getByTestId("p-audience").fill("People with their first job");
    let go = () => {};
    const held = new Promise<void>((r) => (go = r));
    await page.route("**/properties/fx-p1", async (r) => {
      if (r.request().method() === "GET") await held;
      await r.fallback();
    });
    await next(page);
    await page.getByTestId("language-en").check();
    await page.getByTestId("region-IN").check();
    await next(page);
    await expect(page.getByTestId("panel-destinations")).toBeVisible();
    expect(posts(log.calls, `${C}/properties/fx-p1`, "PATCH").map((c) => (c.body as { expected_version: number }).expected_version)).toEqual([1, 2]);
    go();
    await expect(page.getByTestId("readiness")).toContainText("2 of 6 points ready");
  });

  test("a new property from its name to the request for activation", async ({ page }) => {
    const w = world([]);
    const log = await installM37(page, gets(), w.answer);
    await page.goto("/onboarding");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Launch a client");
    await page.locator('[data-brand="fx-brand-b"]').getByTestId("add-property").click();
    await page.getByTestId("new-property-name").fill("Saving for beginners");
    await page.getByTestId("new-property-kind").selectOption("branded");
    await page.getByTestId("new-property-save").click();
    expect(posts(log.calls, `${C}/brands/fx-brand-b/properties`)[0].body).toEqual({ name: "Saving for beginners", kind: "branded" });

    await expect(page.getByTestId("panel-identity")).toContainText("Detail of identity.");
    await expect(page.getByTestId("readiness")).toContainText("0 of 6 points ready");
    await page.getByTestId("p-description").fill("Plain help with a first budget");
    await next(page);
    await expect(page.getByTestId("field-error")).toHaveText("Say who it is for, for example: people with their first job.");
    await expect(page.getByTestId("p-audience")).toBeFocused();
    await expect(page.getByTestId("p-audience")).toHaveAttribute("aria-invalid", "true");
    await page.getByTestId("p-audience").fill("People with their first job");
    await expect(page.getByTestId("field-error")).toHaveCount(0);
    await next(page);
    await expect(page.getByTestId("readiness")).toContainText("1 of 6 points ready");
    await page.getByTestId("language-en").check();
    await next(page);
    await expect(page.getByTestId("field-error")).toHaveText("Choose at least one region.");
    expect(posts(log.calls, `${C}/properties/fx-prop-new`, "PATCH")).toHaveLength(1);
    await page.getByTestId("region-IN").check();
    await next(page);
    await page.getByTestId("dest-url").fill("http://example.com");
    await page.getByTestId("dest-label").fill("Shop");
    await page.getByTestId("dest-add").click();
    await expect(page.getByTestId("field-error")).toHaveText("Only secure addresses are possible. It has to start with https://");
    await page.getByTestId("dest-url").fill("https://example.com/shop");
    await page.getByTestId("dest-add").click();
    await expect(page.getByTestId("dest-row")).toContainText("Another person decides.");
    await expect(page.getByTestId("dest-row")).toContainText("proposed by Esha Editor");
    await expect(page.getByTestId("dest-covers")).toHaveText("This page only. A page below it, or another address behind the question mark, needs its own approval.");
    if (process.env.BN_E2E_SHOTS) {
      const was = page.viewportSize()!;
      for (const width of [390, 1440]) {
        await page.setViewportSize({ width, height: 900 });
        await page.getByTestId("dest-table").screenshot({ path: `${process.env.BN_E2E_SHOTS}/addresses-${width}.png` });
      }
      await page.setViewportSize(was);
    }
    await expect(page.getByTestId("dest-row")).not.toContainText("fx-editor");
    await expect(page.getByTestId("dest-approve")).toHaveCount(0);

    await page.getByTestId("step-goals").click();
    await page.getByTestId("goal-metric").fill("approved posts");
    await page.getByTestId("goal-target").fill("30");
    await page.getByTestId("goal-unit").fill("posts");
    await page.getByTestId("goal-owner").selectOption("fx-approver");
    await page.getByTestId("goal-due").fill("2099-03-31");
    await page.getByTestId("rights-basis").selectOption("owned");
    await next(page);
    await page.getByTestId("approver-fx-approver").check();
    await next(page);
    await expect(page.getByTestId("panel-accounts")).toBeVisible();
    await page.getByTestId("step-functions").click();
    for (const s of await page.getByRole("switch").all()) await expect(s).not.toBeChecked();
    await expect(page.getByTestId("switch-save")).toBeDisabled();
    await expect(page.getByText("Nothing is changed here. To leave it so, open the last step above.")).toBeVisible();
    await page.getByTestId("switch-content").check();
    await expect(page.getByText("Nothing is changed here.")).toHaveCount(0);
    await page.getByTestId("switch-save").click();

    await expect(page.getByTestId("dry-ready")).toBeVisible();
    await expect(page.getByTestId("dry-functions").locator('[data-function="content"]')).toContainText(/activation\.\s*chosen/);
    await expect(page.getByTestId("move-activate")).toHaveCount(0);
    await page.getByTestId("move-request").click();
    await page.getByTestId("move-dialog-reason").fill("ready for the start");
    await page.getByTestId("move-dialog-submit").click();
    await expect(page.getByTestId("waiting")).toContainText("Another administrator has to activate it.");
    const sent = w.props.get("fx-prop-new")!;
    expect(sent).toMatchObject({ status: "requested", languages: ["en"], regions: ["IN"], approvers: ["fx-approver"], rights: { basis: "owned" }, goals: [{ metric: "approved posts", target: 30, unit: "posts", days: 90, owner: "fx-approver", due_on: "2099-03-31" }] });
    expect((sent.switches as Record<string, boolean>).content).toBe(true);
    expect((sent.switches as Record<string, boolean>).publishing).toBe(false);
  });

  test("a page about a neighbouring subject names that subject and who runs it", async ({ page }) => {
    const w = world([]);
    const log = await installM37(page, gets(), w.answer);
    await page.goto("/onboarding");
    await page.locator('[data-brand="fx-brand-b"]').getByTestId("add-property").click();
    await page.getByTestId("new-property-name").fill("Kitchen tools");
    await page.getByTestId("new-property-kind").selectOption("adjacent");
    await page.getByTestId("new-property-save").click();
    await expect(page.getByTestId("launch-property")).toContainText("neighbouring subject");
    expect(posts(log.calls, `${C}/brands/fx-brand-b/properties`)[0].body).toEqual({ name: "Kitchen tools", kind: "adjacent" });
    await expect(page.getByTestId("property-steps")).toContainText("about a subject next to the brand's");
    await page.getByTestId("p-description").fill("How to choose what a kitchen needs");
    await page.getByTestId("p-audience").fill("People who cook at home");
    await next(page);
    await expect(page.getByTestId("field-error")).toHaveText(["Name the subject next to the one of the brand.", "A property like this says openly who runs it."]);
    await page.getByTestId("p-niche").fill("Tools for the kitchen");
    await page.getByTestId("p-disclosure").fill("Run by Example Ltd.");
    await usable(page, "a page about a neighbouring subject");
    if (process.env.BN_E2E_SHOTS) await page.screenshot({ path: `${process.env.BN_E2E_SHOTS}/adjacent-identity-${page.viewportSize()!.width}.png`, fullPage: true });
    await next(page);
    await expect(page.getByTestId("panel-places")).toBeVisible();
    expect(posts(log.calls, `${C}/properties/fx-prop-new`, "PATCH")[0].body).toMatchObject({ kind: "adjacent", identity: { niche: "Tools for the kitchen", disclosure: "Run by Example Ltd." } });
  });

  test("words about who runs it that nobody could compare are read and confirmed by the one who activates", async ({ page }) => {
    const all = { identity: { description: "x", disclosure: "In partnership with Northwind." }, languages: ["en"], regions: ["IN"], approvers: ["fx-approver"], rights: { basis: "owned" }, switches: { content: true }, goals: [{ metric: "posts", target: 3, unit: "posts", days: 30, owner: "fx-approver", due_on: "2099-03-31" }] };
    const w = world([property("fx-p1", { ...all, kind: "generic", status: "requested", requested_by: "fx-other", requested_at: T, may: { edit: true, propose_destination: true, decide_destination: true, request: false, activate: true, confirm_switches: false } })]);
    const log = await installM37(page, gets(), w.answer);
    await page.goto("/workspace?tab=properties");
    await page.getByTestId("open-property").click(); // only a draft is opened by itself
    await page.getByTestId("step-start").click();
    await expect(page.getByTestId("to-confirm")).toContainText("In partnership with Northwind");
    await page.getByTestId("move-activate").click();
    const dialog = page.getByTestId("move-dialog");
    await page.getByTestId("move-dialog-reason").fill("I called them");
    await expect(page.getByTestId("move-dialog-submit")).toBeDisabled();
    await dialog.getByTestId("confirm-who-runs-it").check();
    if (process.env.BN_E2E_SHOTS) await page.screenshot({ path: `${process.env.BN_E2E_SHOTS}/who-runs-it-${page.viewportSize()!.width}.png`, fullPage: true });
    await page.getByTestId("move-dialog-submit").click();
    await expect.poll(() => posts(log.calls, `${C}/properties/fx-p1/status`).length).toBe(1);
    expect(posts(log.calls, `${C}/properties/fx-p1/status`)[0].body).toMatchObject({ step: "activate", confirms_who_runs_it: true });
  });

  test("a goal names who answers for it and until when; without that the launch does not go on", async ({ page }) => {
    const w = world([property("fx-p1", { goals: [{ metric: "approved posts", target: 30, unit: "posts", days: 90 }], rights: { basis: "owned" } })]);
    const log = await installM37(page, gets(), w.answer);
    await page.goto("/workspace?tab=properties");
    await page.getByTestId("step-start").click();
    await expect(page.getByTestId("dry-open")).toContainText("Detail of goals.");
    await expect(page.getByTestId("move-request")).toBeDisabled();
    await expect(page.getByTestId("launch-owner")).toContainText("Who brings this launch to the end");
    for (const width of [390, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
      if (process.env.BN_E2E_SHOTS) await page.screenshot({ path: `${process.env.BN_E2E_SHOTS}/launch-start-${width}.png`, fullPage: true });
    }
    await usable(page, "start");
    await page.getByTestId("dry-open").getByRole("button", { name: /goals/i }).click();
    await expect(page.getByLabel("Who answers for it")).toHaveValue("");
    await page.getByRole("button", { name: /^Save/ }).click();
    await expect(page.getByTestId("field-error")).toHaveText(["Choose the person who answers for it.", "Choose the day."]);
    await page.getByLabel("Who answers for it").selectOption("fx-approver");
    await page.getByLabel("Reached by").fill("2099-03-31");
    await usable(page, "goals");
    await next(page);
    expect((posts(log.calls, `${C}/properties/fx-p1`, "PATCH")[0].body as { goals: unknown }).goals).toEqual([{ metric: "approved posts", target: 30, unit: "posts", days: 90, owner: "fx-approver", due_on: "2099-03-31" }]);
    await page.getByTestId("step-start").click();
    await expect(page.getByTestId("dry-open")).toBeVisible();
    await expect(page.getByTestId("dry-open")).not.toContainText("Detail of goals.");
  });

  test("comes back to the first open step, and keeps the brand and the step after a reload", async ({ page }) => {
    const w = world([property("fx-p1", { identity: { description: "x" } }), property("fx-p2", { status: "archived" })]);
    await installM37(page, gets(), w.answer);
    await page.goto("/workspace?tab=properties");
    await expect(page.getByTestId("panel-places")).toBeVisible();
    await expect(page.getByTestId("launch-property")).toHaveCount(1);
    await page.getByTestId("step-start").click();
    await expect(page.getByTestId("move-request")).toBeDisabled();
    await expect(page.getByTestId("dry-open")).toContainText("Detail of goals.");
  });

  test("going back keeps what was typed, also after a reload, until it is saved or typed back", async ({ page }) => {
    const w = world([property("fx-p1", { identity: { description: "x", audience: "y" } })]);
    const log = await installM37(page, gets(), w.answer);
    await page.goto("/onboarding");
    await expect(page.getByTestId("panel-places")).toBeVisible();
    await page.getByTestId("language-hi").check();
    await page.getByTestId("step-goals").click();
    await page.getByTestId("goal-metric").fill("approved posts");
    await page.getByTestId("goal-target").fill("many");
    await next(page);
    await expect(page.getByTestId("field-error").first()).toHaveText("Write a number, 0 or more.");
    await expect(page.getByTestId("typed-places")).toBeVisible();
    await page.getByTestId("step-places").click();
    await expect(page.getByTestId("language-hi")).toBeChecked();
    await page.reload();
    await expect(page.getByTestId("language-hi")).toBeChecked();
    await page.getByTestId("step-goals").click();
    await expect(page.getByTestId("goal-metric")).toHaveValue("approved posts");
    await page.getByTestId("step-places").click();
    await page.getByTestId("region-IN").check();
    await next(page);
    await expect(page.getByTestId("panel-destinations")).toBeVisible();
    await expect(page.getByTestId("typed-places")).toHaveCount(0);
    await expect(page.getByTestId("typed-goals")).toBeVisible();
    expect(posts(log.calls, `${C}/properties/fx-p1`, "PATCH")).toHaveLength(1);
    await page.getByTestId("step-goals").click();
    await page.getByTestId("goal-metric").fill("");
    await page.getByTestId("goal-target").fill("");
    await page.getByTestId("step-places").click();
    await expect(page.getByTestId("typed-goals")).toHaveCount(0);
  });

  test("the brand itself: what is stored, what applies until then, and wrong values at their field", async ({ page }) => {
    const w = world([property("fx-p1")]);
    let brand: Record<string, unknown> = { ...client().brands[0], settings: { tone: "calm" }, version: 4 };
    const point = (key: string, label: string, state: string, detail: string) => ({ key, label, state, detail });
    const log = await installM37(page, gets(), (c) => {
      if (c.path === `${C}/brands/fx-brand-a/basics`) {
        const s = brand.settings as Record<string, string>;
        const items = [point("audience", "Who it speaks to", s.audience ? "set" : "open", s.audience ?? "Say who the content is for."), point("look", "Colours", s.color_primary ? "set" : "standard", s.color_primary ?? "The neutral colours are used."), point("strategy", "Content plan", "open", "Write what the brand publishes.")];
        return { body: { brand_id: "fx-brand-a", name: "Fixture Brand A", items, ready: items.filter((i) => i.state === "set").length } };
      }
      if (c.path === `${C}/brands/fx-brand-a`) {
        if (c.method === "PATCH") brand = { ...brand, version: 5, settings: { ...(brand.settings as object), ...((c.body as { settings: object }).settings) } };
        return { body: brand };
      }
      return w.answer(c);
    });
    await page.goto("/onboarding");
    await page.locator('[data-testid="launch-brand"][data-brand="fx-brand-a"]').getByTestId("open-basics").click();
    await expect(page.getByTestId("basics")).toContainText("0 of 3 chosen");
    await expect(page.locator('[data-testid="basics-point"][data-key="strategy"]').getByRole("link")).toHaveAttribute("href", "/workspace/strategy?tenant=fx-client-a&brand=fx-brand-a");
    await page.getByTestId("basics-audience").fill("People with their first job");
    await page.getByTestId("basics-color_primary").fill("blue");
    await page.getByTestId("basics-timezone").fill("India");
    await page.getByTestId("basics-save").click();
    await expect(page.getByTestId("field-error")).toHaveText(["This time zone is not known. Choose one from the list, for example Asia/Kolkata.", "Write the colour as # and six digits, for example #1A2B3C."]);
    expect(posts(log.calls, `${C}/brands/fx-brand-a`, "PATCH")).toHaveLength(0);
    await page.getByTestId("basics-timezone").fill("Asia/Kolkata");
    await page.getByTestId("basics-color_primary").fill("#0B5A3C");
    await page.getByTestId("basics-color_text").fill("#EEEEEE");
    await page.getByTestId("basics-color_background").fill("#FFFFFF");
    await expect(page.getByTestId("basics-contrast")).toBeVisible();
    await page.getByTestId("basics-color_text").fill("");
    await page.getByTestId("basics-save").click();
    await expect(page.getByTestId("basics")).toHaveAttribute("data-ready", "2");
    expect(posts(log.calls, `${C}/brands/fx-brand-a`, "PATCH")[0].body).toEqual({ expected_version: 4, settings: { audience: "People with their first job", timezone: "Asia/Kolkata", color_primary: "#0B5A3C", color_background: "#FFFFFF" } });
    await expect(page.getByTestId("basics-audience")).toHaveValue("People with their first job");
  });

  test("two people at once: the second change is refused and the new state is shown", async ({ page }) => {
    const w = world([property("fx-p1", { identity: { description: "x" }, languages: ["en"], regions: ["IN"] })]);
    await installM37(page, gets(), w.answer);
    await page.goto("/onboarding");
    await page.getByTestId("step-functions").click();
    await page.getByTestId("switch-content").check();
    const p = w.props.get("fx-p1")!;
    w.props.set("fx-p1", { ...p, version: 9, name: "Renamed by another person" });
    await page.getByTestId("switch-save").click();
    await expect(page.locator('[data-testid="property-error"][data-code="VERSION_CONFLICT"]')).toBeVisible();
    await expect(page.getByRole("heading", { name: /Renamed by another person/ })).toBeVisible();
    expect((w.props.get("fx-p1")!.switches as Record<string, boolean>).content).toBe(false);
  });

  test("in an active property a function goes on only after another administrator confirms it", async ({ page }) => {
    const ready = { status: "active", identity: { description: "x" }, languages: ["en"], regions: ["IN"], goals: [{ metric: "posts", target: 5, unit: "posts", days: 30 }], approvers: ["fx-approver"], rights: { basis: "owned" } };
    const w = world([property("fx-p1", ready)]);
    const log = await installM37(page, gets(), w.answer);
    await page.goto("/onboarding");
    await page.getByTestId("open-property").click(); // only a draft is opened by itself
    await page.getByTestId("step-functions").click();
    await page.getByTestId("switch-content").check();
    await page.getByTestId("switch-save").click();
    await page.getByTestId("switch-dialog-reason").fill("The season begins");
    await page.getByTestId("switch-dialog-submit").click();
    await expect(page.getByTestId("switch-waiting")).toContainText("to switch on: ");
    await expect(page.getByTestId("switch-waiting")).toContainText("It stays off until then.");
    await expect(page.getByTestId("switch-content")).not.toBeChecked();
    await expect(page.getByTestId("switch-confirm")).toHaveCount(0); // not the person who asked
    const p = w.props.get("fx-p1")!;
    w.props.set("fx-p1", { ...p, may: { ...(p.may as object), confirm_switches: true }, switch_request: { ...(p.switch_request as object), asked_by: "fx-boss" } });
    await page.reload();
    await page.getByTestId("open-property").click();
    await page.getByTestId("step-functions").click();
    await page.getByTestId("switch-confirm").click();
    await page.getByTestId("switch-decision-reason").fill("Rights and account checked");
    await page.getByTestId("switch-decision-submit").click();
    await expect(page.getByTestId("switch-content")).toBeChecked();
    await expect(page.getByTestId("switch-waiting")).toHaveCount(0);
    expect(posts(log.calls, `${C}/properties/fx-p1/switches/decision`)[0].body).toEqual({ decision: "confirm", reason: "Rights and account checked", expected_version: p.version });
  });

  test("a person who may only look sees no button that changes something", async ({ page }) => {
    const may = { edit: false, propose_destination: false, decide_destination: false, request: false, activate: false };
    await installM37(page, gets(CTX_VIEWER), world([property("fx-p1", { may })], false).answer);
    await page.goto("/onboarding");
    await expect(page.getByTestId("read-only")).toBeVisible();
    for (const gone of ["add-brand", "add-property", "step-save", "people", "ws-invitations"]) await expect(page.getByTestId(gone)).toHaveCount(0);
    await usable(page, "launch, reader");
  });

  test("a failed load says so and can be repeated; no client says so too", async ({ page }) => {
    let fail = true;
    const w = world([property("fx-p1")]);
    await installM37(page, gets(), (c) => (fail && c.path === `${C}/launch` ? err(503, "UNAVAILABLE", "not available") : w.answer(c)));
    await page.goto("/onboarding");
    await expect(page.getByTestId("launch-error")).toBeVisible();
    fail = false;
    await page.getByTestId("launch-error").getByRole("button").click();
    await expect(page.getByTestId("launch-board")).toBeVisible();
    await installM37(page, gets({ ...CTX_VIEWER, scopes: [] }));
    await page.goto("/onboarding");
    await expect(page.getByTestId("launch-no-client")).toBeVisible();
  });

  test("one form: checked, passed on, and an approved one leads to its draft", async ({ page }) => {
    const w = world([property("fx-p1", { from_form: "fx-run-1" })]);
    const run = (id: string, over: Record<string, unknown>) => ({ execution_id: id, status: "COMPLETED", niche: `Form ${id}`, checklist: [{ check_id: "c1", label: "Baseline", status: "MISSING", detail: "No figure from before." }], created_at: T, ...over });
    const log = await installM37(page, gets(), (c) =>
      c.path === "onboarding/runs" ? { status: c.method === "POST" ? 202 : 200, body: c.method === "POST" ? run("fx-run-3", { approval_id: "fx-ap" }) : { items: [run("fx-run-1", { approval_id: "a1", approval_decision: "GO" }), run("fx-run-2", { approval_id: "a2", approval_decision: "PENDING" })], next_cursor: null, synthetic: true } } : w.answer(c));
    await page.goto("/onboarding");
    await page.getByTestId("form-open").click();
    await expect(page.getByTestId("bf-run").nth(1)).toContainText("Waits for a decision");
    await expect(page.getByTestId("bf-run").nth(1).getByRole("link")).toHaveAttribute("href", "/approvals");
    await page.getByTestId("bf-open").click();
    await expect(page.getByTestId("property-steps")).toHaveAttribute("data-property", "fx-p1");
    await page.getByTestId("bf-niche").fill("Budgeting");
    await page.getByTestId("bf-description").fill("Plain help");
    await page.getByTestId("bf-metric").fill("approved posts");
    await page.getByTestId("bf-target").fill("5");
    await page.getByTestId("bf-unit").fill("posts");
    await page.getByTestId("bf-address").fill("example.com");
    await page.getByTestId("bf-send").click();
    await expect(page.getByTestId("field-error")).toHaveText("This is not a full address. Write it like https://example.com");
    expect(posts(log.calls, "onboarding/runs")).toHaveLength(0);
    await page.getByTestId("bf-address").fill("https://example.com");
    await page.getByTestId("bf-send").click();
    await expect(page.getByTestId("bf-done")).toContainText("Another person now decides");
    expect(posts(log.calls, "onboarding/runs")[0].body).toMatchObject({ mode: "existing_brand", brand_id: "fx-brand-a", commercial_destination: "https://example.com", objectives: [{ metric: "approved posts", target: 5, unit: "posts", horizon_days: 90, baseline: null }] });
  });

  test("the Super Admin comes from the client's page to the launch of this client", async ({ page }) => {
    const all = { ...gets(CTX_ADMIN), "platform/clients": { items: [summary(1), { ...summary(2), tenant_id: "fx-client-a" }], total: 2, limit: 100, offset: 0 } };
    await installM37(page, all, world([property("fx-p1")]).answer);
    await page.goto("/platform/clients/fx-client-a");
    await page.getByTestId("client-open-launch").click();
    await expect(page).toHaveURL(/\/onboarding\?tenant=fx-client-a/);
    await expect(page.getByTestId("launch-property")).toHaveCount(1);
    await expect(page.getByTestId("scope-bar-tenant")).toHaveValue("fx-client-a");
  });
});

const access = (over: Record<string, unknown> = {}) => ({
  actor_id: "fx-approver", display_name: "Fixture fx-approver", roles: ["sandbox_approver"], status: "active", version: 3, brand_id: null, access_mode: "all", access_expires_at: null, ended: false, whole_client: true,
  include_new_brands: false, include_role: null, possible_roles: ["viewer", "analyst", "approver", "full"], grants: [], ...over,
});

test.describe("access of one person", () => {
  test("one brand to approve until a date and one single property to look at; then withdrawn", async ({ page }) => {
    let now = access();
    const broken: string[] = [];
    page.on("pageerror", (e) => broken.push(e.message));
    const w = world([property("fx-p1"), property("fx-p2", { brand_id: "fx-brand-b", name: "Second page", kind: "adjacent" })]);
    const log = await installM37(page, gets(), (c) => {
      if (c.path === `${C}/team/fx-approver/access` && c.method === "GET") return { body: now };
      if (c.path === `${C}/team/fx-approver/access`) {
        const b = c.body as { grants: { brand_id: string; property_id?: string; role: string; expires_at: string | null }[]; include_new_brands: boolean };
        now = access({ version: 4, access_mode: "selected", whole_client: false, include_new_brands: b.include_new_brands, grants: b.grants.map((g, i) => ({ grant_id: `fx-g${i}`, brand_name: g.brand_id, property_id: null, source: "person", state: "active", created_at: T, created_by: "fx-editor", revoked_at: null, revoked_by: null, revoked_reason: null, ...g })) });
        return { body: now };
      }
      if (c.path.endsWith("/access/fx-g0/withdraw")) {
        now = { ...now, version: 5, grants: (now.grants as Record<string, unknown>[]).map((g, i) => (i ? g : { ...g, state: "withdrawn", revoked_at: T, revoked_by: "fx-editor", revoked_reason: "project ended" })) as never[] };
        return { body: now };
      }
      return w.answer(c);
    });
    await page.goto("/workspace?tab=team");
    await page.locator('[data-testid="team-row"][data-actor="fx-approver"]').getByTestId("team-access").click();
    await expect(page.getByTestId("access-now")).toContainText("Sees every brand, also new ones.");
    await usable(page, "access of a person");
    await page.getByTestId("access-none").click();
    await page.getByTestId("access-new-brands").uncheck();
    await page.getByTestId("access-pick-fx-brand-a").check();
    await page.getByTestId("access-role-fx-brand-a").selectOption("approver");
    await page.getByTestId("access-until-fx-brand-a").fill("2099-01-31");
    await expect(page.locator('[data-testid="access-row"][data-key="fx-brand-b|fx-p2"]')).toContainText("only Second page (neighbouring subject)");
    await page.getByTestId("access-pick-fx-brand-b|fx-p2").check();
    await expect(page.getByTestId("access-role-fx-brand-b|fx-p2").locator("option")).toHaveText(["Look only", "Look and analyse", "Approve"]);
    await page.getByTestId("access-save").click();
    await page.getByTestId("access-dialog-reason").fill("works on one brand");
    await page.getByTestId("access-dialog-submit").click();
    await expect.poll(() => broken.length || page.getByTestId("access-now").count()).toBe(1);
    expect(broken).toEqual([]);
    await expect(page.getByTestId("access-now")).toContainText("Sees 2 chosen areas.");
    await expect(page.getByTestId("access-grants")).toContainText("Second page (neighbouring subject)");
    const sent = posts(log.calls, `${C}/team/fx-approver/access`, "PUT")[0].body as { grants: { expires_at: string | null }[] };
    expect(sent).toMatchObject({ expected_version: 3, include_new_brands: false, include_role: null, access_expires_at: null, reason: "works on one brand", grants: [{ brand_id: "fx-brand-a", role: "approver" }, { brand_id: "fx-brand-b", property_id: "fx-p2", role: "viewer", expires_at: null }] });
    expect(new Date(sent.grants[0].expires_at!).getTime()).toBeGreaterThan(Date.parse("2099-01-31T00:00:00Z"));

    await page.locator('[data-testid="grant-row"][data-state="active"]').first().getByTestId("grant-withdraw").click();
    await page.getByTestId("withdraw-dialog-reason").fill("project ended");
    await page.getByTestId("withdraw-dialog-submit").click();
    await expect(page.locator('[data-testid="grant-row"][data-state="withdrawn"]')).toContainText("project ended");
    await expect(page.getByTestId("access-now")).toContainText("Sees one chosen area.");
  });

  test("an account of one property: the page says that nothing goes beyond it and offers nothing else", async ({ page }) => {
    const w = world([property("fx-p1"), property("fx-p2", { brand_id: "fx-brand-b", name: "Second page", kind: "adjacent" })]);
    await installM37(page, gets(), (c) =>
      c.path === `${C}/team/fx-approver/access` ? { body: access({ whole_client: false, only_property: { brand_id: "fx-brand-b", property_id: "fx-p2", name: "Second page" } }) } : w.answer(c));
    await page.goto("/workspace?tab=team");
    await page.locator('[data-testid="team-row"][data-actor="fx-approver"]').getByTestId("team-access").click();
    await expect(page.getByTestId("access-only-property")).toContainText("limited to Second page (neighbouring subject)");
    await page.getByTestId("access-none").click();
    await expect(page.getByTestId("access-pick-fx-brand-b|fx-p2")).toBeVisible();
    await expect(page.getByTestId("access-pick-fx-brand-a")).toHaveCount(0);
    await usable(page, "access of an account of one property");
  });

  test("access given on the launch page counts at once in what is still open", async ({ page }) => {
    const w = world([property("fx-p1")]);
    let given = false;
    const without = (keys: string[]) => (given ? keys.filter((k) => k !== "approvers") : keys);
    await installM37(page, gets(), (c) => {
      if (c.path === `${C}/team/fx-approver/access`) {
        if (c.method === "PUT") given = true;
        return { body: access(given ? { version: 4 } : {}) };
      }
      const r = w.answer(c) as { body: Record<string, unknown> } | undefined;
      if (c.path === `${C}/launch`) return { body: { ...r!.body, properties: (r!.body.properties as { missing: string[] }[]).map((p) => ({ ...p, missing: without(p.missing) })) } };
      if (c.path.endsWith("/dry-run")) return { body: { ...r!.body, checks: (r!.body.checks as { key: string; ok: boolean }[]).map((k) => ({ ...k, ok: k.ok || (given && k.key === "approvers") })) } };
      return r;
    });
    await page.goto("/onboarding");
    const row = page.getByTestId("launch-property");
    const count = async () => Number(/(\d+) points open/.exec((await row.textContent()) ?? "")?.[1]);
    await expect(row).toContainText("points open");
    const before = await count();
    const steps = page.getByTestId("readiness");
    await expect(steps).toContainText("point approvers");
    await page.locator('[data-testid="person"][data-actor="fx-approver"]').getByTestId("person-access").click();
    await page.getByTestId("access-none").click();
    await page.getByTestId("access-pick-fx-brand-a").check();
    await page.getByTestId("access-save").click();
    await page.getByTestId("access-dialog-reason").fill("decides for this brand");
    await page.getByTestId("access-dialog-submit").click();
    await expect.poll(count).toBe(before - 1);
    await expect(steps).not.toContainText("point approvers");
  });

  test("nobody changes their own access; an administrator is never limited here", async ({ page }) => {
    const w = world([]);
    await installM37(page, gets(), (c) => (c.path.endsWith("/access") ? { body: access({ actor_id: c.path.split("/")[3], roles: c.path.includes("fx-editor") ? ["tenant_admin"] : ["brand_editor"] }) } : w.answer(c)));
    await page.goto("/onboarding");
    await page.locator('[data-testid="person"][data-actor="fx-editor"]').getByTestId("person-access").click();
    await expect(page.getByTestId("access-admin")).toBeVisible();
    await expect(page.getByTestId("access-form")).toHaveCount(0);
  });

  test("an invitation can start without any brand", async ({ page }) => {
    const log = await installM37(page, gets(), world([]).answer);
    await page.goto("/onboarding");
    await page.getByTestId("inv-actor").fill("fx-new");
    await page.getByTestId("inv-name").fill("New Person");
    await page.getByTestId("inv-email").fill("new@example.com");
    await page.getByTestId("inv-role-client_viewer").check();
    await page.getByTestId("inv-brand").selectOption("*choose");
    await page.getByTestId("inv-create").click();
    await expect.poll(() => posts(log.calls, `${C}/invitations`).length).toBe(1);
    expect(posts(log.calls, `${C}/invitations`)[0].body).toMatchObject({ choose_access: true, brand_id: null });
  });

  test("a download with the open brand's rights; a refusal is a text, not a file", async ({ page }) => {
    const w = world([property("fx-p1")]);
    const log = await installM37(page, gets(), (c) => (c.path === `${C}/export` ? err(403, "ANALYST_REQUIRED", "figures need more rights") : w.answer(c)));
    await page.goto("/workspace?tab=analytics");
    await page.getByTestId("export-figures").click();
    await expect(page.locator('[data-testid="export-figures-error"]')).toContainText("the right to analyse");
    const asked = log.calls.find((c) => c.path === `${C}/export`)!;
    expect(asked.search).toContain("what=figures");
    expect(asked.headers["x-bn-brand"]).toBe("fx-brand-a");
  });
});
