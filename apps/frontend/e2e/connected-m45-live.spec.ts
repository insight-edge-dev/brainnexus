/**
 * Mission 45: an open page hears that something changed. Fixture backend: which events a person gets is tested with real open
 * streams in apps/backend (test_m45_live.py). Here: the page reads again at once, stops when the stream is closed for it, works
 * without a stream, and the proxy hands events on as they come.
 */
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { expect, test, type Page } from "@playwright/test";
import { NextRequest } from "next/server";
import { GET } from "../app/api/sandbox/[...path]/route";
import { installM37 } from "./fixtures/m37-backend";
import { m41Gets, serveMedia } from "./fixtures/m41-backend";

const EVENT = 'event: changed\ndata: {"kind":"approvals","brand_id":"fx-brand"}\n\n';
/** The stream of the fixture: one answer for each time the page connects; the last one is repeated. */
async function stream(page: Page, answers: { status?: number; body: string }[]) {
  const asked: string[] = [];
  await page.route("**/api/sandbox/live", (route) => {
    const a = answers[Math.min(asked.length, answers.length - 1)];
    asked.push(route.request().url());
    return route.fulfill({ status: a.status ?? 200, contentType: a.status ? "application/json" : "text/event-stream", body: a.body });
  });
  return asked;
}
const reads = (calls: { path: string; search: string }[]) => calls.filter((c) => c.path === "content/items" && c.search.includes("awaiting_approval")).length;

test("a change is read at once, not at the next turn", async ({ page }) => {
  const log = await installM37(page, m41Gets("editor"));
  await serveMedia(page);
  const asked = await stream(page, [{ body: "retry: 60000\nevent: ready\ndata: {}\n\n" + EVENT + EVENT }]);
  await page.goto("/");
  await expect(page.getByTestId("activity-review").getByTestId("content-row")).toHaveCount(1);
  await expect.poll(() => reads(log.calls), { timeout: 8_000 }).toBeGreaterThanOrEqual(2); // the ordinary turn comes after 15 seconds
  expect(asked).toHaveLength(1); // one connection for the whole page
});

test("a stream that is closed for the person is not opened again, and the page goes on", async ({ page }) => {
  await installM37(page, m41Gets("editor"));
  await serveMedia(page);
  const asked = await stream(page, [{ body: 'retry: 200\nevent: closed\ndata: {"code":"ACCESS_NONE"}\n\n' }]);
  await page.goto("/");
  await expect.poll(() => asked.length).toBe(1);
  await page.waitForTimeout(1_500);
  expect(asked).toHaveLength(1);
  await expect(page.getByTestId("activity-review").getByTestId("content-row")).toHaveCount(1);
});

test("too many open pages: this one shows the same without a stream", async ({ page }) => {
  await installM37(page, m41Gets("editor"));
  await serveMedia(page);
  const asked = await stream(page, [{ status: 429, body: '{"error_code":"TOO_MANY_STREAMS"}' }]);
  await page.goto("/content");
  await expect.poll(() => asked.length).toBe(1);
  await page.waitForTimeout(1_000);
  expect(asked).toHaveLength(1);
  await expect(page.getByTestId("content-row").first()).toBeVisible();
});

test("the proxy hands on each event when it comes and ends the stream with the page", async () => {
  let gone = false;
  let accept: string | undefined;
  const server = createServer((req, res) => {
    accept = req.headers.accept;
    res.writeHead(200, { "content-type": "text/event-stream" });
    res.write(EVENT); // and nothing more: the answer stays open
    res.on("close", () => (gone = true));
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  const before = { base: process.env.BN_SANDBOX_API_BASE, token: process.env.BN_SANDBOX_API_TOKEN, env: process.env.BN_ENV };
  Object.assign(process.env, { BN_SANDBOX_API_BASE: `http://127.0.0.1:${(server.address() as AddressInfo).port}`, BN_SANDBOX_API_TOKEN: "fixture-only-".repeat(3), BN_ENV: "test" });
  const page = new AbortController();
  try {
    const res = await GET(new NextRequest("http://127.0.0.1/api/sandbox/live", { signal: page.signal }), { params: Promise.resolve({ path: ["live"] }) });
    expect([res.status, res.headers.get("content-type"), accept]).toEqual([200, "text/event-stream", "text/event-stream"]);
    const first = await res.body!.getReader().read();
    expect(new TextDecoder().decode(first.value)).toBe(EVENT);
    page.abort();
    await expect.poll(() => gone).toBe(true);
  } finally {
    for (const [k, v] of [["BN_SANDBOX_API_BASE", before.base], ["BN_SANDBOX_API_TOKEN", before.token], ["BN_ENV", before.env]] as const) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
    server.closeAllConnections();
    server.close();
  }
});
