/**
 * Mission 43 (PROPOSED beyond RC4; sandbox, pre-T00): the visual workflow editor on the shared canvas, against the
 * hermetic fixture backend: palette search and drag, nodes with their own editor, compare / restore / test / duplicate.
 * What the nodes do is proved by the backend tests (test_m43_workflow_editor*).
 */
import { expect, test, type Page } from "@playwright/test";
import { CATALOG, CTX_EDITOR, CTX_VIEWER, VALID, automation, installM37, m37Gets, posts, run, type Call, type Reply } from "./fixtures/m37-backend";
import { m38Gets } from "./fixtures/m38-backend";

const OTHER = "11111111-1111-4111-8111-111111111111";
const obj = (properties: Record<string, unknown>) => ({ type: "object", additionalProperties: false, properties });
const base = { operation: null, calls_provider: false, mandatory: false };
const NODES = [
  ...CATALOG.nodes.map((n) => (n.type === "research" ? { ...n, accepts: [...n.accepts, "conditional_branch"], executes: "The production run's research stage, on approved stored sources.", execution: "production.stage.research", when: "run" } : n)),
  { ...base, type: "conditional_branch", category: "intelligence", label: "Conditional branch", accepts: ["manual_trigger", "schedule_trigger"], max_count: 1, when: "create", execution: "automation.routing", executes: "The first matching rule decides.", config_schema: obj({ rules: { type: "array", items: { $ref: "#/$defs/RoutingRule" }, title: "Rules" } }) },
  { ...base, type: "sub_workflow", category: "delivery", label: "Start another automation", accepts: ["quality_assurance"], max_count: 3, when: "after", execution: "automation.child_run (Temporal)", executes: "Starts one run of another active, approved automation of this brand.", config_schema: obj({ automation_id: { type: "string", title: "Automation Id" }, topic: { type: "string", enum: ["same", "own"], default: "same", title: "Topic" } }) },
];

