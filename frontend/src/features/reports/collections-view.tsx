"use client";

import { useLocale, useTranslations } from "next-intl";

import { ErrorState, PageHeader } from "@/components/page";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { contactName } from "@/features/leads/ui";
import { localName } from "@/features/shell/app-shell";
import { Link, type Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { formatDate, formatNumber } from "@/lib/format";
import { useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

import { useCollectionsReport } from "./api";
import { BarList, ColumnChart, SERIES, TableView } from "./charts";
import { ChartCard, ExportButton, FilterBar, ProjectSelect, ReportTabs, StatTile, monthLabel, pctText, useMoney } from "./ui";

const KEYS = ["project_id"] as const;

export function CollectionsReportView() {
  const t = useTranslations("reports");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const money = useMoney();
  const { values, update } = useListParams(KEYS);
  const filters = { project_id: values.project_id || undefined };
  const query = useCollectionsReport(filters);
  const report = query.data;
  const n = (v: number) => formatNumber(v, locale);
  const totals = report?.totals;

  return (
    <div className="space-y-6">
      <PageHeader title={t("title")} description={t("collections.description")} actions={<ExportButton report="collections" filters={filters} />} />
      <ReportTabs />
      <FilterBar>
        <ProjectSelect value={values.project_id} onChange={(v) => update({ project_id: v })} />
        {report ? <span className="text-xs text-muted-foreground">{t("asOf", { day: formatDate(report.as_of, locale) })}</span> : null}
      </FilterBar>

      {query.isError ? (
        <Card>
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        </Card>
      ) : (
        <div className={cn("space-y-6", query.isPlaceholderData && "opacity-60 transition-opacity")}>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
            <StatTile loading={!totals} label={t("collections.dueThisMonth")} value={totals ? money.short(totals.due_this_month) : ""} hint={totals ? t("collections.paidOf", { paid: money.full(totals.paid_this_month), pct: pctText(totals.month_rate_pct, locale) }) : null} />
            <StatTile loading={!totals} label={t("collections.rate")} value={totals ? pctText(totals.collection_rate_pct, locale) : ""} hint={totals ? t("collections.rateHint", { paid: money.short(totals.paid_to_date), due: money.short(totals.due_to_date) }) : null} />
            <StatTile loading={!totals} label={t("collections.overdue")} value={totals ? money.short(totals.overdue_amount) : ""} hint={totals ? t("collections.overdueHint", { count: totals.overdue_count }) : null} />
            <StatTile loading={!totals} label={t("collections.next30")} value={totals ? money.short(totals.due_next_30_days) : ""} hint={totals ? money.full(totals.due_next_30_days) : null} />
            <StatTile loading={!totals} label={t("collections.cheques")} value={totals ? money.short(totals.pending_cheques_amount) : ""} hint={totals ? t("collections.chequesHint", { count: totals.pending_cheques_count }) : null} />
            <StatTile loading={!totals} label={t("collections.received")} value={totals ? money.short(totals.received_this_month) : ""} hint={totals ? t("collections.penalties", { amount: money.full(totals.penalties_outstanding) }) : null} />
          </div>

          <div className="grid gap-6 lg:grid-cols-3">
            <ChartCard title={t("collections.monthlyTitle")} description={t("collections.monthlyDescription")} className="lg:col-span-2">
              {report ? (
                <>
                  <ColumnChart
                    label={t("collections.monthlyTitle")}
                    categories={report.monthly.map((m) => monthLabel(m.month, locale))}
                    series={[
                      { label: t("collections.due"), color: SERIES[0], values: report.monthly.map((m) => Number(m.due)) },
                      { label: t("collections.paid"), color: SERIES[1], values: report.monthly.map((m) => Number(m.paid)) },
                    ]}
                    formatValue={money.full}
                    formatAxis={money.short}
                  />
                  <TableView
                    caption={t("collections.monthlyTitle")}
                    head={[t("month"), t("collections.due"), t("collections.paid"), t("collections.rate")]}
                    rows={report.monthly.map((m) => [monthLabel(m.month, locale), money.full(m.due), money.full(m.paid), pctText(m.rate_pct, locale)])}
                  />
                </>
              ) : (
                <div className="h-52" />
              )}
            </ChartCard>
            <ChartCard title={t("collections.agingTitle")} description={t("collections.agingDescription")}>
              {report ? (
                <BarList
                  label={t("collections.overdue")}
                  color={SERIES[1]}
                  rows={report.aging.map((a) => ({
                    key: a.bucket,
                    label: t(`collections.buckets.${a.bucket as "1_30"}`),
                    value: Number(a.amount),
                    display: money.short(a.amount),
                    details: [{ label: t("collections.installments"), value: n(a.installments) }],
                  }))}
                />
              ) : null}
            </ChartCard>
          </div>

          <Card className="overflow-hidden">
            <div className="space-y-0.5 p-4 sm:p-5">
              <h2 className="text-sm font-semibold">{t("collections.overdueTitle")}</h2>
              <p className="text-xs text-muted-foreground">{t("collections.overdueDescription")}</p>
            </div>
            {report && report.overdue_contracts.length === 0 ? (
              <p className="px-5 pb-5 text-sm text-muted-foreground">{t("collections.noneOverdue")}</p>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead>{t("collections.contract")}</TableHead>
                    <TableHead className="text-end">{t("collections.installments")}</TableHead>
                    <TableHead className="text-end">{t("collections.overdue")}</TableHead>
                    <TableHead className="text-end">{t("collections.oldest")}</TableHead>
                    <TableHead className="text-end">{t("collections.daysLate")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {report?.overdue_contracts.map((c) => (
                    <TableRow key={c.contract_id}>
                      <TableCell className="min-w-56">
                        <Link href={`/contracts/${c.contract_id}`} className="font-medium text-primary hover:underline" dir="ltr">
                          {c.contract_number}
                        </Link>
                        <p className="text-xs text-muted-foreground">
                          {contactName({ full_name_ar: c.client_ar, full_name_en: c.client_en }, locale)} · <bdi dir="ltr">{c.unit_code}</bdi> ·{" "}
                          {localName({ name_ar: c.project_ar, name_en: c.project_en }, locale)}
                        </p>
                      </TableCell>
                      <TableCell className="text-end tabular-nums">{n(c.installments)}</TableCell>
                      <TableCell className="whitespace-nowrap text-end font-semibold tabular-nums">{money.full(c.amount)}</TableCell>
                      <TableCell className="whitespace-nowrap text-end">{formatDate(c.oldest_due_date, locale)}</TableCell>
                      <TableCell className="text-end tabular-nums">{n(c.days_overdue)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
