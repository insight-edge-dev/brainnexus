/**
 * Final mission FM-6 offline checks. No test talks to the backend.
 */
import { expect, test, type Page } from "@playwright/test";
import { contentRange, parseRange, proxyRange } from "../src/lib/http-range";
import { ROLE_REQUIREMENTS, roleBlock } from "../src/lib/roles";
import { EMPTY_REGISTRY_DRAFT, registryBody, registryDraftErrors, reviewBlock, type RegistryDraft } from "../src/lib/registries-client";
import { fxBody, fxErrors, invoiceBody, invoiceErrors, rateErrors, type FxDraft, type InvoiceDraft, type RateDraft } from "../src/lib/usage-evidence";
import { EVIDENCE_WORKFLOWS, parseRunInput, readActivity } from "../src/lib/runs-client";
import type { RegistryEntryView } from "../src/contracts/generated";

async function noBackend(page: Page): Promise<string[]> {
  const calls: string[] = [];
  for (const glob of ["**/api/sandbox/**", "**/api/auth/**"]) {
    await page.route(glob, (route) => {
      calls.push(route.request().url());
      return route.abort();
    });
  }
  return calls;
}

test("parseRange: single ranges, suffix, open-ended, clamping, unsatisfiable, ignored forms", () => {
  expect(parseRange(null, 100)).toBeNull();
  expect(parseRange("bytes=0-9", 100)).toEqual({ start: 0, end: 9 });
  expect(parseRange("bytes=90-", 100)).toEqual({ start: 90, end: 99 });
  expect(parseRange("bytes=-10", 100)).toEqual({ start: 90, end: 99 });
  expect(parseRange("bytes=-500", 100)).toEqual({ start: 0, end: 99 });
  expect(parseRange("bytes=50-5000", 100)).toEqual({ start: 50, end: 99 });
  expect(parseRange("bytes=100-", 100)).toBe("unsatisfiable");
  expect(parseRange("bytes=-0", 100)).toBe("unsatisfiable");
  expect(parseRange("bytes=0-0", 0)).toBe("unsatisfiable");
  expect(parseRange("bytes=9-3", 100)).toBeNull();
  expect(parseRange("bytes=0-1,5-6", 100)).toBeNull();
  expect(parseRange("bytes=-", 100)).toBeNull();
  expect(parseRange("items=0-1", 100)).toBeNull();
  expect(parseRange("bytes=1234567890123456-", 100)).toBeNull();
  expect(contentRange({ start: 0, end: 9 }, 100)).toBe("bytes 0-9/100");
  expect(contentRange("unsatisfiable", 100)).toBe("bytes */100");
});

test("proxyRange: backend 206/416 passed through; a full 200 is sliced; malformed upstream Content-Range not trusted", () => {
  const data = new Uint8Array([...Array(20).keys()]).buffer;
  expect(proxyRange(206, "bytes 0-4/20", data.slice(0, 5), "bytes=0-4")).toMatchObject({ status: 206, contentRange: "bytes 0-4/20" });
  expect(proxyRange(416, "bytes */20", new ArrayBuffer(0), "bytes=30-")).toMatchObject({ status: 416, body: null, contentRange: "bytes */20" });
  const sliced = proxyRange(200, null, data, "bytes=5-9");
  expect(sliced.status).toBe(206);
  expect(sliced.contentRange).toBe("bytes 5-9/20");
  expect([...new Uint8Array(sliced.body as ArrayBuffer)]).toEqual([5, 6, 7, 8, 9]);
  expect(proxyRange(200, null, data, "bytes=20-")).toMatchObject({ status: 416, contentRange: "bytes */20" });
  expect(proxyRange(200, null, data, null)).toMatchObject({ status: 200 });
  expect(proxyRange(404, null, data, "bytes=0-1")).toMatchObject({ status: 404 });
  // a 206 with a header-injection attempt is not echoed
  expect(proxyRange(206, "bytes 0-4/20\r\nSet-Cookie: x=1", data, "bytes=0-4").contentRange).toBeUndefined();
});

