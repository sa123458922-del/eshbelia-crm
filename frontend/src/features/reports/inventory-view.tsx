"use client";

import { useLocale, useTranslations } from "next-intl";

import { ErrorState, PageHeader } from "@/components/page";
import { Card } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { localName } from "@/features/shell/app-shell";
import type { Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import type { InventoryCounts } from "@/lib/api/types";
import { formatNumber } from "@/lib/format";
import { useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

import { useInventoryReport } from "./api";
import { Legend, SERIES, StackedBar, TableView } from "./charts";
import { ChartCard, ExportButton, FilterBar, ProjectSelect, ReportTabs, StatTile, pctText, useMoney } from "./ui";

const KEYS = ["project_id"] as const;

/** Four groups keep the bar readable: what's for sale, what's spoken for, what's sold, the owners'. */
const GROUPS = [
  { key: "available", color: SERIES[0], count: (s: InventoryCounts) => s.available },
  { key: "held", color: SERIES[1], count: (s: InventoryCounts) => s.on_hold + s.reserved },
  { key: "sold", color: SERIES[2], count: (s: InventoryCounts) => s.contracted + s.sold + s.delivered },
  { key: "ownerShare", color: SERIES[3], count: (s: InventoryCounts) => s.owner_share },
] as const;

const STATUS_COLUMNS = ["available", "on_hold", "reserved", "contracted", "sold", "delivered", "owner_share"] as const;

export function InventoryReportView() {
  const t = useTranslations("reports");
  const statuses = useTranslations("inventory.unitStatus");
  const types = useTranslations("inventory.unitType");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const money = useMoney();
  const { values, update } = useListParams(KEYS);
  const filters = { project_id: values.project_id || undefined };
  const query = useInventoryReport(filters);
  const report = query.data;
  const n = (v: number) => formatNumber(v, locale);
  const totals = report?.totals;
  const sold = totals ? totals.contracted + totals.sold + totals.delivered : 0;
  const forSale = totals ? totals.total - totals.owner_share : 0;

  return (
    <div className="space-y-6">
      <PageHeader title={t("title")} description={t("inventory.description")} actions={<ExportButton report="inventory" filters={filters} />} />
      <ReportTabs />
      <FilterBar>
        <ProjectSelect value={values.project_id} onChange={(v) => update({ project_id: v })} />
      </FilterBar>

      {query.isError ? (
        <Card>
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        </Card>
      ) : (
        <div className={cn("space-y-6", query.isPlaceholderData && "opacity-60 transition-opacity")}>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatTile loading={!totals} label={t("inventory.units")} value={totals ? n(totals.total) : ""} hint={totals ? t("inventory.ownerShareHint", { count: totals.owner_share }) : null} />
            <StatTile loading={!totals} label={t("inventory.groups.available")} value={totals ? n(totals.available) : ""} hint={totals ? money.full(totals.available_value) : null} />
            <StatTile loading={!totals} label={t("inventory.groups.held")} value={totals ? n(totals.on_hold + totals.reserved) : ""} hint={totals ? t("inventory.heldHint", { hold: totals.on_hold, reserved: totals.reserved }) : null} />
            <StatTile
              loading={!totals}
              label={t("inventory.groups.sold")}
              value={totals ? n(sold) : ""}
              hint={totals ? t("inventory.soldHint", { pct: pctText(forSale ? String((sold / forSale) * 100) : null, locale) }) : null}
            />
          </div>

          <ChartCard title={t("inventory.byProjectTitle")} description={t("inventory.byProjectDescription")}>
            {report ? (
              report.projects.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t("inventory.empty")}</p>
              ) : (
                <>
                  <Legend items={GROUPS.map((g) => ({ label: t(`inventory.groups.${g.key}`), color: g.color }))} />
                  <div className="space-y-4">
                    {report.projects.map((p) => (
                      <StackedBar
                        key={p.project_id}
                        title={localName({ name_ar: p.project_ar, name_en: p.project_en }, locale)}
                        formatValue={(v) => t("inventory.unitsCount", { count: v })}
                        segments={GROUPS.map((g) => ({ label: t(`inventory.groups.${g.key}`), value: g.count(p), color: g.color }))}
                      />
                    ))}
                  </div>
                  <TableView
                    caption={t("inventory.byProjectTitle")}
                    head={[t("inventory.project"), ...GROUPS.map((g) => t(`inventory.groups.${g.key}`)), t("inventory.units")]}
                    rows={report.projects.map((p) => [
                      localName({ name_ar: p.project_ar, name_en: p.project_en }, locale),
                      ...GROUPS.map((g) => n(g.count(p))),
                      n(p.total),
                    ])}
                  />
                </>
              )
            ) : (
              <div className="h-24" />
            )}
          </ChartCard>

          <Card className="overflow-hidden">
            <div className="space-y-0.5 p-4 sm:p-5">
              <h2 className="text-sm font-semibold">{t("inventory.byTypeTitle")}</h2>
              <p className="text-xs text-muted-foreground">{t("inventory.byTypeDescription")}</p>
            </div>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>{t("inventory.project")}</TableHead>
                  <TableHead>{t("inventory.unitType")}</TableHead>
                  <TableHead className="text-end">{t("inventory.units")}</TableHead>
                  {STATUS_COLUMNS.map((s) => (
                    <TableHead key={s} className="text-end">{statuses(s)}</TableHead>
                  ))}
                  <TableHead className="text-end">{t("inventory.availableValue")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {report?.rows.map((r) => (
                  <TableRow key={`${r.project_id}-${r.unit_type}`}>
                    <TableCell className="min-w-40">{localName({ name_ar: r.project_ar, name_en: r.project_en }, locale)}</TableCell>
                    <TableCell>{types(r.unit_type)}</TableCell>
                    <TableCell className="text-end font-medium tabular-nums">{n(r.total)}</TableCell>
                    {STATUS_COLUMNS.map((s) => (
                      <TableCell key={s} className={cn("text-end tabular-nums", r[s] === 0 && "text-muted-foreground")}>{n(r[s])}</TableCell>
                    ))}
                    <TableCell className="whitespace-nowrap text-end tabular-nums">{money.full(r.available_value)}</TableCell>
                  </TableRow>
                ))}
                {totals && report && report.rows.length > 1 ? (
                  <TableRow className="bg-muted/40 font-semibold hover:bg-muted/40">
                    <TableCell colSpan={2}>{t("total")}</TableCell>
                    <TableCell className="text-end tabular-nums">{n(totals.total)}</TableCell>
                    {STATUS_COLUMNS.map((s) => (
                      <TableCell key={s} className="text-end tabular-nums">{n(totals[s])}</TableCell>
                    ))}
                    <TableCell className="whitespace-nowrap text-end tabular-nums">{money.full(totals.available_value)}</TableCell>
                  </TableRow>
                ) : null}
              </TableBody>
            </Table>
          </Card>
        </div>
      )}
    </div>
  );
}
