/**
 * Home lane B (2026-12-21): presenter video panel helpers + offline behaviour. No test talks to the backend.
 */
import { expect, test } from "@playwright/test";
import {
  avatarLabel,
  costText,
  estimateText,
  jobLinks,
  jobView,
  presenterBody,
  presenterDraftErrors,
  selectionProblem,
  type PresenterCatalog,
  type PresenterDraft,
  type PresenterEstimate,
} from "../src/lib/presenter-client";

const SHA = "ab".repeat(32);
const draft: PresenterDraft = { brandId: "brand-a1", provider: "mock", script: "Index funds pool money.", avatarId: "mock-avatar", voiceId: "mock-voice", workflow: "W08", variant: 0, retry: false };

test("presenterDraftErrors mirrors the backend contract", () => {
  expect(presenterDraftErrors(draft)).toEqual([]);
  expect(presenterDraftErrors({ ...draft, brandId: "" })).toContain("Choose a brand.");
  expect(presenterDraftErrors({ ...draft, script: "  " })).toContain("Write the presenter script.");
  expect(presenterDraftErrors({ ...draft, script: "x".repeat(5001) }).join(" ")).toContain("5000");
  expect(presenterDraftErrors({ ...draft, avatarId: "../x" }).join(" ")).toContain("Avatar id");
  expect(presenterDraftErrors({ ...draft, voiceId: "" }).join(" ")).toContain("Voice id");
  expect(presenterDraftErrors({ ...draft, variant: 100 }).join(" ")).toContain("Variant");
});

test("presenterBody submits one W08 segment through the gateway path", () => {
  const b = presenterBody({ ...draft, provider: "heygen", avatarId: "look_abc", voiceId: "voice_xyz", variant: 2, retry: true }, "studio-1");
  expect(b).toMatchObject({ brand_id: "brand-a1", provider_id: "heygen", submit: true, retry: true, workflow_id: "W08" });
  expect(b.video).toMatchObject({ task_id: "studio-1", avatar_id: "look_abc", voice_id: "voice_xyz", aspect_ratio: "16:9", use: "long_form_intro", variant: 2 });
});

test("W09 Shorts submits a 9:16 short_presenter segment", () => {
  const b = presenterBody({ ...draft, workflow: "W09" }, "studio-2");
  expect(b.workflow_id).toBe("W09");
  expect(b.video).toMatchObject({ aspect_ratio: "9:16", use: "short_presenter" });
});

const consent = (status: string, selectable: boolean) => ({ status, reason: selectable ? null : `${status}: x`, allowed_uses: [], voice_ids: [], expires_on: null }) as PresenterCatalog["avatars"][number]["consent"];
const catalog: PresenterCatalog = {
  source: "heygen", state: "CACHED", synthetic: false, use: "long_form_intro", note: "cached", fetched: { avatars: "2026-12-20T09:00:00.000Z", voices: null, wallet: null }, voices: [{ voice_id: "voice_xyz", name: "Calm" }],
  avatars: [
    { avatar_id: "look_abc", name: "Studio", supported_api_engines: [], consent: consent("IN_FORCE", true), selectable: true, approved_voice_ids: ["voice_xyz"], blocked_reason: null },
    { avatar_id: "look_other", name: "Other", supported_api_engines: [], consent: consent("MISSING", false), selectable: false, approved_voice_ids: [], blocked_reason: "AVATAR_CONSENT_MISSING: no consent" },
  ],
};

test("selectionProblem: an avatar without matching consent is shown as blocked", () => {
  expect(selectionProblem(catalog, "look_abc", "voice_xyz")).toBeNull();
  expect(selectionProblem(catalog, "look_other", "voice_xyz")).toBe("Blocked: AVATAR_CONSENT_MISSING: no consent");
  expect(selectionProblem(catalog, "look_abc", "voice_other")).toContain("does not cover this voice");
  expect(selectionProblem(catalog, "", "")).toContain("Choose an avatar");
  expect(selectionProblem(null, "look_abc", "voice_xyz")).toContain("not loaded");
  expect(selectionProblem({ ...catalog, state: "UNAVAILABLE", avatars: [], note: "no cached catalog" }, "look_abc", "voice_xyz")).toContain("UNAVAILABLE");
  expect(avatarLabel(catalog.avatars[1])).toContain("blocked: MISSING");
  expect(avatarLabel(catalog.avatars[0])).not.toContain("blocked");
});

