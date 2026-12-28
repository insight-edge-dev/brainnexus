/** Mission 44 release: a sign-in belongs to the browser that started it, and an invited person can take an invitation up. */
import { createServer, type Server } from "node:http";
import { expect, test } from "@playwright/test";
import { NextRequest } from "next/server";
import { POST } from "../app/api/auth/[...path]/route";
import { invitationLink, readInvitation } from "../src/lib/sign-in-link";

const STATE = "state-of-this-browser-0123456789";
const seen: { url: string; body: string; cookie: string }[] = [];
let server: Server;
const before = process.env.BN_SANDBOX_API_BASE;

test.describe.configure({ mode: "serial" });
test.beforeAll(async () => {
  server = createServer((req, res) => {
    let body = "";
    req.on("data", (d) => (body += d));
    req.on("end", () => {
      seen.push({ url: req.url ?? "", body, cookie: req.headers.cookie ?? "" });
      res.setHeader("content-type", "application/json");
      if (/callback|complete/.test(req.url ?? "")) res.setHeader("set-cookie", "__Host-bn_session=opaque; Path=/; Secure; HttpOnly");
      res.end(JSON.stringify({ authorization_url: "https://idp.example/a", state: STATE, expires_in_s: 600 }));
    });
  });
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  process.env.BN_SANDBOX_API_BASE = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
});
test.afterAll(() => {
  if (before === undefined) delete process.env.BN_SANDBOX_API_BASE;
  else process.env.BN_SANDBOX_API_BASE = before;
  server.close();
});

const post = (path: string, body: unknown, cookie = "") =>
  POST(new NextRequest(`https://console.example/api/auth/${path}`, { method: "POST", body: JSON.stringify(body), headers: cookie ? { cookie } : {} }), { params: Promise.resolve({ path: path.split("/") }) });
const loginCookie = (r: Response) => r.headers.getSetCookie().find((c) => c.startsWith("__Host-bn_login="))!;

for (const [start, end, to] of [
  ["login", "callback", ["/auth/v1/login", "/auth/v1/callback"]],
  ["invitation/start", "invitation/complete", ["/sandbox/v1/invitations/accept/start", "/sandbox/v1/invitations/accept/complete"]],
] as const) {
  test(`${end}: only the browser that started the sign-in can finish it, once`, async () => {
    seen.length = 0;
    const started = loginCookie(await post(start, { tenant_id: "acme" }));
    expect(started).toMatch(/Secure/i);
    expect(started).toMatch(/HttpOnly/i);
    const mine = started.split(";")[0];
    const done = { state: STATE, code: "code" };
    // another browser (no cookie), another sign-in's cookie, and a state nobody asked for: refused before the backend
    for (const [body, cookie] of [[done, ""], [done, "__Host-bn_login=another-browser-0123456789abcdef"], [{ code: "code" }, mine]] as const) {
      const r = await post(end, body, cookie);
      expect(r.status).toBe(401);
      expect((await r.json()).error_code).toBe("LOGIN_NOT_STARTED_HERE");
      expect(r.headers.getSetCookie()).toEqual([]);
    }
    expect(seen.map((s) => s.url)).toEqual([to[0]]);
    const ok = await post(end, done, mine);
    expect(ok.status).toBe(200);
    expect(seen.map((s) => s.url)).toEqual([to[0], to[1]]);
    expect(seen[1].cookie).not.toContain("bn_login");
    expect(ok.headers.getSetCookie().some((c) => c.startsWith("__Host-bn_session="))).toBe(true);
    expect(loginCookie(ok)).toMatch(/__Host-bn_login=;.*Max-Age=0/i);
  });
}

test("several open tabs each keep their own sign-in, the oldest falls out", async () => {
  const old = ["a", "b", "c", "d"].map((x) => x.repeat(20)).join(".");
  const c = loginCookie(await post("login", {}, `__Host-bn_login=${old}`));
  expect(c.split(";")[0]).toBe(`__Host-bn_login=${["b", "c", "d"].map((x) => x.repeat(20)).join(".")}.${STATE}`);
});

test("an invitation link carries client and token behind the #, and nothing else is read as one", () => {
  const i = { client: "acme", token: "bninv1.abcDEF_-0123456789" };
  const link = invitationLink("https://console.example", i);
  expect(new URL(link).search).toBe("");
  expect(readInvitation(new URL(link).hash)).toEqual(i);
  for (const bad of ["", "#client=acme", "#token=bninv1.abcDEF_-0123456789", "#client=acme&token=other.abcdefghijk", "#client=../x&token=bninv1.abcDEF_-0123456789"]) expect(readInvitation(bad)).toBeNull();
});
