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
  /** only for a navigation that contains the first page: a set of the platform team, or of a client alone */
  lead?: boolean;
}

const set = (label: string, icon: IconName, pages: Record<string, string>): JoinedPages => ({
  label,
  icon,
  pages: Object.entries(pages).map(([href, tab]) => ({ href, tab })),
});

export const JOINED: JoinedPages[] = [
  // before the sets it takes pages from: a page stands in the first set of the navigation that has it
  { ...set("Intelligence", "cpu", { "/platform/feed": "Data Feed", "/platform/library": "Library", "/platform/sources": "Sources", "/platform/guides": "Guides", "/platform/taxonomy": "Categories", "/platform/taxonomy/authorizations": "Per client", "/prompts": "Agents and prompts", "/benchmark": "Comparison", "/intelligence/center": "Training Center", "/intelligence/company": "Company research", "/intelligence/feedback": "Feedback", "/learning": "Learning", "/intelligence/playground": "Playground", "/intelligence/competitors": "Competitors", "/platform/knowledge": "Shared knowledge", "/platform/strategies": "Strategies" }), lead: true },
  set("Content", "inbox", { "/content": "All content", "/content/requests": "Requests", "/content/posts": "Overviews and questions", "/content/published": "Published", "/content/playlists": "Playlists", "/content/corrections": "Corrections", "/signals": "Trading signals", "/production": "Production", "/pipeline": "From the calendar" }),
  set("Performance", "analytics", { "/analytics": "Results", "/search-figures": "Google figures" }),
  set("Onboarding", "brand", { "/onboarding": "Brand details", "/client-studio": "Client Studio selections" }),
  set("Media Library", "database", { "/media/library": "Library", "/media": "File checks" }),
  set("Runs", "activity", { "/executions": "All runs", "/workspace/watch": "Queue and connections", "/factory": "Pieces at the same time", "/recovery": "Repair a failed run", "/runs": "Start by hand", "/handoffs": "Handovers" }),
  // a client's own set, before "Costs": its credits and what it may order stand with its plan
  { ...set("Plan & Credits", "receipt", { "/plan": "Plan and credits", "/credits": "Credit records", "/spending": "What is allowed", "/my-data": "Your data" }), lead: true },
  // the Super Admin's own set, before "Costs": what may be spent stands with what was spent
  { ...set("Budgets & Costs", "spend", { "/platform/budgets": "Budgets", "/spending": "What is allowed", "/spend": "Spending", "/budget": "Limits", "/usage": "Usage", "/credits": "Credits" }), lead: true },
  set("Costs", "spend", { "/spending": "What is allowed", "/spend": "Spending", "/budget": "Limits", "/usage": "Usage", "/credits": "Credits" }),
  set("Commercial", "receipt", {
    "/platform/commercial": "Clients", "/platform/plans": "What a plan allows", "/platform/commercial/prices": "Prices and plans", "/platform/commercial/costs": "Supplier costs", "/platform/commercial/rates": "Supplier rates",
    "/platform/commercial/supplier-bills": "Supplier bills", "/platform/commercial/applications": "Applications", "/platform/commercial/data": "Clients' data",
  }),
  set("Releases", "server", { "/platform/releases": "Installing", "/platform/release": "Origin and records" }),
  set("System Health", "health", { "/health": "Now", "/platform/guardian": "Watch and alerts", "/continuity": "Continuity", "/lifecycle": "Renewals", "/security": "Credentials" }),
  set("AI Services", "plug", { "/providers": "Services", "/readiness": "Agents", "/platform/readiness": "Connections", "/platform/provider-selection": "Which service is used" }),
  set("Strategy & Trends", "brand", { "/workspace/strategy": "Content strategy", "/workspace/niches": "Subjects of the brand", "/intelligence": "Trends", "/research": "Research", "/articles": "Articles" }),
  set("Knowledge", "globe", { "/intelligence/center": "Training Center", "/intelligence/company": "Company research", "/intelligence/feed": "Feed", "/intelligence/library": "Library", "/intelligence/sources": "Sources", "/intelligence/guides": "Guides", "/intelligence/competitors": "Competitors", "/intelligence/playground": "Ask" }),
  set("Memory & Learning", "cpu", { "/intelligence/brain": "Central brain", "/intelligence/knowledge": "What we know", "/intelligence/claims": "Claims", "/intelligence/withdrawn": "Withdrawn", "/intelligence/why": "Why this topic", "/intelligence/agents": "What the agents know", "/intelligence/work": "How the work runs", "/intelligence/feedback": "Feedback", "/learning": "Learning", "/memory": "Brand memory" }),
  set("Creative Tools", "layers", { "/creative/briefs": "Briefs", "/creative/qc": "Quality check", "/quality": "How we judge", "/creative/references": "References", "/creative/ratings": "Rate pieces", "/creative/dna": "Creative DNA", "/think-tank": "Think tank" }),
  set("Rights & Evidence", "shield", { "/policy": "Rules and rights", "/evidence": "Evidence", "/platform/finance": "Countries and licences" }),
];

const covers = (href: string, path: string) => path === href || path.startsWith(`${href}/`);

/** The sets of this navigation with the pages it contains; a set of fewer than two pages does not apply. */
function setsOf(hrefs: Set<string>): JoinedPages[] {
  const taken = new Set<string>();
  return JOINED.flatMap((j) => {
    if (j.lead && !hrefs.has(j.pages[0].href)) return [];
    const pages = j.pages.filter((p) => hrefs.has(p.href) && !taken.has(p.href));
    if (pages.length < 2) return [];
    pages.forEach((p) => taken.add(p.href));
    return [{ ...j, pages }];
  });
}

const hrefsOf = (groups: NavGroup[]) => new Set(groups.flatMap((g) => g.items.map((i) => i.href)).filter((h): h is string => !!h));

/** The menu: one entry per set, where the first page of the set stood. */
export function joinMenu(groups: NavGroup[]): NavGroup[] {
  const hrefs = hrefsOf(groups);
  const first = new Map<string, NavEntry>();
  const hidden = new Set<string>();
  for (const j of setsOf(hrefs)) {
    first.set(j.pages[0].href, { href: j.pages[0].href, label: j.label, icon: j.icon });
    j.pages.slice(1).forEach((p) => hidden.add(p.href));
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
  const set = setsOf(hrefs).find((j) => j.pages.some((p) => p.href === active));
  return set ? { label: set.label, pages: set.pages, active } : null;
}
