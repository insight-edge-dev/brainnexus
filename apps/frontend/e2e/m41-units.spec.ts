/**
 * Mission 41 lane A (operator-approved, beyond RC4): Node-only unit tests for the portal navigation, the UX route
 * guard and the Content Command Center query/URL rules (no browser page is opened). The backend authorizes every
 * request; these rules only decide what the console shows.
 */
import { expect, test } from "@playwright/test";
import type { PortalMe } from "../src/contracts/generated";
import {
  CONTENT_STATUSES,
  contentHref,
  contentMediaUrl,
  durationText,
  isContentId,
  listQuery,
  slides,
  statusBadgeClass,
  versionAssets,
  type ContentAsset,
} from "../src/lib/content-client";
import { joinMenu } from "../src/lib/joined";
import { NAV_GROUPS, findNav } from "../src/lib/nav";
import { findPortalNav, isInstallationPage, portalKind, portalNav, routeBlock } from "../src/lib/portal";

const CID = "pr-0b0f7d4e-58a8-4a59-9c5e-2f6b2c1f9a10";
const SHA = "a".repeat(64);

function me(over: Partial<PortalMe>): PortalMe {
  return {
    actor_id: "fx-actor", brand_id: null, client_role: null, human: true, notes: [], operator_tenant_id: "platform-operator", permissions: [],
    platform_role: null, portal: "client", property_id: null, roles: [], tenant_id: "fx-client-a", ...over,
  };
}

const hrefs = (groups: ReturnType<typeof portalNav>) => groups.flatMap((g) => g.items.map((e) => e.href).filter((h): h is string => !!h));
const ALL = hrefs(NAV_GROUPS);
const isPlatform = (h: string) => h === "/platform" || h.startsWith("/platform/");

test("portal kind comes from the backend summary; unknown keeps the full console", () => {
  expect(portalKind(null)).toBeNull();
  expect(portalKind(undefined)).toBeNull();
  expect(portalKind(me({ portal: "super_admin", platform_role: "platform_admin", tenant_id: "platform-operator" }))).toBe("super_admin");
  expect(portalKind(me({ client_role: "editor" }))).toBe("client");
  expect(portalKind(me({ client_role: "client_admin" }))).toBe("client");
  expect(portalKind(me({ client_role: "client_viewer" }))).toBe("client_viewer");
  expect(portalNav(null)).toBe(NAV_GROUPS);
});

test("navigation keeps the console entries: Command Center and Published Library are in the Workspace group", () => {
  const ws = NAV_GROUPS.find((g) => g.label === "Workspace")!;
  expect(ws.items.map((e) => e.href)).toContain("/content");
  expect(ws.items.map((e) => e.href)).toContain("/content/published");
  expect(findNav("/content/published")?.entry.href).toBe("/content/published");
  expect(findNav(`/content/${CID}`)?.entry.href).toBe("/content");
  expect(findNav("/content")?.entry.label).toBe("Content Command Center");
});

test("Super Admin navigation: platform administration first, no console page lost", () => {
  const nav = portalNav("super_admin");
  expect(nav[0].label).toBe("Platform");
  // Mission 47: the compliance notices and the media storage joined it (deliberate change).
  expect(hrefs([nav[0]])).toEqual(["/", "/universe", "/platform", "/platform/clients", "/platform/guardian", "/platform/budgets", "/platform/plans", "/platform/decisions", "/platform/notices", "/platform/media-store", "/settings/content", "/avatar-studio"]);
  expect(nav[nav.length - 1].label).toBe("Administration");
  const got = hrefs(nav);
  // only the two pages about the signed-in client itself are left out: they have nothing to show to the platform
  expect(ALL.filter((h) => !got.includes(h))).toEqual(["/plan", "/my-data"]);
  expect(new Set(got).size).toBe(got.length); // each page once
  // Mission 45: no entry without a page, and what is not used every day is folded
  expect(nav.flatMap((g) => g.items).filter((e) => e.planned || !e.href)).toEqual([]);
  expect(hrefs(joinMenu(nav).filter((g) => !g.folded)).length).toBeLessThanOrEqual(24); // what the menu shows: pages of one subject are one entry
});

