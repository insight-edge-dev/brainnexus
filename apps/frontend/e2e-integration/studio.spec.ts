import { expect, test, type Browser, type Page } from "@playwright/test";

/**
 * Mission 44 (operator-approved beyond RC4): the Avatar & Voice Studio against a LIVE throwaway stack (BN_E2E_BASE_URL),
 * not fixtures, for two clients. It needs the demo clients (./dev.sh demo clients), the loopback development identity
 * provider and the lists taken over once (Lists -> "Take over the saved lists"). Nothing is generated, spent, published
 * or read from a provider: the reading switch is not touched.
 *
 * It writes rows (a collection, one brand preference that is set back, and with BN_E2E_STUDIO_RUN=1 one simulated
 * automation run), so point it at a throwaway database only. A missing identity or list is a skip, not a pass.
 */
const A = "demo-forex";
const B = "demo-bakery";
const WAIT = { timeout: 20_000 };
const API = "/api/sandbox/studio";
type Json = Record<string, unknown>;
interface Person {
  provider_id: string;
  kind: string;
  person_id: string;
  name: string;
  selectable: boolean;
}
interface Preferences {
  version: number;
  settings: { key: string; value: unknown; level: string; may_change: boolean }[];
}

async function signedIn(browser: Browser, baseURL: string | undefined, user: string, tenant: string, brand: string | null): Promise<Page> {
  const page = await (await browser.newContext({ baseURL })).newPage();
  await page.goto("/session");
  const status = await page.request.get("/api/auth/status");
  test.skip(!status.ok() || ((await status.json()) as Json).login_available !== true, "no identity provider is configured (./dev.sh idp up)");
  const start = await page.request.post("/api/auth/login", { data: { redirect_uri: new URL("/auth/callback", page.url()).href, tenant_id: tenant, brand_id: brand } });
  test.skip(!start.ok(), `the sign-in start was refused (HTTP ${start.status()})`);
  const url = String(((await start.json()) as Json).authorization_url);
  test.skip(!["127.0.0.1", "localhost"].includes(new URL(url).hostname), "the identity provider is not the loopback development provider");
  await page.goto(`${url}&login_hint=${user}`);
  const cb = page.getByTestId("auth-callback");
  await expect(cb).not.toHaveAttribute("data-state", /idle|working/, WAIT);
  test.skip((await cb.getAttribute("data-state")) !== "done", `${user} is not seeded (./dev.sh demo clients)`);
  return page;
}

/** Same-origin fetch from the page, so the browser sets Origin (the backend's CSRF check for cookie sessions). */
async function call<T = Json>(page: Page, method: string, path: string, body?: unknown): Promise<{ status: number; json: T }> {
  return page.evaluate(
    async ({ method, path, body }) => {
      const headers: Record<string, string> = { accept: "application/json" };
      if (body !== undefined) headers["content-type"] = "application/json";
      if (method === "POST") headers["idempotency-key"] = `e2e-${crypto.randomUUID()}`;
      const r = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), credentials: "include" });
      return { status: r.status, json: await r.json().catch(() => ({})) };
    },
    { method, path, body },
  ) as Promise<{ status: number; json: T }>;
}
const read = async <T,>(page: Page, path: string): Promise<T> => {
  const r = await call<T>(page, "GET", path);
  expect(r.status, `${path} ${JSON.stringify(r.json).slice(0, 200)}`).toBe(200);
  return r.json;
};

test.describe.configure({ mode: "default" });

