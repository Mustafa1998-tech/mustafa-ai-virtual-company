import { expect, test } from "@playwright/test";

test("opens the Arabic dynamic hiring flow", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator('.status-panel [data-action="employee-open"]')).toBeVisible();
  await page.locator('[data-action="employee-open"]').first().evaluate((element) => (element as HTMLElement).click());
  await expect(page.locator('[data-page="employees"]')).toBeAttached();
  await expect(page.locator('[data-page="employees"] [data-action="hire-open"]')).toBeAttached();
});
