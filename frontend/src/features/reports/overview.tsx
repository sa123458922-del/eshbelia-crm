"use client";

import { useLocale, useTranslations } from "next-intl";
import type { ReactNode } from "react";

import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Link, type Locale } from "@/i18n/routing";
import { formatNumber } from "@/lib/format";

import { useOverview } from "./api";
import { useMoney } from "./ui";

function Tile({ href, label, value, hint, loading }: { href: string; label: string; value: ReactNode; hint?: ReactNode; loading: boolean }) {
  return (
    <Link href={href} className="group rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2">
      <Card className="h-full space-y-1 p-4 transition-colors group-hover:border-primary/40">
        <p className="text-xs font-medium text-muted-foreground">{label}</p>
        {loading ? <Skeleton className="h-7 w-20" /> : <p className="text-2xl font-semibold tabular-nums tracking-tight">{value}</p>}
        {hint && !loading ? <p className="text-xs text-muted-foreground">{hint}</p> : null}
      </Card>
    </Link>
  );
}

/** The home page's numbers, within what the user may see (an agent: their own). */
export function HomeOverview() {
  const t = useTranslations("reports.overview");
  const locale = useLocale() as Locale;
  const money = useMoney();
  const query = useOverview();
  const o = query.data;
  const loading = !o;
  if (query.isError) return null;
  const n = (v: number) => formatNumber(v, locale);
  return (
    <section aria-labelledby="overview" className="space-y-3">
      <div className="flex items-baseline justify-between gap-3">
        <h2 id="overview" className="text-sm font-medium text-muted-foreground">{t("title")}</h2>
        <Link href="/reports/sales" className="text-xs font-medium text-primary hover:underline">
          {t("allReports")}
        </Link>
      </div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-7">
        <Tile loading={loading} href="/leads" label={t("openLeads")} value={o ? n(o.leads_open) : ""} hint={o && o.leads_unassigned ? t("unassigned", { count: o.leads_unassigned }) : null} />
        <Tile loading={loading} href="/reports/sales?period=month" label={t("newLeads")} value={o ? n(o.leads_new_this_month) : ""} hint={t("thisMonth")} />
        <Tile loading={loading} href="/agenda" label={t("visits")} value={o ? n(o.visits_next_7_days) : ""} hint={t("next7")} />
        <Tile loading={loading} href="/contracts" label={t("contracts")} value={o ? n(o.contracts_this_month) : ""} hint={o ? money.full(o.contracted_this_month) : null} />
        <Tile loading={loading} href="/reports/collections" label={t("collected")} value={o ? money.short(o.collected_this_month) : ""} hint={t("thisMonth")} />
        <Tile loading={loading} href="/collections?status=overdue" label={t("overdue")} value={o ? money.short(o.overdue_amount) : ""} hint={o ? t("overdueHint", { count: o.overdue_count }) : null} />
        <Tile loading={loading} href="/reports/inventory" label={t("available")} value={o ? n(o.units_available) : ""} hint={t("units")} />
      </div>
    </section>
  );
}
