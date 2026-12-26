/** Mission 45: amounts, states and refusals of the spending pages, and the badge of a piece without a file. Pure functions. */
import { expect, test } from "@playwright/test";
import type { SpendingApproval } from "../src/contracts/generated";
import { heldText, keptText } from "../src/lib/executions-client";
import { hasNoFile, statusOf } from "../src/lib/media-status";
import { portalNav } from "../src/lib/portal";
import { microOf, missingText, STATE, usdOf, usedText } from "../src/lib/spending-client";

test("an amount is read exactly, and nonsense is no amount", () => {
  expect(microOf("5")).toBe(5_000_000);
  expect(microOf("0,25")).toBe(250_000);
  expect(microOf("0.2754")).toBe(275_400);
  for (const bad of ["", "0", "-1", "1e3", "5 USD", "1.23456", "12345"]) expect(microOf(bad), bad).toBeNull();
});

test("an amount is never rounded to less than it is", () => {
  expect(usdOf(1_000_000)).toBe("USD 1.00");
  expect(usdOf(275_400)).toBe("USD 0.2754");
  expect(usdOf(0)).toBe("USD 0.00");
  expect(usdOf(null)).toBe("not known");
});

test("what is used names each part", () => {
  const a = { spent_microcredits: 100_000, reserved_microcredits: 0, unclear_microcredits: 50_000, held_microcredits: 200_000 } as SpendingApproval;
  expect(usedText(a)).toBe("USD 0.10 spent, USD 0.20 set aside for pieces being made, USD 0.05 unclear, may have been charged");
  expect(Object.keys(STATE).sort()).toEqual(["ended", "expired", "in_force", "prices_changed", "used_up"]);
  expect(missingText({ code: "X", detail: "nobody has approved a budget for this client", provider_id: null, who: "w" })).toBe("Nobody has approved a budget for this client.");
});

test("a real run without a file is no test fixture", () => {
  expect(hasNoFile({ synthetic: false, asset_count: 0, media_status: null })).toBe(true);
  expect(hasNoFile({ synthetic: true, asset_count: 0 })).toBe(false);
  expect(statusOf({ synthetic: true, asset_count: 0 }).origin).toBe("TEST_FIXTURE");
  expect(hasNoFile({ synthetic: false })).toBe(false); // a page that does not know the number says "unknown"
});

test("the page is offered to those who may read it", () => {
  const has = (k: "super_admin" | "client" | "client_viewer") => portalNav(k).some((g) => g.items.some((i) => i.href === "/spending"));
  expect([has("super_admin"), has("client"), has("client_viewer")]).toEqual([true, true, false]);
});

test("a held piece says what is missing, what was not ordered and what is kept", () => {
  const part = (p: string, because: "unavailable" | "not_ordered") => ({ part: p, because, unit_id: null, provider_id: "elevenlabs" });
  expect(heldText({ provider: "ElevenLabs", held: [part("voice", "unavailable"), part("voice", "not_ordered"), part("voice", "not_ordered")] })).toBe(
    "This piece is held because ElevenLabs is unavailable. Missing because of it: 1 voice. Not ordered any more: 2 voices.",
  );
  expect(keptText({ kept: [{ part: "script", count: 1 }, { part: "picture", count: 3 }] })).toBe("Already made and kept: 1 script, 3 pictures.");
  expect(keptText({ kept: [] })).toBe("Nothing was made before it stopped.");
});
