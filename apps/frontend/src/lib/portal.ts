/**
 * Mission 41 lane A (operator-approved, beyond RC4: OP-02): two portals over one console.
 *
 * - Super Admin portal: platform roles in the platform operator tenant (platform_admin, operator, reviewer).
 * - Client portal: a client organization's own team; read-only client accounts (client_viewer) get the narrow
 *   client view only.
 *
 * The portal comes from GET /sandbox/v1/portal/me (the backend's deterministic summary of the principal). Navigation
 * and the route guard below are UX only: every page's data still comes from endpoints that authorize the principal
 * server-side (scope from the principal, forced RLS, object ownership), so hiding or showing a link never grants or
 * removes access. Unknown portal (offline, loading, an older backend) keeps the full console navigation.
 */
import type { PortalMe } from "../contracts/generated";
import { NAV_GROUPS, findNav, type NavEntry, type NavGroup } from "./nav";

export type PortalKind = "super_admin" | "client" | "client_viewer";

export function portalKind(p: PortalMe | null | undefined): PortalKind | null {
  if (!p) return null;
  if (p.portal === "super_admin") return "super_admin";
  return p.client_role === "client_viewer" ? "client_viewer" : "client";
}

export const PORTAL_LABEL: Record<PortalKind, string> = {
  super_admin: "Super Admin",
  client: "Client portal",
  client_viewer: "Client portal · read-only",
};

type Layout = { label: string; items: (string | NavEntry)[] }[];

/** Every href of the full console navigation, with its label and icon (one source of truth: nav.ts). */
function catalog(): Map<string, NavEntry> {
  const m = new Map<string, NavEntry>();
  for (const g of NAV_GROUPS) for (const e of g.items) if (e.href && !m.has(e.href)) m.set(e.href, e);
  return m;
}

const PLANNED_SETTINGS: NavEntry = { label: "Settings", icon: "settings", planned: true };

const SUPER_ADMIN: Layout = [
  { label: "Platform", items: ["/", "/platform", "/platform/clients", "/platform/plans", "/platform/readiness", "/platform/release", "/platform/decisions", "/platform/provider-selection", "/avatar-studio", "/workspace", "/settings/content"] },
  { label: "Content operations", items: ["/operations", "/content", "/content/requests", "/content/published", "/approvals", "/calendar", "/production", "/runs", "/platforms", "/media/library", "/media"] },
  // Mission 41 central merge: Lane C creative production lab (briefs, QC & output, Creative DNA; internal principals only)
  { label: "Creative production", items: ["/creative/briefs", "/creative/qc", "/creative/dna"] },
  { label: "Intelligence & automation", items: ["/intelligence", "/intelligence/brain", "/research", "/automations", "/executions", "/workflows", "/memory", "/articles"] },
  // Mission 41 central merge: Lane D category intelligence pages (platform taxonomy and shared-knowledge review first)
  { label: "Category intelligence", items: ["/platform/taxonomy", "/platform/taxonomy/authorizations", "/platform/knowledge", "/platform/strategies", "/workspace/niches", "/workspace/strategy", "/intelligence/knowledge", "/intelligence/why", "/learning"] },
  { label: "Commercial", items: ["/platform/commercial", "/platform/commercial/prices", "/platform/commercial/costs", "/platform/commercial/rates", "/platform/commercial/supplier-bills", "/platform/commercial/applications", "/platform/commercial/data"] },
  { label: "Insights & costs", items: ["/analytics", "/cockpit", "/spend", "/usage", "/credits", "/budget"] },
  {
    label: "System",
    items: ["/providers", "/readiness", "/benchmark", "/factory", "/security", "/health", "/recovery", "/continuity", "/lifecycle", "/policy", "/handoffs", "/evidence", "/think-tank", "/prompts", "/pipeline", "/onboarding", "/studio", "/demo"],
  },
  { label: "Administration", items: ["/session", "/admin", PLANNED_SETTINGS] },
];

const CLIENT: Layout = [
  { label: "Workspace", items: ["/", "/content", "/operations", "/content/requests", "/studio", "/media/library", "/media", "/content/published", "/calendar", "/approvals"] },
  { label: "Brand & intelligence", items: ["/workspace", "/settings/content", "/avatar-studio", "/platforms", "/intelligence", "/intelligence/brain", "/memory"] },
  // Mission 41 central merge: Lane D client pages (never the /platform taxonomy or shared-knowledge review pages)
  { label: "Category intelligence", items: ["/workspace/strategy", "/workspace/niches", "/intelligence/knowledge", "/intelligence/why", "/learning"] },
  { label: "Automation", items: ["/automations", "/executions", "/runs", "/workflows"] },
  { label: "Insights", items: ["/analytics", "/cockpit", "/budget"] },
];

