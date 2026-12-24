"use client";

import { Download } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useCan, useSession } from "@/features/auth/use-session";
import { useProjects } from "@/features/inventory/api";
import { localName } from "@/features/shell/app-shell";
import { useTeams } from "@/features/users/api";
import { Link, usePathname, type Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import type { ReportName } from "@/lib/api/types";
import { cairoDay, formatCompact, formatEGP } from "@/lib/format";
import { cn } from "@/lib/utils";

import { downloadReport, type ProjectFilter, type SalesFilters } from "./api";

export const REPORTS: { name: ReportName; href: string }[] = [
  { name: "sales", href: "/reports/sales" },
  { name: "inventory", href: "/reports/inventory" },
  { name: "collections", href: "/reports/collections" },
];

/** Tabs between the three reports. */
export function ReportTabs() {
  const t = useTranslations("reports");
  const pathname = usePathname();
  return (
    <nav aria-label={t("title")} className="flex gap-1 overflow-x-auto shadow-[inset_0_-1px_0_hsl(var(--border))]">
      {REPORTS.map(({ name, href }) => {
        const active = pathname === href;
        return (
          <Link
            key={name}
            href={href}
            aria-current={active ? "page" : undefined}
            className={cn(
              "whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium transition-colors",
              active ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            {t(`tabs.${name}`)}
          </Link>
        );
      })}
    </nav>
  );
}

export function ExportButton({ report, filters }: { report: ReportName; filters: SalesFilters | ProjectFilter }) {
  const t = useTranslations("reports");
  const can = useCan();
  const locale = useLocale() as "ar" | "en";
  const errorText = useErrorText();
  const [busy, setBusy] = useState(false);
  if (!can("reports:export")) return null;
  const run = async () => {
    setBusy(true);
    try {
      await downloadReport(report, locale, filters);
    } catch (error) {
      toast.error(errorText(error));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Button variant="outline" onClick={() => void run()} disabled={busy}>
      <Download aria-hidden />
      {busy ? t("exporting") : t("export")}
    </Button>
  );
}

export function ProjectSelect({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const t = useTranslations("reports");
  const locale = useLocale() as Locale;
  const projects = useProjects({ size: 100, sort: "name_ar" });
  return (
    <Select value={value} onChange={(e) => onChange(e.target.value)} aria-label={t("filters.project")} className="w-auto min-w-48">
      <option value="">{t("filters.allProjects")}</option>
      {projects.data?.items.map((p) => (
        <option key={p.id} value={p.id}>
          {localName(p, locale)}
        </option>
      ))}
    </Select>
  );
}

/** Only roles that see the whole company can narrow down to a team. */
export function TeamSelect({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const t = useTranslations("reports");
  const locale = useLocale() as Locale;
  const { user } = useSession();
  const wide = user ? ["admin", "sales_director", "finance", "viewer"].includes(user.role) : false;
  const teams = useTeams({ size: 100 }, wide);
  if (!wide) return null;
  return (
    <Select value={value} onChange={(e) => onChange(e.target.value)} aria-label={t("filters.team")} className="w-auto min-w-40">
      <option value="">{t("filters.allTeams")}</option>
      {teams.data?.items.map((team) => (
        <option key={team.id} value={team.id}>
          {localName(team, locale)}
        </option>
      ))}
    </Select>
  );
}

export const PERIODS = ["12m", "month", "quarter", "year", "custom"] as const;
export type PeriodKey = (typeof PERIODS)[number];

function addMonths(day: string, months: number): string {
  const [y = 1970, m = 1] = day.split("-").map(Number);
  const index = y * 12 + (m - 1) + months;
  return `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, "0")}-01`;
}

/** The dates a period choice stands for; the server's default (last 12 months) sends none. */
export function periodDates(period: string, from: string, to: string): { date_from?: string; date_to?: string } {
  const today = cairoDay(new Date());
  switch (period as PeriodKey) {
    case "month":
      return { date_from: addMonths(today, 0), date_to: today };
    case "quarter":
      return { date_from: addMonths(today, -2), date_to: today };
    case "year":
      return { date_from: `${today.slice(0, 4)}-01-01`, date_to: today };
    case "custom":
      return { date_from: from || undefined, date_to: to || undefined };
    default:
      return {};
  }
}

export function PeriodFilter({
  period,
  from,
  to,
  update,
}: {
  period: string;
  from: string;
  to: string;
  update: (v: Record<string, string | null>) => void;
}) {
  const t = useTranslations("reports");
  const current = (PERIODS as readonly string[]).includes(period) ? period : "12m";
  return (
    <>
      <Select
        value={current}
        onChange={(e) => update({ period: e.target.value === "12m" ? null : e.target.value })}
        aria-label={t("filters.period")}
        className="w-auto min-w-40"
      >
        {PERIODS.map((p) => (
          <option key={p} value={p}>
            {t(`periods.${p}`)}
          </option>
        ))}
      </Select>
      {current === "custom" ? (
        <>
          <Input type="date" value={from} onChange={(e) => update({ from: e.target.value || null })} aria-label={t("filters.from")} className="w-auto" />
          <Input type="date" value={to} onChange={(e) => update({ to: e.target.value || null })} aria-label={t("filters.to")} className="w-auto" />
        </>
      ) : null}
    </>
  );
}

/** One row of filters above everything they scope. */
export function FilterBar({ children }: { children: ReactNode }) {
  return <div className="flex flex-wrap items-center gap-2">{children}</div>;
}

export function StatTile({ label, value, hint, loading }: { label: string; value: ReactNode; hint?: ReactNode; loading?: boolean }) {
  return (
    <Card className="space-y-1 p-4">
      <p className="text-xs font-medium text-muted-foreground">{label}</p>
      {loading ? (
        <Skeleton className="h-7 w-24" />
      ) : (
        <p className="text-2xl font-semibold tabular-nums tracking-tight">{value}</p>
      )}
      {hint && !loading ? <p className="text-xs text-muted-foreground">{hint}</p> : null}
    </Card>
  );
}

export function ChartCard({ title, description, children, className }: { title: string; description?: string; children: ReactNode; className?: string }) {
  return (
    <Card className={cn("space-y-4 p-4 sm:p-5", className)}>
      <div className="space-y-0.5">
        <h2 className="text-sm font-semibold">{title}</h2>
        {description ? <p className="text-xs text-muted-foreground">{description}</p> : null}
      </div>
      {children}
    </Card>
  );
}

// ---------------------------------------------------------------- formatting

export function useMoney() {
  const locale = useLocale() as Locale;
  return {
    full: (n: number | string) => formatEGP(n, locale),
    short: (n: number | string) => formatCompact(n, locale),
  };
}

export function pctText(value: string | null | undefined, locale: Locale): string {
  if (value === null || value === undefined) return "—";
  return `${new Intl.NumberFormat(locale === "ar" ? "ar-EG-u-nu-latn" : "en", { maximumFractionDigits: 1 }).format(Number(value))}%`;
}

export function monthLabel(iso: string, locale: Locale): string {
  const [y = 1970, m = 1] = iso.split("-").map(Number);
  return new Intl.DateTimeFormat(locale === "ar" ? "ar-EG-u-nu-latn" : "en", {
    month: "short",
    year: "2-digit",
    timeZone: "UTC",
  }).format(new Date(Date.UTC(y, m - 1, 1)));
}
