import { defineConfig } from "@playwright/test";

// Runs against servers that are already up. It signs in with the seeded accounts and creates real tests in that database.
export default defineConfig({
  testDir: "e2e",
  workers: 1, // one account may have only one running attempt per test, and the steps build on each other
  timeout: 90_000,
  reporter: "list",
  use: {
    baseURL: process.env.E2E_URL ?? "http://127.0.0.1:3000",
    channel: "chrome",
    viewport: { width: 1440, height: 900 },
    screenshot: "only-on-failure",
  },
});
