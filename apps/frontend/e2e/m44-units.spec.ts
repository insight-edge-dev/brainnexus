/**
 * Mission 44 (beyond RC4): pure checks of the live view, the shared viewer, the client's content settings, the workflow
 * editor's undo and problem texts, and the owner decision list. No server.
 */
import { expect, test } from "@playwright/test";
import { captionFile, toVtt } from "../src/lib/captions";
import { emptyHistory, MERGE_MS, record, redo, undo } from "../src/lib/editor-history";
import { fieldIssue, issueText, sideBySide } from "../src/lib/editor-issues";
import { ranTogether, stepTime } from "../src/lib/executions-client";
import type { Catalog, Definition } from "../src/lib/multiclient-client";
import { isOpen, readTestMode, type TestMode } from "../src/lib/owner-decisions-client";
import { consentText, toggleMay, webUrl } from "../src/lib/provider-selection-client";
import { viewingOrder } from "../src/lib/run-files";
import { opaqueFor, SandboxApiError } from "../src/lib/sandbox-client";
import { validateWire } from "../src/contracts/validate";
import { CATALOG } from "./fixtures/m37-backend";

const catalog = CATALOG as unknown as Catalog;
const graph = (nodes: string[], edges: [string, string][]) => ({ nodes: nodes.map((id, i) => ({ id, type: i ? "research" : "manual_trigger", config: {} })), edges: edges.map(([from, to]) => ({ from, to })), settings: {} }) as unknown as Definition;

test("undo and redo: typing in one field is one change, a new change ends the redo line", () => {
  let h = emptyHistory<string>();
  h = record(h, "", "topic", 0);
  h = record(h, "a", "topic", 100);
  h = record(h, "ab", "topic", 200);
  expect(h.past).toEqual([""]);
  h = record(h, "abc", "topic", 200 + MERGE_MS); // a pause makes a new change
  h = record(h, "abcd", null, 210 + MERGE_MS); // removing a step never joins
  expect(h.past).toEqual(["", "abc", "abcd"]);
  const back = undo(h, "now")!;
  expect(back.value).toBe("abcd");
  expect(redo(back.h, back.value)!.value).toBe("now");
  expect(record(back.h, back.value, "x", 1).future).toEqual([]);
  expect(undo(emptyHistory(), "x")).toBeNull();
  expect(redo(emptyHistory(), "x")).toBeNull();
});

test("a problem is said in plain words, with the names people see; an unknown code keeps the backend's text", () => {
  const label = catalog.nodes.find((n) => n.type === "quality_assurance")!.label;
  expect(issueText(catalog, { code: "MANDATORY_CONTROL_MISSING", message: "quality_assurance is mandatory and cannot be removed", node: null })).toContain(`“${label}” is missing`);
  expect(issueText(catalog, { code: "CONTROL_BYPASSED", message: "every path into human_approval must pass quality_assurance", node: "x" })).toContain(`without “${label}”`);
  expect(issueText(catalog, { code: "UNREACHABLE_NODE", message: "every non-trigger node needs an input", node: "x" })).toContain("Connect an earlier step");
  expect(issueText(catalog, { code: "NEW_RULE", message: "quality_assurance came too late", node: "x" })).toBe(`${label} came too late`.replace(/^./, (c) => c.toUpperCase()));
  const bad = [{ code: "NODE_CONFIG_INVALID", message: "tone: Input should be 'friendly'; max_words: Input should be less than 500", node: "x" }];
  expect(fieldIssue(bad, "max_words")).toBe("Input should be less than 500");
  expect(fieldIssue(bad, "words")).toBeNull();
});

test("steps are side by side only when no path connects them", () => {
  const m = sideBySide(catalog, graph(["a", "b", "c", "d", "loose", "after"], [["a", "b"], ["a", "c"], ["b", "d"], ["c", "d"], ["loose", "after"]]));
  expect(m.get("b")).toEqual(["c"]);
  expect(m.get("a")).toEqual([]);
  expect(m.get("d")).toEqual([]);
  expect([m.get("loose"), m.get("after")]).toEqual([undefined, undefined]); // the trigger does not lead there
});

