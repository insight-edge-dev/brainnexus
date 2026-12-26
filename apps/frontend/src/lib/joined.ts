/**
 * Mission 45: pages about one subject share one entry in the menu and one row of tabs above the page. Every page keeps
 * its own address, so old links and bookmarks go on working. Which of them an account sees comes from its portal's
 * navigation (lib/portal.ts): a set of which only one page is left has its ordinary entry and no tabs.
 */
import type { IconName } from "../components/ui/Icon";
import type { NavEntry, NavGroup } from "./nav";

export interface JoinedPages {
  label: string;
  icon: IconName;
  pages: { href: string; tab: string }[];
}

const set = (label: string, icon: IconName, pages: Record<string, string>): JoinedPages => ({
  label,
  icon,
  pages: Object.entries(pages).map(([href, tab]) => ({ href, tab })),
});

export const JOINED: JoinedPages[] = [
  set("Content", "inbox", { "/content": "All content", "/content/requests": "Requests", "/content/published": "Published", "/production": "Production" }),
  set("Media Library", "database", { "/media/library": "Library", "/media": "File checks" }),
  set("Runs", "activity", { "/executions": "All runs", "/recovery": "Repair a failed run", "/runs": "Start by hand", "/handoffs": "Handovers" }),
  set("Costs", "spend", { "/spend": "Spending", "/budget": "Limits", "/usage": "Usage", "/credits": "Credits" }),
  set("Commercial", "receipt", {
    "/platform/commercial": "Clients", "/platform/commercial/prices": "Prices and plans", "/platform/commercial/costs": "Supplier costs", "/platform/commercial/rates": "Supplier rates",
    "/platform/commercial/supplier-bills": "Supplier bills", "/platform/commercial/applications": "Applications", "/platform/commercial/data": "Clients' data",
  }),
  set("System Health", "health", { "/health": "Now", "/continuity": "Continuity", "/lifecycle": "Renewals", "/security": "Credentials" }),
  set("AI Services", "plug", { "/providers": "Services", "/readiness": "Agents", "/platform/readiness": "Connections", "/platform/provider-selection": "Which service is used" }),
  set("AI Quality", "cpu", { "/benchmark": "Comparison", "/prompts": "Instructions", "/factory": "Proposals for agents" }),
  set("Subject Areas", "layers", { "/platform/taxonomy": "Subject areas", "/platform/taxonomy/authorizations": "Per client", "/platform/knowledge": "Shared knowledge", "/platform/strategies": "Strategies" }),
  set("Subjects & Strategy", "brand", { "/workspace/strategy": "Content strategy", "/workspace/niches": "Subjects of the brand" }),
  set("Shared Knowledge", "database", { "/platform/feed": "Feed", "/platform/library": "Library" }),
  set("Knowledge", "globe", { "/intelligence/feed": "Feed", "/intelligence/library": "Library", "/intelligence/playground": "Ask", "/intelligence/brain": "Central brain", "/intelligence/knowledge": "What we know", "/intelligence/claims": "Claims", "/intelligence/withdrawn": "Withdrawn", "/intelligence/why": "Why this topic", "/learning": "Learning", "/memory": "Brand memory" }),
  set("Trends & Research", "search", { "/intelligence": "Trends", "/research": "Research", "/articles": "Articles" }),
  set("Creative Tools", "layers", { "/creative/briefs": "Briefs", "/creative/qc": "Quality check", "/creative/dna": "Creative DNA", "/think-tank": "Think tank" }),
  set("Rights & Evidence", "shield", { "/policy": "Rules and rights", "/evidence": "Evidence" }),
];

const covers = (href: string, path: string) => path === href || path.startsWith(`${href}/`);

/** The pages of a set that this navigation contains; null when the set does not apply (fewer than two are left). */
function shown(j: JoinedPages, hrefs: Set<string>): JoinedPages["pages"] | null {
  const pages = j.pages.filter((p) => hrefs.has(p.href));
  return pages.length > 1 ? pages : null;
}

const hrefsOf = (groups: NavGroup[]) => new Set(groups.flatMap((g) => g.items.map((i) => i.href)).filter((h): h is string => !!h));

/** The menu: one entry per set, where the first page of the set stood. */
export function joinMenu(groups: NavGroup[]): NavGroup[] {
  const hrefs = hrefsOf(groups);
  const first = new Map<string, NavEntry>();
  const hidden = new Set<string>();
  for (const j of JOINED) {
    const pages = shown(j, hrefs);
    if (!pages) continue;
    first.set(pages[0].href, { href: pages[0].href, label: j.label, icon: j.icon });
    pages.slice(1).forEach((p) => hidden.add(p.href));
  }
  return groups
    .map((g) => ({ ...g, items: g.items.filter((i) => !i.href || !hidden.has(i.href)).map((i) => (i.href && first.get(i.href)) || i) }))
    .filter((g) => g.items.length > 0);
}

/** The tabs above a page, and which of them is open; null for a page on its own. */
export function tabsFor(groups: NavGroup[], pathname: string): { label: string; pages: JoinedPages["pages"]; active: string } | null {
  const hrefs = hrefsOf(groups);
  // the longest address of the whole navigation decides, so /platform/clients never counts as a page of another set
  const active = [...hrefs].filter((h) => h !== "/" && covers(h, pathname)).sort((a, b) => b.length - a.length)[0];
  if (!active) return null;
  for (const j of JOINED) {
    const pages = shown(j, hrefs);
    if (pages?.some((p) => p.href === active)) return { label: j.label, pages, active };
  }
  return null;
}