test("a Super Admin finds a look among all of them and opens it to one client; the other client never sees it", async ({ browser, baseURL }) => {
  test.setTimeout(180_000);
  const admin = await signedIn(browser, baseURL, "dev-platform-admin", "platform-operator", null);
  const looks = await read<{ items: Person[]; total: number }>(admin, `${API}/people?kind=avatar&tenant_id=${A}&brand_id=${A}-brand&limit=100`);
  test.skip(looks.total === 0, "the lists were not taken over on this stack");

  await admin.goto(`/avatar-studio/presenters?tenant=${A}&brand=${A}-brand`);
  await expect(admin.getByTestId("avatar-total")).toContainText(looks.total.toLocaleString("en-US"), WAIT);
  // never one that the provider labels as a minor: such a look cannot be used at all (422 LABELLED_AS_MINOR)
  const minor = (x: Person) => /minor|child|teen|kid|boy|girl|baby|year/i.test(JSON.stringify(x));
  const target = looks.items.find((x) => !x.selectable && !minor(x)) ?? looks.items.find((x) => !minor(x))!;
  await admin.getByTestId("avatar-search").fill(target.name);
  await expect(admin.locator(`[data-testid=person][data-person="${target.person_id}"]`)).toBeVisible(WAIT);

  // not open to anybody yet: a client cannot even see that it exists in the list of who can be chosen
  const a = await signedIn(browser, baseURL, `${A}-editor`, A, `${A}-brand`);
  const b = await signedIn(browser, baseURL, `${B}-editor`, B, `${B}-brand`);
  const name = `E2E ${Date.now()}`;
  const made = await call<{ collection_id: string; version: number }>(admin, "POST", `${API}/collections`, { name, clients: [A], add: [{ provider_id: target.provider_id, kind: "avatar", person_id: target.person_id }] });
  expect(made.status, JSON.stringify(made.json)).toBe(201);
  const id = made.json.collection_id;
  try {
    const of = async (page: Page) => (await read<{ items: { collection_id: string }[] }>(page, `${API}/collections`)).items.map((x) => x.collection_id);
    expect(await of(a)).toContain(id);
    expect(await of(b)).not.toContain(id);

    await a.goto("/avatar-studio/collections");
    await expect(a.getByTestId("collections-list")).toContainText(name, WAIT);
    await b.goto("/avatar-studio/collections");
    await expect(b.getByTestId("studio-collections")).toBeVisible(WAIT);
    await expect(b.getByText(name)).toHaveCount(0);

    const open = async (page: Page) => (await read<{ items: Person[] }>(page, `${API}/people?kind=avatar&only=selectable&limit=100&q=${encodeURIComponent(target.name)}`)).items.map((x) => x.person_id);
    expect(await open(a)).toContain(target.person_id);
    expect(await open(b)).not.toContain(target.person_id);

    // the client's team cannot change a platform collection, nor reach the pages of the Super Admin
    expect((await call(a, "PATCH", `${API}/collections/${id}`, { expected_version: made.json.version, name: "mine now" })).status).toBeGreaterThanOrEqual(400);
    for (const path of ["catalogue", "library-voices"]) expect((await call(a, "GET", `${API}/${path}`)).status, path).toBe(403);
  } finally {
    const left = await call(admin, "PATCH", `${API}/collections/${id}`, { expected_version: made.json.version, retire: true });
    expect(left.status, JSON.stringify(left.json)).toBe(200);
  }
});

test("a client cannot read or change another client's studio", async ({ browser, baseURL }) => {
  const b = await signedIn(browser, baseURL, `${B}-owner`, B, null);
  for (const path of [`people?kind=avatar&tenant_id=${A}`, `preferences?tenant_id=${A}`, `rights?tenant_id=${A}`, `selections?tenant_id=${A}`, `collections?tenant_id=${A}`]) {
    const r = await call(b, "GET", `${API}/${path}`);
    expect([403, 404, 422], `${path} -> ${r.status}`).toContain(r.status);
  }
  const mine = await read<Preferences>(b, `${API}/preferences`);
  expect((await call(b, "PUT", `${API}/preferences?tenant_id=${A}`, { expected_version: mine.version, reason: "not mine", changes: { mode: "manual" } })).status).toBe(403);
});

test("a client administrator chooses the brand's presenter; the other client keeps its own", async ({ browser, baseURL }) => {
  test.setTimeout(120_000);
  const a = await signedIn(browser, baseURL, `${A}-owner`, A, null);
  const b = await signedIn(browser, baseURL, `${B}-owner`, B, null);
  const looks = (await read<{ items: Person[] }>(a, `${API}/people?kind=avatar&only=selectable&brand_id=${A}-brand&limit=100`)).items;
  const now = await read<Preferences>(a, `${API}/preferences?brand_id=${A}-brand`);
  const at = (p: Preferences) => p.settings.find((x) => x.key === "avatar");
  const next = looks.find((v) => v.person_id !== at(now)?.value);
  test.skip(!at(now)?.may_change, "the presenter is not open to this client: a Super Admin opens it under Preferences");
  test.skip(!next, "no second look is open to this client");
  const before = at(await read<Preferences>(b, `${API}/preferences?brand_id=${B}-brand`));

  await a.goto(`/avatar-studio/preferences?level=brand&brand=${A}-brand`);
  await a.getByTestId("pref-avatar-pick").click();
  const dialog = a.getByTestId("pick-dialog");
  await dialog.getByTestId("avatar-search").fill(next!.name);
  await dialog.locator(`[data-testid=person][data-person="${next!.person_id}"]`).getByTestId("person-pick").click();
  await a.getByTestId("preferences-save").click();
  await a.getByRole("dialog").getByRole("textbox").fill("E2E: another presenter for this brand");
  await a.getByRole("dialog").getByRole("button", { name: /save/i }).click();
  await expect(a.getByTestId("preferences-saved-done")).toBeVisible(WAIT);
  await expect(a.getByTestId("pref-avatar-origin")).toContainText("Brand");
  const saved = await read<Preferences>(a, `${API}/preferences?brand_id=${A}-brand`);
  expect([at(saved)?.value, at(saved)?.level]).toEqual([next!.person_id, "brand"]);
  expect(at(await read<Preferences>(b, `${API}/preferences?brand_id=${B}-brand`))).toEqual(before);

  // and back to what was there, so the test can run again
  const back = await call(a, "PUT", `${API}/preferences?brand_id=${A}-brand`, { expected_version: saved.version, reason: "E2E: set back", changes: { avatar: at(now)?.level === "brand" ? at(now)?.value : null } });
  expect(back.status, JSON.stringify(back.json)).toBe(200);
});

