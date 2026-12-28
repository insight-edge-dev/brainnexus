/**
 * Mission 45: a new client sets up its first brand against the real API, first step to last, at 1440 and at 390. Every step is
 * first sent empty where it can be, so that the page has to say what is missing. Started by
 * apps/backend/src/brain_nexus/tests/test_m45_launch_journey.py on a throwaway database, which checks the records afterwards.
 */
import { expect, test, type Browser, type Page } from "@playwright/test";

const SHOTS = process.env.BN_JOURNEY_SHOTS;
test.skip(process.env.BN_LAUNCH_JOURNEY !== "1", "started by test_m45_launch_journey.py only: it needs a throwaway API");
test.setTimeout(300_000);

async function as(browser: Browser, who: string, width: number): Promise<Page> {
  const url = process.env.BN_E2E_BASE_URL as string;
  const context = await browser.newContext({ baseURL: url, viewport: { width, height: width < 600 ? 844 : 900 }, hasTouch: width < 600 });
  await context.addCookies([{ name: "bn_dev_principal", value: who, url }]);
  return context.newPage();
}

for (const width of [1440, 390])
  test(`a new client, first step to last (${width})`, async ({ browser }) => {
    const [first, second] = [await as(browser, `first${width}`, width), await as(browser, `second${width}`, width)];
    const problems: string[] = [];
    for (const p of [first, second]) {
      p.on("pageerror", (e) => problems.push(String(e)));
      p.on("response", (r) => r.status() >= 500 && problems.push(`${r.status()} ${new URL(r.url()).pathname}`));
    }
    let n = 0;
    const seen = async (page: Page, name: string) => {
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `${name} fits the screen`).toBeLessThanOrEqual(0);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/${width}-${String(++n).padStart(2, "0")}-${name}.png`, fullPage: true });
    };
    const at = (step: string) => expect(first.getByTestId(`panel-${step}`)).toBeVisible();
    const next = () => first.getByTestId("step-save").click();

    await first.goto("/onboarding");
    await expect(first.getByTestId("launch-empty")).toContainText("Add the first brand");
    await seen(first, "empty");
    await first.getByTestId("add-brand").click();
    await first.getByTestId("new-brand-save").click();
    await expect(first.getByTestId("field-error")).toContainText("Write the name of the brand");
    await first.getByTestId("new-brand-name").fill("Harbour Bakery");
    await first.getByTestId("new-brand-save").click();

    await at("identity");
    await next();
    await expect(first.getByTestId("step-wrong")).toBeVisible();
    await seen(first, "identity-refused");
    await first.getByTestId("p-description").fill("Bread and cakes from a small bakery at the harbour.");
    await first.getByTestId("p-audience").fill("People of the town who buy fresh bread.");
    await next();

    await at("places");
    await next();
    await expect(first.getByTestId("field-error")).toHaveCount(2);
    await first.getByTestId("language-en").check();
    await first.getByTestId("region-IN").check();
    await seen(first, "places");
    await next();

    await at("destinations");
    await first.getByTestId("dest-url").fill("http://bakery.example.com");
    await first.getByTestId("dest-add").click();
    await expect(first.getByTestId("field-error").first()).toContainText("https://");
    await first.getByTestId("dest-url").fill("https://bakery.example.com/shop");
    await first.getByTestId("dest-label").fill("Shop");
    await first.getByTestId("dest-add").click();
    await expect(first.getByTestId("dest-row")).toHaveAttribute("data-state", "proposed");
    await expect(first.getByTestId("dest-row")).toContainText("proposed by Ada Sample");
    await expect(first.getByTestId("dest-approve")).toHaveCount(0); // nobody approves their own address
    await seen(first, "addresses");

    await first.getByTestId("step-goals").click();
    await next();
    await expect(first.getByTestId("step-wrong")).toBeVisible();
    await first.getByTestId("goal-metric").fill("approved posts");
    await first.getByTestId("goal-target").fill("12");
    await first.getByTestId("goal-unit").fill("posts");
    await first.getByTestId("goal-owner").selectOption({ label: "Ada Sample" });
    await first.getByTestId("goal-due").fill("2099-03-31");
    await first.getByTestId("rights-basis").selectOption("owned");
    await seen(first, "goals");
    await next();

    await at("people");
    await next();
    await expect(first.getByTestId("field-error")).toContainText("at least one approver");
    await first.getByLabel("Cleo Sample").check();
    await seen(first, "approvers");
    await next();

    await at("accounts");
    await expect(first.getByTestId("route-no-accounts")).toContainText("Accounts for publishing");
    await seen(first, "accounts");
    await first.getByTestId("step-functions").click();
    await at("functions");
    await first.getByTestId("switch-research").check();
    await first.getByTestId("switch-content").check();
    await seen(first, "functions");
    await first.getByTestId("switch-save").click();

    // Cleo was in the team before the brand existed, and new brands stay closed: the page names the person and the way
    await at("start");
    await expect(first.getByTestId("panel-start")).toContainText("Cannot decide for this brand at the moment: Cleo Sample. Give access to the brand under People and access");
    await expect(first.getByTestId("move-request")).toBeDisabled();
    const button = await first.getByTestId("dry-open").getByRole("button", { name: "Open step: Approvers" }).boundingBox();
    expect(button?.height, "the button stays on one line").toBeLessThan(50);
    expect(await first.getByTestId("dry-functions").evaluate((x) => x.scrollWidth - x.clientWidth), "nothing of the rehearsal is cut").toBeLessThanOrEqual(0);
    await seen(first, "approver-without-access");
    await first.getByTestId("person").filter({ hasText: "Cleo Sample" }).getByTestId("person-access").click();
    await first.getByTestId("access-form").getByLabel("Harbour Bakery", { exact: true }).check();
    await seen(first, "access");
    await first.getByTestId("access-save").click();
    await first.getByTestId("access-dialog-reason").fill("decides about the new brand");
    await first.getByTestId("access-dialog-submit").click();
    await expect(first.getByTestId("access-now")).toContainText("Sees one chosen area");
    await first.getByTestId("step-start").click();
    await expect(first.getByTestId("dry-ready")).toBeVisible();
    await seen(first, "ready");
    await first.getByTestId("move-request").click();
    await seen(first, "ask-dialog");
    await first.getByTestId("move-dialog-reason").fill("everything is answered");
    await first.getByTestId("move-dialog-submit").click();
    await expect(first.getByTestId("waiting")).toContainText("Another administrator has to activate it");
    await expect(first.getByTestId("waiting")).toContainText("Asked by Ada Sample");
    await expect(first.getByTestId("move-activate")).toHaveCount(0);
    await seen(first, "asked");

    await second.goto("/onboarding");
    await expect(second.getByTestId("launch-waiting")).toContainText("waits for activation");
    await second.getByTestId("open-property").click();
    await second.getByTestId("step-destinations").click();
    await second.getByTestId("dest-approve").click();
    await expect(second.getByTestId("dest-row")).toHaveAttribute("data-state", "approved");
    await second.getByTestId("step-start").click();
    await second.getByTestId("move-activate").click();
    await second.getByTestId("move-dialog-reason").fill("looked at every step");
    await second.getByTestId("move-dialog-submit").click();
    await expect(second.getByTestId("property-steps")).toHaveAttribute("data-status", "active");
    await seen(second, "active");

    // the first person comes back later and finds it as it is
    await first.reload();
    await expect(first.getByTestId("launch-property")).toHaveAttribute("data-status", "active");
    await expect(first.getByTestId("add-brand")).toBeDisabled(); // the plan allows one brand, and the page says so
    await expect(first.getByTestId("launch-board")).toContainText("The plan allows one brand, and it is used.");
    await seen(first, "back-again");
    expect(problems).toEqual([]);
  });
