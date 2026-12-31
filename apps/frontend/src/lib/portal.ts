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

export function portalKind(p: Pick<PortalMe, "portal" | "client_role"> | null | undefined): PortalKind | null {
  if (!p) return null;
  if (p.portal === "super_admin") return "super_admin";
  return p.client_role === "client_viewer" ? "client_viewer" : "client";
}

export const PORTAL_LABEL: Record<PortalKind, string> = {
  super_admin: "Super Admin",
  client: "Client portal",
  client_viewer: "Client portal · read-only",
};

type Layout = { label: string; items: (string | NavEntry)[]; folded?: boolean }[];

/** Every href of the full console navigation, with its label and icon (one source of truth: nav.ts). */
function catalog(): Map<string, NavEntry> {
  const m = new Map<string, NavEntry>();
  for (const g of NAV_GROUPS) for (const e of g.items) if (e.href && !m.has(e.href)) m.set(e.href, e);
  return m;
}

// Mission 45: what is used every day stands open and first; the rest is folded under its name. Pages that show one
// brand of the signed-in account's own organization ("Tools of a brand's team") have nothing to show to an administrator
// of the platform, so they come last.
const SUPER_ADMIN: Layout = [
  { label: "Platform", items: ["/", "/universe", "/platform", "/platform/clients", "/platform/guardian", "/platform/budgets", "/platform/plans", "/platform/decisions", "/platform/notices", "/platform/media-store", "/settings/content", "/avatar-studio"] },
  { label: "Content", items: ["/operations", "/activity", "/content", "/content/requests", "/content/posts", "/approvals", "/content/corrections", "/quality", "/calendar", "/media/library", "/content/published", "/content/playlists"] },
  { label: "Automation", items: ["/automations", "/executions", "/intelligence/brain"] },
  { label: "Results", items: ["/analytics", "/search-figures", "/cockpit"] },
  { label: "Commercial", items: ["/platform/commercial", "/platform/commercial/prices", "/platform/commercial/costs", "/platform/commercial/rates", "/platform/commercial/supplier-bills", "/platform/commercial/applications", "/platform/commercial/data"] },
  { label: "Installation", folded: true, items: ["/spending", "/health", "/platform/readiness", "/platform/provider-selection", "/providers", "/readiness", "/platform/releases", "/platform/release", "/platform/ai-governance", "/security", "/recovery", "/continuity", "/lifecycle", "/factory", "/prompts", "/benchmark", "/spend"] },
  { label: "Subjects & knowledge", folded: true, items: ["/platform/feed", "/platform/library", "/platform/sources", "/platform/guides", "/platform/taxonomy", "/platform/taxonomy/authorizations", "/platform/knowledge", "/platform/strategies", "/workspace/niches", "/workspace/strategy", "/intelligence/center", "/intelligence/company", "/intelligence/competitors", "/intelligence/playground", "/intelligence/knowledge", "/intelligence/claims", "/intelligence/withdrawn", "/intelligence/why", "/intelligence/agents", "/intelligence/work", "/intelligence/feedback", "/learning"] },
  { label: "Tools of a brand's team", folded: true, items: ["/workspace", "/workspace/watch", "/signals", "/client-studio", "/studio", "/production", "/runs", "/platforms", "/media", "/creative/briefs", "/creative/qc", "/creative/references", "/creative/ratings", "/creative/dna", "/intelligence", "/intelligence/feed", "/intelligence/library", "/intelligence/sources", "/intelligence/guides", "/research", "/memory", "/articles", "/pipeline", "/onboarding", "/policy", "/platform/finance", "/evidence", "/handoffs", "/think-tank", "/usage", "/credits", "/budget", "/demo"] },
  { label: "Administration", items: ["/session", "/admin"] },
];

/** The same page under the word a client uses for it. */
const OWN: Record<string, NavEntry> = {
  work: { href: "/operations", label: "Live work", icon: "activity" },
  brand: { href: "/workspace", label: "Brand & account", icon: "brand" },
  channels: { href: "/platforms", label: "Channels", icon: "globe" },
  presenter: { href: "/avatar-studio", label: "Presenter & voice", icon: "users" },
  performance: { href: "/analytics", label: "Performance", icon: "analytics" },
  reports: { href: "/cockpit", label: "Reports", icon: "file" },
};