test("the live view says how long a step works, and which steps really overlapped", () => {
  const t0 = Date.parse("2026-12-25T10:00:00Z");
  expect(stepTime({ state: "running", started_at: "2026-12-25T10:00:00Z", duration_ms: null }, t0 + 2500)).toBe("2.0 s");
  expect(stepTime({ state: "running", started_at: "2026-12-25T10:00:00Z", duration_ms: null }, null)).toBeNull();
  expect(stepTime({ state: "completed", started_at: null, duration_ms: null }, t0)).toBeNull(); // never invented
  const n = (id: string, a: string, b: string | null, state = "completed") => ({ id, started_at: `2026-12-25T10:00:${a}Z`, finished_at: b && `2026-12-25T10:00:${b}Z`, state });
  expect(ranTogether([n("a", "00", "10"), n("b", "05", "15"), n("c", "10", "20"), n("d", "12", null, "running")], "b")).toEqual(["a", "c", "d"]);
  expect(ranTogether([n("a", "00", "10"), n("c", "10", "20")], "a")).toEqual([]);
});

test("previews start with what a person can see; captions become WebVTT", () => {
  const f = (mime_type: string) => ({ mime_type, role: null });
  expect(viewingOrder([f("application/json"), f("image/png"), f("application/octet-stream")])[0]).toEqual(f("image/png"));
  const vtt = toVtt("1\r\n00:00:01,500 --> 00:00:02,000\r\nHello, you\r\n");
  expect(vtt.startsWith("WEBVTT")).toBe(true);
  expect(vtt).toContain("00:00:01.500 --> 00:00:02.000");
  expect(vtt).toContain("Hello, you");
  expect(captionFile([f("image/png")])).toBeNull();
});

test("content settings: ticking options, safe sample addresses and consent in words", () => {
  const one = toggleMay({}, "avatar", "a1");
  expect(one).toEqual({ avatar: ["a1"] });
  expect(toggleMay(one, "avatar", "a1")).toEqual({});
  expect(webUrl("https://files.example/x.mp4")).toBe("https://files.example/x.mp4");
  for (const bad of ["javascript:alert(1)", "data:text/html,x", "http://plain.example/x", "", null]) expect(webUrl(bad)).toBeNull();
  expect(consentText({ status: "SOMETHING_NEW", expires_on: null })).toContain("has not recorded"); // an unknown state is never consent
  expect(consentText({ status: "IN_FORCE", expires_on: null })).not.toContain("has not recorded");
});

test("owner decisions: 'later' stays open; a missing development test is not an error, a failure is", async () => {
  const d = (outcome: string) => ({ recordable: true, decision: { outcome } }) as never;
  expect([isOpen({ recordable: true, decision: null }), isOpen(d("later")), isOpen(d("other")), isOpen({ recordable: false, decision: null })]).toEqual([true, true, false, false]);
  const gone = new SandboxApiError("Not Found", 404, "HTTP_404", null, false);
  expect(await readTestMode(async () => ["a"], async () => Promise.reject(gone))).toEqual({ status: null });
  await expect(readTestMode(async () => ["a"], async () => Promise.reject(new SandboxApiError("no", 403, "PLATFORM_ADMIN_REQUIRED", null, false)))).rejects.toThrow();
  const s = (available_here: boolean, mode: string) => ({ available_here, mode, providers: [] }) as unknown as TestMode;
  expect((await readTestMode(async () => ["a", "b"], async (t) => s(t === "b", t))).status!.mode).toBe("b");
  expect((await readTestMode(async () => ["a", "b"], async (t) => s(false, t))).status!.mode).toBe("a");
});

test("the provider settings' plain times pass, and nothing else on those pages is let through", () => {
  const micro = { items: [{ updated_at: "2026-12-25T09:13:09.727010Z" }] };
  for (const path of ["platform/provider-selections", "platform/provider-selections/presenters?tenant_id=a", "provider-options"]) expect(validateWire(micro, "$", opaqueFor(path)).ok).toBe(true);
  expect(validateWire({ items: [{ signed_at: "2026-12-25T09:13:09.727010Z" }] }, "$", opaqueFor("provider-options")).ok).toBe(false);
  expect(validateWire({ items: [{ updatedAt: "x" }] }, "$", opaqueFor("provider-options")).ok).toBe(false);
  expect(validateWire(micro, "$", opaqueFor("platform/clients")).ok).toBe(false);
  expect(validateWire(micro, "$", opaqueFor("provider-options-other")).ok).toBe(false);
});
