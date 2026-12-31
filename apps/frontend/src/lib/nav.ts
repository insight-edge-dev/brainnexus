import type { IconName } from "../components/ui/Icon";

/**
 * Primary navigation. Only implemented modules carry an href; planned modules
 * are shown as non-interactive entries labelled "Planned" (no fake functionality).
 */
export interface NavEntry {
  label: string;
  icon: IconName;
  href?: string;
  planned?: boolean;
}

export interface NavGroup {
  label: string;
  /** Shown closed under its name until opened, or until one of its pages is the open one. */
  folded?: boolean;
  items: NavEntry[];
}

/** Pages for somebody who is not signed in: they have a name, and beside them no menu of the console. */
export const OUTSIDE_PAGES: Record<string, string> = { "/sign-in": "Sign in", "/sign-up": "Become a client", "/auth/callback": "Signing in", "/invitation": "Invitation" };

export const NAV_GROUPS: NavGroup[] = [
  {
    label: "Workspace",
    items: [
      { href: "/", label: "Overview", icon: "overview" },
      { href: "/studio", label: "Content Studio", icon: "studio" },
      { href: "/calendar", label: "Content Calendar", icon: "calendar" },
      { href: "/production", label: "Production Runs", icon: "layers" },
      // Mission 41 lane A (operator-approved, beyond RC4): one content identity across runs, approvals and schedules.
      { href: "/content", label: "Content Command Center", icon: "inbox" },
      { href: "/content/requests", label: "Content Requests", icon: "file" },
      { href: "/content/posts", label: "Overviews and Questions", icon: "calendar" },
      { href: "/operations", label: "Operations Center", icon: "activity" },
      { href: "/content/corrections", label: "Corrections", icon: "alert" },
      { href: "/quality", label: "Quality", icon: "check" },
      { href: "/search-figures", label: "Google Figures", icon: "analytics" },
      { href: "/client-studio", label: "Client Studio Selections", icon: "file" },
      { href: "/activity", label: "Activity", icon: "clock" },
      { href: "/universe", label: "Universe", icon: "globe" },
      { href: "/content/published", label: "Published Library", icon: "check" },
      { href: "/content/playlists", label: "Playlists", icon: "layers" },
      { href: "/signals", label: "Trading Signals", icon: "activity" }, // Mission 47 (PROPOSED ADR-0081)
      // Mission 43: the library people browse comes first; /media keeps the file inspection and render tools.
      { href: "/media/library", label: "Media Library", icon: "database" },
      { href: "/media", label: "Media Tools", icon: "box" },
      { href: "/demo", label: "Demo Runs", icon: "activity" },
    ],
  },
  // ---- Mission 41 Lane C (operator-approved beyond RC4): creative production lab ----
  {
    label: "Creative Production",
    items: [
      { href: "/creative/briefs", label: "Creative Briefs", icon: "file" },
      { href: "/creative/qc", label: "Creative QC & Output", icon: "check" },
      { href: "/creative/references", label: "References", icon: "file" },
      { href: "/creative/ratings", label: "Rate Pieces", icon: "check" },
      { href: "/creative/dna", label: "Creative DNA", icon: "layers" },
    ],
  },
  // ---- end Mission 41 Lane C ----
  // ---- Mission 41 Lane E (operator-approved beyond RC4): real-provider benchmark (mock runs from the console) ----
  {
    label: "Benchmark",
    items: [{ href: "/benchmark", label: "Provider Benchmark", icon: "analytics" }],
  },
  // ---- end Mission 41 Lane E ----
  {
    // Mission 37 (PROPOSED beyond RC4): multi-client SaaS foundations, synthetic sandbox only.
    label: "Clients & Automation",
    items: [
      { href: "/platform", label: "Platform Overview", icon: "server" },
      { href: "/platform/clients", label: "Clients", icon: "users" },
      { href: "/platform/guardian", label: "Watch & Alerts", icon: "health" },
      { href: "/platform/budgets", label: "Budgets", icon: "spend" },
      { href: "/platform/plans", label: "Plans", icon: "receipt" },
      { href: "/platform/releases", label: "Releases", icon: "server" },
      { href: "/platform/release", label: "Release Origin", icon: "shield" },
      { href: "/platform/ai-governance", label: "AI Governance Center", icon: "shield" },
      { href: "/platform/readiness", label: "Integration Readiness", icon: "plug" },
      { href: "/platform/decisions", label: "Owner Decisions", icon: "approvals" },
      { href: "/platform/notices", label: "Compliance Notices", icon: "shield" },
      { href: "/platform/media-store", label: "Media Storage", icon: "database" },
      { href: "/platform/provider-selection", label: "Provider Selection", icon: "settings" },
      { href: "/avatar-studio", label: "Avatar & Voice Studio", icon: "users" },
      { href: "/workspace", label: "Client Workspace", icon: "brand" },
      { href: "/workspace/watch", label: "Queue & Connections", icon: "clock" },
      { href: "/settings/content", label: "Content Settings", icon: "settings" },
      { href: "/spending", label: "Spending Approvals", icon: "spend" },
      { href: "/automations", label: "Automation Studio", icon: "zap" },
      { href: "/executions", label: "Runs", icon: "activity" },
    ],
  },
  // Mission 45 (T29 to T43): works completely, commercially switched off.
  {
    label: "Commercial",
    items: [
      { href: "/platform/commercial", label: "Clients & Credits", icon: "users" },
      { href: "/platform/commercial/prices", label: "Prices & Plans", icon: "receipt" },
      { href: "/platform/commercial/costs", label: "Supplier Costs", icon: "spend" },
      { href: "/platform/commercial/rates", label: "Supplier Rates", icon: "database" },
      { href: "/platform/commercial/supplier-bills", label: "Supplier Bills", icon: "file" },
      { href: "/platform/commercial/applications", label: "Applications", icon: "inbox" },
      { href: "/platform/commercial/data", label: "Clients' Data", icon: "shield" },
      { href: "/plan", label: "Plan & Credits", icon: "receipt" },
      { href: "/my-data", label: "Your Data", icon: "shield" },
    ],
  },
  // ---- Mission 41 Lane D (operator-approved beyond RC4): category intelligence. Begin. ----
  {
    label: "Category Intelligence",
    items: [
      { href: "/platform/taxonomy", label: "Subject Areas", icon: "layers" },
      { href: "/platform/taxonomy/authorizations", label: "Subject Areas per Client", icon: "lock" },
      { href: "/platform/feed", label: "Feed Knowledge", icon: "inbox" },
      { href: "/platform/library", label: "Knowledge Library", icon: "database" },
      { href: "/platform/sources", label: "Knowledge Sources", icon: "refresh" },
      { href: "/platform/guides", label: "Guides of Subject Areas", icon: "file" },
      { href: "/platform/knowledge", label: "Shared Knowledge Review", icon: "globe" },
      { href: "/workspace/niches", label: "Brand Niches", icon: "brand" },
      { href: "/workspace/strategy", label: "Content Strategy", icon: "file" },
      { href: "/platform/strategies", label: "All Content Strategies", icon: "users" },
      { href: "/intelligence/center", label: "Training Center", icon: "cpu" },
      { href: "/intelligence/company", label: "Company Intelligence", icon: "search" },
      { href: "/intelligence/feed", label: "Feed Knowledge", icon: "inbox" },
      { href: "/intelligence/library", label: "Knowledge Library", icon: "database" },
      { href: "/intelligence/sources", label: "Knowledge Sources", icon: "refresh" },
      { href: "/intelligence/guides", label: "Guides of Subject Areas", icon: "file" },
      { href: "/intelligence/competitors", label: "Competitors", icon: "users" },
      { href: "/intelligence/playground", label: "Ask the Knowledge", icon: "search" },
      { href: "/intelligence/knowledge", label: "Knowledge Levels", icon: "database" },
      { href: "/intelligence/claims", label: "Claims", icon: "approvals" },
      { href: "/intelligence/withdrawn", label: "Withdrawn Knowledge", icon: "shield" },
      { href: "/intelligence/why", label: "Why This Topic", icon: "info" },
      { href: "/intelligence/agents", label: "What the Agents Know", icon: "users" },
      { href: "/intelligence/work", label: "How the Work Runs", icon: "layers" },
      { href: "/intelligence/brain", label: "Central Brain", icon: "cpu" },
      { href: "/intelligence/feedback", label: "Feedback", icon: "refresh" },
      { href: "/learning", label: "Learning Center", icon: "refresh" },
    ],
  },
  // ---- Mission 41 Lane D. End. ----
  {
    label: "Operations",
    items: [
      { href: "/platforms", label: "Platforms & Channels", icon: "platforms" },
      { href: "/runs", label: "Workflow Runs", icon: "activity" },
      { href: "/onboarding", label: "Brand Onboarding", icon: "brand" },
      { href: "/pipeline", label: "Content Pipeline", icon: "layers" },
      { href: "/articles", label: "Articles & Knowledge", icon: "file" },
      { href: "/research", label: "Research & Signals", icon: "search" },
      { href: "/intelligence", label: "Intelligence Hub", icon: "analytics" },
      { href: "/recovery", label: "Failure Recovery", icon: "activity" },
      { href: "/continuity", label: "Business Continuity", icon: "shield" },
      { href: "/lifecycle", label: "Asset Lifecycle", icon: "globe" },
      { href: "/approvals", label: "Approvals", icon: "approvals" },
      { href: "/policy", label: "Policy & Rights", icon: "shield" },
      { href: "/platform/finance", label: "Financial Content", icon: "shield" }, // Mission 47 (PROPOSED ADR-0081)
      { href: "/handoffs", label: "Context Handoffs", icon: "layers" },
      { href: "/evidence", label: "Manual Evidence", icon: "file" },
      { href: "/think-tank", label: "Creative Think Tank", icon: "users" },
      { href: "/prompts", label: "AI Instructions", icon: "refresh" },
      { href: "/factory", label: "Pieces at the same time", icon: "cpu" },
      { href: "/security", label: "Security & Credentials", icon: "lock" },
      { href: "/memory", label: "Brand Memory", icon: "brand" },
    ],
  },
  {
    label: "Insights",
    items: [
      { href: "/cockpit", label: "Decision Cockpit", icon: "analytics" },
      { href: "/analytics", label: "Analytics", icon: "analytics" },
      { href: "/budget", label: "Budget & Limits", icon: "spend" },
      { href: "/spend", label: "Spend & Usage", icon: "spend" },
      { href: "/usage", label: "Usage Metering", icon: "database" },
      { href: "/credits", label: "Credit Ledger", icon: "receipt" },
      { href: "/providers", label: "Provider Readiness", icon: "plug" },
      { href: "/readiness", label: "AI Execution & Readiness", icon: "cpu" },
      { href: "/health", label: "System Health", icon: "health" },
    ],
  },
  {
    label: "Administration",
    items: [
      { href: "/session", label: "My Account", icon: "user" },
      { href: "/admin", label: "People & Access", icon: "user" },
    ],
  },
];

/** The entry whose href is the longest prefix of the path (so /platform/clients wins over /platform). */
export function findNav(pathname: string): { group: string; entry: NavEntry } | null {
  let best: { group: string; entry: NavEntry } | null = null;
  for (const g of NAV_GROUPS) {
    for (const e of g.items) {
      if (e.href && (e.href === "/" ? pathname === "/" : pathname === e.href || pathname.startsWith(`${e.href}/`))) {
        if (!best || (best.entry.href ?? "").length < e.href.length) best = { group: g.label, entry: e };
      }
    }
  }
  return best;
}

/** Pages that only a development computer has (Mission 45). */
export const DEV_PAGES: readonly string[] = ["/demo"];

/** A menu without the pages of a development computer; the same menu there. */
export function menuFor(groups: NavGroup[], dev: boolean): NavGroup[] {
  if (dev) return groups;
  return groups.map((g) => ({ ...g, items: g.items.filter((i) => !i.href || !DEV_PAGES.includes(i.href)) })).filter((g) => g.items.length > 0);
}

/** The one number of this release; the server has the same one (core/release_manifest.py), a test compares them. */
export const RELEASE_REF = "5.0.2-RC4";
