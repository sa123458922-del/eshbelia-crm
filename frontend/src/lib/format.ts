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

/** Short amounts for tiles and chart axes: 1.2M / 350K (ar: 1.2 مليون / 350 ألف). */
export function formatCompact(value: number | string, locale: Locale): string {
  const n = typeof value === "string" ? Number(value) : value;
  return new Intl.NumberFormat(intlLocale(locale), {
    notation: "compact",
    maximumFractionDigits: Math.abs(n) >= 1000 ? 1 : 0,
  }).format(n);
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

/** Cairo's UTC offset on a given instant, e.g. "+02:00" (winter) or "+03:00" (DST). */
export function cairoOffset(at: Date): string {
  const name =
    new Intl.DateTimeFormat("en-US", { timeZone: APP_TIME_ZONE, timeZoneName: "longOffset" })
      .formatToParts(at)
      .find((part) => part.type === "timeZoneName")?.value ?? "GMT";
  const match = /GMT([+-]\d{2}:\d{2})/.exec(name);
  return match?.[1] ?? "+00:00";
}

/** "2026-12-22" -> start or end of that calendar day in Cairo, as an ISO timestamp. */
export function cairoDayBoundary(day: string, edge: "start" | "end"): string {
  const offset = cairoOffset(new Date(`${day}T12:00:00Z`));
  return `${day}T${edge === "start" ? "00:00:00" : "23:59:59.999"}${offset}`;
}

/** Calendar date in Cairo, e.g. "22 ديسمبر 2026" / "22 Dec 2026". */
export function formatDate(value: string | Date, locale: Locale): string {
  return new Intl.DateTimeFormat(intlLocale(locale), {
    timeZone: APP_TIME_ZONE,
    dateStyle: "medium",
  }).format(typeof value === "string" ? new Date(value) : value);
}

/** An instant as a `datetime-local` value in Cairo time, e.g. "2026-12-23T11:00". */
export function toCairoInput(value: string | Date): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: APP_TIME_ZONE,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(typeof value === "string" ? new Date(value) : value);
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "00";
  return `${get("year")}-${get("month")}-${get("day")}T${get("hour")}:${get("minute")}`;
}

/** A `datetime-local` value typed as Cairo time -> ISO timestamp with Cairo's offset. */
export function fromCairoInput(value: string): string {
  const offset = cairoOffset(new Date(`${value}:00Z`));
  return `${value}:00${offset}`;
}

/** "Wed 23 Dec, 11:00" style: weekday, short date and time in Cairo, for agendas and cards. */
export function formatShortDateTime(value: string | Date, locale: Locale): string {
  return new Intl.DateTimeFormat(intlLocale(locale), {
    timeZone: APP_TIME_ZONE,
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
  }).format(typeof value === "string" ? new Date(value) : value);
}

/** Cairo calendar day of an instant, "2026-12-23": for grouping by day. */
export function cairoDay(value: string | Date): string {
  return toCairoInput(value).slice(0, 10);
}
