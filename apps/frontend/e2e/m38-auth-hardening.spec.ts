import { expect, test } from "@playwright/test";
import { getApiMode } from "../src/lib/mode";
import { configuredPrincipals, DEV_AUTH_SETTINGS, sessionOnly, tokenFor, unsafeAuthConfig } from "../src/lib/dev-principal";

// Mission 38 (K-S1): development authentication fails closed outside explicit dev/test modes and can never be
// re-enabled at runtime in a production build. Values used here are inert placeholders.
const TOKENS = {
  BN_SANDBOX_API_TOKEN: "placeholder-token-value",
  BN_SANDBOX_API_PRINCIPALS: JSON.stringify({ demo: "placeholder".repeat(3) }),
};

test("unset BN_ENV fails closed: no dev principals", () => {
  expect(sessionOnly({}, "")).toBe(true);
  expect(configuredPrincipals({ ...TOKENS }).size).toBe(0);
  expect(tokenFor("demo", { ...TOKENS })).toBeNull();
});

test("explicit dev/test modes keep the sandbox principals in a non-production build", () => {
  for (const mode of ["dev", "development", "test"]) {
    expect(sessionOnly({ BN_ENV: mode }, "")).toBe(false);
  }
  expect(configuredPrincipals({ BN_ENV: "dev", ...TOKENS }, ).size).toBe(2);
  expect(unsafeAuthConfig({ BN_ENV: "dev", ...TOKENS }, "")).toEqual([]);
});

test("a production build ignores a runtime BN_ENV=dev override", () => {
  for (const mode of ["dev", "development", "test", undefined]) {
    const env = { BN_ENV: mode, ...TOKENS };
    expect(sessionOnly(env, "production")).toBe(true);
  }
});

test("the offline demo, which needs no sign-in, exists in development and test only", () => {
  const before = { env: process.env.BN_ENV, mode: process.env.BN_API_MODE };
  try {
    process.env.BN_API_MODE = "offline-demo";
    for (const mode of ["production", "staging", "Production", "prod", "", undefined]) {
      if (mode === undefined) delete process.env.BN_ENV; else process.env.BN_ENV = mode;
      expect(getApiMode()).toBe("connected-sandbox");
      expect(unsafeAuthConfig({ BN_ENV: mode, BN_API_MODE: "Offline-Demo" }, "").join(" ")).toContain("BN_API_MODE");
      expect(unsafeAuthConfig({ BN_ENV: mode, NEXT_PUBLIC_BN_API_MODE: "mock" }, "").join(" ")).toContain("NEXT_PUBLIC_BN_API_MODE");
    }
    process.env.BN_ENV = "test";
    expect(getApiMode()).toBe("offline-demo");
    expect(unsafeAuthConfig({ BN_ENV: "production", BN_API_MODE: "connected-sandbox" }, "production")).toEqual([]);
  } finally {
    if (before.env === undefined) delete process.env.BN_ENV; else process.env.BN_ENV = before.env;
    if (before.mode === undefined) delete process.env.BN_API_MODE; else process.env.BN_API_MODE = before.mode;
  }
});

test("every local token stops a server, whatever its name", () => {
  for (const mode of ["production", "staging", "Production", "", undefined]) {
    for (const k of DEV_AUTH_SETTINGS) {
      const problems = unsafeAuthConfig({ BN_ENV: mode, [k]: "placeholder-token-value" }, "");
      expect(problems).toEqual([`${k} is a development-only setting`]);
    }
  }
});

test("a development token goes to this computer's backend only", () => {
  for (const base of ["https://api.example.com", "http://backend:8000", "http://127.0.0.1.example.com", "not a url"]) {
    const env = { BN_ENV: "dev", ...TOKENS, BN_SANDBOX_API_BASE: base };
    expect(tokenFor("demo", env)).toBeNull();
    expect(unsafeAuthConfig(env, "")).toHaveLength(1);
  }
  for (const base of ["http://127.0.0.1:8000", "http://localhost:8000/", ""]) {
    expect(configuredPrincipals({ BN_ENV: "dev", ...TOKENS, BN_SANDBOX_API_BASE: base }).size).toBe(2);
  }
});

test("startup guard: production build refuses dev modes, unset BN_ENV and dev credentials", () => {
  expect(unsafeAuthConfig({ BN_ENV: "production" }, "production")).toEqual([]);
  expect(unsafeAuthConfig({ BN_ENV: "staging" }, "production")).toEqual([]);
  for (const mode of ["dev", "test", "development", undefined, ""]) {
    const p = unsafeAuthConfig({ BN_ENV: mode }, "production");
    expect(p.length).toBeGreaterThan(0);
    expect(p[0]).toContain("production build requires BN_ENV=production or staging");
  }
  const withTokens = unsafeAuthConfig({ BN_ENV: "production", ...TOKENS, BN_PROTO_DEV_TOKENS: "{}x" }, "production");
  expect(withTokens).toEqual([
    "BN_SANDBOX_API_TOKEN is a development-only setting",
    "BN_SANDBOX_API_PRINCIPALS is a development-only setting",
    "BN_PROTO_DEV_TOKENS is a development-only setting",
  ]);
  // names only: no value ever appears in a message
  expect(withTokens.join(" ")).not.toContain("placeholder");
});

test("non-production build: deployed or unset BN_ENV with dev credentials is unsafe; empty values are not", () => {
  for (const mode of ["production", "staging", undefined]) {
    expect(unsafeAuthConfig({ BN_ENV: mode, ...TOKENS }, "")).toHaveLength(2);
  }
  expect(unsafeAuthConfig({ BN_ENV: "production", BN_SANDBOX_API_TOKEN: "  " }, "")).toEqual([]);
});
