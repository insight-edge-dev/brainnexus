import { defineConfig, devices } from "@playwright/test";

const PORT = Number(process.env.BN_E2E_PORT ?? 3100);
const DEMO_RUNS_DIR = `${process.cwd()}/.e2e-demo-runs/${PORT}`;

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
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    // Runs against the production build (`next build` must run first).
    command: `npx next start -H 127.0.0.1 -p ${PORT}`,
    url: `http://127.0.0.1:${PORT}/`,
    reuseExistingServer: false,
    timeout: 120_000,
    // Batch 8 lane F: /demo reads demonstration runs from this git-ignored directory (fixtures written by e2e/b8-lane-f).
    env: { NEXT_TELEMETRY_DISABLED: "1", BN_API_MODE: "offline-demo", BN_PROTO_NAMED_APPROVER: "", BN_DEMO_RUNS_DIR: DEMO_RUNS_DIR },
  },
});
