import { expect, type APIRequestContext, type Page } from "@playwright/test";

/** Seed users share one password; see .env.example (never hard-code it here). */
export function seedPassword(): string {
  const password = process.env.E2E_PASSWORD ?? process.env.SEED_USER_PASSWORD;
  if (!password) throw new Error("Set E2E_PASSWORD (or SEED_USER_PASSWORD) to the seed password");
  return password;
}

export const users = {
  director: "director@eshbelia.example",
  agent: "agent1@eshbelia.example",
  finance: "finance@eshbelia.example",
} as const;

/** Today in Cairo, as YYYY-MM-DD (the API's business dates are Cairo dates). */
export function cairoToday(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Cairo" }).format(new Date());
}

/** Sign in through the form (Arabic by default) and wait for the app shell. */
export async function signIn(page: Page, email: string, locale: "ar" | "en" = "en"): Promise<void> {
  await page.goto(`/${locale}/login`);
  const labels = locale === "ar"
    ? { email: "البريد الإلكتروني", password: "كلمة المرور", submit: "سجّل الدخول" }
    : { email: "Email", password: "Password", submit: "Sign in" };
  await page.getByLabel(labels.email).fill(email);
  await page.getByLabel(labels.password, { exact: true }).fill(seedPassword());
  await page.getByRole("button", { name: labels.submit }).click();
  await expect(page).not.toHaveURL(/\/login/);
}

/** A small API client for test setup, signed in as ``email`` (through the web proxy). */
export async function apiAs(request: APIRequestContext, email: string) {
  const login = await request.post("/api/v1/auth/login", { data: { email, password: seedPassword() } });
  expect(login.ok(), await login.text()).toBeTruthy();
  const { access_token: token } = (await login.json()) as { access_token: string };
  const headers = { Authorization: `Bearer ${token}` };
  const call = async <T>(method: "GET" | "POST" | "PUT", path: string, data?: unknown): Promise<T> => {
    const response = await request.fetch(`/api/v1${path}`, { method, headers, data });
    expect(response.ok(), `${method} ${path}: ${await response.text()}`).toBeTruthy();
    return (await response.json()) as T;
  };
  return {
    get: <T>(path: string) => call<T>("GET", path),
    post: <T>(path: string, data: unknown) => call<T>("POST", path, data),
    put: <T>(path: string, data: unknown) => call<T>("PUT", path, data),
  };
}

/** A mobile number no seed contact has: 010 + 8 random digits. */
export function freshPhone(): string {
  return `010${String(Math.floor(Math.random() * 1e8)).padStart(8, "0")}`;
}
