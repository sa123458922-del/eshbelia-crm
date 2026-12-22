import type { Locale } from "@/i18n/routing";
import type { UnitStatus } from "@/lib/api/types";

/**
 * One colour per unit status, used by the grid cells, the legend and badges.
 * Sellable is green; each later sale stage gets warmer/darker; owner share is hatched grey
 * so it never reads as "for sale". Text colours keep 4.5:1 on their backgrounds.
 */
export const STATUS_STYLE: Record<UnitStatus, { cell: string; dot: string; badge: string }> = {
  available: {
    cell: "bg-emerald-50 border-emerald-300 text-emerald-950 hover:bg-emerald-100 dark:bg-emerald-950/40 dark:border-emerald-700 dark:text-emerald-50 dark:hover:bg-emerald-900/50",
    dot: "bg-emerald-500",
    badge: "bg-emerald-100 text-emerald-900 dark:bg-emerald-900/50 dark:text-emerald-100",
  },
  on_hold: {
    cell: "bg-amber-50 border-amber-300 text-amber-950 hover:bg-amber-100 dark:bg-amber-950/40 dark:border-amber-700 dark:text-amber-50",
    dot: "bg-amber-500",
    badge: "bg-amber-100 text-amber-900 dark:bg-amber-900/50 dark:text-amber-100",
  },
  reserved: {
    cell: "bg-orange-100 border-orange-400 text-orange-950 hover:bg-orange-200 dark:bg-orange-950/50 dark:border-orange-700 dark:text-orange-50",
    dot: "bg-orange-500",
    badge: "bg-orange-100 text-orange-900 dark:bg-orange-900/50 dark:text-orange-100",
  },
  contracted: {
    cell: "bg-sky-100 border-sky-400 text-sky-950 hover:bg-sky-200 dark:bg-sky-950/50 dark:border-sky-700 dark:text-sky-50",
    dot: "bg-sky-600",
    badge: "bg-sky-100 text-sky-900 dark:bg-sky-900/50 dark:text-sky-100",
  },
  sold: {
    cell: "bg-slate-700 border-slate-800 text-white hover:bg-slate-800 dark:bg-slate-600 dark:border-slate-500",
    dot: "bg-slate-700 dark:bg-slate-400",
    badge: "bg-slate-200 text-slate-900 dark:bg-slate-700 dark:text-slate-50",
  },
  delivered: {
    cell: "bg-violet-100 border-violet-400 text-violet-950 hover:bg-violet-200 dark:bg-violet-950/50 dark:border-violet-700 dark:text-violet-50",
    dot: "bg-violet-600",
    badge: "bg-violet-100 text-violet-900 dark:bg-violet-900/50 dark:text-violet-100",
  },
  owner_share: {
    cell: "border-dashed border-zinc-400 bg-[repeating-linear-gradient(135deg,theme(colors.zinc.100)_0_6px,theme(colors.zinc.200)_6px_12px)] text-zinc-700 hover:border-zinc-500 dark:border-zinc-600 dark:bg-[repeating-linear-gradient(135deg,theme(colors.zinc.800)_0_6px,theme(colors.zinc.900)_6px_12px)] dark:text-zinc-300",
    dot: "bg-zinc-400",
    badge: "bg-zinc-100 text-zinc-800 dark:bg-zinc-800 dark:text-zinc-200",
  },
};

/** "1.97 مليون" / "1.97M": short prices for grid cells. */
export function formatCompactEGP(amount: string | number, locale: Locale): string {
  return new Intl.NumberFormat(locale === "ar" ? "ar-EG-u-nu-latn" : "en-EG", {
    notation: "compact",
    maximumFractionDigits: 2,
  }).format(Number(amount));
}

/** m² with up to two decimals, Western digits. */
export function formatArea(value: string | number, locale: Locale): string {
  const n = new Intl.NumberFormat(locale === "ar" ? "ar-EG-u-nu-latn" : "en-EG", {
    maximumFractionDigits: 2,
  }).format(Number(value));
  return locale === "ar" ? `${n} م²` : `${n} m²`;
}