const CLIENT_ADMIN: Layout = [{ label: "Administration", items: ["/plan", "/my-data", "/session", "/admin"] }];

/**
 * Read-only client accounts: only the pages whose endpoints accept a client principal (client_ok on the backend;
 * page-by-page proof in apps/backend/src/brain_nexus/tests/test_m41_portal_access.py).
 */
const VIEWER: Layout = [
  { label: "Workspace", items: ["/", "/content", "/content/requests", "/content/published"] },
  { label: "Brand", items: ["/workspace", "/settings/content", "/avatar-studio", "/automations", "/executions", "/cockpit"] },
  { label: "Account", items: ["/plan", "/session"] },
];

/** Pages about the signed-in client itself: the backend answers them for a client only. */
const CLIENT_ONLY: readonly string[] = ["/plan", "/my-data"];

function build(layout: Layout, cat: Map<string, NavEntry>): NavGroup[] {
  return layout
    .map((g) => ({
      label: g.label,
      items: g.items.map((i) => (typeof i === "string" ? cat.get(i) : i)).filter((e): e is NavEntry => !!e),
    }))
    .filter((g) => g.items.length > 0);
}

export const isPlatformRoute = (href: string) => href === "/platform" || href.startsWith("/platform/");

/** The navigation for a portal. A client team (not read-only) also keeps the console's other team tools. */
export function portalNav(kind: PortalKind | null): NavGroup[] {
  if (!kind) return NAV_GROUPS;
  const cat = catalog();
  if (kind === "super_admin") {
    const groups = build(SUPER_ADMIN, cat);
    const seen = new Set(groups.flatMap((g) => g.items.map((e) => e.href)));
    const rest = [...cat.values()].filter((e) => !seen.has(e.href) && !CLIENT_ONLY.includes(e.href ?? ""));
    return rest.length ? [...groups.slice(0, -1), { label: "More", items: rest }, groups[groups.length - 1]] : groups;
  }
  if (kind === "client_viewer") return build(VIEWER, cat);
  const groups = build(CLIENT, cat);
  const seen = new Set(groups.flatMap((g) => g.items.map((e) => e.href)));
  for (const g of CLIENT_ADMIN) for (const i of g.items) if (typeof i === "string") seen.add(i);
  const tools = [...cat.values()].filter((e) => e.href && !seen.has(e.href) && !isPlatformRoute(e.href));
  return [...groups, ...(tools.length ? [{ label: "Team tools", items: tools, folded: true }] : []), ...build(CLIENT_ADMIN, cat)];
}

/** The nav entry for a path within the portal's navigation (breadcrumbs); falls back to the full console. */
export function findPortalNav(kind: PortalKind | null, pathname: string): { group: string; entry: NavEntry } | null {
  const groups = portalNav(kind);
  let best: { group: string; entry: NavEntry } | null = null;
  for (const g of groups) {
    for (const e of g.items) {
      if (e.href && (e.href === "/" ? pathname === "/" : pathname === e.href || pathname.startsWith(`${e.href}/`))) {
        if (!best || (best.entry.href ?? "").length < e.href.length) best = { group: g.label, entry: e };
      }
    }
  }
  return best ?? findNav(pathname);
}

/**
 * Route guard (UX only). null = render the page. A console page outside the principal's portal explains where it
 * belongs instead of rendering controls the backend would refuse. Routes that are not console pages (sign-in and
 * OAuth callbacks, not-found) are never blocked here.
 */
export function routeBlock(kind: PortalKind | null, pathname: string): string | null {
  if (!kind || kind === "super_admin") return null;
  if (isPlatformRoute(pathname)) {
    return "Platform administration (clients, plans, integration readiness) is part of the Super Admin portal. The backend refuses it for this principal (403).";
  }
  if (kind !== "client_viewer" || !findNav(pathname)) return null;
  const allowed = portalNav("client_viewer").flatMap((g) => g.items.map((e) => e.href).filter((h): h is string => !!h));
  const inPortal = allowed.some((h) => (h === "/" ? pathname === "/" : pathname === h || pathname.startsWith(`${h}/`)));
  return inPortal
    ? null
    : "This console page is not part of the client portal for read-only accounts. Its data comes from endpoints that refuse client viewer principals (403); your client's team members can use it.";
}
