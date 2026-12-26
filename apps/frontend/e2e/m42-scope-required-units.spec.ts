/** Mission 42: the "client / brand must be selected" detection (pure; no browser, no backend). */
import { expect, test } from "@playwright/test";
import { missingScope, workspaceHref } from "../src/lib/scope-required";

const e = (status: number, error_code: string, message: string) => ({ status, error_code, message });

test("the dedicated codes decide, whatever the message says", () => {
  expect(missingScope(e(422, "BRAND_REQUIRED", "any text"))).toBe("brand");
  expect(missingScope(e(422, "CLIENT_REQUIRED", "any text"))).toBe("client");
  expect(missingScope(e(403, "BRAND_REQUIRED", "any text"))).toBeNull();
  // research routes: still the shared code, so status, code and message are all required
  expect(missingScope(e(422, "VALIDATION_FAILED", "brand_id is required for a multi-brand principal"))).toBe("brand");
  expect(missingScope(e(422, "VALIDATION_FAILED", "tenant_id is required for a platform administrator"))).toBeNull();
  // the same code is used for every other rejected request
  expect(missingScope(e(422, "VALIDATION_FAILED", "request failed sandbox contract validation"))).toBeNull();
  expect(missingScope(e(422, "VALIDATION_FAILED", "field brand_id is required for a multi-brand principal"))).toBeNull();
  expect(missingScope(e(422, "INVALID_WINDOW", "brand_id is required for a multi-brand principal"))).toBeNull();
  expect(missingScope(e(403, "VALIDATION_FAILED", "brand_id is required for a multi-brand principal"))).toBeNull();
  expect(missingScope(e(0, "NETWORK", "fetch failed"))).toBeNull();
  expect(missingScope(null)).toBeNull();
});

test("a page maps to the workspace tab that holds the same work; anything else opens the workspace", () => {
  expect(workspaceHref("/media")).toBe("/workspace?tab=media");
  expect(workspaceHref("/platforms")).toBe("/workspace?tab=connections");
  expect(workspaceHref("/cockpit")).toBe("/workspace?tab=analytics");
  expect(workspaceHref("/mediation")).toBe("/workspace");
  expect(workspaceHref("/research")).toBe("/workspace");
  expect(workspaceHref(null)).toBe("/workspace");
});
