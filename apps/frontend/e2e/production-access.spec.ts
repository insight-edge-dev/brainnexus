import { expect, test } from "@playwright/test";
import { NextRequest } from "next/server";
import { configuredPrincipals, tokenFor } from "../src/lib/dev-principal";
import { GET, POST } from "../app/api/sandbox/[...path]/route";
import { GET as demo } from "../app/api/demo/[...path]/route";
import { GET as labels } from "../app/api/dev-principal/route";

test("T13 deployed API refuses development fallback and foreign origins", async () => {
  const previous = process.env.BN_ENV;
  const request = new NextRequest("https://brainnexus.com/api/sandbox/context");
  const ctx = { params: Promise.resolve({ path: ["context"] }) };
  try {
    for (const mode of ["production", "staging", "unknown", ""]) {
      process.env.BN_ENV = mode;
      const env = { BN_ENV: mode, BN_SANDBOX_API_TOKEN: "unused", BN_SANDBOX_API_PRINCIPALS: JSON.stringify({ demo: "unused".repeat(4) }) };
      expect(configuredPrincipals(env).size).toBe(0);
      expect(tokenFor("demo", env)).toBeNull();
      expect((await GET(request, ctx)).status).toBe(401);
      expect((await labels(request)).status).toBe(404);
      expect((await demo(request, ctx)).status).toBe(404);
      const foreign = new NextRequest(request.url, { method: "POST", headers: {
        host: "brainnexus.com", origin: "https://example.invalid", cookie: "__Host-bn_session=invalid",
      } });
      expect((await POST(foreign, ctx)).status).toBe(403);
    }
  } finally {
    if (previous === undefined) delete process.env.BN_ENV;
    else process.env.BN_ENV = previous;
  }
});