function gets(ctx: Parameters<typeof m37Gets>[0]) {
  return {
    ...m38Gets(ctx),
    "automations/catalog": { ...CATALOG, nodes: NODES },
    automations: { items: [{ ...automation(), runs: 0, last_run_at: null }, { ...automation({ automation_id: OTHER, name: "Follow-up post", status: "active" }), runs: 0, last_run_at: null }], total: 2, limit: 200, offset: 0 },
  };
}
const node = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`);
const edges = (page: Page) => page.locator(".react-flow__edge");

async function open(page: Page, ctx: Parameters<typeof m37Gets>[0], handler?: (c: Call) => Reply) {
  const log = await installM37(page, gets(ctx), (c) => handler?.(c) ?? (c.path === "automations/validate" ? { body: VALID } : undefined));
  await page.goto("/automations/fx-auto-1/editor");
  await expect(edges(page)).toHaveCount(6);
  return log;
}

test("the canvas shows the whole workflow without touching boxes, with zoom, overview map and search", async ({ page }) => {
  await open(page, CTX_EDITOR);
  await expect(page.locator(".react-flow__minimap")).toBeVisible();
  await expect(page.locator(".react-flow__controls")).toBeVisible();
  const boxes = await Promise.all((await page.locator(".react-flow__node").all()).map(async (n) => (await n.boundingBox())!));
  for (const [i, a] of boxes.entries()) for (const b of boxes.slice(i + 1)) expect(a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y).toBe(true);
  await page.getByTestId("flow-search").fill("approval");
  await expect(page.getByTestId("flow-hits")).toContainText("1 of 7");
});

test("palette: search, drag onto the canvas, connect by dragging, and a refusal that says why", async ({ page }) => {
  await open(page, CTX_EDITOR);
  await page.getByTestId("palette-search").fill("another automation");
  await expect(page.locator('[data-testid^="palette-add-"]')).toHaveCount(1);
  const stage = page.locator(".flow-stage");
  await expect(page.getByTestId("editor-validation")).toHaveAttribute("data-state", "valid"); // the header has its final height
  await stage.scrollIntoViewIfNeeded();
  await page.getByTestId("palette-drag-sub_workflow").hover();
  await page.mouse.down();
  const box = (await stage.boundingBox())!;
  // The browser accepts a drop only after the target has answered a dragover, so stay over it for a few moves.
  for (const dx of [0, 5, 10, 15, 20]) {
    await page.mouse.move(box.x + 280 + dx, box.y + 120);
    await page.waitForTimeout(60);
  }
  await page.mouse.up();
  await expect(page.getByTestId("flow-node")).toHaveCount(8);
  await expect(page.getByTestId("node-panel")).toHaveAttribute("data-node", "sub_workflow_1");
  await expect(page.getByTestId("node-executes")).toContainText("Starts one run of another active, approved automation");
  await page.getByTestId("cfg-automation_id").selectOption({ label: "Follow-up post (Active)" });

  const drag = async (from: string, to: string) => {
    // choosing a step opens its settings beside the canvas, which then fits the graph again: aim when it stands still
    // (for four looks in a row: on a busy computer the fit may start late)
    let before = "", still = 0;
    await expect.poll(async () => {
      const now = JSON.stringify([await node(page, from).boundingBox(), await node(page, to).boundingBox()]);
      still = now === before ? still + 1 : 0;
      before = now;
      return still;
    }, { intervals: [150] }).toBeGreaterThanOrEqual(4);
    const a = (await node(page, from).locator(".react-flow__handle-right").boundingBox())!;
    const b = (await node(page, to).locator(".react-flow__handle-left").boundingBox())!;
    await page.mouse.move(a.x + a.width / 2, a.y + a.height / 2);
    await page.mouse.down();
    await page.mouse.move(b.x + b.width / 2 - 20, b.y + b.height / 2, { steps: 6 });
    await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2, { steps: 3 });
    await page.mouse.up();
  };
  await drag("research_1", "sub_workflow_1");
  await expect(page.getByTestId("editor-message")).toContainText("cannot feed");
  await expect(edges(page)).toHaveCount(6);
  await drag("quality_assurance_4", "sub_workflow_1");
  await expect(edges(page)).toHaveCount(7);
  await expect(page.getByTestId("editor-message")).toContainText("Connected “Quality assurance” with “Start another automation”.");
});

test("a conditional branch is edited as rules and saved with the graph; groups and layout stay drawing only", async ({ page }) => {
  const log = await open(page, CTX_EDITOR, (c) => (c.path === "automations/fx-auto-1/versions" ? { status: 201, body: automation({ latest_version: 3 }) } : undefined));
  await page.getByTestId("palette-add-conditional_branch").click();
  await expect(page.getByTestId("palette-add-conditional_branch")).toBeDisabled(); // at most one
  await page.getByTestId("rule-add").click();
  await page.getByTestId("rule-name").fill("weekend hold");
  await page.getByTestId("rule-trigger").selectOption("schedule");
  await page.getByRole("group", { name: "Weekdays" }).getByLabel("Sat").check();
  await page.getByTestId("rule-hold").check();
  await page.getByTestId("node-group").fill("Decide");
  await expect(page.locator(".flow-frame")).toHaveText("Decide");
  await page.getByTestId("node-connect-to").selectOption("research_1");
  await page.getByTestId("node-connect").click();
  await page.getByTestId("flow-layout").click();
  await page.getByTestId("editor-save").click();
  await expect.poll(() => posts(log.calls, "automations/fx-auto-1/versions").length).toBe(1);
  const d = (posts(log.calls, "automations/fx-auto-1/versions")[0].body as { definition: { nodes: { type: string; group?: string; config: unknown }[]; edges: unknown[] } }).definition;
  const b = d.nodes.find((n) => n.type === "conditional_branch")!;
  expect(b.config).toEqual({ rules: [{ name: "weekend hold", when: { trigger: "schedule", weekdays: [5] }, then: { hold: true } }] });
  expect(b.group).toBe("Decide");
  expect(d.edges).toContainEqual({ from: "conditional_branch_1", to: "research_1" });
});

test("test, duplicate, compare and restore reach the backend", async ({ page }) => {
  const log = await open(page, CTX_EDITOR, (c) => {
    if (c.path === "automations/fx-auto-1/versions/2/test-run") return { status: 202, body: { ...run("fx-run-t", "awaiting_approval"), trigger: "test" } };
    if (c.path === "automations/fx-auto-1/versions/1/restore") return { status: 201, body: automation({ latest_version: 3 }) };
    if (c.path === "automations/fx-auto-1/clone") return { status: 201, body: automation({ automation_id: "fx-auto-2", name: "Copy" }) };
    return undefined;
  });
  await page.getByTestId("editor-test").click();
  await expect(page.getByTestId("editor-test-run").getByRole("link", { name: "Open the test run" })).toHaveAttribute("href", "/automations/fx-auto-1/runs/fx-run-t");
  expect(posts(log.calls, "automations/fx-auto-1/versions/2/test-run")[0].headers["idempotency-key"]).toMatch(/^test-version-/);
  await expect(page.getByTestId("editor-test-watch")).toHaveAttribute("href", "/executions/automation/fx-run-t");
  await page.getByTestId("ver-diff-compare").click();
  await expect(page.getByTestId("ver-diff-nodes-changed")).toContainText("config.tone: friendly → educational");
  await page.getByTestId("set-budget").fill("0.03");
  await expect(page.getByTestId("editor-test")).toHaveText("Test this draft");
  await expect(page.getByTestId("ver-restore")).toBeDisabled(); // unsaved changes would be lost
  await page.reload();
  await page.getByTestId("ver-restore").click();
  await expect(page.getByTestId("ver-restore-done")).toContainText("draft v3");
  expect(posts(log.calls, "automations/fx-auto-1/versions/1/restore")[0].body).toEqual({ expected_latest_version: 2 });
  await page.getByTestId("editor-duplicate").click();
  await page.getByTestId("editor-duplicate-dialog-reason").fill("Copy");
  await page.getByTestId("editor-duplicate-dialog-submit").click();
  await expect(page).toHaveURL(/\/automations\/fx-auto-2\/editor$/);
  expect(log.external).toEqual([]);
});

test("a client viewer sees the workflow but cannot test, duplicate, restore or save it", async ({ page }) => {
  const log = await open(page, CTX_VIEWER);
  for (const id of ["editor-test", "editor-duplicate", "ver-restore", "editor-save"]) await expect(page.getByTestId(id)).toBeDisabled();
  expect(log.calls.filter((c) => c.method === "POST" && c.path !== "automations/validate")).toEqual([]);
});

/** Mission 44: the stored state of a test, as GET /executions/production/{id}/graph reports it. */
const step = (id: string, state: string) => ({ id, label: id, state });
test("an unsaved draft is tested as drawn: it starts at once, the editor stays usable and the progress is followed", async ({ page }) => {
  let asked = 0;
  const graph = () => ({ state: ++asked < 2 ? "running" : "waiting_approval", moving: asked < 2, nodes: [step("Research", "completed"), step("Script", asked < 2 ? "running" : "completed"), step("Voice", "skipped")] });
  const log = await installM37(page, gets(CTX_EDITOR), (c) =>
    c.path === "executions/production/fx-draft-1/graph" ? { body: graph() } : c.path === "automations/validate" ? { body: VALID } : c.path === "automations/test-definition" ? { status: 202, body: { run_id: "fx-draft-1", run_status: "QUEUED" } } : undefined,
  );
  await page.goto("/automations/fx-auto-1/editor");
  await expect(edges(page)).toHaveCount(6);
  await page.getByTestId("set-budget").fill("0.03");
  await expect(page.getByTestId("editor-validation")).toHaveAttribute("data-state", "valid");
  await page.getByTestId("editor-test").click();
  const line = page.getByTestId("editor-test-run");
  await expect(line).toContainText("1 of 2 steps done"); // a skipped step is not counted
  await expect(line).toContainText("now at “Script”");
  await expect(page.getByTestId("editor-test")).toBeEnabled();
  await expect(page.getByTestId("editor-test-watch")).toHaveAttribute("href", "/executions/production/fx-draft-1");
  await expect(line).toContainText("2 of 2 steps done", { timeout: 8000 });
  await expect(page.getByTestId("editor-test-watch")).toHaveText("See every step");
  const sent = posts(log.calls, "automations/test-definition");
  expect(sent).toHaveLength(1);
  expect((sent[0].body as { definition: { settings: { budget_microcredits: number } } }).definition.settings.budget_microcredits).toBe(30000);
  expect(posts(log.calls, "automations/fx-auto-1/versions")).toHaveLength(0); // nothing was saved
  await page.waitForTimeout(3000);
  const now = asked;
  await page.waitForTimeout(3000);
  expect(asked).toBe(now); // it stops asking when the test ended
});

test("undo and redo by button and keyboard; going back to the saved drawing has no unsaved changes", async ({ page }) => {
  await open(page, CTX_EDITOR);
  await expect(page.getByTestId("editor-undo")).toBeDisabled();
  await page.getByTestId("palette-add-conditional_branch").click();
  await expect(page.getByTestId("flow-node")).toHaveCount(8);
  await page.getByTestId("rule-add").click();
  await page.getByTestId("rule-name").pressSequentially("weekend");
  await page.getByTestId("rule-name").press("Control+z"); // inside a field the browser's own undo works
  await expect(page.getByTestId("flow-node")).toHaveCount(8);
  await page.getByTestId("editor-undo").focus();
  while (await page.getByTestId("editor-undo").isEnabled()) await page.getByTestId("editor-undo").click();
  await expect(page.getByTestId("flow-node")).toHaveCount(7);
  await expect(page.getByTestId("editor-dirty")).toHaveCount(0);
  await expect(page.getByTestId("editor-save")).toBeDisabled();
  await node(page, "research_1").focus();
  await page.keyboard.press("Control+y");
  await expect(page.getByTestId("flow-node")).toHaveCount(8);
  await page.keyboard.press("Control+z");
  await expect(page.getByTestId("flow-node")).toHaveCount(7);
  await page.keyboard.press("Control+Shift+Z");
  await expect(page.getByTestId("flow-node")).toHaveCount(8);
});

test("a problem is written on the step in plain words and stops the test", async ({ page }) => {
  await installM37(page, gets(CTX_EDITOR), (c) =>
    c.path === "automations/validate" ? { body: { ...VALID, valid: false, issues: [{ code: "UNREACHABLE_NODE", message: "every non-trigger node needs an input", node: "research_1" }] } } : undefined,
  );
  await page.goto("/automations/fx-auto-1/editor");
  await expect(node(page, "research_1")).toContainText("Nothing leads into this step");
  await expect(node(page, "research_1")).toHaveAttribute("aria-label", /1 problem: Nothing leads into this step/);
  await expect(page.getByTestId("editor-issue")).toContainText("Connect an earlier step");
  await page.getByTestId("set-budget").fill("0.03");
  await expect(page.getByTestId("editor-test")).toBeDisabled();
});
