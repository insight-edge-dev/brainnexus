/**
 * Mission 46: a failed run is repaired by the people who work for the client, on the page of the run: the editor has it checked,
 * another person decides, the editor continues it and opens the run it goes on as. The portals are the real ones (`portal/me`
 * is answered), a Super Admin reads the same page of the client. The server's side is proved by test_recovery_api. Synthetic.
 */
import { expect, test, type Page } from "@playwright/test";
import { CTX_APPROVER, CTX_EDITOR, T, err, installM37, posts, summary, type Call, type Reply } from "./fixtures/m37-backend";
import { CID, RUN, m41Gets } from "./fixtures/m41-backend";

const FAILED = "7a0f7d4e-58a8-4a59-9c5e-2f6b2c1f9a11";
const CHECK = "7a0f7d4e-58a8-4a59-9c5e-2f6b2c1f9a12";
const NEW = "7a0f7d4e-58a8-4a59-9c5e-2f6b2c1f9a13";
const DECISION = "7a0f7d4e-58a8-4a59-9c5e-2f6b2c1f9a14";

const node = (id: string, label: string, state: string) => ({
  assets: 0, attempts: 1, child: null, cost_microcredits: null, duration_ms: 10, finished_at: T, group: null, id, kind: "stage", label, made_with: null, origin: "simulated", position: null, preview_sha256: null, reason: null, started_at: T, state, sub: null,
});
const graph = (over: Record<string, unknown> = {}) => ({
  attempt: 1, automation_id: null, brand_id: "fx-brand-a", client_view: false, content_id: null, correlation_id: null, costs_visible: false, created_at: T, current: [], duration_ms: 10, edges: [{ source: "s1", target: "s2", state: "taken" }], error_code: null,
  files: [], id: FAILED, kind: "workflow", media_status: null, moving: false, next: [], nodes: [node("s1", "Research", "completed"), node("s2", "Writing", "failed")], origin: "simulated", parent: null, production_run_id: null, revision: "r1", stalled: false,
  started_by: null, state: "failed", tenant_id: "fx-client-a", test_run: false, timeline: [], title: "Message about saving", totals: null, updated_at: T, workflow: "W12", ...over,
});
const checked = (over: Record<string, unknown> = {}) => ({
  execution_id: CHECK, status: "AWAITING_APPROVAL", spec_workflow_id: "W24", approval_id: DECISION, approval_decision: "PENDING", failure_code: null, failure_message: null, subject_execution_id: FAILED, subject_workflow_id: "W12",
  trigger: "worker_failure", event_key: "k", claim_decision: "CLAIMED", duplicate_of: null, checkpoint_decision: "CHECKPOINTED", checkpoint_problems: [], failed_step: "s2", disposition: "RETRY_PROPOSED", category: "transient", retry_attempt: 1,
  retry_schedule_s: [1], reconcile_state: "NO_SIDE_EFFECT", plan_kind: "RESUME_PLAN", resume_allowed: true, refusals: [], incident_id: "i", severity: "low", approval_level: "sandbox_review", corrective_actions: [], watchdog_available: true,
  watchdog_frozen: false, resumed_execution_id: null, created_at: T, applied: false, published: false, synthetic: true, ...over,
});

type Portal = Parameters<typeof m41Gets>[0];
/** What the server has stored; the answers of the page follow it, so a reload shows what is really kept. */
interface Stored { item: ReturnType<typeof checked> | null; ready: boolean; refuse?: Reply }
async function open(page: Page, portal: Portal, s: Stored, o: { ctx?: unknown; at?: string; run?: Record<string, unknown> } = {}) {
  const chooses = portal === "admin" ? { "platform/clients": { items: [{ ...summary(1), tenant_id: "fx-client-a", display_name: "Fixture Client A" }], total: 1, limit: 100, offset: 0 } } : {}; // the clients a Super Admin may read
  const gets = { ...m41Gets(portal, o.ctx ? { context: o.ctx } : {}), ...chooses, [`executions/workflow/${FAILED}/graph`]: graph(o.run), [`executions/workflow/${NEW}/graph`]: graph({ id: NEW, state: "waiting_approval", title: "Message about saving, again", nodes: [node("s1", "Research", "completed"), node("s2", "Writing", "completed")] }) };
  const log = await installM37(page, gets, (c: Call): Reply => {
    if (c.path === "recovery/events" && c.method === "GET") return { body: { items: s.item ? [s.item] : [], next_cursor: null, synthetic: true, may_continue_now: s.ready } };
    if (c.path === "recovery/events" && c.method === "POST") {
      s.item = checked();
      return { status: 202, body: s.item };
    }
    if (c.path === `recovery/events/${CHECK}/resume` && c.method === "POST") {
      if (s.refuse) return s.refuse;
      s.item = { ...s.item!, resumed_execution_id: NEW } as never;
      return { status: 202, body: { recovery_execution_id: CHECK, subject_execution_id: FAILED, resumed_execution_id: NEW, resumed_status: "AWAITING_APPROVAL", new_idempotency_key: "k", created: true, published: false, synthetic: true } };
    }
    return undefined;
  });
  await page.goto(`/executions/workflow/${FAILED}${o.at ?? ""}`);
  return log;
}
const box = (page: Page) => page.getByTestId("repair");

