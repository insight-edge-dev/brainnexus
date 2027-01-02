/** Node-only unit tests for the Mission 39 lane G helpers (no browser page is opened). */
import { expect, test } from "@playwright/test";
import { callbackRedirectUri, comparePeriods, isGoogleConsentUrl, jobActions, parseCallback, scopeStatus } from "../src/lib/publishing-client";
import { policyLabel, signoffInvalidation, signoffProgress, type RequirementView } from "../src/lib/onboarding-client";
import { connectBlock, isConnected, qrSecondsLeft, receiptErrors, safeQrImage, settingsErrors as waSettingsErrors, switchBlock, type WaAccount } from "../src/lib/whatsapp-client";
import { approverPolicyText, cleanSettings, parseTopics, settingsErrors } from "../src/lib/automation-settings";
import type { DefSettings } from "../src/lib/multiclient-client";
import { opaqueFor } from "../src/lib/sandbox-client";
import { validateWire } from "../src/contracts/validate";
import { invitationErrors, parseAccountIds } from "../src/components/m39/TeamOnboarding";
import { deltaText, metricText } from "../src/components/m39/YouTubeAnalyticsPanel";
import { providerVerdict } from "../src/components/m39/IntegrationReadinessView";
import { NOT_REPORTED } from "../src/lib/reported";
import type { ProviderHealthItem } from "../src/lib/providers-client";

const U = "https://www.googleapis.com/auth/";

test.describe("YouTube OAuth helpers", () => {
  test("scopeStatus: required vs granted; unknown granted list is never assumed", () => {
    const full = scopeStatus([`${U}youtube.upload`, `${U}youtube.readonly`]);
    expect(full.complete).toBe(true);
    expect(full.rows.find((r) => r.short === "yt-analytics.readonly")).toMatchObject({ required: false, granted: false });
    const partial = scopeStatus([`${U}youtube.readonly`, `${U}extra.scope`]);
    expect(partial.complete).toBe(false);
    expect(partial.missingRequired).toEqual(["youtube.upload"]);
    expect(partial.rows.map((r) => r.short)).toContain("extra.scope");
    const unknown = scopeStatus(null);
    expect(unknown.complete).toBeNull();
    expect(unknown.rows.every((r) => r.granted === null)).toBe(true);
  });

  test("only Google's https consent endpoint is followed", () => {
    expect(isGoogleConsentUrl("https://accounts.google.com/o/oauth2/v2/auth?client_id=x")).toBe(true);
    expect(isGoogleConsentUrl("http://accounts.google.com/o/oauth2/v2/auth")).toBe(false);
    expect(isGoogleConsentUrl("https://accounts.google.com.evil.test/o/oauth2/v2/auth")).toBe(false);
    expect(isGoogleConsentUrl("https://accounts.google.com/other")).toBe(false);
    expect(isGoogleConsentUrl("javascript:alert(1)")).toBe(false);
    expect(isGoogleConsentUrl("not a url")).toBe(false);
  });

  test("parseCallback sanitizes the query; callbackRedirectUri is exact", () => {
    expect(parseCallback("?state=abc123&code=4/0Ab-c_d")).toEqual({ state: "abc123", code: "4/0Ab-c_d", error: null, mock: false });
    expect(parseCallback("?state=abc&error=access_denied&bn_mock=1")).toEqual({ state: "abc", code: null, error: "access_denied", mock: true });
    expect(parseCallback("?state=<script>&code=a b").state).toBeNull();
    expect(parseCallback(`?state=${"a".repeat(600)}`).state).toBeNull();
    expect(callbackRedirectUri("http://127.0.0.1:3100/")).toBe("http://127.0.0.1:3100/oauth/youtube/callback");
  });

  test("comparePeriods: adjacent equal windows ending yesterday (UTC)", () => {
    const p = comparePeriods(28, new Date(Date.UTC(2026, 11, 21, 15)));
    expect(p).toEqual({ current_start: "2026-11-23", current_end: "2026-12-20", previous_start: "2026-10-26", previous_end: "2026-11-22" });
    const one = comparePeriods(0, new Date(Date.UTC(2026, 0, 1)));
    expect(one.current_start).toBe(one.current_end);
    expect(one.current_end).toBe("2025-12-31");
  });
});

