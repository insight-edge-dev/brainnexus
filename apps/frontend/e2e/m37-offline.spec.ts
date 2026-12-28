/**
 * Mission 37 offline checks (chromium project, Offline Demo Mode server): the new pages say they need Connected
 * Sandbox Mode and show no sample data; none of them calls the multi-client endpoints; nav grouping; and unit checks of
 * the pure editor/client helpers (mirrors of backend rules, which stay authoritative).
 */
import { expect, test } from "@playwright/test";
import { addNode, cleanConfig, configFields, connectError, fieldError, removeError, removeNode } from "../src/lib/automation-graph";
import { ERROR_TEXT, SECRETISH, VAULT_REF, explainError, microcredits, qs, seg, type Catalog, type Definition } from "../src/lib/multiclient-client";
import { NAV_GROUPS, findNav } from "../src/lib/nav";
import { ROLE_REQUIREMENTS, roleBlock } from "../src/lib/roles";
import { SandboxApiError, opaqueFor } from "../src/lib/sandbox-client";
import { validateWire } from "../src/contracts/validate";
import { CATALOG, DEFINITION } from "./fixtures/m37-backend";

const PAGES = ["/platform", "/platform/clients", "/platform/plans", "/platform/clients/fx-client-a", "/workspace", "/automations", "/automations/fx-auto-1", "/automations/fx-auto-1/editor"];

test.describe("M37 pages offline", () => {
  for (const path of PAGES) {
    test(`${path}: needs Connected Sandbox Mode, no multi-client request`, async ({ page }) => {
      const hits: string[] = [];
      await page.route("**/api/sandbox/**", (route) => {
        hits.push(new URL(route.request().url()).pathname);
        return route.abort();
      });
      await page.goto(path);
      await expect(page.getByTestId("offline-demo-indicator")).toBeVisible();
      await expect(page.getByTestId("connected-only")).toBeVisible();
      await page.waitForLoadState("networkidle");
      expect(hits.filter((h) => /\/api\/sandbox\/(platform\/(overview|clients|plans)|clients|accounts|knowledge|automations)/.test(h))).toEqual([]);
    });
  }

  test("nav: one Clients & Automation group; longest prefix is active", () => {
    const g = NAV_GROUPS.find((x) => x.label === "Clients & Automation");
    // Mission 39 lane G: the Super Admin integration-readiness page joined the group (deliberate change).
    // Mission 43: provider selection and the execution history joined it too (deliberate change).
    // Mission 44: the origin of the release joined it. Mission 47: the releases themselves (deliberate change).
    // Mission 47: the compliance notices, the media storage and the budgets joined it (deliberate change).
    expect(g?.items.map((i) => i.href)).toEqual(["/platform", "/platform/clients", "/platform/guardian", "/platform/budgets", "/platform/plans", "/platform/releases", "/platform/release", "/platform/readiness", "/platform/decisions", "/platform/notices", "/platform/media-store", "/platform/provider-selection", "/avatar-studio", "/workspace", "/workspace/watch", "/settings/content", "/spending", "/automations", "/executions"]);
    expect(findNav("/platform/readiness")?.entry.href).toBe("/platform/readiness");
    expect(findNav("/platform/clients/fx-client-a")?.entry.href).toBe("/platform/clients");
    expect(findNav("/platform")?.entry.href).toBe("/platform");
    expect(findNav("/platforms")?.entry.href).toBe("/platforms");
    expect(findNav("/automations/x/editor")?.entry.href).toBe("/automations");
  });
});

