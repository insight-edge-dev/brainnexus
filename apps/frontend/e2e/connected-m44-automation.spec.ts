/**
 * Mission 44 (beyond RC4): the live view of a run and the workflow editor, against the hermetic fixture backend. A broken
 * connection keeps the last state and goes on by itself; a step says what it received and what it made; one stored run is
 * shown on the drawing. The records themselves are proved by test_m43_executions* and test_m44_execution*.
 */
import { expect, test, type Page } from "@playwright/test";
import { CID, m41Gets, mediaStatus, serveMedia, SLIDE1 } from "./fixtures/m41-backend";
import { CTX_EDITOR, VALID, err, installM37 } from "./fixtures/m37-backend";
import { m38Gets } from "./fixtures/m38-backend";

const T = "2026-12-21T10:00:00.000Z";
const RUN = "0f8b7c1e-1111-4222-8333-444455556666";
const node = (id: string, label: string, state: string, over: Record<string, unknown> = {}) => ({
  assets: 0, attempts: 1, child: null, cost_microcredits: null, duration_ms: state === "completed" ? 4200 : null, finished_at: null, group: null, id, kind: "generation", label, made_with: null, origin: "simulated",
  position: null, preview_sha256: null, reason: null, started_at: T, state, sub: null, ...over,
});
const file = (at: string) => ({ sha256: SLIDE1, mime_type: "image/png", role: "slide_1", synthetic: true, in_content: true, media_status: mediaStatus(), node: at });
const graph = (kind: string, nodes: ReturnType<typeof node>[], edges: [string, string][], over: Record<string, unknown> = {}) => ({
  attempt: 1, automation_id: null, brand_id: "fx-brand-a", client_view: false, content_id: CID, correlation_id: null, costs_visible: false, created_at: T, current: [], duration_ms: 9000,
  edges: edges.map(([source, target]) => ({ source, target, state: "taken" })), error_code: null, files: [file(nodes[0].id)], id: RUN, kind, media_status: mediaStatus(), moving: false, next: [], nodes, origin: "simulated",
  parent: null, production_run_id: RUN, revision: "r1", stalled: false, started_by: null, state: "completed", tenant_id: "fx-client-a", test_run: false, timeline: [], title: "Fixture run", totals: null, updated_at: T, workflow: null, ...over,
});
const inspector = (n: ReturnType<typeof node>, over: Record<string, unknown> = {}) => ({ ...n, purpose: "What it is for", facts: [], checks: [], media: [], stages: [], approval: null, content_id: CID, history: [], ...over });
const step = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`);

test("live view: a broken connection keeps the last state, says so, and goes on by itself", async ({ page }) => {
  let down = false, done = false;
  const nodes = () => [node("script", "Script", "completed"), node("voice", "Voice", done ? "completed" : "running", { made_with: "elevenlabs" })];
  await installM37(page, m41Gets("editor"), (c) =>
    c.path === `executions/production/${RUN}/graph`
      ? down
        ? err(503, "BACKEND_UNAVAILABLE", "the backend is starting again")
        : { body: graph("production", nodes(), [["script", "voice"]], done ? {} : { state: "running", moving: true, current: ["voice"], duration_ms: null }) }
      : undefined,
  );
  await serveMedia(page);
  await page.goto(`/executions/production/${RUN}`);
  await expect(page.getByTestId("ex-now")).toContainText("Working on: Voice (elevenlabs).");
  down = true;
  await expect(page.getByTestId("reconnecting")).toContainText("The connection was interrupted", { timeout: 8000 });
  await expect(page.getByTestId("ex-now")).toContainText("Reconnecting");
  await expect(step(page, "voice")).toBeVisible(); // the last state stays on screen
  down = false;
  done = true;
  await expect(page.getByTestId("reconnecting")).toHaveCount(0, { timeout: 15_000 });
  await expect(page.getByTestId("ex-now")).toContainText("Finished");
});

test("live view: a refusal is no broken connection: it is shown as what it is", async ({ page }) => {
  let refused = false;
  await installM37(page, m41Gets("editor"), (c) =>
    c.path === `executions/production/${RUN}/graph` ? (refused ? err(404, "EXECUTION_NOT_FOUND", "execution not found") : { body: graph("production", [node("script", "Script", "running")], [], { state: "running", moving: true }) }) : undefined,
  );
  await page.goto(`/executions/production/${RUN}`);
  await expect(page.getByTestId("execution")).toBeVisible();
  refused = true;
  await expect(page.getByTestId("execution")).toHaveCount(0, { timeout: 8000 });
  await expect(page.getByTestId("reconnecting")).toHaveCount(0);
});

test("live view: a step shows what it received, from where, and where it goes", async ({ page }) => {
  const nodes = [node("pictures", "Pictures", "completed", { assets: 1 }), node("video", "Video", "completed"), node("review", "Review", "waiting_approval")];
  await installM37(page, {
    ...m41Gets("editor"),
    [`executions/production/${RUN}/graph`]: graph("production", nodes, [["pictures", "video"], ["video", "review"]]),
    [`executions/production/${RUN}/nodes/video`]: inspector(nodes[1]),
    [`executions/production/${RUN}/nodes/pictures`]: inspector(nodes[0], { media: [file("pictures")] }),
  });
  await serveMedia(page);
  await page.goto(`/executions/production/${RUN}`);
  await page.getByTestId("ex-step-list").getByRole("button", { name: /^Video/ }).click();
  const io = page.getByTestId("ex-inspector").getByTestId("step-io");
  await expect(io.getByTestId("step-input")).toContainText("1 file");
  await expect(io).toContainText("Review");
  await io.getByRole("button", { name: "Pictures" }).click();
  await expect(page.getByTestId("ex-inspector")).toHaveAttribute("data-node", "pictures");
  await expect(page.getByTestId("ex-inspector").getByTestId("step-io")).toContainText("the run starts here");
  await expect(page.getByTestId("ex-step-files")).toBeVisible();
});

test("editor: one stored run on the drawing; the chosen step shows its input, files and findings of that run", async ({ page }, info) => {
  const nodes = [node("manual_trigger_0", "Manual trigger", "completed"), node("research_1", "Research", "completed", { assets: 1 }), node("central_brain_2", "Central Brain planning", "failed", { reason: "No approved knowledge on this topic." })];
  const row = { kind: "automation", id: RUN, brand_id: "fx-brand-a", title: "Fixture run", workflow: null, automation_id: "fx-auto-1", trigger: "test", state: "failed", stored_status: null, error_code: null, attempt: 1, created_at: T, updated_at: T, duration_ms: 9000, correlation_id: null, test_run: true, parent: null, origin: "simulated", published_externally: false };
  const log = await installM37(page, {
    ...m38Gets(CTX_EDITOR),
    executions: { items: [row], next_cursor: null, counts: [] },
    [`executions/automation/${RUN}/graph`]: graph("automation", nodes, [["manual_trigger_0", "research_1"], ["research_1", "central_brain_2"]], { state: "failed", files: [file("research_1")] }),
    [`executions/automation/${RUN}/nodes/central_brain_2`]: inspector(nodes[2], { facts: [{ name: "topic", value: "What is a pip" }] }),
    [`executions/automation/${RUN}/nodes/research_1`]: inspector(nodes[1], { media: [file("research_1")] }),
  }, (c) => (c.path === "automations/validate" ? { body: VALID } : undefined));
  await serveMedia(page);
  await page.goto("/automations/fx-auto-1/editor");
  await expect(page.getByTestId("flow-node")).toHaveCount(7);
  await expect(page.locator('[data-testid="flow-node"][data-state="failed"]')).toHaveCount(0); // the drawing alone has no states
  await page.getByTestId("editor-run-select").selectOption(RUN);
  const last = await page.locator(".react-flow__node").evaluateAll((all) => all.map((n) => n.getAttribute("data-id")));
  const brain = last.find((x) => x?.startsWith("central_brain"))!;
  await expect(page.locator('[data-testid="flow-node"][data-state="failed"]')).toHaveCount(1);
  await step(page, brain).click();
  const record = page.getByTestId("node-run");
  await expect(record).toHaveAttribute("data-state", "failed");
  await expect(record).toContainText("No approved knowledge on this topic.");
  await expect(record).toContainText("What is a pip");
  await expect(record.getByTestId("step-input")).toContainText("1 file");
  await expect(page.getByTestId("node-data")).toContainText("It gives");
  await page.screenshot({ path: info.outputPath("editor-run.png"), fullPage: true });
  await page.locator(".react-flow__node").last().click();
  await expect(record).toContainText("not part of the shown run");
  await expect(page.getByTestId("editor-run-open")).toHaveAttribute("href", `/executions/automation/${RUN}`);
  await page.getByTestId("editor-run-select").selectOption("");
  await expect(page.locator('[data-testid="flow-node"][data-state="failed"]')).toHaveCount(0);
  expect(log.calls.filter((c) => c.method === "POST" && !c.path.endsWith("validate"))).toEqual([]); // looking changes nothing
});