test("roleBlock: unknown roles never block; a missing role gives the exact reason; any listed role allows", () => {
  expect(roleBlock(null, ROLE_REQUIREMENTS.usageEvidence)).toBeNull();
  expect(roleBlock(["brand_editor"], ROLE_REQUIREMENTS.usageEvidence)).toBeNull();
  expect(roleBlock(["publisher"], ROLE_REQUIREMENTS.registryAuthor)).toBeNull();
  const r = roleBlock(["viewer"], ROLE_REQUIREMENTS.registryReviewer);
  expect(r).toContain("needs this role: Approver"); // in words, not in the names of the backend (Mission 45)
  expect(r).toContain("You have: Viewer");
  expect(roleBlock([], ROLE_REQUIREMENTS.usageEvidence)).toContain("You have: No role");
});

const REG: RegistryDraft = { ...EMPTY_REGISTRY_DRAFT, registry: "consent", action: "RECORD", subject: "list-1", basis: "contract", purpose: "service updates", regulated: false, linksAllowed: false, note: "" };

test("registries: validation mirrors store.validate; bodies carry only the registry's fields; review blocks", () => {
  expect(registryDraftErrors(REG)).toEqual([]);
  expect(registryDraftErrors({ ...REG, basis: "x" }).join()).toContain("Basis");
  expect(registryDraftErrors({ ...REG, subject: " " }).join()).toContain("required");
  expect(registryDraftErrors({ ...REG, registry: "destination", subject: "http://example.org/x" }).join()).toContain("https URL");
  expect(registryDraftErrors({ ...REG, registry: "destination", subject: "https://u:p@example.org/x" }).join()).toContain("without credentials");
  expect(registryDraftErrors({ ...REG, registry: "destination", subject: "https://example.org/x" })).toEqual([]);
  expect(registryDraftErrors({ ...REG, registry: "link_rule", subject: "WhatsApp" }).join()).toContain("platform id");
  expect(registryDraftErrors({ ...REG, action: "REVOKE", basis: "", purpose: "" })).toEqual([]);
  expect(registryDraftErrors({ ...REG, note: "ab" }).join()).toContain("Note");
  expect(registryBody(REG, "b1")).toEqual({ subject_key: "list-1", action: "RECORD", value: { basis: "contract", purpose: "service updates" }, brand_id: "b1", note: null });
  expect(registryBody({ ...REG, action: "REVOKE" }, "").value).toEqual({});
  // a page may say what it is for; without that only the tick is sent
  expect(registryBody({ ...REG, registry: "destination", subject: "https://e.org", regulated: true }, "b").value).toEqual({ regulated: true, purpose: "service updates" });
  expect(registryBody({ ...REG, registry: "destination", subject: "https://e.org", regulated: true, purpose: " " }, "b").value).toEqual({ regulated: true });
  expect(registryBody({ ...REG, registry: "link_rule", subject: "whatsapp", linksAllowed: true }, "b").value).toEqual({ links_allowed: true });
  const e: RegistryEntryView = { entry_id: "e1", registry: "consent", subject_key: "s", action: "RECORD", value: {}, author_id: "alice", author_role: "brand_editor", synthetic: false, entry_sha256: "0".repeat(64), created_at: "2026-12-20T00:00:00.000Z", status: "PENDING_REVIEW", may_decide: true, why_not: null };
  expect(reviewBlock(e, null)).toBeNull();
  expect(reviewBlock({ ...e, may_decide: false, why_not: "OWN_WORK" }, null)).toContain("another approver"); // the server knows both accounts of a person
  expect(reviewBlock({ ...e, may_decide: false, why_not: "ROLE" }, "Approver needed")).toBe("Approver needed");
  expect(reviewBlock({ ...e, may_decide: false, why_not: "ROLE" }, null)).toContain("does not accept");
  expect(reviewBlock({ ...e, synthetic: true }, null)).toContain("fixture");
  expect(reviewBlock({ ...e, action: "REVOKE" }, null)).toContain("not reviewed");
  expect(reviewBlock({ ...e, review: { decision: "APPROVED", reviewer_id: "carol", reviewed_at: "2026-12-20T00:00:00.000Z" } }, null)).toContain("approved");
});

