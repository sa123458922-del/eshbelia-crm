import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests run against a running stack with the demo data seeded
 * (`make up && make seed`, or the API and `next start` locally). They sign in as the seed
 * users, so set E2E_PASSWORD (or SEED_USER_PASSWORD) to the seed password.
 *
 * The tests change data (they reserve units and record payments), so they run one at a
 * time; reseed to start from a clean slate.
 *
 * PW_CHANNEL picks an installed browser (msedge, chrome) instead of Playwright's own
 * Chromium, which CI installs with `npx playwright install --with-deps chromium`.
 */
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    timezoneId: "Africa/Cairo",
  },
  projects: [
    {
      name: "chromium",
      use: { ...devices["Desktop Chrome"], channel: process.env.PW_CHANNEL || undefined },
    },
  ],
});
