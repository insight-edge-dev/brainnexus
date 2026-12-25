/** Mission 44: the words, the money and the changes of the Avatar & Voice Studio (pure functions, no page). */
import { expect, test } from "@playwright/test";
import { amountText, changesOf, dateText, endsText, priceText, totalText, unitsText, usdText } from "../src/lib/studio-client";
import { reasonText } from "../src/lib/executions-client";
import { ESTIMATE, PREFS, price } from "./fixtures/studio";

const P = (s: string, per: number | null, unit: string | null) => price(s, per, unit) as Parameters<typeof priceText>[0];
const E = (over: Record<string, unknown> = {}) => ({ ...ESTIMATE, ...over }) as unknown as Parameters<typeof totalText>[0];

test("a price nobody stated is never zero, and a starting price is never the price", () => {
  expect([usdText(null), usdText(undefined), usdText(0)]).toEqual(["not known", "not known", "USD 0.00"]);
  expect(priceText(P("NOT_KNOWN", null, null))).toBe("not known");
  expect(priceText(P("NO_REQUEST", null, null))).toBe("no cost: no provider request");
  expect(priceText(P("STARTING_PRICE", 50_000, "second"))).toBe("from USD 0.05 per second, final price not confirmed");
  expect(priceText(P("PUBLISHED", 80, "character"))).toBe("USD 0.08 per 1,000 characters");
  expect([amountText(null, "PUBLISHED", "expected"), amountText(10, "NOT_KNOWN", "highest"), amountText(1_000_000, "STARTING_PRICE", "highest")]).toEqual(["not known", "not known", "USD 1.00 (our planning limit)"]);
});

test("a sum says what is missing from it", () => {
  expect(totalText(E())).toEqual({ expected: "at least USD 1.50", highest: "not known" });
  expect(totalText(E({ complete: true }))).toEqual({ expected: "from USD 1.50", highest: "USD 3.00 (our planning limit)" });
  expect(totalText(E({ complete: true, not_confirmed: [] }))).toEqual({ expected: "USD 1.50", highest: "USD 3.00" });
  expect(totalText(E({ lines: ESTIMATE.lines.slice(1) }))).toEqual({ expected: "not known", highest: "not known" });
  expect(totalText(E({ lines: [{ ...ESTIMATE.lines[0], price: price("NO_REQUEST", null, null) }] })).expected).toContain("nothing");
});

test("only real changes are sent; giving a value back is null", () => {
  const s = PREFS.settings as unknown as Parameters<typeof changesOf>[0];
  expect(changesOf(s, {})).toEqual({});
  expect(changesOf(s, { voice_en: "v_a" })).toEqual({});
  expect(changesOf(s, { voice_en: null, avatar: "look_a" })).toEqual({ voice_en: null, avatar: "look_a" });
});

test("units and days in words", () => {
  expect([unitsText(1, "character"), unitsText(1_200, "character"), unitsText(2, null)]).toEqual(["1 character", "1,200 characters", "2 units"]);
  expect([dateText("2027-01-05"), dateText(null)]).toEqual(["5 Jan 2027", "not reported"]);
});

test("a hold of the design check is a sentence; the finding stays readable behind it", () => {
  const raw = "DESIGN_QUALITY_HELD: V-CONTRAST:cover: unreadable";
  expect(reasonText(raw)).toMatch(/^The design check stopped this piece: text is hard to read on its background\..*V-CONTRAST:cover/);
  expect(reasonText("Waiting for a person")).toBe("Waiting for a person");
});

test("a voice with an announced end says so before and after the day, and nothing without one", () => {
  expect(endsText(null, "2026-12-25")).toBeNull();
  expect(endsText("2026-12-31", "2026-12-31")).toBe("The provider ends this voice on 31 Dec 2026. Choose another voice before then.");
  expect(endsText("2026-12-31", "2027-01-01")).toBe("The provider ended this voice on 31 Dec 2026. Choose another voice.");
});