test("client team navigation: content first, a fixed list of real pages, nothing about the platform or its AI services", () => {
  const nav = portalNav("client");
  expect(nav[0].label).toBe("Workspace");
  expect(hrefs([nav[0]]).slice(0, 2)).toEqual(["/", "/content"]);
  const got = hrefs(nav);
  for (const h of got) expect(ALL, h).toContain(h);
  // not in the menu: pages that the automations, the studio and the list of one's own tasks open
  expect(ALL.filter((x) => !isPlatform(x) && !isInstallationPage(x) && !got.includes(x)).sort()).toEqual(["/factory", "/handoffs", "/runs"]);
  expect(got.filter((h) => isPlatform(h) || isInstallationPage(h))).toEqual([]);
  expect(hrefs(joinMenu(nav).filter((g) => !g.folded)).length).toBeLessThanOrEqual(20);
  expect(new Set(got).size).toBe(got.length);
  // The links the connected console spec expects for a client-tenant operator stay present.
  const labels = nav.flatMap((g) => g.items.map((e) => e.label));
  for (const l of ["Overview", "Content Studio", "Content Calendar", "Channels", "Approvals", "Policy & Rights", "Performance", "Brand Memory", "Brand & account", "Reports"]) {
    expect(labels, l).toContain(l);
  }
  expect(got).toContain("/settings/content"); // Mission 44: a real page in place of the planned "Settings"
});

test("read-only client navigation: only pages whose endpoints accept a client principal", () => {
  const got = hrefs(portalNav("client_viewer"));
  expect(got).toEqual(["/", "/content", "/activity", "/content/requests", "/content/corrections", "/content/published", "/universe", "/workspace", "/settings/content", "/avatar-studio", "/automations", "/executions", "/cockpit", "/intelligence/company", "/plan", "/session"]);
  for (const h of ["/approvals", "/studio", "/platform", "/spend", "/health", "/memory", "/credits"]) expect(got).not.toContain(h);
});

test("route guard (UX only): platform pages outside Super Admin, team pages outside the read-only portal", () => {
  for (const p of ["/platform", "/platform/clients", "/platform/clients/fx-client-a", "/approvals", "/content", "/"]) expect(routeBlock(null, p), p).toBeNull();
  for (const p of ["/platform", "/platform/clients/fx-client-a", "/approvals", "/health", "/workspace/watch"]) expect(routeBlock("super_admin", p), p).toBeNull();
  for (const p of ["/plan", "/my-data"]) {
    expect(routeBlock("super_admin", p), p).toContain("Open the client"); // the server answers them for a client only
    for (const kind of ["client", null] as const) expect(routeBlock(kind, p), p).toBeNull();
  }
  expect(routeBlock("client", "/platform")).toContain("Super Admin portal");
  expect(routeBlock("client", "/platform/clients/fx-client-a")).toContain("Super Admin portal");
  for (const p of ["/platforms", "/content", `/content/${CID}`, "/approvals", "/studio", "/admin", "/"]) expect(routeBlock("client", p), p).toBeNull();
  for (const p of ["/workspace/watch", "/factory", "/handoffs"]) expect(routeBlock("client", p), p).toBeNull(); // the queue, the limits and the tasks of the own organization
  expect(routeBlock("client_viewer", "/platform/plans")).toContain("Super Admin portal");
  for (const kind of ["client", "client_viewer"] as const) for (const p of ["/providers", "/readiness", "/health", "/spend", "/benchmark"]) expect(routeBlock(kind, p), p).toContain("platform team");
  for (const p of ["/approvals", "/studio", "/memory", "/credits"]) expect(routeBlock("client_viewer", p), p).toContain("read-only");
  for (const p of ["/", "/content", `/content/${CID}`, "/content/published", "/workspace", "/automations/fx-auto-1", "/session", "/auth/callback", "/oauth/youtube/callback"]) {
    expect(routeBlock("client_viewer", p), p).toBeNull();
  }
});

test("breadcrumbs resolve within the portal and fall back to the console", () => {
  expect(findPortalNav("client", "/content/published")?.entry.href).toBe("/content/published");
  expect(findPortalNav("client", `/content/${CID}`)?.entry.href).toBe("/content");
  expect(findPortalNav("super_admin", "/platform/clients/fx-client-a")?.group).toBe("Platform");
  expect(findPortalNav("client_viewer", "/approvals")?.entry.href).toBe("/approvals"); // console fallback (the guard explains)
  expect(findPortalNav(null, "/content")?.group).toBe("Workspace");
});

