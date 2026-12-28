/**
 * Mission 46: where a second person decides, the page follows what the server says about THIS signed-in person (`may_decide`,
 * `why_not`) and compares no account names. Three people look at each page: the author, the author under a second account, and
 * another approver. That the answer is the one the decision gives is proved by test_m45_two_people. Synthetic.
 */
import { expect, test, type Page } from "@playwright/test";
import { inReach, usable } from "./fixtures/a11y";
import { baseFixtures } from "./fixtures/connected-backend";
import { CTX_ADMIN, CTX_APPROVER, CTX_EDITOR, KNOWLEDGE, T, account, automation, client, installM37, m37Gets, posts, summary, type Call, type Reply } from "./fixtures/m37-backend";
import { m38Gets, member } from "./fixtures/m38-backend";
import { byKind, RIGHT, studioGets } from "./fixtures/studio";
import { who } from "./fixtures/work";

const C = "clients/fx-client-a";
const PEOPLE = [
  { name: "the author", actor: "fx-author", yes: false },
  { name: "the author under a second account", actor: "fx-second-account", yes: false },
  { name: "another approver", actor: "fx-boss", yes: true },
] as const;
type Person = (typeof PEOPLE)[number];
const verdict = (p: Person, why = "OWN_WORK") => (p.yes ? { may_decide: true, why_not: null } : { may_decide: false, why_not: why });
const as = (p: Person, ctx: object = CTX_EDITOR) => ({ ...ctx, actor_id: p.actor });

/** Fits both widths and is usable by everybody; with BN_E2E_SHOTS a picture of each for the eye. */
async function look(page: Page, name: string, p: Person) {
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
    if (["knowledge", "registry"].includes(name) && p.actor !== "fx-second-account") { const b = (await page.screenshot({ type: "jpeg", quality: 60, fullPage: true })).toString("base64"); for (let i = 0; i * 6000 < b.length; i++) console.log(`PIC ${name}-${p.actor}-${width} ${i} ${b.slice(i * 6000, (i + 1) * 6000)}`); }
    if (process.env.BN_E2E_SHOTS) await page.screenshot({ path: `${process.env.BN_E2E_SHOTS}/${name}-${p.actor}-${width}.png`, fullPage: true });
  }
  await usable(page, name);
}

const NO = { research: false, content: false, publishing: false, analytics: false, seo: false, website: false, cta: false };
function property(p: Person, over: Record<string, unknown> = {}) {
  return {
    property_id: "fx-p1", tenant_id: "fx-client-a", brand_id: "fx-brand-a", brand_name: "Fixture Brand A", name: "Page one", slug: "fx-p1", kind: "branded", presence: "website", risk_class: "STANDARD",
    status: "draft", version: 1, identity: { description: "Plain help" }, languages: ["en"], regions: ["IN"], goals: [], approvers: [], rights: { basis: "owned" }, carried_over: false, requested_by: null, requested_at: null,
    activated_by: null, activated_at: null, created_by: "fx-author", created_at: T, updated_by: null, updated_at: T, switches: NO, switch_request: null, people: [{ actor_id: "fx-author", name: "Ada Author" }], history: [],
    destinations: [{ destination_id: "fx-d1", url: "https://example.com/shop", label: "Shop", purpose: "shop", state: "proposed", proposed_by: "fx-author", proposed_at: T, decided_by: null, decided_at: null, note: null, version: 1, covers: "This page only.", ...verdict(p) }],
    routes: [route(p, "fx-r1", true), route(p, "fx-r2", false)],
    may: { edit: true, propose_destination: true, decide_destination: true, request: true, activate: false, confirm_switches: false }, may_decide: false, why_not: "NOT_OPEN", ...over,
  };
}
const route = (p: Person, id: string, connected: boolean) => ({
  route_id: id, platform: "youtube", account_id: `acc-${id}`, account_name: connected ? "Fixture channel" : "Channel without a connection", account_status: connected ? "connected" : "disconnected", account_connected: connected,
  format: "short", action: "publish", mode: "off", evidence_state: "declared", evidence_ref: "contract folder", evidence_by: "fx-author", evidence_at: T, created_by: "fx-author", updated_by: "fx-author", updated_at: T, version: 3,
  ...(connected || !p.yes ? verdict(p) : { may_decide: false, why_not: "NOT_CONNECTED" }),
});
async function launch(page: Page, p: Person, prop: Record<string, unknown>) {
  const gets = {
    ...m38Gets(as(p)), "work/assignments": who("task", "launch:fx-p1"), [`${C}/team`]: { items: [member("fx-author", ["tenant_admin"]), member("fx-boss", ["tenant_admin"])], total: 2 }, [`${C}/invitations`]: { items: [], total: 0 },
    accounts: { items: [account("fx-acc-yt", "youtube", "connected_synthetic", "ENABLED_PLANNING")], total: 1, limit: 100, offset: 0 },
    [`${C}/launch`]: { tenant_id: "fx-client-a", client_name: "Fixture Client A", client_status: "active", max_brands: 5, may_edit: true, brands: client().brands.map((b) => ({ brand_id: b.brand_id, name: b.name, status: b.status })), properties: [{ ...prop, missing: [] }] },
    [`${C}/properties/fx-p1`]: prop,
    [`${C}/properties/fx-p1/dry-run`]: { property_id: "fx-p1", to_confirm: null, ready: true, client_active: true, checks: [], functions: [], routes: [] },
  };
  const log = await installM37(page, gets, (c: Call): Reply => (c.method === "POST" && c.path.startsWith(`${C}/properties/fx-p1/`) ? { body: prop } : undefined));
  await page.goto("/workspace?tab=properties");
  if (prop.status !== "draft") await page.getByTestId("open-property").click();
  return log;
}

