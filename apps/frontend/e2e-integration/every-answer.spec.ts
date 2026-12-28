import { expect, test, type APIRequestContext, type Browser, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";
import { validateWire } from "../src/contracts/validate";
import { opaqueFor } from "../src/lib/sandbox-client";

/**
 * Mission 47: every readable address of the interface is asked on a RUNNING installation, with the records that are really in it, and
 * each answer has to pass the rule by which the pages refuse one ("The answer cannot be shown"). Test samples cannot show such a fault.
 * Read-only: GET requests only. The people are those of the development sign-in service; nothing leaves 127.0.0.1.
 * BN_E2E_CLIENT names the client whose records are read (default demo-forex).
 */
const CLIENT = process.env.BN_E2E_CLIENT ?? "demo-forex";
type Parameter = { name: string; in: string; required?: boolean };
type Spec = { paths: Record<string, Record<string, { parameters?: Parameter[]; responses?: Record<string, { content?: Record<string, unknown> }> }>> };
const spec = JSON.parse(readFileSync(path.resolve(__dirname, "../../../packages/contracts/openapi.json"), "utf8")) as Spec;
const PREFIX = "/sandbox/v1/";

async function signIn(browser: Browser, baseURL: string | undefined, client: string, person: string): Promise<Page> {
  const page = await (await browser.newContext({ baseURL })).newPage();
  await page.goto(`/sign-in?client=${client}`);
  const pick = page.locator(`a[data-user="${person}"]`);
  await expect.poll(async () => (await pick.count()) > 0 || (await page.request.get("/api/auth/session")).ok(), { timeout: 30_000 }).toBe(true);
  if (await pick.count()) await pick.first().click();
  await expect.poll(async () => (await page.request.get("/api/auth/session")).ok(), { timeout: 30_000 }).toBe(true);
  return page;
}

/** Every identifier in an answer, by the name of its field. */
function collect(v: unknown, into: Map<string, Set<string>>): void {
  if (Array.isArray(v)) return void v.slice(0, 40).forEach((x) => collect(x, into));
  if (v === null || typeof v !== "object") return;
  for (const [k, x] of Object.entries(v)) {
    if (typeof x === "string" && x.length > 0 && x.length < 200 && !/[\s?#]/.test(x)) into.set(k, (into.get(k) ?? new Set()).add(x));
    else if (typeof x === "object") collect(x, into);
  }
}

async function everyAnswer(api: APIRequestContext, fixed: Record<string, string>, named: Record<string, string>) {
  const known = new Map<string, Set<string>>();
  const near = new Map<string, Map<string, Set<string>>>(); // the identifiers in the list above an address belong to it first
  const asked = new Set<string>();
  const bad: string[] = [];
  const count = { answered: 0, refused: 0, not_asked: [] as string[] };
  const gets = Object.entries(spec.paths).filter(([p, m]) => p.startsWith(PREFIX) && m.get?.responses?.["200"]?.content?.["application/json"]).sort(([a], [b]) => a.split("{").length - b.split("{").length || a.localeCompare(b));
  for (const [route, methods] of gets) {
    const parameters = methods.get.parameters ?? [];
    let targets = [route.slice(PREFIX.length)];
    for (const key of [...route.matchAll(/\{([^}]+)\}/g)].map((m) => m[1])) {
      const above = near.get(route.slice(PREFIX.length).split(`/{${key}}`)[0]);
      const values = fixed[key] ? [fixed[key]] : [...(above?.get(key) ?? above?.get("id") ?? known.get(key) ?? [])].slice(-3);
      targets = targets.flatMap((t) => values.map((v) => t.replace(`{${key}}`, encodeURIComponent(v))));
    }
    const missing = parameters.filter((x) => x.in === "query" && x.required && !(x.name in named));
    if (missing.length || !targets.length) {
      count.not_asked.push(route);
      continue;
    }
    const query = new URLSearchParams(parameters.filter((x) => x.in === "query" && x.name in named).map((x) => [x.name, named[x.name]]));
    for (const t of targets) {
      const address = query.size ? `${t}?${query}` : t;
      if (asked.has(address)) continue;
      asked.add(address);
      const r = await api.get(`/api/sandbox/${address}`, { timeout: 60_000 }).catch((e: Error) => e);
      if (r instanceof Error) {
        bad.push(`${address}: no answer (${r.message.slice(0, 80)})`);
        continue;
      }
      if (r.status() >= 500) bad.push(`${address}: HTTP ${r.status()} ${(await r.text()).slice(0, 160)}`);
      if (!r.ok()) {
        count.refused += 1;
        continue;
      }
      if (!(r.headers()["content-type"] ?? "").includes("application/json")) continue;
      const answer: unknown = await r.json();
      count.answered += 1;
      const seen = new Map<string, Set<string>>();
      collect(answer, seen);
      near.set(t, seen);
      collect(answer, known);
      const v = validateWire(answer, "$", opaqueFor(address));
      if (!v.ok) bad.push(`${address}: ${[...new Set(v.errors.map((e) => e.replace(/\[\d+\]/g, "[]")))].slice(0, 6).join(" | ")}`);
    }
  }
  return { bad, ...count };
}

for (const [who, client, person, named] of [
  ["the owner of a client", CLIENT, `${CLIENT}-owner`, { brand_id: `${CLIENT}-brand` }],
  ["the Super Admin", "platform-operator", "dev-platform-admin", {}],
  ["the Super Admin, for a client", "platform-operator", "dev-platform-admin", { tenant_id: CLIENT, brand_id: `${CLIENT}-brand` }],
] as [string, string, string, Record<string, string>][]) {
  test(`every answer can be shown: ${who}`, async ({ browser, baseURL }) => {
    test.setTimeout(900_000);
    const page = await signIn(browser, baseURL, client, person);
    const out = await everyAnswer(page.request, { tenant_id: CLIENT, brand_id: `${CLIENT}-brand` }, named);
    console.log(`${who}: ${out.answered} answers read, ${out.refused} refused, ${out.not_asked.length} not asked (they need something this list does not have)`);
    expect(out.answered).toBeGreaterThan(80);
    expect(out.bad).toEqual([]);
  });
}
