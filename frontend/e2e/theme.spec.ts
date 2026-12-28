import { expect, test } from "@playwright/test";

test.use({ colorScheme: "light" });

test("the appearance choice applies at once and survives a reload", async ({ page }) => {
  const html = page.locator("html");
  await page.goto("/en/login");
  await expect(html).not.toHaveClass(/\bdark\b/); // follows the (light) device by default

  await page.getByRole("button", { name: "Appearance" }).click();
  await page.getByRole("menuitemradio", { name: "Dark" }).click();
  await expect(html).toHaveClass(/\bdark\b/);

  // Applied before the first paint on the next load, in either language.
  await page.goto("/ar/login");
  await expect(html).toHaveClass(/\bdark\b/);

  await page.getByRole("button", { name: "المظهر" }).click();
  await page.getByRole("menuitemradio", { name: "حسب الجهاز" }).click();
  await expect(html).not.toHaveClass(/\bdark\b/);
  expect(await page.evaluate(() => localStorage.getItem("eshbelia.theme"))).toBeNull();
});
