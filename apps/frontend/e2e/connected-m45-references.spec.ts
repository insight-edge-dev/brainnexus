/**
 * Mission 45: the reference library of a brand (/creative/references). A file is stored and measured, a person describes and
 * decides, and the page shows what new pieces follow. Fixture backend: these tests show what the page says and sends; the
 * rules themselves are tested in the backend (test_m45_references_db.py).
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { CTX_EDITOR, installM37, m37Gets, posts, type Call, type Reply } from "./fixtures/m37-backend";

const ID = "11111111-2222-4333-8444-555555555555";
const SHA = "c".repeat(64);
const SHOTS = process.env.BN_E2E_SHOTS;
const PATH = "creative/references";
const VOCABULARY = { light: ["dark", "light"], density: ["low", "medium", "high"], composition: ["centered", "split", "grid"] };

const reference = (over: Record<string, unknown> = {}) => ({
  reference_id: ID, brand_id: "fx-brand-1", kind: "carousel", variant: "any", title: "Fixture carousel", asset_sha256: SHA, mime_type: "image/png", rights: "own", rights_note: "", expires_on: null,
  verdict: "pending", verdict_reason: null, decided_by: null, decided_at: null, measured: { colours: [{ colour: "#17385B", share: 0.6 }] }, primary_colour: null, accent_colour: null,
  characteristics: [{ part: "light", value: "light", origin: "measured" }, { part: "density", value: "low", origin: "measured" }, { part: "composition", value: "", origin: "unknown" }],
  archived: false, guides: false, guides_not_because: "nobody has decided about it yet", used_in_briefs: 0, created_by: "fx-editor", created_at: "2026-12-26T09:00:00.000Z", history: [], ...over,
});
const library = (items: unknown[], over: Record<string, unknown> = {}) => ({
  items, vocabulary: VOCABULARY, analyzer: "fixture", may_add: true, may_upload: true, storing: { may_decide: true, roles: ["publisher", "brand_editor"], people: 1 }, may_decide: true, note: "This is stored knowledge: no model is trained.",
  guides: ["static", "carousel", "thumbnail", "video"].map((format_kind) => ({ format_kind, guide: null })), ...over,
});

async function open(page: Page, first: Record<string, unknown>, answer: (c: Call) => Reply = () => undefined) {
  const log = await installM37(page, { ...m37Gets(CTX_EDITOR), [PATH]: first }, answer);
  await page.goto("/creative/references");
  await expect(page.getByTestId("references-list")).toBeVisible();
  return log;
}

test("a file is stored and measured first; it guides nothing before somebody approves it", async ({ page }) => {
  let now = library([]);
  const log = await open(page, now, (c) => {
    if (c.method === "GET" && c.path === PATH) return { body: now };
    if (c.method === "POST" && c.path === "creative/assets") return { status: 201, body: { sha256: SHA } };
    if (c.method === "POST" && c.path === PATH) {
      now = library([reference()]);
      return { status: 201, body: reference() };
    }
    if (c.method === "POST" && c.path === `${PATH}/${ID}/decision`) {
      const r = reference({ verdict: "approved", verdict_reason: "calm and clear", guides: true, guides_not_because: "" });
      now = library([r], { guides: [{ format_kind: "carousel", guide: { light: "light", density: "low", notes: ["light pages", "few words"], primary: "#17385B" } }] });
      return { body: r };
    }
    return undefined;
  });
  const send = page.getByTestId("reference-add-send");
  await expect(send).toBeDisabled();
  await expect(page.getByTestId("reference-add")).toContainText("Give the reference a name.");
  await page.getByLabel("Name", { exact: true }).fill("Fixture carousel");
  await expect(page.getByTestId("reference-add")).toContainText("Choose a file.");
  await page.getByLabel(/^File/).setInputFiles({ name: "slide.png", mimeType: "image/png", buffer: Buffer.from("fixture bytes") });
  await page.getByLabel("Right to use it").selectOption("licensed");
  await expect(page.getByTestId("reference-add")).toContainText("Say which licence");
  await page.getByLabel("Licence or permission").fill("Fixture licence 1");
  await send.click();
  await expect(page.getByTestId("reference-add")).toContainText("is stored and measured");
  const sent = posts(log.calls, PATH);
  expect(sent.length).toBe(1);
  expect(sent[0].body).toMatchObject({ brand_id: "fx-brand-1", kind: "carousel", title: "Fixture carousel", rights: "licensed", rights_note: "Fixture licence 1", asset_sha256: SHA });
  expect(sent[0].headers["idempotency-key"]).toBeTruthy();

  const item = page.getByTestId("reference");
  await expect(item).toHaveAttribute("data-verdict", "pending");
  await expect(page.getByTestId("reference-use")).toContainText("Not used: nobody has decided about it yet");
  await expect(item.getByRole("button", { name: "Approve" })).toBeDisabled(); // no decision without its reason
  await item.getByLabel("What is good or bad about it").fill("calm and clear");
  await item.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByTestId("reference-use")).toContainText("New pieces follow it.");
  await expect(page.getByTestId("guide-carousel")).toContainText("few words");
  expect(posts(log.calls, `${PATH}/${ID}/decision`)[0].body).toEqual({ brand_id: "fx-brand-1", verdict: "approved", reason: "calm and clear" });
  expect(log.external).toEqual([]);
});

test("a person states what cannot be measured; a refused save says so and stays unsaved", async ({ page }) => {
  let refuse = true;
  const log = await open(page, library([reference()]), (c) => {
    if (c.method !== "POST") return undefined;
    if (refuse) return { status: 409, body: { error_code: "REFERENCE_ARCHIVED", message: "the reference is archived" } };
    return { body: reference() };
  });
  const box = page.getByTestId("reference-describe");
  await box.locator("summary").click();
  await expect(box).toContainText("measured in the file");
  await expect(box.getByRole("button", { name: "Save the description" })).toBeDisabled();
  await box.getByLabel(/^Arrangement/).selectOption("grid");
  await box.getByRole("button", { name: "Save the description" }).click();
  await expect(box).toContainText("Not saved: ");
  refuse = false;
  await box.getByRole("button", { name: "Save the description" }).click();
  await expect(box).not.toContainText("Not saved: ");
  expect(posts(log.calls, `${PATH}/${ID}/characteristics`)[1].body).toEqual({ brand_id: "fx-brand-1", recorded: { composition: "grid" } });
});

test("the logo is sent with the word on its rights, waits for approval, and then replaces the written name", async ({ page }) => {
  const logo = reference({ kind: "logo", title: "Logo", characteristics: [], measured: { logo: { width: 480, height: 120, transparent: true, reads_on: { dark: false, light: true } } } });
  let now = library([]);
  const log = await open(page, now, (c) => {
    if (c.method === "GET" && c.path === PATH) return { body: now };
    if (c.method === "POST" && c.path === `${PATH}/logo`) {
      now = library([logo]);
      return { status: 201, body: logo };
    }
    if (c.method === "POST" && c.path === `${PATH}/${ID}/decision`) {
      now = library([{ ...logo, verdict: "approved", verdict_reason: "ours", guides: true, guides_not_because: "" }]);
      return { body: now.items[0] };
    }
    return undefined;
  });
  const box = page.getByTestId("brand-logo");
  await expect(page.getByTestId("logo-now")).toContainText("carry the written name");
  await expect(page.getByTestId("logo-send")).toBeDisabled();
  await box.getByLabel(/^Logo \(PNG/).setInputFiles({ name: "logo.svg", mimeType: "image/svg+xml", buffer: Buffer.from("<svg/>") });
  await expect(box).toContainText("Confirm the right to use it.");
  await box.getByLabel("I confirm that this brand may use the logo on its pieces.").check();
  await page.getByTestId("logo-send").click();
  await expect(page.getByTestId("logo-item")).toHaveAttribute("data-verdict", "pending");
  const sent = posts(log.calls, `${PATH}/logo`);
  expect(sent.length).toBe(1);
  expect(Object.fromEntries(new URLSearchParams(sent[0].search))).toEqual({ brand_id: "fx-brand-1", variant: "any", rights: "own", rights_confirmed: "true", rights_note: "" });
  await expect(page.getByTestId("logo-item")).toContainText("Readable on: light.");
  await expect(page.getByTestId("logo-now")).toContainText("carry the written name"); // stored is not approved
  await page.getByTestId("logo-item").getByLabel("What is good or bad about it").fill("ours");
  await page.getByTestId("logo-item").getByRole("button", { name: "Approve" }).click();
  await expect(page.getByTestId("logo-now")).toContainText("New pieces carry this logo.");
});

test("a logo that cannot be used is refused with the reason of the backend", async ({ page }) => {
  await open(page, library([]), (c) => (c.method === "POST" ? { status: 422, body: { error_code: "LOGO_HAS_TEXT", message: "the SVG holds live text: export it with the letters as shapes (outlines)" } } : undefined));
  const box = page.getByTestId("brand-logo");
  await box.getByLabel(/^Logo \(PNG/).setInputFiles({ name: "logo.svg", mimeType: "image/svg+xml", buffer: Buffer.from("<svg/>") });
  await box.getByLabel("I confirm that this brand may use the logo on its pieces.").check();
  await page.getByTestId("logo-send").click();
  await expect(box).toContainText("Not stored: ");
  await expect(box).toContainText("export it with the letters as shapes");
  await expect(page.getByTestId("logo-item")).toHaveCount(0);
});

test("an administrator who may not store files reads who can, and may still add colours", async ({ page }) => {
  await open(page, library([], { may_upload: false, storing: { may_decide: false, roles: ["publisher", "brand_editor"], people: 2 } }));
  const form = page.getByTestId("reference-add");
  await expect(form.getByLabel("File (PNG, JPEG, WebP or MP4)")).toBeDisabled();
  await expect(page.getByTestId("reference-no-upload")).toHaveText("Your account cannot store a file. A person with the role Publisher or Editor can. 2 people in the team have it. Colours can be added without a file.");
  await form.getByLabel("What it is").selectOption("palette");
  await form.getByLabel("Name").fill("House colours");
  await form.getByLabel("Main colour (else measured)").fill("#17385B");
  await expect(page.getByTestId("reference-add-send")).toBeEnabled();
});

test("who may neither add nor decide only reads", async ({ page }) => {
  await open(page, library([reference()], { may_add: false, may_decide: false }));
  await expect(page.getByTestId("reference-add")).toHaveCount(0);
  await expect(page.getByTestId("reference")).toContainText("needs the approver or administrator role");
  await expect(page.getByTestId("logo-form")).toHaveCount(0);
  for (const name of ["Approve", "Refuse", "Archive"]) await expect(page.getByRole("button", { name })).toHaveCount(0);
});

test("the page keeps to the width of a phone", async ({ page }) => {
  await open(page, library([reference(), reference({ reference_id: ID.replace("1111", "9999"), title: "A second reference with a name that is much longer than the first one", verdict: "rejected", guides: true, verdict_reason: "too loud" })]));
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${width}: scrolls sideways`).toBeLessThanOrEqual(1);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/references-${width}.png`, fullPage: true });
  }
  await usable(page, "references");
});

test("somebody of one property adds a reference; what all pages follow is decided for the whole brand", async ({ page }) => {
  await installM37(page, { ...m37Gets({ ...CTX_EDITOR, limited_to_property: "fx-prop-a" }), [PATH]: library([reference()], { may_decide: false }) });
  await page.goto("/creative/references");
  await expect(page.getByTestId("references-limit")).toContainText("This belongs to the whole brand.");
  await expect(page.getByTestId("brand-logo")).toContainText("This belongs to the whole brand.");
  await expect(page.getByTestId("reference-add")).toBeVisible();
  for (const name of ["Approve", "Archive", "Save the description"]) await expect(page.getByTestId("reference").getByRole("button", { name }), name).toHaveCount(0);
  await usable(page, "references-of-one-property");
});
