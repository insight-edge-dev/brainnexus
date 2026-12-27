/**
 * SYNTHETIC mock data for the PROTOTYPE operator console.
 * Neutral placeholders only — no real channel names, client data or account IDs.
 * Nothing here is evidence for any task or gate.
 */
import type { Platform, Scope } from "../contracts/types";

export const SYNTHETIC = true as const;

/** Global safety posture shown in the banner. Values are fixed, not configurable from the UI. */
export const SAFETY = {
  production: "HOLD",
  live_publishing: "OFF",
  paid_usage: "OFF",
  spend_cap: 0,
  spend_cap_currency: "INR",
} as const;

export interface MockTenant {
  tenant_id: string;
  label: string;
  brands: { brand_id: string; label: string; properties: { property_id: string; label: string }[] }[];
}

export const MOCK_TENANTS: MockTenant[] = [
  {
    tenant_id: "tenant-synthetic-1",
    label: "Tenant 1 (synthetic)",
    brands: [
      {
        brand_id: "brand-synthetic-a",
        label: "Brand A (synthetic)",
        properties: [
          { property_id: "property-synthetic-a1", label: "Property A1 (synthetic)" },
          { property_id: "property-synthetic-a2", label: "Property A2 (synthetic)" },
        ],
      },
      {
        brand_id: "brand-synthetic-b",
        label: "Brand B (synthetic)",
        properties: [{ property_id: "property-synthetic-b1", label: "Property B1 (synthetic)" }],
      },
    ],
  },
  {
    tenant_id: "tenant-synthetic-2",
    label: "Tenant 2 (synthetic)",
    brands: [
      {
        brand_id: "brand-synthetic-c",
        label: "Brand C (synthetic)",
        properties: [{ property_id: "property-synthetic-c1", label: "Property C1 (synthetic)" }],
      },
    ],
  },
];

export const DEFAULT_SCOPE: Scope = {
  tenant_id: "tenant-synthetic-1",
  brand_id: null,
  property_id: null,
};

export type PlatformState = "PLANNING_SCOPE_LIVE_OFF" | "OFF" | "PENDING_OWNER_DECISION";

export interface PlatformRow {
  id: string;
  platform: Platform;
  label: string;
  state: PlatformState;
  /** Always false in this prototype: live publishing is OFF everywhere. */
  live_enabled: false;
}

const wa: PlatformRow[] = Array.from({ length: 7 }, (_, i) => ({
  id: `whatsapp-${i + 1}`,
  platform: "whatsapp",
  label: `WhatsApp channel ${i + 1}`,
  state: "PLANNING_SCOPE_LIVE_OFF",
  live_enabled: false,
}));

const yt: PlatformRow[] = Array.from({ length: 3 }, (_, i) => ({
  id: `youtube-${i + 1}`,
  platform: "youtube",
  label: `YouTube channel ${i + 1}`,
  state: "PLANNING_SCOPE_LIVE_OFF",
  live_enabled: false,
}));

const off: PlatformRow[] = (
  [
    ["instagram", "Instagram"],
    ["facebook", "Facebook"],
    ["x", "X"],
    ["linkedin", "LinkedIn"],
    ["telegram", "Telegram"],
    ["tiktok", "TikTok"],
    ["pinterest", "Pinterest"],
    ["threads", "Threads"],
  ] as const
).map(([platform, label]) => ({
  id: platform,
  platform,
  label,
  state: "OFF" as const,
  live_enabled: false as const,
}));

const website: PlatformRow = {
  id: "website",
  platform: "website",
  label: "Website / website builder",
  state: "PENDING_OWNER_DECISION",
  live_enabled: false,
};

export const PLATFORM_ROWS: PlatformRow[] = [...wa, ...yt, ...off, website];

export type ApprovalKind = "content" | "regulated" | "signal";

export interface ApprovalItem {
  approval_id: string;
  title: string;
  kind: ApprovalKind;
  channel_label: string;
  requested_at: string;
  synthetic: true;
}