test("usage evidence: rate card / FX / invoice validation mirrors the request models and router refusals", () => {
  const rate: RateDraft = { rateCardId: "rc-1", providerId: "mock-llm", meter: "input_tokens", unit: "token", version: "1", rate: "0.5", currency: "USD", effectiveFrom: "2026-12-01T00:00:00.000Z", source: "SYNTHETIC", sourceRef: "fixture", synthetic: true };
  expect(rateErrors(rate)).toEqual([]);
  expect(rateErrors({ ...rate, synthetic: false }).join()).toContain("marked as test data");
  expect(rateErrors({ ...rate, version: "0" }).join()).toContain("Version");
  expect(rateErrors({ ...rate, currency: "usd" }).join()).toContain("Currency");
  expect(rateErrors({ ...rate, effectiveFrom: "2026-12-01" }).join()).toContain("UTC timestamp");
  const fx: FxDraft = { fromCurrency: "USD", rate: "83.25", asOf: "2026-12-01T00:00:00.000Z", source: "RECORDED", sourceRef: "bank statement 12", synthetic: false };
  expect(fxErrors(fx)).toEqual([]);
  expect(fxErrors({ ...fx, rate: "0" }).join()).toContain("greater than 0");
  expect(fxErrors({ ...fx, rate: "" }).join()).toContain("greater than 0");
  expect(fxErrors({ ...fx, sourceRef: "x" }).join()).toContain("Source reference");
  expect(fxBody(fx)).toEqual({ from_currency: "USD", rate: "83.25", as_of: "2026-12-01T00:00:00.000Z", source: "RECORDED", source_ref: "bank statement 12", synthetic: false });
  const inv: InvoiceDraft = { providerId: "p", invoiceId: "i-1", lineId: "l-1", meter: "m", quantity: "", amount: "-1.5", currency: "USD", periodStart: "2026-12-01T00:00:00.000Z", periodEnd: "2026-12-31T00:00:00.000Z", revision: "1", source: "SYNTHETIC", synthetic: true };
  expect(invoiceErrors(inv)).toEqual([]);
  expect(invoiceBody(inv).quantity).toBeNull(); // blank stays Unknown, never 0
  expect(invoiceBody(inv).amount).toBe("-1.5");
  expect(invoiceErrors({ ...inv, periodEnd: inv.periodStart }).join()).toContain("after period start");
  expect(invoiceErrors({ ...inv, quantity: "-1" }).join()).toContain("Quantity");
  expect(invoiceErrors({ ...inv, revision: "1001" }).join()).toContain("Revision");
});

test("readActivity: active role/capability while running, output field names only, reservations, approval, holds", () => {
  const plan = { workflow_id: "W01", steps: [{ step_id: "s1", role_id: "A03", capability_id: "C010" }, { step_id: "s2", role_id: "A05", capability_id: "C020" }], approval: { level: "sandbox_review", approver_role: "sandbox_approver", reasons: [] } };
  const running = readActivity({ status: "RUNNING", plan, steps: [{ step_id: "s1", role_id: "A03", capability_id: "C010", status: "SUCCEEDED", tools_used: ["kb.search"], output: { draft: "secret text", claims: [] }, reservation_id: "res-123456789", confidence: 0.7, evidence_ids: ["e1"] }], result: null, failure: null, approval_id: null });
  expect(running.active).toEqual({ step_id: "s2", role_id: "A05", capability_id: "C020", index: 2, total: 2 });
  expect(running.steps[0].output_fields).toEqual(["draft", "claims"]);
  expect(JSON.stringify(running)).not.toContain("secret text");
  expect(running.reservations).toEqual(["res-123456789"]);
  expect(running.approval).toContain("not yet requested");
  const held = readActivity({ status: "AWAITING_APPROVAL", plan, steps: [], result: { holds: ["h1"], gates_pending: ["T47"] }, failure: null, approval_id: "12345678-aaaa-bbbb-cccc-1234567890ab" });
  expect(held.active).toBeNull();
  expect(held.approval).toContain("sandbox_approver");
  expect(held.held).toEqual(["Hold: h1", "Gate pending: T47"]);
});

