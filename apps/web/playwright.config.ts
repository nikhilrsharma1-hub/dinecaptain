import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  use: { baseURL: "http://localhost:4173", trace: "off" },
  webServer: { command: "pnpm vite preview --mode prototype --outDir dist-prototype --port 4173 --strictPort", url: "http://localhost:4173", reuseExistingServer: true },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1720, height: 1000 } } },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
});
