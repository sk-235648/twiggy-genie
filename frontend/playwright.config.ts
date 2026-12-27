import { defineConfig, devices } from "@playwright/test";

const WEB = 3100;
const API = 8101;

/** Browser tests against the built application and an imitated API. They never use Gemini. */
export default defineConfig({
  testDir: "tests/e2e",
  timeout: 30_000,
  expect: { timeout: 8_000 },
  fullyParallel: true,
  workers: 4,
  reporter: [["list"]],
  use: { baseURL: `http://localhost:${WEB}`, channel: "chrome", trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], channel: "chrome", viewport: { width: 1280, height: 800 } } },
    { name: "phone", use: { ...devices["Pixel 7"], channel: "chrome" } },
  ],
  webServer: [
    {
      command: "node tests/mock-api.mjs",
      url: `http://localhost:${API}/health`,
      env: { MOCK_PORT: String(API), MOCK_PACE: "0.4", MOCK_STATUS_AFTER: "6,12,15,18" },
    },
    {
      // Run "npm run build" first. The address of the API is fixed while building.
      command: `npx next start -p ${WEB}`,
      url: `http://localhost:${WEB}`,
      env: { BACKEND_URL: `http://localhost:${API}` },
    },
  ],
});
