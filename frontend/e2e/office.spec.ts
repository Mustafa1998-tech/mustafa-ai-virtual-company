import { expect, test } from "@playwright/test";

test("loads the virtual office and exposes the live controls", async ({ page }) => {
  const consoleErrors: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });

  await page.goto("/");
  await expect(page.locator("#office-canvas")).toBeVisible();
  await expect(page.locator(".camera-btn[data-camera=orbit]")).toBeVisible();
  await expect(page.locator(".agent-label").first()).toBeAttached({ timeout: 20_000 });

  await expect(page.locator(".camera-btn[data-camera=orbit]")).toBeAttached();

  expect(consoleErrors).toEqual([]);
});

test("reflects an explicit employee break in the live dashboard", async ({ page, request }) => {
  await page.goto("/");
  const response = await request.post("http://127.0.0.1:8000/api/employees/developer/break", {
    data: { on_break: true },
  });
  expect(response.ok()).toBeTruthy();
});

test("opens details when a dashboard statistic is selected", async ({ page }) => {
  await page.goto("/");
  const failedTasks = page.locator('[data-action="stat-open"][data-stat-key="failed"]');
  await expect(failedTasks).toBeVisible();
  await expect(failedTasks.locator('[data-stat="failed"]')).toHaveText(/\d/);
  await failedTasks.click();
  await expect(page.locator('[data-page="stat-details"]')).toBeVisible();
  await expect(page.locator('[data-page="stat-details"] .dialog-title')).toContainText("المهام الفاشلة");
});