export const APPROVAL_QUEUE: ApprovalItem[] = [
  {
    approval_id: "appr-synthetic-001",
    title: "Educational explainer draft (synthetic)",
    kind: "content",
    channel_label: "WhatsApp channel 1",
    requested_at: "2026-12-18T09:00:00.000Z",
    synthetic: true,
  },
  {
    approval_id: "appr-synthetic-002",
    title: "Market-education short script (synthetic)",
    kind: "regulated",
    channel_label: "YouTube channel 1",
    requested_at: "2026-12-18T09:05:00.000Z",
    synthetic: true,
  },
  {
    approval_id: "appr-synthetic-003",
    title: "Daily buy/sell signal post (synthetic)",
    kind: "signal",
    channel_label: "WhatsApp channel 2",
    requested_at: "2026-12-18T09:10:00.000Z",
    synthetic: true,
  },
  {
    approval_id: "appr-synthetic-004",
    title: "Community update draft (synthetic)",
    kind: "content",
    channel_label: "YouTube channel 2",
    requested_at: "2026-12-18T09:15:00.000Z",
    synthetic: true,
  },
];

export interface MockUsageRow {
  provider_label: string;
  calls_attempted: number;
  calls_denied: number;
  real_spend: number;
  synthetic: true;
}

export const MOCK_USAGE: MockUsageRow[] = [
  { provider_label: "Model provider 1 (mock)", calls_attempted: 12, calls_denied: 12, real_spend: 0, synthetic: true },
  { provider_label: "Media provider 1 (mock)", calls_attempted: 3, calls_denied: 3, real_spend: 0, synthetic: true },
];

/**
 * SYNTHETIC offline copy of the backend's W04 sandbox metric definition registry and method registry
 * (apps/backend/.../skills_evidence.py, METRIC_DEFINITIONS / PERMITTED_METHODS). Planning configuration only:
 * not a statement of any platform's current features, terms or metric definitions. Offline Demo Mode shows
 * it read-only; it never files evidence and never produces a snapshot.
 */
export interface MockEvidenceDefinitions {
  platform: "whatsapp" | "youtube";
  metrics: { key: string; label: string; unit: string; aggregation: "sum" | "latest" | "ratio"; people: boolean; denominator: string | null }[];
  permitted_methods: { method: string; description: string }[];
  freshness_days: number;
  gates: string[];
  note: string;
  synthetic: true;
}

const EVIDENCE_GATES = [
  "Restrictions are respected, and nobody presumes that AI may read the data.",
  "What a person noted is not presented as live or complete market data.",
  "A gap is shown as a gap, never as zero; restricted data stays as it is.",
  "Restricted raw data does not enter the AI index.",
];
const EVIDENCE_NOTE =
  "Offline copy of the sandbox definitions and methods: planning configuration, not statements of any platform's current features, terms or metric definitions; verify them before any real use.";

export const MOCK_EVIDENCE_DEFINITIONS: Record<"whatsapp" | "youtube", MockEvidenceDefinitions> = {
  whatsapp: {
    platform: "whatsapp",
    metrics: [
      { key: "followers", label: "Followers", unit: "count", aggregation: "latest", people: true, denominator: null },
      { key: "posts_published", label: "Posts published", unit: "count", aggregation: "sum", people: false, denominator: null },
      { key: "views", label: "Post views", unit: "count", aggregation: "sum", people: false, denominator: null },
      { key: "reactions", label: "Reactions", unit: "count", aggregation: "sum", people: false, denominator: null },
    ],
    permitted_methods: [
      { method: "native_ui_reading", description: "read from the platform's own insights screen by an authorized person" },
      { method: "owner_report", description: "reported in writing by the account owner from the platform's own screens" },
    ],
    freshness_days: 7,
    gates: EVIDENCE_GATES,
    note: EVIDENCE_NOTE,
    synthetic: true,
  },
  youtube: {
    platform: "youtube",
    metrics: [
      { key: "subscribers", label: "Subscribers", unit: "count", aggregation: "latest", people: true, denominator: null },
      { key: "views", label: "Views", unit: "count", aggregation: "sum", people: false, denominator: null },
      { key: "watch_time_hours", label: "Watch time", unit: "hours", aggregation: "sum", people: false, denominator: null },
      { key: "impressions", label: "Impressions", unit: "count", aggregation: "sum", people: false, denominator: null },
      { key: "impression_ctr", label: "Impression click-through rate", unit: "ratio_0_1", aggregation: "ratio", people: false, denominator: "impressions" },
    ],
    permitted_methods: [
      { method: "native_ui_export", description: "exported from the platform's own analytics screen by an authorized person" },
      { method: "native_ui_reading", description: "read from the platform's own analytics screen by an authorized person" },
      { method: "owner_report", description: "reported in writing by the channel owner from the platform's own screens" },
    ],
    freshness_days: 7,
    gates: EVIDENCE_GATES,
    note: EVIDENCE_NOTE,
    synthetic: true,
  },
};
