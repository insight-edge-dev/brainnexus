/** Mission 46: made-up selections of a client for the page tests. */
import type { ClientSelection, ClientSelectionView, SelectionCosts } from "../../src/contracts/generated";

const T = "2026-12-26T09:00:00.000Z";

export const COSTS: SelectionCosts = {
  currency: "INR", before_tax: true, period: "month", total_paisa: 120_000, missing: [], example: true, needed_microcredits: 50_000_000, included_microcredits: 100_000_000,
  plan_terms_version: 2, credit_price_version: 1, lines: [{ kind: "plan", ref: "fx-plan", text: "Fixture plan, one month", count: 1, unit_paisa: 120_000, amount_paisa: 120_000 }],
};
const OFFER: ClientSelectionView["offer"] = {
  plans: [{ plan: "fx-plan", name: "Fixture plan", priced: true, example: true, price_month_paisa: 120_000, price_year_paisa: null, most_brands: 2, most_channels: 3, formats: ["static", "shorts"], extras: [{ extra: "more", name: "Ten credits more", price_paisa: 5_000 }] }],
  brands: [{ brand: "fx-brand-a", name: "Fixture brand" }], most_pieces: 1000, most_extras: 100,
  formats: [{ format: "static", label: "Static creative", channel: "whatsapp", channel_label: "WhatsApp", microcredits: 5_000_000 }, { format: "shorts", label: "YouTube Short", channel: "youtube", channel_label: "YouTube", microcredits: 40_000_000 }],
};
export const selections = (o: Partial<ClientSelection> = {}): ClientSelectionView => ({
  can_change: true, why_not: null, offer: OFFER,
  items: [{
    accept_blocked: null, brands: 1, checksum: "a".repeat(64), costs: COSTS, costs_now: { total_paisa: 120_000, missing: [] }, difference: [], wishes: [{ brand: "Fixture brand", channel: "WhatsApp", format: "Static creative", pieces_per_month: 10 }],
    imported_at: T, imported_by: "fx-editor", made_at: T, selection_id: "fx-selection", title: "FX-1", review_blocked: "Another person decides about it.", review_note: null, reviewed_at: null, reviewed_by: null, state: "draft", ...o,
  }],
});