test("estimateText: per clip and per video; unknown stays unknown", () => {
  const base: PresenterEstimate = { provider_id: "heygen", clips: [{ index: 0, chars: 100, bound_seconds: 60 }], chunk_limit_chars: 2376, cost_note: "PENDING_OWNER: no verified rate", spend_limits: { state: "NONE" }, blockers: [], synthetic: false, per_video_microcredits: null };
  expect(estimateText(base)).toBe("1 clip (≤ 2376 chars each); cost unknown (PENDING_OWNER: no verified rate)");
  expect(estimateText({ ...base, per_clip_max_microcredits: 1_500_000, per_video_microcredits: 3_000_000 })).toBe("1 clip (≤ 2376 chars each); per clip ≤ $1.50; per video ≤ $3.00 worst case");
  expect(estimateText({ ...base, synthetic: true, per_clip_max_microcredits: 60, per_video_microcredits: 120 })).toContain("simulated; no spend");
  expect(estimateText({ ...base, cost_note: "", per_clip_max_microcredits: null, per_video_microcredits: 3_000_000 })).toBe("1 clip (≤ 2376 chars each); per video ≤ $3.00 worst case"); // what a client reads: the sum only
});

test("jobView is deterministic per backend state and never invents success", () => {
  const base = { synthetic: true, failure_code: null, hold_reason: null, cancel_requested_at: null };
  expect(jobView({ ...base, state: "COMPLETED" }).label).toContain("test placeholder");
  expect(jobView({ ...base, synthetic: false, state: "COMPLETED" }).detail).toContain("publish BLOCKED");
  expect(jobView({ ...base, state: "HELD", hold_reason: "AVATAR_CONSENT_MISSING: x" })).toMatchObject({ tone: "warn", detail: "AVATAR_CONSENT_MISSING: x", cancellable: true });
  expect(jobView({ ...base, state: "UNCERTAIN", failure_code: "RENDERER_UNAVAILABLE" }).detail).toContain("never re-sent");
  expect(jobView({ ...base, state: "SUBMITTED", cancel_requested_at: "2026-12-21T00:00:00Z" })).toMatchObject({ cancellable: false });
  expect(jobView({ ...base, state: "SUBMITTED", cancel_requested_at: "2026-12-21T00:00:00Z" }).detail).toContain("may still render and bill");
  for (const s of ["FAILED", "CANCELLED", "COMPLETED"] as const) expect(jobView({ ...base, state: s }).terminal).toBe(true);
  expect(jobView({ ...base, state: "FAILED" }).cancellable).toBe(false);
});

test("costText: unknown stays unknown; synthetic is labelled; real is a worst-case bound", () => {
  expect(costText(null, false, "PENDING_OWNER: no verified rate")).toBe("unknown (PENDING_OWNER: no verified rate)");
  expect(costText(undefined, true)).toBe("unknown");
  expect(costText(60, true)).toContain("test credits (simulated; no spend)");
  expect(costText(3_000_000, false)).toBe("≤ $3.00 worst case (bound × configured rate)");
});

test("jobLinks exist only for stored hashes and use the same-origin proxy", () => {
  expect(jobLinks("brand-a1", { asset_sha256: null, thumbnail_sha256: null, captions_sha256: null })).toEqual({ preview: null, download: null, thumbnail: null, captions: null });
  const l = jobLinks("brand-a1", { asset_sha256: SHA, thumbnail_sha256: SHA, captions_sha256: "not-a-sha" });
  expect(l.preview).toBe(`/api/sandbox/creative/assets/${SHA}/preview?brand_id=brand-a1`);
  expect(l.download).toBe(`/api/sandbox/creative/assets/${SHA}/download?brand_id=brand-a1`);
  expect(l.captions).toBeNull();
});

test("offline demo Studio shows no presenter panel and makes no backend call", async ({ page }) => {
  const calls: string[] = [];
  await page.route("**/api/sandbox/**", (route) => {
    calls.push(route.request().url());
    return route.abort();
  });
  await page.goto("/studio");
  await expect(page.getByTestId("studio-offline")).toBeVisible();
  await expect(page.getByTestId("presenter-panel")).toHaveCount(0);
  expect(calls).toEqual([]);
});
