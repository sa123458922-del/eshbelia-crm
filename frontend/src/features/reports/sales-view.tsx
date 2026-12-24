"use client";

import { useLocale, useTranslations } from "next-intl";

import { ErrorState, PageHeader } from "@/components/page";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { localName } from "@/features/shell/app-shell";
import type { Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { formatDate, formatNumber } from "@/lib/format";
import { useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

import { useSalesReport } from "./api";
import { BarList, ColumnChart, SERIES, TableView } from "./charts";
import {
  ChartCard,
  ExportButton,
  FilterBar,
  PeriodFilter,
  ProjectSelect,
  ReportTabs,
  StatTile,
  TeamSelect,
  monthLabel,
  pctText,
  periodDates,
  useMoney,
} from "./ui";

const KEYS = ["period", "from", "to", "project_id", "team_id"] as const;

export function SalesReportView() {
  const t = useTranslations("reports");
  const stages = useTranslations("leads.stage");
  const sources = useTranslations("leads.source");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const money = useMoney();
  const { values, update } = useListParams(KEYS);
  const filters = {
    ...periodDates(values.period, values.from, values.to),
    project_id: values.project_id || undefined,
    team_id: values.team_id || undefined,
  };
  const query = useSalesReport(filters);
  const report = query.data;
  const n = (v: number) => formatNumber(v, locale);
  const totals = report?.totals;

  return (
    <div className="space-y-6">
      <PageHeader title={t("title")} description={t("sales.description")} actions={<ExportButton report="sales" filters={filters} />} />
      <ReportTabs />
      <FilterBar>
        <PeriodFilter period={values.period} from={values.from} to={values.to} update={update} />
        <ProjectSelect value={values.project_id} onChange={(v) => update({ project_id: v })} />
        <TeamSelect value={values.team_id} onChange={(v) => update({ team_id: v })} />
        {report ? (
          <span className="text-xs text-muted-foreground">
            {t("periodRange", { from: formatDate(report.period.date_from, locale), to: formatDate(report.period.date_to, locale) })}
          </span>
        ) : null}
      </FilterBar>

      {query.isError ? (
        <Card>
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        </Card>
      ) : (
        <div className={cn("space-y-6", query.isPlaceholderData && "opacity-60 transition-opacity")}>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
            <StatTile loading={!totals} label={t("sales.newLeads")} value={totals ? n(totals.leads) : ""} hint={totals ? t("sales.stillOpen", { count: totals.open_leads }) : null} />
            <StatTile loading={!totals} label={t("sales.conversion")} value={totals ? pctText(totals.conversion_pct, locale) : ""} hint={totals ? t("sales.wonOf", { won: totals.won, leads: totals.leads }) : null} />
            <StatTile loading={!totals} label={t("sales.contracts")} value={totals ? n(totals.contracts) : ""} hint={totals && totals.cancelled_contracts ? t("sales.cancelled", { count: totals.cancelled_contracts }) : null} />
            <StatTile loading={!totals} label={t("sales.contracted")} value={totals ? money.short(totals.contracted) : ""} hint={totals ? money.full(totals.contracted) : null} />
            <StatTile loading={!totals} label={t("sales.collected")} value={totals ? money.short(totals.collected) : ""} hint={totals ? money.full(totals.collected) : null} />
            <StatTile loading={!totals} label={t("sales.averageDeal")} value={totals?.average_deal ? money.short(totals.average_deal) : "—"} hint={totals ? t("sales.visits", { count: totals.visits_completed }) : null} />
          </div>

          <ChartCard title={t("sales.monthlyTitle")} description={t("sales.monthlyDescription")}>
            {report ? (
              <>
                <ColumnChart
                  label={t("sales.monthlyTitle")}
                  categories={report.monthly.map((m) => monthLabel(m.month, locale))}
                  series={[
                    { label: t("sales.contracted"), color: SERIES[0], values: report.monthly.map((m) => Number(m.contracted)) },
                    { label: t("sales.collected"), color: SERIES[1], values: report.monthly.map((m) => Number(m.collected)) },
                  ]}
                  formatValue={money.full}
                  formatAxis={money.short}
                />
                <TableView
                  caption={t("sales.monthlyTitle")}
                  head={[t("month"), t("sales.contracts"), t("sales.contracted"), t("sales.collected")]}
                  rows={report.monthly.map((m) => [monthLabel(m.month, locale), n(m.contracts), money.full(m.contracted), money.full(m.collected)])}
                />
              </>
            ) : (
              <div className="h-52" />
            )}
          </ChartCard>

          <div className="grid gap-6 lg:grid-cols-2">
            <ChartCard title={t("sales.funnelTitle")} description={t("sales.funnelDescription")}>
              {report ? (
                <>
                  <BarList
                    label={t("sales.reached")}
                    rows={report.funnel.map((f) => ({
                      key: f.stage,
                      label: stages(f.stage),
                      value: f.reached,
                      display: n(f.reached),
                      details: [
                        { label: t("sales.ofLeads"), value: pctText(f.pct_of_leads, locale) },
                        { label: t("sales.ofPrevious"), value: pctText(f.pct_of_previous, locale) },
                      ],
                    }))}
                  />
                  <TableView
                    caption={t("sales.funnelTitle")}
                    head={[t("sales.stage"), t("sales.reached"), t("sales.ofLeads"), t("sales.ofPrevious")]}
                    rows={report.funnel.map((f) => [stages(f.stage), n(f.reached), pctText(f.pct_of_leads, locale), pctText(f.pct_of_previous, locale)])}
                  />
                </>
              ) : null}
            </ChartCard>

            <ChartCard title={t("sales.sourcesTitle")} description={t("sales.sourcesDescription")}>
              {report ? (
                report.by_source.length === 0 ? (
                  <p className="text-sm text-muted-foreground">{t("noLeads")}</p>
                ) : (
                  <>
                    <BarList
                      label={t("sales.leads")}
                      rows={report.by_source.map((s) => ({
                        key: s.source,
                        label: sources(s.source),
                        value: s.leads,
                        display: n(s.leads),
                        details: [
                          { label: t("sales.won"), value: n(s.won) },
                          { label: t("sales.conversion"), value: pctText(s.conversion_pct, locale) },
                        ],
                      }))}
                    />
                    <TableView
                      caption={t("sales.sourcesTitle")}
                      head={[t("sales.source"), t("sales.leads"), t("sales.won"), t("sales.conversion")]}
                      rows={report.by_source.map((s) => [sources(s.source), n(s.leads), n(s.won), pctText(s.conversion_pct, locale)])}
                    />
                  </>
                )
              ) : null}
            </ChartCard>
          </div>

          <Card className="overflow-hidden">
            <div className="space-y-0.5 p-4 sm:p-5">
              <h2 className="text-sm font-semibold">{t("sales.agentsTitle")}</h2>
              <p className="text-xs text-muted-foreground">{t("sales.agentsDescription")}</p>
            </div>
            {report && report.agents.length === 0 ? (
              <p className="px-5 pb-5 text-sm text-muted-foreground">{t("noLeads")}</p>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead>{t("sales.salesperson")}</TableHead>
                    <TableHead className="text-end">{t("sales.leads")}</TableHead>
                    <TableHead className="text-end">{t("sales.conversion")}</TableHead>
                    <TableHead className="text-end">{t("sales.visitsHeld")}</TableHead>
                    <TableHead className="text-end">{t("sales.contracts")}</TableHead>
                    <TableHead className="text-end">{t("sales.contracted")}</TableHead>
                    <TableHead className="text-end">{t("sales.collected")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {report?.agents.map((a, i) => (
                    <TableRow key={a.user_id}>
                      <TableCell className="font-medium">
                        <span className="me-2 inline-block w-5 text-xs tabular-nums text-muted-foreground">{i + 1}</span>
                        {localName({ name_ar: a.name_ar, name_en: a.name_en }, locale)}
                      </TableCell>
                      <TableCell className="text-end tabular-nums">{n(a.leads)}</TableCell>
                      <TableCell className="text-end tabular-nums">{pctText(a.conversion_pct, locale)}</TableCell>
                      <TableCell className="text-end tabular-nums">{n(a.visits_completed)}</TableCell>
                      <TableCell className="text-end tabular-nums">{n(a.contracts)}</TableCell>
                      <TableCell className="whitespace-nowrap text-end tabular-nums">{money.full(a.contracted)}</TableCell>
                      <TableCell className="whitespace-nowrap text-end tabular-nums">{money.full(a.collected)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </Card>

          {report && report.lost_reasons.length > 0 ? (
            <ChartCard title={t("sales.lostTitle")} description={t("sales.lostDescription", { count: report.totals.lost })}>
              <BarList
                label={t("sales.leads")}
                color={SERIES[1]}
                rows={report.lost_reasons.map((r) => ({
                  key: r.reason_id ?? "none",
                  label: localName({ name_ar: r.name_ar, name_en: r.name_en }, locale),
                  value: r.leads,
                  display: n(r.leads),
                }))}
              />
            </ChartCard>
          ) : null}
        </div>
      )}
    </div>
  );
}
