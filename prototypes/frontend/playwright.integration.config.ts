import { defineConfig, devices } from "@playwright/test";

/**
 * Integration tests for Connected Sandbox Mode.
 * Expects the local FastAPI backend (127.0.0.1:8000) and the Next.js server
 * (BN_API_MODE=connected-sandbox) to be running already. No webServer here.
 */
export default defineConfig({
  testDir: "./e2e-integration",
  fullyParallel: false,
  workers: 1,
  forbidOnly: true,
  retries: 0,
  reporter: [["list"]],
  use: { baseURL: process.env.BN_E2E_BASE_URL ?? "http://127.0.0.1:3100", trace: "off" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
