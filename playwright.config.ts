import { defineConfig } from "@playwright/test";

const recordDemo = process.env.ORBIT_RECORD_DEMO === "1";

export default defineConfig({
  testDir: "./tests/browser",
  outputDir: "test-results/browser",
  timeout: 120_000,
  expect: { timeout: 15_000 },
  workers: 1,
  reporter: "list",
  use: {
    baseURL: process.env.ORBIT_TEST_WEB_URL ?? "http://127.0.0.1:3000",
    browserName: "chromium",
    actionTimeout: 15_000,
    navigationTimeout: 20_000,
    channel: process.env.ORBIT_TEST_CHROMIUM_CHANNEL,
    viewport: { width: 1280, height: 900 },
    screenshot: "only-on-failure",
    video: recordDemo ? { mode: "on", size: { width: 960, height: 675 } } : "off",
    trace: "off",
  },
});
