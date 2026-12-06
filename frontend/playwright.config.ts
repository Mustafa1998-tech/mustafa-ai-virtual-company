import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  timeout: 60_000,
  use: {
    baseURL: "http://127.0.0.1:5173",
    browserName: "chromium",
    trace: "off",
    screenshot: "only-on-failure",
    video: "off",
    launchOptions: {
      args: ["--disable-gpu", "--use-gl=swiftshader"],
    },
    ...devices["Desktop Chrome"],
  },
});
