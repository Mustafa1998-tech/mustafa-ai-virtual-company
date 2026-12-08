import { defineConfig, devices } from "@playwright/test";

// The virtual office renders a real WebGL scene. Headless Chromium falls back
// to SwiftShader (software), which caps the render loop near 1 FPS and makes
// time-based behaviour impossible to observe. These tests therefore run in a
// real browser window by default so the GPU is used; set PW_HEADLESS=1 to
// force the software path when no display is available.
export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  timeout: 90_000,
  use: {
    baseURL: "http://127.0.0.1:5173",
    browserName: "chromium",
    headless: process.env.PW_HEADLESS === "1",
    trace: "off",
    screenshot: "only-on-failure",
    video: "off",
    launchOptions: {
      args: ["--disable-background-timer-throttling", "--disable-renderer-backgrounding"],
    },
    ...devices["Desktop Chrome"],
  },
});
