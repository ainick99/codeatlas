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
  // Locally the dev server compiles each page on its first visit (and again after `next build`,
  // which shares the .next folder), so assertions get longer to settle there. CI tests the
  // production build with the default 5 seconds.
  expect: { timeout: process.env.CI ? 5_000 : 15_000 },
  use: {
    baseURL,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], channel } }],
  // Caddy forwards pages to the Next.js server on port 3000. Start one for the run unless it's
  // already up: the dev server locally, the production build in CI (built by an earlier step).
  // The Compose stack (API, worker, PostgreSQL, Caddy) must be running either way.
  webServer: {
    command: process.env.CI
      ? "pnpm exec next start --hostname 0.0.0.0 --port 3000"
      : "pnpm exec next dev --hostname 127.0.0.1 --port 3000",
    url: "http://127.0.0.1:3000",
    reuseExistingServer: true,
    timeout: 120_000,
  },
});
