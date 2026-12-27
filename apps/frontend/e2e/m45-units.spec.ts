import { expect, test } from "@playwright/test";
import { clientAddress } from "../src/lib/client-address";
import { areaAt, areasFor, barOf, viewOf } from "../src/lib/areas";
import { actionText, bucketLabel, countLine, shareChange, testNote } from "../src/lib/command";
import { NAV_GROUPS, menuFor } from "../src/lib/nav";
import { tabsFor } from "../src/lib/joined";
import { portalNav } from "../src/lib/portal";
import { chosenFrom, periodFrom } from "../src/lib/view-choice";
import { validateWire } from "../src/contracts/validate";
import { durationText } from "../src/lib/executions-client";
import { plainValue } from "../src/components/ui/PlainRecord";
import { rightsWord, storedName } from "../src/lib/media-library-client";
import { reasonText, withoutCodes } from "../src/lib/plain-text";
import { opaqueFor } from "../src/lib/sandbox-client";
import { placeFrom, placeOf } from "../src/lib/work-client";
import { inSeason, readSeasons, seasonPaths, seasonWord, type Season } from "../src/lib/seasons";

/** Mission 45 units: no browser. */
const ON = { BN_TRUST_PROXY_CLIENT_ADDRESS: "1" };

test.describe("the visitor's address for the rate limit", () => {
  test("is told only where the deployment says that a proxy is in front", () => {
    for (const env of [{}, { BN_TRUST_PROXY_CLIENT_ADDRESS: "" }, { BN_TRUST_PROXY_CLIENT_ADDRESS: "true" }]) {
      expect(clientAddress("198.51.100.7", env)).toBeNull();
    }
    expect(clientAddress("198.51.100.7", ON)).toBe("198.51.100.7");
    expect(clientAddress("2001:db8::7", ON)).toBe("2001:db8::7");
    expect(clientAddress(null, ON)).toBeNull();
  });

  test("is the last entry, the one the proxy wrote, never one from outside", () => {
    expect(clientAddress("10.0.0.1, 203.0.113.9 , 198.51.100.7", ON)).toBe("198.51.100.7");
    for (const bad of ["198.51.100.7, unknown", "198.51.100.7,", "198.51.100.7:4711", "fe80::1%eth0", "999.1.1.1", "a\r\nX: 1", ""]) {
      expect(clientAddress(bad, ON), bad).toBeNull();
    }
  });
});

test.describe("the short menu", () => {
  const VIEWS = [["owner", "super_admin"], ["team", "super_admin"], ["client", "client"], ["client", "client_viewer"]] as const;

  test("follows the signed-in person: owner by results, team by work, client with areas of its own", () => {
    expect(viewOf({ portal: "super_admin", platform_role: "platform_admin" })).toBe("owner");
    expect(viewOf({ portal: "super_admin", platform_role: "platform_operator" })).toBe("team");
    expect(viewOf({ portal: "client", platform_role: null })).toBe("client");
    expect(viewOf(null)).toBeNull();
    const ids = (v: "owner" | "team" | "client", k: "super_admin" | "client" | "client_viewer") => areasFor(v, portalNav(k)).map((a) => a.id);
    expect(ids("owner", "super_admin")).toEqual(["overview", "brands", "live", "decisions", "activity", "incidents", "intelligence", "settings"]);
    expect(ids("team", "super_admin")).toEqual(["overview", "live", "decisions", "incidents", "brands", "activity", "intelligence", "settings"]);
    expect(ids("client", "client")).toEqual(["overview", "content", "performance", "universe", "updates", "settings"]);
    expect(barOf(areasFor("owner", portalNav("super_admin"))).map((a) => a.label)).toEqual(["Overview", "Brands", "Live Ops", "Decisions"]);
  });

  test("loses no page: each one is in exactly one area, and the area is found from its address", () => {
    for (const [view, kind] of VIEWS) {
      const nav = portalNav(kind), areas = areasFor(view, nav);
      const placed = areas.flatMap((a) => a.items.map((i) => i.href));
      expect(new Set(placed).size).toBe(placed.length);
      for (const h of nav.flatMap((g) => g.items.map((i) => i.href!))) {
        expect(placed.includes(h) || placed.includes(tabsFor(nav, h)?.pages[0].href), `${view} ${h}`).toBe(true);
        expect(areaAt(areas, nav, h), `${view} ${h}`).not.toBeNull();
      }
    }
    const nav = portalNav("super_admin"), areas = areasFor("owner", nav);
    expect(areaAt(areas, nav, "/platform/clients/fx-client-a")?.area.id).toBe("brands");
    expect(areaAt(areas, nav, "/platform/plans")?.area.id).toBe("settings");
    expect(areaAt(areas, nav, "/")?.area.id).toBe("overview");
  });
});

