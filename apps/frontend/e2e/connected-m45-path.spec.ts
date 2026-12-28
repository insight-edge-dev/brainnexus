/** Mission 45: from claim to result on the page of one piece. Fixture backend; the reading itself is tested in tests/test_m45_claim_path.py. */
import { expect, test } from "@playwright/test";
import type { ClaimPathView } from "../src/contracts/generated";
import { usable } from "./fixtures/a11y";
import { CID, detail, m41Gets, serveMedia } from "./fixtures/m41-backend";
import { installM37 } from "./fixtures/m37-backend";

const T = "2026-12-21T10:00:00.000Z";
const PATH: ClaimPathView = {
  content_id: CID, brand_id: "fx-brand-a", missing: [],
  claims: [{ title: "Fibre", level: "brand", source: null, cited: true, practice: true, versions: [1, 2], claim: {
    claim_id: "fx-claim-1", statement: "Whole flour has 12 grams of fibre.", kind: "number", state: "challenged", state_text: "Doubted, left out until this is settled", calculated: false, entered_by: "fx-editor", confirmed_by: ["fx-second"],
    sources: [{ title: "Table of foods", url: "https://foods.example/flour", quote: "12 grams of fibre" }, { title: "Handbook", url: null, quote: "It has 12 grams." }] } }],
  other_knowledge: [{ title: "How dough rises", level: "shared", source: "Shared handbook", cited: false, practice: true, versions: [2] }],
  versions: [
    { version: 1, execution_id: "20000000-0000-4000-8000-000000000001", approval_id: "a1", made_at: T, decision: "GO", decided_by: "fx-boss", decided_at: T, passport_version: 1 },
    { version: 2, execution_id: null, approval_id: null, made_at: null, decision: null, decided_by: null, decided_at: null, passport_version: null },
  ],
  publications: [
    { job_id: "j1", platform: "youtube", version: 1, state: "PUBLISHED", practice: false, exact: true, published_at: T, platform_ref: "x", address: null, placed_by: null, figures: { from_day: "2026-12-01", to_day: "2026-12-14", read_at: T, practice: false, values: [{ label: "Views", value: 1200 }] }, link_results: [{ how: "reported", how_text: "reported by the page of the link", clicks: 1, results: 2, last_at: T }] },
    { job_id: "j2", platform: "whatsapp", version: 1, state: "PUBLISHED", practice: true, exact: true, published_at: T, platform_ref: null, address: null, placed_by: null, figures: null, link_results: [] },
  ],
  follow_ups: [{ direction: "to", kind_label: "The full video", state: "accepted", reason: "Same subject, more time.", content_id: "ar-20000000-0000-4000-8000-0000000000aa", title: "Bread in ten minutes", format_label: "Video", link: null }],
};

test("the page names claim, source, version, publication and figures, and practice stays practice", async ({ page }) => {
  await installM37(page, m41Gets("editor", { [`content/items/${CID}`]: detail(), [`content/items/${CID}/path`]: PATH }));
  await serveMedia(page);
  await page.goto(`/content/${CID}`);
  await page.getByTestId("content-tab-sources").click();
  const claim = page.getByTestId("path-claim");
  for (const t of ["Whole flour has 12 grams", "Doubted", "versions 1, 2", "Entered by fx-editor, confirmed by fx-second", "12 grams of fibre"]) await expect(claim).toContainText(t);
  await expect(claim.getByRole("link", { name: "Table of foods" })).toHaveAttribute("href", "https://foods.example/flour");
  await expect(page.getByTestId("path-knowledge")).toContainText("from Shared handbook: given to an agent in version 2");
  await expect(page.getByTestId("path-version").first()).toContainText("approved by fx-boss");
  const pubs = page.getByTestId("path-publication");
  await expect(pubs.first()).toContainText("exactly the approved version");
  await expect(pubs.last()).toContainText("practice run, nothing was published");
  await expect(page.getByTestId("path-figures")).toContainText("Views 1,200");
  await expect(page.getByTestId("path-figures")).toContainText("1 click, 2 results");
  const next = page.getByTestId("path-follow-up");
  await expect(next).toContainText("The full video: Bread in ten minutes (Video). Chosen, not public yet.");
  await expect(next.getByRole("link", { name: "Bread in ten minutes" })).toHaveAttribute("href", /\/content\/ar-20000000/);
  await usable(page, "/content");
});

test("a step without a record is named, and nothing is made up", async ({ page }) => {
  const empty: ClaimPathView = { ...PATH, claims: [], other_knowledge: [], publications: [], versions: [], follow_ups: [], missing: [
    { step: "claims", text: "No claim that two people stand behind was used in this piece." }, { step: "sources", text: "No run of this piece recorded what it was made from." },
    { step: "versions", text: "No production run is recorded for this piece." }, { step: "publications", text: "It is not published, and nothing was prepared." }, { step: "figures", text: "Figures exist only after a publication." }, { step: "follow_ups", text: "No piece is chosen that follows this one." }] };
  await installM37(page, m41Gets("editor", { [`content/items/${CID}`]: detail(), [`content/items/${CID}/path`]: empty }));
  await serveMedia(page);
  await page.goto(`/content/${CID}`);
  await page.getByTestId("content-tab-sources").click();
  for (const m of empty.missing) await expect(page.getByTestId(`path-missing-${m.step}`)).toHaveText(m.text);
});