test.describe("Publication job actions follow the engine's rules", () => {
  test("execute / reconcile / resolve / cancel by state", () => {
    expect(jobActions({ state: "PENDING" })).toMatchObject({ execute: null, resolve: expect.any(String), cancel: null });
    expect(jobActions({ state: "HELD" }).execute).toBeNull();
    expect(jobActions({ state: "FAILED_RETRYABLE" }).execute).toBeNull();
    const amb = jobActions({ state: "RECONCILE_REQUIRED" });
    expect(amb.execute).toContain("Reconcile first");
    expect(amb.reconcile).toBeNull();
    expect(amb.resolve).toBeNull();
    expect(amb.cancel).toContain("cannot be cancelled");
    expect(amb.unknown).toEqual(expect.any(String));
    expect(jobActions({ state: "DELIVERING" })).toMatchObject({ reconcile: null, cancel: expect.any(String), unknown: null });
    for (const s of ["PUBLISHED", "FAILED_TERMINAL", "CANCELLED", "DENIED"] as const) {
      const a = jobActions({ state: s });
      expect([a.execute, a.reconcile, a.resolve, a.cancel, a.unknown].every((x) => typeof x === "string")).toBe(true);
    }
  });
});

test.describe("Sign-off helpers", () => {
  test("progress only from reported numbers; invalidation reasons", () => {
    expect(signoffProgress({ collected: 1, min_signers: 2 } as RequirementView)?.text).toBe("1 of 2");
    expect(signoffProgress({ collected: 1 } as RequirementView)).toBeNull();
    expect(signoffProgress(null)).toBeNull();
    const cur = { content_version: 2, asset_hash: "b".repeat(64) };
    const now = Date.parse("2026-12-21T12:00:00Z");
    expect(signoffInvalidation({ content_version: 1, asset_hash: "b".repeat(64) } as never, cur, now)).toBe("content changed: signed v1, current v2");
    expect(signoffInvalidation({ content_version: 2, asset_hash: "c".repeat(64) } as never, cur, now)).toBe("asset hash changed after signing");
    expect(signoffInvalidation({ content_version: 2, asset_hash: "b".repeat(64), expires_at: "2026-12-21T11:00:00.123456Z" } as never, cur, now)).toBe("sign-off expired");
    expect(signoffInvalidation({ content_version: 2, asset_hash: "b".repeat(64), expires_at: "2026-12-22T11:00:00Z" } as never, cur, now)).toBeNull();
    expect(policyLabel("dual_independent")).toContain("two distinct humans");
    expect(policyLabel(null)).toBe(NOT_REPORTED);
  });
});

test.describe("Team onboarding helpers", () => {
  test("account scope parsing", () => {
    expect(parseAccountIds("")).toEqual({ ids: null, error: null });
    expect(parseAccountIds("fx-acc-yt, fx-acc-wa fx-acc-yt")).toEqual({ ids: ["fx-acc-yt", "fx-acc-wa"], error: null });
    expect(parseAccountIds("fx-acc-yt bad!").error).toContain('"bad!"');
  });

  test("invitation validation mirrors the backend rules", () => {
    const ok = { actor: "fx-new", name: "New", roles: ["publisher"], brand: "", email: "a@example.test", subject: "", ttl: "48", accounts: "" };
    expect(invitationErrors(ok)).toEqual([]);
    expect(invitationErrors({ ...ok, email: "", subject: "" }).join()).toContain("Identity");
    expect(invitationErrors({ ...ok, email: "", subject: "idp|123" })).toEqual([]);
    expect(invitationErrors({ ...ok, ttl: "721" }).join()).toContain("1 to 720");
    expect(invitationErrors({ ...ok, ttl: "0" }).join()).toContain("Expiry");
    expect(invitationErrors({ ...ok, roles: [] }).join()).toContain("Roles");
    expect(invitationErrors({ ...ok, roles: ["tenant_admin"], brand: "fx-brand-a" }).join()).toContain("for the whole client");
    expect(invitationErrors({ ...ok, email: "nope" }).join()).toContain("Email");
  });
});