test("the kept choice of period and brand: anything else in the store means the usual one", () => {
  expect([periodFrom("1"), periodFrom("30"), periodFrom("2"), periodFrom(null)]).toEqual([1, 30, 7, 7]);
  expect(chosenFrom(JSON.stringify({ tenant: "a", client: "A", brand: "b", brandName: "B" }))).toEqual({ tenant: "a", client: "A", brand: "b", brandName: "B" });
  for (const bad of [null, "", "{", "[]", "3", JSON.stringify({ tenant: 7 })]) expect(chosenFrom(bad)).toEqual({ tenant: null, client: null, brand: null, brandName: null });
});

test("the words of the overview and of the history", () => {
  expect(shareChange(87.5, 75)).toEqual({ direction: "up", text: "+12.5 points on the period before" });
  expect(shareChange(null, 75)).toBeNull();
  expect(countLine([[2, "running"], [0, "stopped"], [1, "made"]])).toBe("2 running · 1 made");
  expect([testNote(0), testNote(1), testNote(3)]).toEqual([undefined, "1 is a test piece", "3 are test pieces"]);
  expect(bucketLabel("2026-12-21T05:00:00.000Z", "hour")).toBe("21 Dec, 05:00");
  expect(actionText("approval.decided")).toBe("Decided on a piece");
  expect(actionText("platform.config_set")).toBe("Config set");
});

test("the demonstration page is in no menu of a server", () => {
  for (const groups of [NAV_GROUPS, portalNav("super_admin"), portalNav("client")]) {
    const all = groups.flatMap((g) => g.items.map((i) => i.href));
    const onServer = menuFor(groups, false).flatMap((g) => g.items.map((i) => i.href));
    expect(onServer).not.toContain("/demo");
    expect(onServer).toEqual(all.filter((h) => h !== "/demo"));
    expect(menuFor(groups, true)).toBe(groups);
  }
});

test.describe("the season of a subject", () => {
  const s = (over: Partial<Season>): Season => ({ subject: "x", state: "seasonal", from_day: "11-10", to_day: "01-06", in_season: true, text: "", source: null, basis: "person", confirmed_at: null, waiting: false, ...over });

  test("a season may run over the new year; what nobody confirmed is not known and never a yes or no", () => {
    for (const [day, yes] of [["2026-11-09", false], ["2026-11-10", true], ["2026-12-31", true], ["2027-01-06", true], ["2027-01-07", false]] as const) expect(inSeason(s({}), day), day).toBe(yes);
    expect(inSeason(s({ from_day: "05-01", to_day: "08-31" }), "2027-02-10")).toBe(false);
    expect(inSeason(s({ state: "all_year", from_day: null, to_day: null }), "2027-02-10")).toBe(true);
    for (const x of [undefined, s({ state: "not_known", from_day: null, to_day: null }), s({ from_day: null })]) expect(inSeason(x, "2027-02-10")).toBeNull();
    expect(seasonWord(s({}))).toBe("Season 10 Nov to 6 Jan");
    expect(seasonWord(s({ state: "not_known" }))).toBe("Season not known");
    expect(seasonWord(s({ state: "all_year" }))).toBe("All year");
  });

  test("each subject is asked once, at most fifty at a time; a server without the answer leaves the page as it is", async () => {
    const many = Array.from({ length: 60 }, (_, i) => `Subject ${i}`);
    const paths = seasonPaths("b1", [...many, "Subject 1", " "], "t1");
    expect(paths.map((p) => new URLSearchParams(p.split("?")[1]).getAll("subject").length)).toEqual([50, 10]);
    expect(paths[0]).toContain("brand_id=b1&tenant_id=t1");
    expect(await readSeasons("b1", ["x"], null, async () => new Response(JSON.stringify({ detail: "Not Found" }), { status: 404 }))).toEqual(new Map());
    await expect(readSeasons("b1", ["x"], null, async () => new Response(JSON.stringify({ error_code: "FORBIDDEN", message: "no" }), { status: 403 }))).rejects.toThrow("no");
  });
});