const CLIENT: Layout = [
  { label: "Workspace", items: ["/", "/content", OWN.work, "/activity", "/content/requests", "/calendar", "/approvals", "/media/library", "/content/published"] },
  { label: "Brand", items: ["/universe", OWN.brand, "/settings/content", OWN.presenter, OWN.channels] },
  { label: "Automation", items: ["/automations", "/executions"] },
  { label: "Results", items: [OWN.performance, OWN.reports] },
  // Mission 41 central merge: Lane D client pages (never the /platform taxonomy or shared-knowledge review pages)
  { label: "Subjects & knowledge", folded: true, items: ["/workspace/strategy", "/workspace/niches", "/intelligence", "/intelligence/center", "/intelligence/company", "/intelligence/feed", "/intelligence/library", "/intelligence/sources", "/intelligence/guides", "/intelligence/competitors", "/intelligence/playground", "/intelligence/brain", "/intelligence/knowledge", "/intelligence/claims", "/intelligence/withdrawn", "/intelligence/why", "/intelligence/agents", "/intelligence/work", "/intelligence/feedback", "/learning", "/memory"] },
  // a fixed list: a new page of the console never gets into a client's menu by itself (Mission 45)
  { label: "More tools", folded: true, items: ["/signals", "/workspace/watch", "/client-studio", "/spending", "/credits", "/studio", "/production", "/pipeline", "/content/posts", "/content/playlists", "/content/corrections", "/quality", "/search-figures", "/creative/briefs", "/creative/qc", "/creative/references", "/creative/ratings", "/creative/dna", "/media", "/articles", "/research", "/policy", "/evidence", "/think-tank", "/onboarding", "/plan", "/my-data"] },
];

/**
 * Mission 45: pages about the installation and its AI services (names, limits and costs of the platform). They are not
 * for a client's people: not in their menu, and the route guard explains it. The backend refuses the list of AI services
 * to anybody signed in for a client organization (``PLATFORM_ONLY``). "/factory" (pieces at the same time) and "/handoffs"
 * (tasks given to a person) work on the brand of the reader, so its team opens them from the automations and its own list.
 */
const INSTALLATION_PAGES: readonly string[] = ["/providers", "/readiness", "/benchmark", "/health", "/security", "/prompts", "/spend", "/usage", "/budget", "/recovery", "/continuity", "/lifecycle", "/demo"];
export const isInstallationPage = (path: string): boolean => INSTALLATION_PAGES.some((h) => path === h || path.startsWith(`${h}/`));

const CLIENT_ADMIN: Layout = [{ label: "Administration", items: ["/session", "/admin"] }];

/**
 * Read-only client accounts: only the pages whose endpoints accept a client principal (client_ok on the backend;
 * page-by-page proof in apps/backend/src/brain_nexus/tests/test_m41_portal_access.py).
 */
const VIEWER: Layout = [
  { label: "Workspace", items: ["/", "/content", "/activity", "/content/requests", "/content/corrections", "/content/published"] },
  { label: "Brand", items: ["/universe", OWN.brand, "/settings/content", OWN.presenter, "/automations", "/executions", OWN.reports, "/intelligence/company"] },
  { label: "Account", items: ["/plan", "/session"] },
];

/** Pages about the signed-in client itself: the backend answers them for a client only. */
const CLIENT_ONLY: readonly string[] = ["/plan", "/my-data"];
export const isClientOnlyPage = (path: string): boolean => CLIENT_ONLY.includes(path);

function build(layout: Layout, cat: Map<string, NavEntry>): NavGroup[] {
  return layout
    .map((g) => ({
      label: g.label,
      ...(g.folded ? { folded: true } : {}),
      items: g.items.map((i) => (typeof i === "string" ? cat.get(i) : i)).filter((e): e is NavEntry => !!e),
    }))
    .filter((g) => g.items.length > 0);
}

export const isPlatformRoute = (href: string) => href === "/platform" || href.startsWith("/platform/");

/** The navigation for a portal: a fixed list for a client's people, every page for the Super Admin. */
export function portalNav(kind: PortalKind | null): NavGroup[] {
  if (!kind) return NAV_GROUPS;
  const cat = catalog();
  if (kind === "super_admin") {
    const groups = build(SUPER_ADMIN, cat);
    const seen = new Set(groups.flatMap((g) => g.items.map((e) => e.href)));
    const rest = [...cat.values()].filter((e) => !seen.has(e.href) && !CLIENT_ONLY.includes(e.href ?? ""));
    return rest.length ? [...groups.slice(0, -1), { label: "More", items: rest, folded: true }, groups[groups.length - 1]] : groups;
  }
  if (kind === "client_viewer") return build(VIEWER, cat);
  return [...build(CLIENT, cat), ...build(CLIENT_ADMIN, cat)];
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
  if (!kind) return null;
  if (kind === "super_admin") return isClientOnlyPage(pathname) ? "This page shows a client its own plan and its own data. Open the client under Clients to see them." : null;
  if (isPlatformRoute(pathname)) {
    return "Clients, plans and the installation are managed in the Super Admin portal by the platform team.";
  }
  if (isInstallationPage(pathname)) return "This page is about the installation itself and is kept by the platform team.";
  if (kind !== "client_viewer" || !findNav(pathname)) return null;
  const allowed = portalNav("client_viewer").flatMap((g) => g.items.map((e) => e.href).filter((h): h is string => !!h));
  const inPortal = allowed.some((h) => (h === "/" ? pathname === "/" : pathname === h || pathname.startsWith(`${h}/`)));
  return inPortal
    ? null
    : "This page is not part of a read-only account. The people of your team who work on the content can open it.";
}