/** Fits both widths, a finger can hit every control, and no word of the makers stands in it. */
async function look(page: Page, name: string) {
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${name} at ${width}`).toBeLessThanOrEqual(1);
    for (const b of await box(page).locator("button, select, a.btn").all()) expect((await b.boundingBox())!.height).toBeGreaterThanOrEqual(24);
    if (process.env.BN_E2E_SHOTS) await page.screenshot({ path: `${process.env.BN_E2E_SHOTS}/repair-${name}-${width}.png`, fullPage: true });
  }
  expect(await box(page).innerText()).not.toMatch(/\bW\d{2}\b|[A-Z]{3,}_[A-Z]{2,}|watchdog|backend|sandbox|disposition|side effect|USD/i);
  await page.setViewportSize({ width: 1440, height: 900 });
}

test("the client's editor has a failed run checked, another person approves, the editor continues it and opens the result", async ({ page }) => {
  const s: Stored = { item: null, ready: true };
  const log = await open(page, "editor", s);
  await expect(box(page)).toHaveAttribute("data-step", "open");
  await look(page, "open");
  await page.getByTestId("repair-what").selectOption("timeout");
  await page.getByTestId("repair-note").fill("It stood still over night");
  await page.getByTestId("repair-check").click();
  await expect(box(page)).toHaveAttribute("data-step", "waits");
  expect(posts(log.calls, "recovery/events").map((c) => c.body)).toEqual([
    { brand_id: "fx-brand-a", subject_execution_id: FAILED, requested_action: "resume", event_ref: null, trigger: "timeout", suspected_side_effect: false, note: "It stood still over night" },
  ]);
  const asked = log.calls.find((c) => c.path === "recovery/events" && c.method === "GET")!;
  expect(asked.search).toContain(`subject_execution_id=${FAILED}`);
  expect(asked.search).not.toContain("tenant_id"); // the own organization

  await page.reload();
  await expect(box(page)).toHaveAttribute("data-step", "waits");
  await expect(page.getByTestId("repair-found")).toContainText("Writing");
  await expect(box(page)).toContainText("Another person than the one who had it checked decides");
  await expect(page.getByTestId("repair-decision")).toHaveAttribute("href", `/approvals/${DECISION}`);
  await expect(page.getByTestId("repair-continue")).toHaveCount(0);
  await expect(page.getByTestId("repair-check")).toHaveCount(0);
  await look(page, "waits");

  s.item = checked({ approval_decision: "GO" });
  await page.reload();
  await expect(box(page)).toHaveAttribute("data-step", "approved");
  await look(page, "approved");
  await page.getByTestId("repair-continue").click();
  await expect(box(page)).toHaveAttribute("data-step", "continued");
  const [sent] = posts(log.calls, `recovery/events/${CHECK}/resume`);
  expect(sent.search).toBe("?brand_id=fx-brand-a");
  expect(sent.headers["idempotency-key"]).toBeTruthy();
  await page.reload(); // stored, not remembered by the page
  await expect(box(page)).toHaveAttribute("data-step", "continued");
  await look(page, "continued");
  await page.getByTestId("repair-new-run").click();
  await expect(page.getByTestId("execution")).toContainText("Message about saving, again");
  await expect(box(page)).toHaveCount(0); // it did not fail
});

test("a Super Admin reads the same steps of the client and changes nothing", async ({ page }) => {
  const s: Stored = { item: null, ready: true };
  const log = await open(page, "admin", s, { at: "?tenant=fx-client-a" });
  await expect(page.getByTestId("repair-who")).toContainText("An editor or publisher of this client");
  await expect(box(page).getByRole("button")).toHaveCount(0);
  await look(page, "admin-open");
  s.item = checked({ approval_decision: "GO" });
  await page.reload();
  await expect(box(page)).toHaveAttribute("data-step", "approved");
  await expect(page.getByTestId("repair-who")).toBeVisible();
  await expect(box(page).getByRole("button")).toHaveCount(0);
  await look(page, "admin-approved");
  const q = new URLSearchParams(log.calls.find((c) => c.path === "recovery/events")!.search);
  expect([q.get("tenant_id"), q.get("brand_id")]).toEqual(["fx-client-a", "fx-brand-a"]);
  expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
});

test("who only decides is told who has it checked, and reaches the decision", async ({ page }) => {
  const ctx = { ...CTX_APPROVER, roles: ["sandbox_approver"] };
  const s: Stored = { item: null, ready: true };
  await open(page, "approver", s, { ctx });
  await expect(page.getByTestId("repair-who")).toContainText("An editor or publisher of this brand");
  await expect(box(page).getByRole("button")).toHaveCount(0);
  s.item = checked();
  await page.reload();
  await expect(page.getByTestId("repair-decision")).toHaveAttribute("href", `/approvals/${DECISION}`);
});

test("a missing condition is named before it costs the only check, and again when the server refuses", async ({ page }) => {
  const s: Stored = { item: null, ready: false };
  const log = await open(page, "editor", s);
  await expect(page.getByTestId("repair-condition")).toContainText("the independent watch over the platform is not running");
  await expect(page.getByTestId("repair-check")).toHaveCount(0);
  await look(page, "condition");
  s.item = checked({ approval_decision: "GO" });
  await page.reload();
  await expect(page.getByTestId("repair-condition")).toContainText("Then the run can be continued here");
  await expect(page.getByTestId("repair-continue")).toHaveCount(0);
  s.ready = true; // it stops between the look and the click
  s.refuse = err(409, "WATCHDOG_UNHEALTHY", "resume refused: watchdog STALE");
  await page.reload();
  await page.getByTestId("repair-continue").click();
  await expect(page.getByTestId("repair-action-error")).toContainText("the independent watch over the platform");
  await expect(page.getByTestId("repair-action-done")).toHaveCount(0);
  await expect(box(page)).toHaveAttribute("data-step", "approved");
  expect(posts(log.calls, "recovery/events")).toEqual([]);
});

for (const [name, item, step, says] of [
  ["not allowed", { approval_decision: "GO", resume_allowed: false, disposition: "BLOCKED", category: "permanent", refusals: ["disposition BLOCKED: no automatic retry"] }, "no-way", "would happen again in the same way"],
  ["already published", { resume_allowed: false, disposition: "RECONCILE_REQUIRED", category: "ambiguous_side_effect", reconcile_state: "RECONCILED_PUBLISHED", refusals: ["x"] }, "waits", "never published twice"],
  ["turned down", { approval_decision: "REJECTED" }, "refused", "The plan was not approved"],
  ["stopped", { status: "HELD", approval_id: null, approval_decision: null, resume_allowed: null }, "stopped", "made no plan"],
] as const)
  test(`a run that cannot continue says why: ${name}`, async ({ page }) => {
    await open(page, "editor", { item: checked(item), ready: true });
    await expect(box(page)).toHaveAttribute("data-step", step);
    await expect(box(page)).toContainText(says);
    await expect(page.getByTestId("repair-continue").or(page.getByTestId("repair-check"))).toHaveCount(0);
    await look(page, step);
  });

test("a check that did not finish can be made again; a check itself has no repair", async ({ page }) => {
  await open(page, "editor", { item: checked({ status: "FAILED", approval_id: null, approval_decision: null }), ready: true });
  await expect(box(page)).toContainText("The last check did not finish");
  await expect(page.getByTestId("repair-check")).toBeEnabled();
  await open(page, "editor", { item: null, ready: true }, { run: { workflow: "W24" } });
  await expect(page.getByTestId("execution")).toBeVisible();
  await expect(box(page)).toHaveCount(0);
});

test("a stopped piece leads to a new version and to the run of its text, not to a page that is closed for the client", async ({ page }) => {
  let text = "failed";
  await installM37(page, { ...m41Gets("editor"), context: CTX_EDITOR, [`executions/production/${RUN}/graph`]: graph({ id: RUN, kind: "production", content_id: CID, production_run_id: RUN }), [`production/runs/${RUN}`]: { run_id: RUN, activity: { workflow_execution_id: FAILED } } }, (c) =>
    c.path === `executions/workflow/${FAILED}/graph` ? { body: graph({ state: text }) } : undefined);
  await page.goto(`/executions/production/${RUN}`);
  await expect(page.getByTestId("repair-piece")).toContainText("ask for a new version there");
  await expect(page.getByTestId("repair-text-run")).toHaveAttribute("href", `/executions/workflow/${FAILED}`);
  await expect(page.locator('main a[href^="/recovery"]')).toHaveCount(0);
  text = "waiting_approval"; // the text was finished; something later stopped
  await page.reload();
  await expect(page.getByTestId("repair-piece")).toBeVisible();
  await expect(page.getByTestId("repair-text-run")).toHaveCount(0);
});
