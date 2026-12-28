/**
 * Mission 45: the short first level of the menu. Every page the account may open (lib/portal.ts) belongs to exactly one
 * area, decided by its address, so a new page of any part of the application has its place without a further list. An
 * area opens its first page; its other pages stand under it.
 *
 * The person's sign-in decides which areas there are and in which order (Owner, Team or Client). It is a presentation
 * only: what may be read or done is decided by the server for every request.
 */
import type { PortalMe } from "../contracts/generated";
import type { IconName } from "../components/ui/Icon";
import { joinMenu, tabsFor } from "./joined";
import type { NavEntry, NavGroup } from "./nav";
import type { PortalKind } from "./portal";

export type View = "owner" | "team" | "client";
export interface Area {
  id: string;
  label: string;
  icon: IconName;
  /** The pages of the area; pages that share tabs are one entry. */
  items: NavEntry[];
}

type Rule = { id: string; label: string; icon: IconName; pages: string[] };

const INTERNAL: Rule[] = [
  { id: "overview", label: "Overview", icon: "overview", pages: ["/", "/universe", "/platform"] },
  { id: "brands", label: "Brands", icon: "brand", pages: ["/platform/clients", "/content", "/calendar", "/media", "/workspace", "/analytics", "/platforms", "/studio", "/avatar-studio", "/settings/content", "/creative", "/onboarding", "/production", "/quality", "/search-figures", "/client-studio", "/signals"] },
  { id: "live", label: "Live Ops", icon: "activity", pages: ["/operations", "/automations", "/executions", "/recovery", "/runs", "/handoffs", "/factory", "/pipeline", "/workspace/watch", "/demo"] },
  { id: "decisions", label: "Decisions", icon: "approvals", pages: ["/approvals", "/platform/decisions", "/platform/finance", "/platform/notices", "/platform/media-store", "/cockpit", "/platform/budgets", "/spending", "/think-tank", "/policy", "/evidence"] },
  { id: "activity", label: "Activity", icon: "clock", pages: ["/activity"] },
  { id: "incidents", label: "Incidents", icon: "alert", pages: ["/platform/guardian", "/health", "/continuity", "/lifecycle", "/security"] },
  { id: "intelligence", label: "Intelligence", icon: "cpu", pages: ["/platform/feed", "/platform/library", "/platform/sources", "/platform/guides", "/intelligence", "/learning", "/memory", "/research", "/articles", "/prompts", "/benchmark", "/platform/taxonomy", "/platform/knowledge", "/platform/strategies", "/workspace/niches", "/workspace/strategy"] },
  { id: "settings", label: "Settings", icon: "settings", pages: ["/session", "/admin", "/platform/plans", "/platform/commercial", "/platform/readiness", "/platform/provider-selection", "/platform/releases", "/platform/release", "/platform/ai-governance"] },
];
const TEAM_ORDER = ["overview", "live", "decisions", "incidents", "brands", "activity", "intelligence", "settings"];

const CLIENT: Rule[] = [
  { id: "overview", label: "Overview", icon: "overview", pages: ["/"] },
  { id: "content", label: "Content", icon: "inbox", pages: ["/content", "/approvals", "/calendar", "/media", "/automations", "/executions", "/operations", "/studio", "/production", "/pipeline", "/creative", "/quality", "/signals", "/client-studio", "/policy", "/evidence", "/think-tank"] },
  { id: "performance", label: "Performance", icon: "analytics", pages: ["/analytics", "/cockpit", "/search-figures"] },
  { id: "universe", label: "Universe", icon: "globe", pages: ["/universe", "/workspace", "/platforms", "/settings/content", "/avatar-studio", "/onboarding", "/intelligence", "/learning", "/memory", "/research", "/articles"] },
  { id: "updates", label: "Updates", icon: "clock", pages: ["/activity"] },
  { id: "settings", label: "Settings", icon: "settings", pages: [] },
];

const under = (page: string, href: string) => (page === "/" ? href === "/" : href === page || href.startsWith(`${page}/`));

/** The area whose longest page covers the address; what no area names belongs to the settings. */
function ruleOf(rules: Rule[], href: string): Rule {
  let best: Rule | null = null, len = -1;
  for (const r of rules) for (const p of r.pages) if (under(p, href) && p.length > len) [best, len] = [r, p.length];
  return best ?? rules[rules.length - 1];
}

export function viewOf(p: Pick<PortalMe, "portal" | "platform_role"> | null | undefined): View | null {
  if (!p) return null;
  if (p.portal === "client") return "client";
  return p.platform_role === "platform_admin" ? "owner" : "team";
}

export const VIEW_LABEL: Record<View, string> = { owner: "Owner", team: "Team", client: "Client" };

export function areasFor(view: View, groups: NavGroup[]): Area[] {
  const rules = view === "client" ? CLIENT : INTERNAL;
  const entries = joinMenu(groups).flatMap((g) => g.items).filter((e): e is NavEntry & { href: string } => !!e.href);
  const place = (r: Rule, href: string) => { const i = r.pages.findIndex((p) => under(p, href)); return i < 0 ? r.pages.length : i; };
  const areas = rules
    .map((r) => ({ id: r.id, label: r.label, icon: r.icon, items: entries.filter((e) => ruleOf(rules, e.href) === r).sort((a, b) => place(r, a.href) - place(r, b.href)) }))
    .filter((a) => a.items.length > 0);
  return view === "team" ? TEAM_ORDER.flatMap((id) => areas.filter((a) => a.id === id)) : areas;
}

/** Which area and which of its entries the address belongs to. */
export function areaAt(areas: Area[], groups: NavGroup[], pathname: string): { area: Area; href: string } | null {
  const joined = tabsFor(groups, pathname)?.pages[0].href;
  let best: { area: Area; href: string } | null = null;
  for (const area of areas)
    for (const e of area.items)
      if (e.href && (e.href === joined || under(e.href, pathname)) && (e.href === joined || !best || (best.href !== joined && e.href.length > best.href.length))) best = { area, href: e.href };
  return best;
}

/** On a phone: the first four areas in the bar at the bottom, everything else under "More". */
export const barOf = (areas: Area[]): Area[] => areas.slice(0, 4);

export const viewKind = (view: View, kind: PortalKind): string => (view === "client" && kind === "client_viewer" ? "Client · read-only" : VIEW_LABEL[view]);
