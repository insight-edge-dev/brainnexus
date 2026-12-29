/**
 * Mission 48 (PROPOSED ADR-0088; beyond RC4): a notice about a release opens the place where its next step is done. Hermetic fixture backend;
 * who is told what, and when, is proved by test_m48_release_notices.
 */
import { expect, test } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { CTX_EDITOR, installM37 } from "./fixtures/m37-backend";
import { m38Gets, notification } from "./fixtures/m38-backend";

const N = "clients/fx-client-a/notifications";
const notice = (id: string, kind: string, title: string) => ({ ...notification(id, false), kind, title, detail: "Next: somebody does this step.", subject_type: "content", subject_id: "pr-00000000-0000-4000-8000-000000000048", brand_id: "fx-brand-a" });

for (const width of [1440, 390])
  test(`a release that waits opens Publishing, an approved piece opens its page (${width})`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await installM37(page, { ...m38Gets(CTX_EDITOR), [N]: { items: [
      notice("fx-1", "release_needs_go", "YouTube: a release waits for the GO: Fixture piece"), notice("fx-2", "publication_to_plan", "Approved for WhatsApp, not planned yet: Fixture piece"),
      notification("fx-3", false)], total: 3 } });
    await page.goto("/workspace?tab=notifications");
    const rows = page.getByTestId("ntf-row");
    await expect(rows).toHaveCount(3);
    await expect(rows.nth(0)).toContainText("a release waits for the GO: Fixture piece");
    await expect(rows.nth(1).getByTestId("ntf-open-piece")).toHaveAttribute("href", "/content/pr-00000000-0000-4000-8000-000000000048");
    await expect(rows.nth(2).getByTestId("ntf-open-publishing")).toHaveCount(0); // other notices stay as they were
    await expect(rows.nth(2).getByTestId("ntf-open-piece")).toHaveCount(0);
    await usable(page, `notices of a release ${width}`);
    await rows.nth(0).getByTestId("ntf-open-publishing").click();
    await expect(page).toHaveURL(/tab=publishing/);
    await expect(page.getByTestId("ws-notifications")).toHaveCount(0);
  });