for (const p of PEOPLE)
  test.describe(p.name, () => {
    test("addresses of a property and the proof of a permission", async ({ page }) => {
      const log = await launch(page, p, property(p));
      await page.getByTestId("step-destinations").click();
      const row = page.getByTestId("dest-row");
      await expect(row).toContainText("proposed by Ada Author");
      await expect(row.getByTestId("dest-approve")).toHaveCount(p.yes ? 1 : 0);
      await expect(row.getByTestId("dest-refuse")).toHaveCount(p.yes ? 1 : 0);
      await expect(row.getByTestId("dest-own")).toHaveCount(p.yes ? 0 : 1);
      await expect(row.getByTestId("dest-withdraw")).toBeEnabled(); // taking it off the list needs no second person
      await look(page, "address", p);
      if (p.yes) {
        await row.getByTestId("dest-approve").click();
        await expect.poll(() => log.calls.filter((c) => c.method === "POST").length).toBe(1);
      }
      await page.getByTestId("step-accounts").click();
      const [ready, off] = [page.getByTestId("route-row").nth(0), page.getByTestId("route-row").nth(1)];
      await expect(ready.getByTestId("proof-confirm")).toBeEnabled({ enabled: p.yes });
      await expect(ready.getByTestId("proof-own")).toHaveCount(p.yes ? 0 : 1);
      await expect(off.getByTestId("proof-confirm")).toBeDisabled();
      await expect(off).toContainText(p.yes ? "It can be confirmed after the account is connected." : "Another administrator confirms it.");
      await look(page, "proof", p);
      if (p.yes) {
        await ready.getByTestId("proof-confirm").click();
        await expect.poll(() => log.calls.filter((c) => c.method === "POST").length).toBe(2);
      }
      expect(log.external).toEqual([]);
    });

    test("a property that waits for its activation", async ({ page }) => {
      const may = { edit: true, propose_destination: true, decide_destination: true, request: false, activate: p.yes, confirm_switches: false };
      await launch(page, p, property(p, { status: "requested", requested_by: "fx-author", requested_at: T, may, ...verdict(p) }));
      await expect(page.getByTestId("launch-waiting")).toHaveCount(p.yes ? 1 : 0);
      await page.getByTestId("step-start").click();
      await expect(page.getByTestId("waiting")).toContainText(p.yes ? "You can activate it." : "Another administrator has to activate it.");
      await expect(page.getByTestId("move-activate")).toHaveCount(p.yes ? 1 : 0);
      await look(page, "activation", p);
    });

    test("a proposal of the Learning Center", async ({ page }) => {
      const proposal = {
        proposal_id: "fx-lp-1", tenant_id: "fx-client-a", scope_level: "brand", brand_id: "fx-brand-a", node_id: null, kind: "retrieval_weighting", target_key: "composer.weights", version: 2, payload: { weights: { relevance: 0.6, freshness: 0.2 } },
        payload_sha256: "a".repeat(64), rationale: "favour fresher brand knowledge", status: "EVALUATED", proposed_by: "fx-author", proposed_at: T, evaluation_label: "synthetic", evaluation_synthetic: true, counts_as_evidence: false, evaluated_at: T,
        evaluation: { passed: true, synthetic: true, checks: [{ check: "no_metric_regression", passed: true }] }, auto_apply: false, fine_tuning: false, ...verdict(p),
      };
      const repair = { ...proposal, proposal_id: "fx-lp-2", version: 3, proposed_by: "system:self-heal", rationale: "bounded self-heal repair", ...verdict(p, "STARTED_REPAIR") };
      const log = await installM37(page, {
        ...m37Gets(as(p)), "learning/benchmark": { benchmark_id: "fx-bench", benchmark_sha256: "b".repeat(64), synthetic: true, counts_as_evidence: false, cases: [], default_weights: {}, label: "Fixture" },
        "learning/proposals": { scope_level: "brand", tenant_id: "fx-client-a", brand_id: "fx-brand-a", proposals: [proposal, repair], active_weights: null, active_weights_source: null, benchmark_id: "fx-bench", fine_tuning: false, cross_client_learning: false, label: "Fixture" },
      }, (c) => (c.method === "POST" && c.path.endsWith("/approve") ? { body: { ...proposal, status: "APPROVED", may_decide: false, why_not: "NOT_OPEN" } } : undefined));
      await page.goto("/learning");
      const [own, started] = [page.getByTestId("learning-row").nth(0), page.getByTestId("learning-row").nth(1)];
      for (const [row, text] of [[own, "You proposed this: another person approves it."], [started, "You started the check that proposed this: another person approves it."]] as const) {
        await expect(row.getByTestId("learning-approve")).toBeEnabled({ enabled: p.yes });
        await expect(row.getByTestId("learning-reject")).toBeEnabled(); // turning it down needs no second person
        if (p.yes) await expect(row.getByTestId("learning-own")).toHaveCount(0);
        else await expect(row.getByTestId("learning-own")).toHaveText(text);
      }
      await look(page, "learning", p);
      if (p.yes) {
        await own.getByTestId("learning-approve").click();
        await expect.poll(() => posts(log.calls, "learning/proposals/fx-lp-1/approve").length).toBe(1);
      }
    });

    test("a right to a likeness or voice", async ({ page }) => {
      const mine = { ...RIGHT, requested_by: "fx-author", ...verdict(p) };
      const licensed = { ...RIGHT, right_id: "33333333-3333-4333-8333-333333333333", display_name: "Licensed Look", subject: "stock", requested_by: "fx-author", may_decide: true, why_not: null };
      await installM37(page, { ...m37Gets(as(p, CTX_ADMIN)), ...studioGets(), "platform/clients": { items: [{ ...summary(1), tenant_id: "fx-client-a" }], total: 1, limit: 100, offset: 0 }, "studio/rights": { items: [mine, licensed] } }, (c) => (c.method === "GET" && c.path === "studio/people" ? { body: byKind(c.search) } : undefined));
      await page.goto("/avatar-studio/rights?tenant=fx-client-a");
      const [own, stock] = [page.getByTestId("right").nth(0), page.getByTestId("right").nth(1)];
      await expect(own.getByTestId("right-approve")).toBeEnabled({ enabled: p.yes });
      await expect(own.getByTestId("right-own")).toHaveCount(p.yes ? 0 : 1);
      await expect(own.getByTestId("right-reject")).toBeEnabled();
      await expect(stock.getByTestId("right-approve")).toBeEnabled(); // a licence of the provider needs no second person
      await look(page, "right", p);
    });

    test("a version of an automation", async ({ page }) => {
      const versions = automation().versions.map((v) => ({ ...v, created_by: "fx-author", ...(v.version === 2 ? verdict(p) : { may_decide: false, why_not: "NOT_OPEN" }) }));
      await installM37(page, { ...m37Gets(as(p)), "automations/fx-auto-1": automation({ versions }) });
      await page.goto("/automations/fx-auto-1");
      const row = page.locator('[data-testid="ver-row"][data-version="2"]');
      await expect(row.getByTestId("ver-approve")).toBeEnabled({ enabled: p.yes });
      await expect(row.getByTestId("ver-self")).toHaveCount(p.yes ? 0 : 1);
      await look(page, "version", p);
    });

    test("a piece of knowledge", async ({ page }) => {
      const log = await installM37(page, { ...m37Gets(as(p)), knowledge: { ...KNOWLEDGE, chunks: [{ ...KNOWLEDGE.chunks[0], actor_id: "fx-author", ...verdict(p) }] } }, (c) => (c.method === "POST" && c.path.startsWith("knowledge/chunks/") ? { body: { chunk_id: "x", review_id: "y", decision: "APPROVED" } } : undefined));
      await page.goto("/workspace?tab=knowledge");
      const row = page.getByTestId("kb-chunk-row");
      await expect(row.getByTestId("kb-approve")).toBeEnabled({ enabled: p.yes });
      await expect(row.getByTestId("kb-reject")).toBeEnabled({ enabled: p.yes });
      await expect(row.getByTestId("kb-self")).toHaveCount(p.yes ? 0 : 1);
      await inReach(page, "kb-chunks-table", "kb-approve", "kb-reject");
      await look(page, "knowledge", p);
      expect(posts(log.calls, "knowledge").length).toBe(0);
    });

    test("an entry of a registry: under the brand policy and in place on a page", async ({ page }) => {
      const entry = {
        entry_id: "11111111-1111-4111-8111-111111111111", registry: "consent", subject_key: "newsletter-list", action: "RECORD", value: { basis: "opt-in form", purpose: "newsletter" }, note: null,
        author_id: "fx-author", author_role: "brand_editor", synthetic: false, entry_sha256: "a".repeat(64), created_at: T, review: null, current: true, status: "PENDING_REVIEW", published: false, used_by: null, ...verdict(p),
      };
      const list = { key: "list-one", entry_id: "e-1", status: "PENDING_REVIEW", author_id: "fx-author", created_at: T, decided_by: null, title: "Three lessons", about: "Short lessons.", account_id: "fx-yt", videos: [], practice: false, active_videos: 0, in_force: false, ...verdict(p) };
      const log = await installM37(page, {
        ...m37Gets(as(p, CTX_APPROVER)), brands: baseFixtures().brands, "brand-policy": { brand_id: "fx-brand-1", current: null, versions: [], disabled_platforms: [], synthetic: true },
        "registries/consent/entries": { items: [entry], next_cursor: null },
        playlists: { brand_id: "fx-brand-1", accounts: [{ account_id: "fx-yt", name: "Fixture channel" }], videos: [], playlists: [list], suggestions: [], smallest: 2, largest: 20 },
      }, (c) => (c.method === "GET" && /polic/.test(c.path) ? { body: { brand_id: "fx-brand-1", current: null, versions: [], disabled_platforms: [], synthetic: true } } : c.method === "POST" ? { status: 201, body: entry } : undefined));
      const says = (id: string) => (p.yes ? expect(page.getByTestId(id)).toHaveCount(0) : expect(page.getByTestId(id)).toContainText("another approver has to check it"));
      await page.goto("/policy");
      await expect(page.getByTestId("registry-approve")).toBeEnabled({ enabled: p.yes });
      await says("registry-review-block");
      await inReach(page, "registry-entries", "registry-approve", "registry-reject");
      await look(page, "registry", p);
      await page.goto("/content/playlists");
      await expect(page.getByTestId("playlist-approve")).toBeEnabled({ enabled: p.yes });
      await says("playlist-review-note");
      await look(page, "playlist", p);
      if (p.yes) {
        await page.getByTestId("playlist-approve").click();
        await expect.poll(() => posts(log.calls, "registries/playlist/entries/e-1/review").length).toBe(1);
      }
    });
  });
