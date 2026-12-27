import { defineConfig, devices } from "@playwright/test";

const WEB = 3100;
const API = 8101;

/**
 * With REAL_BACKEND=1, the tests in tests/real use the real FastAPI backend with the isolated test
 * database. Start backend/tests/browser_backend.py first. It has to end by itself, because it
 * removes its temporary schema at the end.
 */
const real = Boolean(process.env.REAL_BACKEND);

/** Browser tests against the built application. They never use Gemini. */
export default defineConfig({
  testDir: real ? "tests/real" : "tests/e2e",
  timeout: real ? 150_000 : 30_000, // the test database is far away
  expect: { timeout: real ? 40_000 : 8_000 },
  fullyParallel: true,
  workers: 4,
  reporter: [["list"]],
  use: {
    baseURL: `http://localhost:${WEB}`, screenshot: "only-on-failure",
    contextOptions: { reducedMotion: "reduce" },
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], channel: "chrome", viewport: { width: 1280, height: 800 } } },
    { name: "phone", use: { ...devices["Pixel 7"], channel: "chrome" } },
  ],
  webServer: [
    ...(real ? [] : [{
      command: "node tests/mock-api.mjs",
      url: `http://localhost:${API}/health`,
      env: { MOCK_PORT: String(API), MOCK_PACE: "0.4", MOCK_STATUS_AFTER: "6,14,24,28" },
    }]),
    {
      // Run "npm run build" first. The address of the API is fixed while building.
      command: `npx next start -p ${WEB}`,
      url: `http://localhost:${WEB}`,
      env: { BACKEND_URL: `http://localhost:${API}` },
    },
  ],
});