test.describe("Analytics and readiness formatting never invents values", () => {
  test("metricText / deltaText", () => {
    expect(metricText("views", 1200)).toBe("1,200");
    expect(metricText("views", null)).toBe(NOT_REPORTED);
    expect(metricText("views", 0)).toBe("0");
    expect(metricText("impressions_ctr", 0.0512)).toBe("5.12%");
    expect(deltaText(200, 20)).toBe("+200 (+20.0%)");
    expect(deltaText(-5, null)).toBe("-5");
    expect(deltaText(null, 10)).toBe(NOT_REPORTED);
  });

  test("providerVerdict: absent provider = not reported; every blocker named", () => {
    expect(providerVerdict(undefined, "DISABLED")).toEqual({ ready: false, reasons: ["not registered in the provider gateway (not reported)"] });
    const off = providerVerdict({ provider_id: "openai", kind: "real", enabled: false, configured: false, decision: "SCOPE_AFTER_APPROVAL", circuit_state: "CLOSED", approved_cap_microcredits: 0 } as ProviderHealthItem, "DISABLED");
    expect(off.ready).toBe(false);
    expect(off.reasons).toEqual(["adapter disabled", "credential or route not configured", "registry decision SCOPE_AFTER_APPROVAL", "no approved spending cap (0)", "real execution DISABLED"]);
    const ok = providerVerdict({ provider_id: "openai", kind: "real", enabled: true, configured: true, decision: "APPROVED", circuit_state: "CLOSED", approved_cap_microcredits: 5 } as ProviderHealthItem, "ENABLED");
    expect(ok).toEqual({ ready: true, reasons: [] });
    expect(providerVerdict({ provider_id: "x", kind: "real", enabled: true, configured: true, decision: "APPROVED", circuit_state: "CLOSED", approved_cap_microcredits: 5 } as ProviderHealthItem, null).reasons).toEqual([`real execution ${NOT_REPORTED}`]);
  });
});