test("offline /runs: the execution explains what the AI did, why it is held and where budget lives; no backend call", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/runs");
  await page.getByTestId("runs-brain-toggle").click();
  const a = page.getByTestId("ai-activity");
  await expect(a).toBeVisible({ timeout: 15_000 });
  await expect(a).toHaveAttribute("data-active", "NONE");
  await expect(a.getByTestId("ai-activity-now")).toContainText("Not running");
  await expect(a.getByTestId("ai-activity-output")).toContainText("Draft (sample)");
  await expect(a.getByTestId("ai-activity-held")).toContainText("Hold: sample hold");
  await expect(a.getByTestId("ai-activity-budget").getByRole("link", { name: /Spend/ })).toHaveAttribute("href", "/spend");
  expect(calls).toEqual([]);
});

test("offline /usage: rate-card, FX and invoice forms validate and stay disabled with the reason", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/usage");
  for (const id of ["w29-rate-form", "w29-fx-form", "w29-invoice-form"]) {
    const f = page.getByTestId(id);
    await expect(f).toBeVisible({ timeout: 15_000 });
    await expect(f.getByTestId(`${id}-submit`)).toBeDisabled();
    await expect(f.getByTestId(`${id}-block`)).toContainText("Offline Demo Mode");
  }
  const fx = page.getByTestId("w29-fx-form");
  await expect(fx.getByTestId("w29-fx-form-errors")).toContainText("greater than 0");
  await fx.getByTestId("w29-fx-form-rate").fill("83.1");
  await expect(fx.getByTestId("w29-fx-form-errors")).toHaveCount(0);
  // Mission 45: only examples are entered here; a real rate needs two platform administrators, and the server refuses it at this place
  for (const id of ["w29-rate-form", "w29-fx-form"]) {
    await expect(page.getByTestId(`${id}-synthetic`)).toHaveCount(0);
    await expect(page.getByTestId(id)).toContainText("Supplier rates");
  }
  expect(calls).toEqual([]);
});

test("offline /policy: registries panel validates per registry, explains the review rule, submit disabled", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/policy");
  const p = page.getByTestId("registries-panel");
  await expect(p).toBeVisible({ timeout: 15_000 });
  await expect(p.getByTestId("registry-submit")).toBeDisabled();
  await expect(p.getByTestId("registry-submit-block")).toContainText("not possible in the offline demonstration");
  await expect(p.getByTestId("registry-errors")).toContainText("Subject key is required");
  await p.getByTestId("registry-tab-destination").click();
  await expect(p.getByTestId("registry-form")).toHaveAttribute("data-registry", "destination");
  await p.getByTestId("registry-subject").fill("http://example.org");
  await expect(p.getByTestId("registry-errors")).toContainText("https URL");
  await p.getByTestId("registry-subject").fill("https://example.org/landing");
  await expect(p.getByTestId("registry-errors")).toHaveCount(0);
  await expect(p.getByRole("button", { name: /approve/i })).toHaveCount(0);
  expect(calls).toEqual([]);
});

test("offline /media: templates, retention and renderer capabilities state honestly that they need the backend", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/media");
  const c = page.getByTestId("media-catalog");
  await expect(c).toBeVisible({ timeout: 15_000 });
  for (const id of ["media-templates-state", "media-retention-state", "media-caps-state"]) await expect(c.getByTestId(id)).toContainText("not available in Offline Demo Mode");
  expect(calls).toEqual([]);
});

test("W25 launch-readiness is offered on /runs (contract endpoint) and needs launch_lanes; start disabled offline", async ({ page }) => {
  expect(EVIDENCE_WORKFLOWS.find((w) => w.id === "W25")?.prefix).toBe("launch-readiness");
  const bad = parseRunInput("W25", "{}");
  expect(bad.ok).toBe(false);
  expect(parseRunInput("W25", '{"launch_lanes": []}').ok).toBe(true);
  const calls = await noBackend(page);
  await page.goto("/runs");
  await page.getByTestId("evidence-workflow-select").selectOption("W25");
  await expect(page.getByTestId("evidence-form")).toHaveAttribute("data-workflow", "W25");
  await expect(page.getByTestId("evidence-submit")).toBeDisabled();
  expect(calls).toEqual([]);
});

test("offline /approvals: no approve button is ever enabled without a backend to record the decision", async ({ page }) => {
  await page.goto("/approvals");
  const buttons = page.getByTestId("approve-button");
  await expect(buttons.first()).toBeVisible({ timeout: 15_000 });
  for (const b of await buttons.all()) await expect(b).toBeDisabled();
});

