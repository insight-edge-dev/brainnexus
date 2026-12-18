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
