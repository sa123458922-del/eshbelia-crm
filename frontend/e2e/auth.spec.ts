import { expect, test } from "@playwright/test";

import { seedPassword, signIn, users } from "./helpers";

test("the app opens in Arabic, right to left", async ({ page }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/ar\/login/);
  const html = page.locator("html");
  await expect(html).toHaveAttribute("lang", "ar");
  await expect(html).toHaveAttribute("dir", "rtl");
  await expect(page.getByRole("heading", { name: "تسجيل الدخول" })).toBeVisible();
});

test("form validation shows each field's message before anything is sent", async ({ page }) => {
  // Guards the form library and its schema adapter: a mismatch between them (zod 4 with
  // @hookform/resolvers 3) throws here instead of showing the messages.
  const pageErrors: Error[] = [];
  page.on("pageerror", (error) => pageErrors.push(error));
  await page.goto("/en/login");
  await page.getByLabel("Email").fill("not-an-email");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("Enter a valid email, like name@company.com.")).toBeVisible();
  await expect(page.getByText("Enter your password.")).toBeVisible();
  await expect(page).toHaveURL(/\/login/);
  expect(pageErrors).toEqual([]);
});

test("a wrong password is refused without saying which part was wrong", async ({ page }) => {
  await page.goto("/en/login");
  await page.getByLabel("Email").fill(users.agent);
  await page.getByLabel("Password", { exact: true }).fill(`${seedPassword()}-wrong`);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert").filter({ hasText: /email or password/i })).toBeVisible();
  await expect(page).toHaveURL(/\/login/);
});

test("signing in shows the user's figures and menu for their role", async ({ page }) => {
  await signIn(page, users.agent, "ar");
  await page.goto("/en");
  await expect(page.locator("html")).toHaveAttribute("dir", "ltr");
  await expect(page.getByRole("heading", { name: /^Welcome, / })).toBeVisible();
  await expect(page.getByRole("heading", { name: "At a glance" })).toBeVisible();
  // An agent sees the reports but can't export them, and has no admin pages.
  await page.goto("/en/reports/sales");
  await expect(page.getByRole("heading", { name: "How far leads got" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Export to Excel" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Users" })).toHaveCount(0);
});