test.describe("WhatsApp helpers", () => {
  const acct = (o: Partial<WaAccount>): WaAccount => ({ account_id: "fx-acc-wa", mode: "experimental", engine: "baileys", connection_state: "none", unresolved_ambiguous: [], ...o });

  test("only a PNG data URL renders as an image; only the backend's 'connected' is connected", () => {
    expect(safeQrImage("data:image/png;base64,iVBORw0KGgoAAAANSUhEUg==")).not.toBeNull();
    expect(safeQrImage("https://example.test/qr.png")).toBeNull();
    expect(safeQrImage("data:image/svg+xml;base64,PHN2Zz48L3N2Zz4AAAAAAAAA")).toBeNull();
    expect(safeQrImage(null)).toBeNull();
    for (const s of ["none", "init", "qr_pending", "disconnected", "revoked"]) expect(isConnected({ connection_state: s })).toBe(false);
    expect(isConnected({ connection_state: "connected" })).toBe(true);
    expect(isConnected(null)).toBe(false);
  });

  test("QR expiry: counted down; unparsable or past expiry counts as expired", () => {
    const now = Date.parse("2026-12-21T10:00:00Z");
    expect(qrSecondsLeft("2026-12-21T10:01:00.123456+00:00", now)).toBe(60);
    expect(qrSecondsLeft("2026-12-21T09:59:00Z", now)).toBe(0);
    expect(qrSecondsLeft("soon", now)).toBe(0);
    expect(qrSecondsLeft(null, now)).toBe(0);
  });

  test("engine switch is never offered past an ambiguous send or an enforcement block", () => {
    expect(switchBlock(acct({}))).toBeNull();
    expect(switchBlock(acct({ unresolved_ambiguous: ["k"] }))).toContain("bypass an ambiguous send");
    expect(switchBlock(acct({ blocked: "RATE_LIMITED" }))).toContain("never used to evade it");
    expect(switchBlock(acct({ mode: "manual" }))).toContain("manual work-order path");
  });

  test("connect gating", () => {
    const ok = { status: "X", experimental_allowed: true };
    expect(connectBlock(acct({}), ok)).toBeNull();
    expect(connectBlock(acct({}), { status: "X", experimental_allowed: false, experimental_reason: "HARD_DISABLED_IN_STAGING" })).toContain("HARD_DISABLED_IN_STAGING");
    expect(connectBlock(acct({ mode: "manual" }), ok)).toContain("experimental mode");
    expect(connectBlock(acct({ engine: null }), ok)).toContain("experimental mode");
    expect(connectBlock(acct({ kill_switch: "KILL_SWITCH_TENANT" }), ok)).toContain("KILL_SWITCH_TENANT");
    expect(connectBlock(acct({ blocked: "ENFORCEMENT_BANNED" }), ok)).toContain("ENFORCEMENT_BANNED");
    expect(connectBlock(acct({ connection_state: "connected" }), ok)).toContain("Already connected");
  });

  test("settings and receipt validation mirror the backend", () => {
    const base = { mode: "experimental", engine: "baileys", destType: "", destId: "", reason: "fine reason" };
    expect(waSettingsErrors(base)).toEqual([]);
    expect(waSettingsErrors({ ...base, engine: "" }).join()).toContain("Engine");
    expect(waSettingsErrors({ ...base, mode: "manual", engine: "" })).toEqual([]);
    expect(waSettingsErrors({ ...base, destType: "channel" }).join()).toContain("go together");
    expect(waSettingsErrors({ ...base, destType: "group", destId: "120363000000000001@newsletter" }).join()).toContain("does not match");
    expect(waSettingsErrors({ ...base, destType: "group", destId: "120363000000000001@g.us" })).toEqual([]);
    expect(waSettingsErrors({ ...base, destType: "channel", destId: "+491234@s.whatsapp.net" }).join()).toContain("Destination id");
    expect(waSettingsErrors({ ...base, reason: "ab" }).join()).toContain("Reason");
    const now = Date.parse("2026-12-21T10:00:00Z");
    expect(receiptErrors({ url: "https://whatsapp.com/channel/0029VaFixture00001", observedAt: "2026-12-21T09:00:00Z", note: "" }, now)).toEqual([]);
    expect(receiptErrors({ url: "https://evil.test/channel/0029VaFixture00001", observedAt: "2026-12-21T09:00:00Z", note: "" }, now).join()).toContain("Placement URL");
    expect(receiptErrors({ url: "https://whatsapp.com/channel/0029VaFixture00001", observedAt: "2026-12-21T11:00:00Z", note: "" }, now).join()).toContain("future");
    expect(receiptErrors({ url: "https://whatsapp.com/channel/0029VaFixture00001", observedAt: "x", note: "" }, now).join()).toContain("date");
  });
});

test.describe("Automation settings additions", () => {
  const base: DefSettings = { budget_microcredits: 1000 } as DefSettings;
  test("topic rotation, runs per day and the 1..3 approver bound", () => {
    expect(settingsErrors({ ...base, topic_rotation: ["SIP basics", "sip basics"] })).toContain("Topic rotation: topics must be different");
    expect(settingsErrors({ ...base, topic_rotation: ["ab"] })).toContain("Topic rotation: each topic 3–200 characters");
    expect(settingsErrors({ ...base, topic_rotation: Array.from({ length: 21 }, (_, i) => `topic ${i}`) })).toContain("Topic rotation: at most 20 topics here. Add more under “Subjects for the next pieces”, where there is no limit");
    expect(settingsErrors({ ...base, budget_limits: { max_runs_per_day: 97 } })).toContain("Runs per day: a whole number from 1 to 96");
    expect(settingsErrors({ ...base, budget_limits: { max_runs_per_day: 4 }, topic_rotation: ["SIP basics"] })).toEqual([]);
    expect(settingsErrors({ ...base, approval_requirements: { stages: ["content"], min_approvers: 4 } })).toContain("Approval: 1 to 3 independent approvers");
    expect(settingsErrors({ ...base, approval_requirements: { stages: ["content"], min_approvers: 3 } })).toEqual([]);
    expect(settingsErrors({ ...base, approval_requirements: { stages: [], min_approvers: 1 } })).toContain("Approval: the content approval stage is mandatory");
  });

  test("cleanSettings drops empty additions; helpers", () => {
    expect(cleanSettings({ ...base, topic_rotation: [], budget_limits: {} })).toEqual(base);
    expect(cleanSettings({ ...base, budget_limits: { max_runs_per_day: 2 } })).toEqual({ ...base, budget_limits: { max_runs_per_day: 2 } });
    expect(parseTopics(" a topic \n\n second  \n")).toEqual(["a topic", "second"]);
    expect(approverPolicyText(1)).toBe("Single independent approver");
    expect(approverPolicyText(2)).toContain("Dual independent");
    expect(approverPolicyText(3)).toBe("3 distinct independent humans");
    expect(approverPolicyText(undefined)).toBe("Single independent approver");
  });
});