test.describe("M37 helpers", () => {
  const catalog = CATALOG as unknown as Catalog;
  const d = DEFINITION as unknown as Definition;

  test("connections follow `accepts`; triggers take no input; duplicates and cycles refused", () => {
    expect(connectError(catalog, d, "manual_trigger_0", "research_1")).toMatch(/already connected/);
    expect(connectError(catalog, d, "human_approval_5", "research_1")).toMatch(/cannot feed/);
    expect(connectError(catalog, d, "research_1", "manual_trigger_0")).toMatch(/trigger cannot have inputs/);
    expect(connectError(catalog, d, "research_1", "research_1")).toMatch(/itself/);
    const r = addNode(catalog, d, "script_generation");
    if ("error" in r) throw new Error(r.error);
    expect(r.id).toBe("script_generation_1");
    expect(connectError(catalog, r.d, "research_1", r.id)).toBeNull();
    expect("error" in addNode(catalog, d, "schedule_trigger")).toBe(true);
    expect("error" in addNode(catalog, d, "run_python")).toBe(true);
  });

  test("mandatory controls cannot be removed unless another copy remains", () => {
    expect(removeError(catalog, d, "quality_assurance_4")).toMatch(/mandatory control/);
    expect(removeError(catalog, d, "human_approval_5")).toMatch(/mandatory control/);
    expect(removeError(catalog, d, "research_1")).toBeNull();
    const r = addNode(catalog, d, "human_approval");
    if ("error" in r) throw new Error(r.error);
    expect(removeError(catalog, r.d, "human_approval_5")).toBeNull();
    expect(removeNode(d, "research_1").edges.some((e) => e.from === "research_1" || e.to === "research_1")).toBe(false);
  });

  test("config fields come only from the schema; values are range-checked; unknown keys stripped", () => {
    const script = catalog.nodes.find((n) => n.type === "script_generation")!;
    const f = configFields(script.config_schema);
    expect(f.map((x) => [x.key, x.kind])).toEqual([["provider", "enum"], ["max_microcredits", "integer"], ["tone", "enum"]]);
    const max = f.find((x) => x.key === "max_microcredits")!;
    expect(fieldError(max, 6_000_000)).toMatch(/at most 5000000/);
    expect(fieldError(max, 1.5)).toMatch(/whole number/);
    expect(fieldError(max, 100)).toBeNull();
    expect(cleanConfig(f, { tone: "friendly", run_code: "x", provider: "" })).toEqual({ tone: "friendly" });
    const note = configFields(catalog.nodes.find((n) => n.type === "schedule_trigger")!.config_schema);
    expect(note).toEqual([expect.objectContaining({ key: "note", kind: "string", nullable: true, maxLength: 200 })]);
  });

  test("client helpers: ids, query strings, credentials, microcredits, error hints, roles, wire opacity", () => {
    expect(() => seg("../x")).toThrow();
    expect(seg("fx-auto-1")).toBe("fx-auto-1");
    expect(qs({ a: "x", b: null, c: "", d: 0 })).toBe("?a=x&d=0");
    expect(VAULT_REF.test("vault://clients/a/b")).toBe(true);
    expect(VAULT_REF.test("sk-abc")).toBe(false);
    expect(SECRETISH.test("sk-" + "abcdefghijklmnopqrstu")).toBe(true);
    expect(microcredits(null)).toBe("not reported");
    expect(microcredits(undefined)).toBe("not reported");
    expect(microcredits(0)).toBe("0 credits");
    expect(microcredits(1234567)).toBe("1.234567 credits");
    for (const code of ["CLIENT_SUSPENDED", "LIMIT_EXCEEDED", "VERSION_CONFLICT", "SELF_APPROVAL", "NOT_VALIDATED", "BRAND_SCOPED_PRINCIPAL_REQUIRED", "ACCOUNT_BUDGET_EXCEEDED", "CLIENT_SPEND_LIMIT_EXCEEDED", "CONCURRENCY_LIMIT", "PLATFORM_DISABLED", "WEBSITE_SCOPE_PENDING", "SECRET_REFUSED", "MANDATORY_CONTROL_MISSING"]) {
      expect(ERROR_TEXT[code], code).toBeTruthy();
    }
    expect(explainError(new SandboxApiError("m", 409, "VERSION_CONFLICT", "c1", false))).toEqual({ code: "VERSION_CONFLICT", message: "m", hint: ERROR_TEXT.VERSION_CONFLICT, correlationId: "c1" });
    expect(roleBlock(["client_viewer"], ROLE_REQUIREMENTS.automationAuthor)).toContain("You have: Read-only");
    expect(roleBlock(["brand_editor"], ROLE_REQUIREMENTS.automationAuthor)).toBeNull();
    expect(roleBlock(null, ROLE_REQUIREMENTS.platformAdmin)).toBeNull();
    // The catalogue's JSON Schema keys are not wire keys; everything else in the response still is.
    expect(validateWire(CATALOG).ok).toBe(false);
    expect(validateWire(CATALOG, "$", opaqueFor("automations/catalog")).ok).toBe(true);
    expect(validateWire({ items: [{ runAt: 1 }] }, "$", opaqueFor("automations/runs")).ok).toBe(false);
  });
});