test("list query: repeated status, unknown values dropped, dates and client ids validated before any request", () => {
  expect(listQuery({})).toBe("?limit=25&offset=0");
  const q = new URLSearchParams(listQuery({ status: ["awaiting_approval", "held", "bogus" as never], brand_id: " fx-brand-a ", q: "  tips  ", limit: 500, offset: -3 }).slice(1));
  expect(q.getAll("status")).toEqual(["awaiting_approval", "held"]);
  expect(q.get("brand_id")).toBe("fx-brand-a");
  expect(q.get("q")).toBe("tips");
  expect(q.get("limit")).toBe("100");
  expect(q.get("offset")).toBe("0");
  expect(new URLSearchParams(listQuery({ q: "x".repeat(300) }).slice(1)).get("q")).toHaveLength(200);
  expect(new URLSearchParams(listQuery({ tenant_id: "fx-client-a", created_from: "2026-12-01", created_to: "2026-12-31" }).slice(1)).get("tenant_id")).toBe("fx-client-a");
  expect(() => listQuery({ created_from: "01/12/2026" })).toThrow(/YYYY-MM-DD/);
  expect(() => listQuery({ tenant_id: "../etc" })).toThrow(/client identifier/);
  expect(CONTENT_STATUSES).toHaveLength(14);
});

test("content URLs: only well-formed ids and hashes reach the BFF; a platform administrator's link names the client", () => {
  expect(isContentId(CID)).toBe(true);
  expect(isContentId(`ar-${CID.slice(3)}`)).toBe(true);
  for (const bad of ["published", "pr-1", `xx-${CID.slice(3)}`, `${CID}/../x`]) expect(isContentId(bad), bad).toBe(false);
  expect(contentMediaUrl(CID, SHA, "preview", null)).toBe(`/api/sandbox/content/items/${CID}/media/${SHA}/preview`);
  expect(contentMediaUrl(CID, SHA, "download", "fx-client-a")).toBe(`/api/sandbox/content/items/${CID}/media/${SHA}/download?tenant_id=fx-client-a`);
  expect(contentMediaUrl(CID, "abc", "preview", null)).toBeNull();
  expect(contentMediaUrl("pr-x", SHA, "preview", null)).toBeNull();
  expect(contentMediaUrl(CID, SHA, "preview", "bad tenant")).toBeNull();
  expect(contentHref(CID, null)).toBe(`/content/${CID}`);
  expect(contentHref(CID, "fx-client-a", 2)).toBe(`/content/${CID}?tenant=fx-client-a&version=2`);
});

test("lifecycle tone: scheduled and approved are never shown as published; durations never invent values", () => {
  expect(statusBadgeClass("published")).toBe("badge-ok");
  expect(statusBadgeClass("scheduled")).not.toBe("badge-ok");
  expect(statusBadgeClass("scheduled")).toBe("badge-accent");
  expect(statusBadgeClass("failed")).toBe("badge-bad");
  expect(statusBadgeClass("held")).toBe("badge-hold");
  expect(statusBadgeClass("revision_required")).toBe("badge-warn");
  expect(statusBadgeClass("researching")).toBe("badge-info");
  expect(durationText(null)).toBe("not reported");
  expect(durationText(-5)).toBe("not reported");
  expect(durationText(Number.NaN)).toBe("not reported");
  expect(durationText(250)).toBe("250 ms");
  expect(durationText(9_500)).toBe("9.5 s");
  expect(durationText(59_990)).toBe("1 min 0 s");
  expect(durationText(119_600)).toBe("2 min 0 s");
  expect(durationText(95_000)).toBe("1 min 35 s");
});

test("assets of one version in viewing order; carousel slides by index", () => {
  const a = (over: Partial<ContentAsset>): ContentAsset =>
    ({ sha256: SHA, kind: "image", version: 1, slide_index: null, role: null, mime_type: "image/png", previewable: true, synthetic: true, stage_key: "render", width: null, height: null, duration_ms: null, ...over }) as ContentAsset;
  const list = [a({ sha256: "v", kind: "video" }), a({ sha256: "s2", slide_index: 2 }), a({ sha256: "x", version: 2 }), a({ sha256: "s1", slide_index: 1 }), a({ sha256: "au", kind: "audio" })];
  const v1 = versionAssets(list, 1);
  expect(v1.map((x) => x.sha256)).toEqual(["s1", "s2", "v", "au"]);
  expect(slides(v1).map((x) => x.sha256)).toEqual(["s1", "s2"]);
  expect(versionAssets(list, 2).map((x) => x.sha256)).toEqual(["x"]);
});