test.describe("Wire-contract exemptions stay narrow", () => {
  test("YouTube readiness credentials only", () => {
    const op = opaqueFor("youtube/readiness");
    expect(validateWire({ status: "NOT_READY", credentials: { GOOGLE_CLIENT_ID: "absent" } }, "$", op).ok).toBe(true);
    expect(validateWire({ status: "NOT_READY", Other: { A: 1 } }, "$", op).ok).toBe(false);
    expect(validateWire({ credentials: { GOOGLE_CLIENT_ID: "absent" } }, "$", opaqueFor("youtube/quota")).ok).toBe(false);
  });

  test("sign-off microsecond timestamps only on signed_at / expires_at", () => {
    const op = opaqueFor("approvals/fx-approval-0001/signoffs");
    const good = { history: [{ signed_at: "2026-12-21T10:01:02.123456Z", expires_at: "2026-12-24T10:01:02.123456Z" }], requirement: { signers: [{ signed_at: "2026-12-21T10:01:02.123456Z" }] } };
    expect(validateWire(good, "$", op).ok).toBe(true);
    expect(validateWire({ history: [{ created_at: "2026-12-21T10:01:02.123456Z" }] }, "$", op).ok).toBe(false);
    expect(validateWire(good, "$", opaqueFor("approvals")).ok).toBe(false);
  });

  test("WhatsApp: readiness credentials, QR expires_at, ledger/event detail only", () => {
    expect(validateWire({ status: "X", credentials: { BN_WA_GATEWAY_SECRET: "absent" } }, "$", opaqueFor("whatsapp/readiness")).ok).toBe(true);
    expect(validateWire({ credentials: { BN_WA_GATEWAY_SECRET: "absent" } }, "$", opaqueFor("whatsapp/accounts")).ok).toBe(false);
    const qr = { account_id: "a", qr: "x", expires_at: "2026-12-21T10:01:00.123456+00:00" };
    expect(validateWire(qr, "$", opaqueFor("whatsapp/accounts/fx-acc-wa/qr")).ok).toBe(true);
    expect(validateWire(qr, "$", opaqueFor("whatsapp/accounts/fx-acc-wa/status")).ok).toBe(false);
    const led = { items: [{ seq: 1, detail: { observed_at: "2026-12-21T10:00:00+00:00", camelKey: 1 }, created_at: "2026-12-21T10:00:00.000Z" }] };
    expect(validateWire(led, "$", opaqueFor("whatsapp/accounts/fx-acc-wa/ledger?limit=50")).ok).toBe(true);
    expect(validateWire({ items: [{ created_at: "2026-12-21T10:00:00+00:00" }] }, "$", opaqueFor("whatsapp/accounts/fx-acc-wa/events?limit=50")).ok).toBe(false);
  });

  test("publication content/receipt/detail only; the job envelope is still checked", () => {
    const op = opaqueFor("publishing/jobs");
    expect(validateWire({ items: [{ state: "PUBLISHED", receipt: { publish_at: "2026-12-22T10:00:00Z" }, content: { privacyStatus: "private" } }] }, "$", op).ok).toBe(true);
    expect(validateWire({ items: [{ state: "PUBLISHED", updated_at: "2026-12-22T10:00:00Z" }] }, "$", op).ok).toBe(false);
    expect(validateWire({ items: [{ jobId: "x" }] }, "$", op).ok).toBe(false);
  });
});
