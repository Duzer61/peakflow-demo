import { defineConfig, devices } from "@playwright/test";

const webPort = Number(process.env.PEAKFLOW_E2E_WEB_PORT ?? 5173);
const baseURL = `http://127.0.0.1:${webPort}`;

export default defineConfig({
  testDir: "./tests/e2e",
  outputDir: "../test-results",
  forbidOnly: true,
  retries: 0,
  workers: 1,
  reporter: "list",
  use: { baseURL, trace: "off", screenshot: "off" },
  projects: [
    { name: "desktop-chromium", use: { ...devices["Desktop Chrome"] } },
    { name: "mobile-chromium", use: { ...devices["Pixel 7"] } },
  ],
  webServer: [
    {
      command: "../scripts/test-api",
      url: "http://127.0.0.1:8001/healthz",
      reuseExistingServer: false,
    },
    {
      command: `npm run dev -- --port ${webPort}`,
      env: { PEAKFLOW_E2E: "1" },
      url: baseURL,
      reuseExistingServer: false,
    },
  ],
});
