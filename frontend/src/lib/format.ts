import type { Locale } from "@/i18n/routing";

export const APP_TIME_ZONE = "Africa/Cairo";
export const APP_CURRENCY = "EGP";

// Western digits (0-9) in both languages: agreed default (PLAN.md §6.1).
const NUMBERING_SYSTEM = "latn";

function intlLocale(locale: Locale): string {
  return locale === "ar" ? `ar-EG-u-nu-${NUMBERING_SYSTEM}` : "en-EG";
}

/** 1250000 -> "1,250,000 ج.م." (ar) / "EGP 1,250,000" (en). Whole pounds unless cents exist. */
export function formatEGP(amount: number | string, locale: Locale): string {
  const value = typeof amount === "string" ? Number(amount) : amount;
  const hasFraction = !Number.isInteger(value);
  return new Intl.NumberFormat(intlLocale(locale), {
    style: "currency",
    currency: APP_CURRENCY,
    minimumFractionDigits: hasFraction ? 2 : 0,
    maximumFractionDigits: 2,
  }).format(value);
}

export function formatNumber(value: number, locale: Locale, fractionDigits = 0): string {
  return new Intl.NumberFormat(intlLocale(locale), {
    maximumFractionDigits: fractionDigits,
  }).format(value);
}

/** Always shown in Cairo time, whatever the browser's time zone. */
export function formatDateTime(value: string | Date, locale: Locale): string {
  return new Intl.DateTimeFormat(intlLocale(locale), {
    timeZone: APP_TIME_ZONE,
    dateStyle: "medium",
    timeStyle: "short",
  }).format(typeof value === "string" ? new Date(value) : value);
}
