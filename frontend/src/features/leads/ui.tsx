"use client";

import { Flame, Snowflake, Sun } from "lucide-react";
import { useTranslations } from "next-intl";

import type { LeadStage, Temperature } from "@/lib/api/types";
import { cn } from "@/lib/utils";

/** A contact may have only an English name (walk-in tourists, web forms in Latin script). */
export function contactName(
  c: { full_name_ar?: string | null; full_name_en?: string | null },
  locale: string,
): string {
  const ar = c.full_name_ar ?? "";
  const en = c.full_name_en ?? "";
  return (locale === "en" ? en || ar : ar || en) || "—";
}

/** "+201012345678" -> "+20 10 1234 5678"; landlines "+20482601234" -> "+20 48 260 1234". */
export function formatPhone(e164: string | null | undefined): string {
  if (!e164) return "—";
  const m = /^\+20(1\d)(\d{4})(\d{4})$/.exec(e164);
  if (m) return `+20 ${m[1]} ${m[2]} ${m[3]}`;
  const l = /^\+20(2|3|\d{2})(\d{3,4})(\d{4})$/.exec(e164);
  if (l) return `+20 ${l[1]} ${l[2]} ${l[3]}`;
  return e164;
}

export function Phone({ value, className }: { value: string | null | undefined; className?: string }) {
  return (
    <span dir="ltr" className={cn("whitespace-nowrap tabular-nums", className)}>
      {formatPhone(value)}
    </span>
  );
}

export const STAGE_STYLE: Record<LeadStage, string> = {
  new: "bg-sky-100 text-sky-900 dark:bg-sky-900/50 dark:text-sky-100",
  contacted: "bg-indigo-100 text-indigo-900 dark:bg-indigo-900/50 dark:text-indigo-100",
  qualified: "bg-violet-100 text-violet-900 dark:bg-violet-900/50 dark:text-violet-100",
  site_visit: "bg-fuchsia-100 text-fuchsia-900 dark:bg-fuchsia-900/50 dark:text-fuchsia-100",
  negotiation: "bg-amber-100 text-amber-900 dark:bg-amber-900/50 dark:text-amber-100",
  reservation: "bg-orange-100 text-orange-900 dark:bg-orange-900/50 dark:text-orange-100",
  contract: "bg-teal-100 text-teal-900 dark:bg-teal-900/50 dark:text-teal-100",
  won: "bg-emerald-100 text-emerald-900 dark:bg-emerald-900/50 dark:text-emerald-100",
  lost: "bg-muted text-muted-foreground",
};

export function StageBadge({ stage }: { stage: LeadStage }) {
  const t = useTranslations("leads.stage");
  return (
    <span className={cn("inline-flex whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium", STAGE_STYLE[stage])}>
      {t(stage)}
    </span>
  );
}

const TEMPERATURE = {
  hot: { icon: Flame, style: "text-red-700 dark:text-red-300", bar: "bg-red-500" },
  warm: { icon: Sun, style: "text-amber-700 dark:text-amber-300", bar: "bg-amber-500" },
  cold: { icon: Snowflake, style: "text-sky-700 dark:text-sky-300", bar: "bg-sky-500" },
} as const;

/** Temperature with its score, e.g. "🔥 Hot · 82"; the icon is decorative, the word is read. */
export function TemperatureBadge({ temperature, score }: { temperature: Temperature; score?: number }) {
  const t = useTranslations("leads.temperature");
  const { icon: Icon, style } = TEMPERATURE[temperature];
  return (
    <span className={cn("inline-flex items-center gap-1 whitespace-nowrap text-xs font-medium", style)}>
      <Icon className="size-3.5" aria-hidden />
      {t(temperature)}
      {score !== undefined ? <span className="tabular-nums text-muted-foreground">· {score}</span> : null}
    </span>
  );
}

export function ScoreBar({ score, temperature }: { score: number; temperature: Temperature }) {
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-muted" aria-hidden>
      <div className={cn("h-full rounded-full", TEMPERATURE[temperature].bar)} style={{ width: `${Math.min(score, 100)}%` }} />
    </div>
  );
}

/** Western digits for phone/ID inputs typed with an Arabic keyboard. */
export const toWestern = (v: string) =>
  v.replace(/[٠-٩]/g, (d) => String(d.charCodeAt(0) - 0x660)).replace(/[۰-۹]/g, (d) => String(d.charCodeAt(0) - 0x6f0));

/** Enough digits to be worth asking the server about (an Egyptian landline has 9-10). */
export function checkablePhone(raw: string): string | null {
  const digits = toWestern(raw).replace(/\D/g, "");
  return digits.length >= 9 ? toWestern(raw).trim() : null;
}
