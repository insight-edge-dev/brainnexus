import { defineConfig, devices } from "@playwright/test";

const PORT = Number(process.env.BN_E2E_PORT ?? 3100);
const DEMO_RUNS_DIR = `${process.cwd()}/.e2e-demo-runs/${PORT}`;
// Home lane E: a second server on the same build in Connected Sandbox Mode for e2e/connected-*.spec.ts. Its BFF points at
// a closed loopback port (discard, :9), so nothing can reach the live sandbox; the specs answer /api/** from fixtures.
const CONNECTED_PORT = Number(process.env.BN_E2E_CONNECTED_PORT ?? PORT + 50);
const CONNECTED = /connected-.*\.spec\.ts$/;

// Mission 38 (K-S1): an unset BN_ENV now fails closed (no dev principals). The test runner imports route modules
// directly, so it declares its mode explicitly; tests that model deployments set BN_ENV themselves.
process.env.BN_ENV ??= "test";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  // Host note: with the default worker count (half the cores) every page navigation timed out on this
  // Windows host (2 runs, 22-24 failures); 2 workers passed. Cause not diagnosed.
  workers: 2,
  forbidOnly: true,
  retries: 0,
  reporter: [["list"], ["html", { open: "never" }]],
  use: { baseURL: `http://127.0.0.1:${PORT}`, trace: "off" },
  projects: [
    { name: "chromium", testIgnore: CONNECTED, use: { ...devices["Desktop Chrome"] } },
    { name: "connected-fixtures", testMatch: CONNECTED, use: { ...devices["Desktop Chrome"], baseURL: `http://127.0.0.1:${CONNECTED_PORT}` } },
  ],
  webServer: [
    {
      // Runs against the production build (`next build` must run first).
      command: `npx next start -H 127.0.0.1 -p ${PORT}`,
      url: `http://127.0.0.1:${PORT}/`,
      reuseExistingServer: false,
      timeout: 120_000,
      // Batch 8 lane F: /demo reads demonstration runs from this git-ignored directory (fixtures written by e2e/b8-lane-f).
      env: { NEXT_TELEMETRY_DISABLED: "1", BN_ENV: "test", BN_API_MODE: "offline-demo", BN_PROTO_NAMED_APPROVER: "", BN_DEMO_RUNS_DIR: DEMO_RUNS_DIR },
    },
    {
      command: `npx next start -H 127.0.0.1 -p ${CONNECTED_PORT}`,
      url: `http://127.0.0.1:${CONNECTED_PORT}/`,
      reuseExistingServer: false,
      timeout: 120_000,
      env: {
        NEXT_TELEMETRY_DISABLED: "1", BN_ENV: "test",
        BN_API_MODE: "connected-sandbox",
        BN_SANDBOX_API_BASE: "http://127.0.0.1:9",
        BN_SANDBOX_API_TOKEN: "",
        BN_PROTO_NAMED_APPROVER: "",
        BN_DEMO_RUNS_DIR: `${DEMO_RUNS_DIR}-connected`,
      },
    },
  ],
});
