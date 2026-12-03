import { defineConfig, devices } from "@playwright/test";

/** End-to-end tests of the real app: built web app (vite preview) + API on a fresh database. */
export default defineConfig({
  testDir: "e2e-app",
  timeout: 60_000,
  fullyParallel: false,
  workers: 1,
  use: { baseURL: "http://localhost:4174", trace: "off" },
  webServer: [
    {
      command: "uv run python scripts/e2e_server.py 8010",
      cwd: "../../services/api",
      url: "http://127.0.0.1:8010/api/health",
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: "pnpm vite build && pnpm vite preview --port 4174 --strictPort",
      env: { API_URL: "http://127.0.0.1:8010" },
      url: "http://localhost:4174/login",
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
});
