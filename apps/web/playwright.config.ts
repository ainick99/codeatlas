import { defineConfig, devices } from "@playwright/test";

// End-to-end tests run against the whole stack through the edge proxy (Caddy), the way a
// browser reaches it. Start the stack first: see docs/operations/LOCAL_DEVELOPMENT.md.
const baseURL = process.env.E2E_BASE_URL ?? "http://localhost:8090";

// CI uses Playwright's bundled Chromium. Locally, E2E_BROWSER_CHANNEL=msedge (or chrome) uses an
// installed, vendor-signed browser instead, which also works where Windows Smart App Control
// blocks unsigned downloaded binaries.
const channel = process.env.E2E_BROWSER_CHANNEL || undefined;

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], channel } }],
});