test.describe("what the pictures of the filled pages showed", () => {
  test("an address from another page: the client is taken from it; a brand alone says nothing to the platform team", () => {
    const at = (q: string) => placeFrom(new URLSearchParams(q));
    expect(at("tenant=t1&brand=b1")).toEqual({ client: "t1", brand: "b1" });
    expect(at("client=t2&tenant=t1&brand=b1").client).toBe("t2");
    expect(placeOf(at("brand=b1&piece=p"), true)).toEqual({});
    expect(placeOf(at("tenant=t1&brand=b1"), true)).toEqual({ client: "t1", brand: "b1" });
    expect(placeOf(at("brand=b1"), false)).toEqual({ brand: "b1" });
  });

  test("a time never reads sixty seconds", () => {
    expect(durationText(359_700)).toBe("6 min 0 s");
    expect(durationText(59_960)).toBe("1 min 0 s");
    expect(durationText(31_600)).toBe("31.6 s");
    expect(durationText(3_599_800)).toBe("1 h 0 min");
  });

  test("the numbers of the parts are left out of a sentence and nothing else is", () => {
    expect(withoutCodes("fact_check (A16 C038) · PASSED")).toBe("fact_check · PASSED");
    expect(withoutCodes("NOT_RUN Mobile and page experience (C074): needs a rendered page")).toBe("Not checked: Mobile and page experience: needs a rendered page");
    expect(withoutCodes("Step 8, Blocked: prepared through W14")).toBe("Step 8, Blocked: prepared through the workflow");
    expect(withoutCodes("Workflow W09 was planned; it owns workflow W09 step 1")).toBe("The workflow was planned; it owns the workflow step 1");
    expect(withoutCodes("Growth · A10 Growth Strategist")).toBe("Growth · Growth Strategist");
    for (const t of ["A4 paper (A5 too)", "Plan (2026)", "WA10 and AW123", "Nothing was sent."]) expect(withoutCodes(t)).toBe(t);
  });

  test("the evidence of a stage may be keyed by a rule in capitals; the time of the stage is still checked", () => {
    const one = (over: object) => ({ execution_id: "x", result: { stages: [{ key: "compliance", started_at: "2026-12-27T00:47:00.000Z", evidence: { run_ledger_statuses: { NO_MATERIAL_CLAIM: 2 } }, ...over }] } });
    const reads = (v: unknown) => validateWire(v, "$", opaqueFor("brain/executions/x")).ok;
    expect([reads(one({})), reads(one({ started_at: "2026-12-25T01:24:33+05:30" })), reads(one({ startedAt: null }))]).toEqual([true, false, false]);
  });

  test("a made piece in the list of runs keeps the list readable; its own keys and times are still checked", () => {
    const run = { created_at: "2026-12-27T00:47:00.000Z", result: { ai: { tasks: { "W06/A15": 1 } }, invariants: { "No-publish": true }, state: { run: { startedAt: "x" } }, waiting_for: { "approval-id": "a" } } };
    expect(validateWire({ items: [run] }, "$", opaqueFor("brain/executions?limit=50")).ok).toBe(true);
    expect(validateWire({ items: [{ ...run, createdBy: "x" }] }, "$", opaqueFor("brain/executions?limit=50")).ok).toBe(false);
    expect(validateWire({ items: [{ ...run, result: { runStatus: "x" } }] }, "$", opaqueFor("brain/executions?limit=50")).ok).toBe(false);
    expect(validateWire({ items: [{ ...run, created_at: "yesterday" }] }, "$", opaqueFor("brain/executions?limit=50")).ok).toBe(false);
  });
});

test("a value of a stored record is said in words; a list or a record is left to its parts", () => {
  expect(["NOT_YET_KNOWN", true, false, 0, "", null, "2026-12-21T10:00:00.000Z", "plain words"].map(plainValue)).toEqual(["Not yet known", "yes", "no", "0", "nothing recorded", "nothing recorded", "21 Dec 2026, 10:00 UTC", "plain words"]);
  expect(plainValue(["a"])).toBeNull();
  expect(plainValue({ a: 1 })).toBeNull();
});

test("stored files and written reasons are named in words, without fingerprints and rule names", () => {
  const sha = "c5ac199ec1d5de2321a52d6dfafa041f18cc842f4f881ec56e4d75f8d5402f7d";
  expect(reasonText(`rights manifest: 19 record(s), not cleared ['${sha}', '${sha}']`)).toBe("rights manifest: 19 record(s), not cleared");
  expect(reasonText("MANDATORY_OVERRIDE: AUTHORIZATION, RIGHTS (held regardless of the score 49.0)")).toBe("Held whatever the score: authorization, rights (held regardless of the score 49.0)");
  expect(["bf-0b20cb88a679c108 s04-kinetic_text shot b at 2030 ms (composed scene)", "faceless_short u01_9x16 1080x1920 (SYNTHETIC sandbox render)", "capability run A21/C029/W09 (COMPLETED)", "captions (WebVTT)", ""].map(storedName))
    .toEqual(["Scene 4, picture at 2.0 s", "Faceless short 1 (9:16) 1080x1920", "Record of a working step", "Captions (WebVTT)", "File without a name"]);
  expect(["SYNTHETIC", "UNKNOWN", undefined, "CLEARED"].map(rightsWord)).toEqual(["test data", "rights not decided", "rights not decided", "rights cleared"]);
});