test("a simulated run shows who presents, every studio step and its files", async ({ browser, baseURL }) => {
  test.skip(process.env.BN_E2E_STUDIO_RUN !== "1", "set BN_E2E_STUDIO_RUN=1 to start one simulated automation run on this stack");
  test.setTimeout(420_000);
  const ed = await signedIn(browser, baseURL, `${A}-editor`, A, `${A}-brand`);
  const ok = await signedIn(browser, baseURL, `${A}-approver`, A, `${A}-brand`);
  const AU = "/api/sandbox/automations";
  const step = async (page: Page, method: string, path: string, body: unknown, want: number): Promise<Json> => {
    const r = await call(page, method, path, body);
    expect(r.status, `${path} ${JSON.stringify(r.json).slice(0, 300)}`).toBe(want);
    return r.json;
  };
  // a topic of its own for every run: the calendar takes one active entry per topic and channel (TOPIC_ALREADY_PLANNED)
  const topic = `How the spread changes the cost of a trade, lesson ${new Date().toISOString().slice(0, 16).replace(/[-T:]/g, "")}`;
  const made = await step(ed, "POST", AU, { brand_id: `${A}-brand`, name: `E2E studio ${Date.now()}`, template_id: "youtube_short_studio", settings: { topic_hint: topic } }, 201);
  const id = String(made.automation_id);
  expect((await step(ed, "POST", `${AU}/${id}/versions/1/validate`, {}, 200)).valid).toBe(true);
  const approved = await step(ok, "POST", `${AU}/${id}/versions/1/approve`, { note: "E2E: independent review" }, 200);
  await step(ed, "POST", `${AU}/${id}/status`, { status: "active", expected_version: approved.version }, 200);
  const run = await step(ed, "POST", `${AU}/${id}/runs`, {}, 202);

  await ed.goto(`/executions/automation/${String(run.run_id)}`);
  await expect(ed.getByTestId("execution")).toHaveAttribute("data-state", /approval|completed|succeeded|held|failed/, { timeout: 330_000 });
  const graph = await read<{ nodes: { id: string; state: string; reason: string | null }[] }>(ed, `/api/sandbox/executions/automation/${String(run.run_id)}/graph`);
  const planned = graph.nodes.find((n) => (n.reason ?? "").startsWith("TOPIC_ALREADY_PLANNED"));
  test.skip(!!planned, "an earlier run already planned this topic on the channel (the product refuses a second one): use a fresh database");
  const steps = graph.nodes.filter((n) => /^(select|generate|compose|quality|store|preview)_/.test(n.id));
  expect(steps).toHaveLength(10);
  // the design check may hold a piece (that is its work); anything else that did not finish is a defect
  // a step this piece does not need says so (Mission 44); it is never shown as done
  const unneeded = (n: { id: string; state: string; reason: string | null }) => n.state === "skipped" && /^generate_(b_roll|motion_graphics)_/.test(n.id) && !!n.reason;
  expect(steps.filter((n) => n.state !== "completed" && !unneeded(n) && !/^DESIGN_QUALITY_HELD/.test(n.reason ?? "")).map((n) => [n.id, n.state, n.reason])).toEqual([]);
  expect(steps.filter((n) => /^(select|store|preview)_/.test(n.id)).map((n) => n.state)).toEqual(["completed", "completed", "completed", "completed"]);
  await expect(ed.getByTestId("run-cast").first()).toBeVisible(WAIT);
  await expect(ed.getByTestId("ex-files")).toBeVisible(WAIT);
  console.log(`studio run /executions/automation/${String(run.run_id)}`);
});
