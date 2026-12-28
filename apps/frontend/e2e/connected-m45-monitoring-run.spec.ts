/**
 * Mission 45, W33: the monitoring run takes what the system recorded; typed observations are only for technicians and are
 * said to be typed. Fixture backend: what is read and what counts as not known is tested in apps/backend.
 */
import { expect, test } from "@playwright/test";
import { CTX_EDITOR, installM37, m37Gets, posts } from "./fixtures/m37-backend";

const RUN = {
  execution_id: "00000000-0000-4000-8000-0000000000e1", status: "AWAITING_APPROVAL", spec_workflow_id: "W33", workflow: "W33", approval_id: null, from_records: true,
  steps: [{ step: 1, capability_id: "V4C25", status: "COMPLETED", findings: ["broken links: UNKNOWN"], holds: [] }, { step: 3, capability_id: "V4C27", status: "COMPLETED", findings: [], holds: [], compared: ["The engine of the voice, one beside the other: not enough runs."] }], holds: [], gates_pending: [], created_at: "2026-12-26T09:00:00.000Z",
  acceptance_evidence: false, applied: false, published: false, synthetic: true,
};

test("the monitoring run reads what is recorded, unless somebody types observations", async ({ page }) => {
  const list = (items: unknown[]) => ({ items, next_cursor: null, synthetic: true });
  const log = await installM37(
    page,
    { ...m37Gets(CTX_EDITOR), brands: list([{ brand_id: "fx-brand-a", tenant_id: "fx-client-a", name: "Fixture brand", synthetic: true }]), "brain/executions": list([]), "certification/runs": list([]),
      "monitoring/runs": list([RUN, { ...RUN, execution_id: "00000000-0000-4000-8000-0000000000e2", from_records: false }]) },
    (c) => (c.path === "monitoring/runs" && c.method === "POST" ? { status: 202, body: RUN } : undefined),
  );
  await page.goto("/runs");
  await page.getByTestId("evidence-workflow-select").selectOption("W33");
  await expect(page.getByTestId("evidence-basis")).toHaveText(["Based on what the system had recorded.", "Based on observations somebody typed."]);
  await expect(page.getByTestId("evidence-steps").first()).toContainText("broken links: UNKNOWN");
  await expect(page.getByTestId("evidence-compared").first()).toContainText("not enough runs");
  await page.getByTestId("evidence-submit").click();
  await expect.poll(() => posts(log.calls, "monitoring/runs").length).toBe(1);
  expect(posts(log.calls, "monitoring/runs")[0].body).toEqual({ from_records: true, brand_id: "fx-brand-a", note: null });
  await page.getByTestId("evidence-input").fill('{"records": []}');
  await page.getByTestId("evidence-submit").click();
  await expect.poll(() => posts(log.calls, "monitoring/runs").length).toBe(2);
  expect(posts(log.calls, "monitoring/runs")[1].body).toEqual({ records: [], brand_id: "fx-brand-a", note: null });
});

for (const [id, prefix, words] of [["W31", "subscriptions", "It changes nothing and takes no money."], ["W32", "tenancy", "It changes and deletes nothing."]] as const)
  test(`the check of ${prefix} against the records starts with one button`, async ({ page }) => {
    const list = (items: unknown[]) => ({ items, next_cursor: null, synthetic: true });
    const run = { ...RUN, spec_workflow_id: id, workflow: id, steps: [{ step: 1, capability_id: "V4C23", status: "COMPLETED", findings: [], holds: [], checks: ["Documents: they agree"] }] };
    const log = await installM37(
      page,
      { ...m37Gets(CTX_EDITOR), brands: list([{ brand_id: "fx-brand-a", tenant_id: "fx-client-a", name: "Fixture brand", synthetic: true }]), "brain/executions": list([]), "certification/runs": list([]), [`${prefix}/runs`]: list([run]) },
      (c) => (c.path === `${prefix}/runs` && c.method === "POST" ? { status: 202, body: run } : undefined),
    );
    await page.goto("/runs");
    await page.getByTestId("evidence-workflow-select").selectOption(id);
    await expect(page.getByTestId("evidence-pages")).toBeVisible(); // where the same is worked on by hand
    await expect(page.getByTestId("evidence-form")).toContainText(words);
    await expect(page.getByTestId("evidence-checks")).toContainText("Documents: they agree");
    await page.getByTestId("evidence-submit").click();
    await expect.poll(() => posts(log.calls, `${prefix}/runs`).length).toBe(1);
    expect(posts(log.calls, `${prefix}/runs`)[0].body).toEqual({ from_records: true, brand_id: "fx-brand-a", note: null });
  });