// ---- FM-6 pass 2 ----
import { provenanceOrigin, recoveryBlock } from "../src/lib/production-client";
import { MOCK_PRODUCTION_RUN } from "../src/mock/production";
import { EMPTY_POST, commentRows, figureRows, postContent, postErrors, quotaOps } from "../src/lib/platform-forms";
import { parseCredentialRefs, parseObject, DISPATCH_BLOCKER } from "../src/lib/platforms-client";
import { MEDIA_OPS, placeholderErrors, readLoudness, resultKind } from "../src/lib/media-tools";
import { opaqueFor } from "../src/lib/sandbox-client";
import { validateWire } from "../src/contracts/validate";

test("production: recovery reasons mirror production_b9c.recover; stage origin read as recorded", () => {
  const run = { ...MOCK_PRODUCTION_RUN };
  expect(recoveryBlock(run, "sample-actor", true)).toContain("Offline");
  expect(recoveryBlock(run, "sample-actor", false)).toContain("can be repaired");
  const failed = { ...run, status: "FAILED", activity: { ...run.activity, recovery_endpoint: "POST /sandbox/v1/production/runs/x/recovery" } };
  expect(recoveryBlock(failed, "someone-else", false)).toContain("can ask for recovery");
  expect(recoveryBlock(failed, "sample-actor", false)).toBeNull();
  expect(recoveryBlock({ ...failed, activity: { ...failed.activity, recovery_endpoint: null } }, "sample-actor", false)).toContain("NO_RECOVERY_SUBJECT");
  expect(provenanceOrigin({ provenance: { kind: "real", origin: "model", answer_source: "knowledge", ai_generated: true } })).toEqual({ origin: "model", answer_source: "knowledge", ai_generated: true });
  expect(provenanceOrigin({ provenance: {} })).toEqual({ origin: null, answer_source: null, ai_generated: false });
  expect(validateWire(MOCK_PRODUCTION_RUN, "$", opaqueFor("production/runs/x")).ok).toBe(true);
});

test("offline /production: the run explains phase, roles, output origin, required action, budget and model authority", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/production");
  const run = page.getByTestId("production-run");
  await run.getByTestId("production-run-toggle").click();
  const a = run.getByTestId("production-activity");
  await expect(a).toHaveAttribute("data-phase", "waiting_for_human");
  await expect(a.getByTestId("production-activity-output")).toContainText("not AI-generated");
  await expect(a.getByTestId("production-activity-action").getByRole("link", { name: "Open Approvals" })).toHaveAttribute("href", "/approvals");
  await expect(a.getByTestId("production-activity-budget")).toHaveAttribute("data-real-authorized", "false");
  await expect(a.getByTestId("production-activity-authority")).toHaveAttribute("data-any", "false");
  await expect(run.getByTestId("production-recovery")).toHaveCount(0); // AWAITING_APPROVAL: not recoverable, no dead button
  expect(calls).toEqual([]);
});

test("platforms helpers: vault reference names only, quota lines, JSON objects; dispatch blocker text", () => {
  expect(parseCredentialRefs("access_token=vault://sandbox/t/b/yt/token").ok).toBe(true);
  const secret = parseCredentialRefs("access_token=ya29.secretvalue");
  expect(secret.ok).toBe(false);
  expect(!secret.ok && secret.error).toContain("vault://");
  expect(parseCredentialRefs("a=vault://x\na=vault://y").ok).toBe(false);
  const day = { day: "2026-12-22", uploads: "2", covers: "1", captions: "0" };
  expect(quotaOps(day).ops.map((o) => o.method)).toEqual(["videos.insert", "videos.insert", "thumbnails.set"]);
  expect(quotaOps({ ...day, day: "tomorrow" }).error).toBeTruthy();
  expect(quotaOps({ ...day, uploads: "-1" }).error).toBeTruthy();
  expect(quotaOps({ ...day, uploads: "0", covers: "0" }).error).toBeTruthy();
  expect(figureRows([{ metric: "views", value: "", definition: "plays" }])).toEqual({ errors: [], rows: [{ metric: "views", value: null, definition: "plays" }] });
  expect(figureRows([{ metric: "views", value: "many", definition: "" }]).errors).toHaveLength(2);
  expect(commentRows([{ kind: "question", text: " ", count: "0" }]).errors).toHaveLength(2);
  expect(postErrors("youtube", EMPTY_POST)).toHaveLength(1);
  expect(postContent("youtube", { ...EMPTY_POST, title: " A ", tags: "x, ,y" })).toMatchObject({ title: "A", tags: ["x", "y"], privacy_status: "private" });
  expect(postContent("whatsapp", { ...EMPTY_POST, text: "Hi", media: "image" }, "a".repeat(64))).toEqual({ text: "Hi", media_type: "image", media_sha256: "a".repeat(64) });
  expect(parseObject("[1]", "Content").ok).toBe(false);
  expect(DISPATCH_BLOCKER).toContain("Nothing is sent from here.");
});

test("offline /platforms: connector operations explain they need the backend and that dispatch is always refused", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/platforms");
  await expect(page.getByTestId("platform-ops-offline")).toContainText("Nothing is sent from here. Publish by hand");
  expect(calls).toEqual([]);
});

test("media tools: every op has a contract path and a JSON sample; placeholders block; loudness and result kinds", () => {
  expect(MEDIA_OPS.map((o) => o.path)).toEqual(expect.arrayContaining(["creative/composition", "creative/transform", "creative/render/w06", "creative/render/w10", "creative/render/thumbnail/compose", "creative/render/thumbnail/concepts", "creative/subtitles", "creative/subtitles/sync", "creative/qa/encoding", "creative/qa/audio", "creative/localize", "creative/audio/clearance", "creative/render/delivery", "creative/lifecycle/sweep", "creative/lifecycle/expire"]));
  for (const o of MEDIA_OPS) expect(o.sample("b1").brand_id).toBe("b1");
  expect(placeholderErrors(JSON.stringify(MEDIA_OPS.find((o) => o.id === "qa-audio")!.sample("b")))).toHaveLength(1);
  expect(placeholderErrors(JSON.stringify(MEDIA_OPS.find((o) => o.id === "w06")!.sample("b")))).toHaveLength(0);
  expect(readLoudness({ output: { loudness: { integrated_lufs: -18.2, loudness_range_lu: 4, true_peak_dbtp: -2, target_lufs: -16, within_target: false, findings: ["quieter than target"], target_status: "SANDBOX_ASSUMPTION_PENDING_OWNER" } } })?.within_target).toBe(false);
  expect(readLoudness({ output: { loudness: null } })).toBeNull();
  expect(resultKind({ capability: "audio_qa", runs: [] })).toBe("capability");
  expect(resultKind({ kind: "thumbnail", status: "RENDERED" })).toBe("bundle");
  expect(resultKind({ in_sync: true })).toBe("sync");
  expect(resultKind({ expired: 0 })).toBe("sweep");
  // capability-run outputs and manifests are opaque payloads; envelope keys are still checked
  expect(validateWire({ runs: [{ output: { "Weird-Key": 1 } }], manifest: { "X": 1 } }, "$", opaqueFor("creative/qa/audio")).ok).toBe(true);
  expect(validateWire({ BadKey: 1 }, "$", opaqueFor("creative/qa/audio")).ok).toBe(false);
});

test("offline /media: tools stay editable, run/upload disabled with the reason; no backend call", async ({ page }) => {
  const calls = await noBackend(page);
  await page.goto("/media");
  const t = page.getByTestId("media-tools");
  await expect(t).toBeVisible({ timeout: 15_000 });
  await expect(t.getByTestId("media-tool-run")).toBeDisabled();
  await expect(t.getByTestId("media-tool-offline")).toContainText("not possible in the offline demonstration");
  await t.getByTestId("media-tool-op").selectOption("qa-audio");
  await expect(t.getByTestId("media-tool-note")).toContainText("loudness");
  await expect(t.getByTestId("media-tool-errors")).toContainText("placeholder");
  await t.getByTestId("media-tool-body").fill("{not json");
  await expect(t.getByTestId("media-tool-errors")).toContainText("Request is not readable");
  await expect(t.getByTestId("media-upload-offline")).toBeVisible();
  expect(calls).toEqual([]);
});
