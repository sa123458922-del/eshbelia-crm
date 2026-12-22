"use client";

import { LayoutGrid, Search, SearchX } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { SortHeader } from "@/components/sort-header";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useProjects, useUnits } from "@/features/inventory/api";
import { formatArea } from "@/features/inventory/status";
import { UnitDrawer, UnitStatusBadge } from "@/features/inventory/unit-drawer";
import { localName } from "@/features/shell/app-shell";
import type { Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { UNIT_STATUSES, UNIT_TYPES, type UnitListItem, type UnitStatus, type UnitType } from "@/lib/api/types";
import { formatEGP, formatNumber } from "@/lib/format";
import { useDebouncedValue, useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 25;
const KEYS = ["q", "project_id", "status", "unit_type", "bedrooms", "min_price", "max_price", "sort"] as const;

export function UnitsView() {
  const t = useTranslations("inventory");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const { values, page, update, clear, active } = useListParams(KEYS);
  const [search, setSearch] = useState(values.q);
  const debounced = useDebouncedValue(search);
  const [minPrice, setMinPrice] = useState(values.min_price);
  const [maxPrice, setMaxPrice] = useState(values.max_price);
  const settledMin = useDebouncedValue(minPrice, 500);
  const settledMax = useDebouncedValue(maxPrice, 500);
  useEffect(() => {
    if (debounced !== values.q) update({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [debounced]);
  useEffect(() => {
    if (settledMin !== values.min_price || settledMax !== values.max_price) update({ min_price: settledMin, max_price: settledMax });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [settledMin, settledMax]);

  const projects = useProjects({ size: 100, sort: "code" });
  const sort = values.sort || "code";
  // Default to what sales can offer: available units, unless a status is chosen.
  const status = (values.status || "available") as UnitStatus | "all";
  const query = useUnits({
    q: values.q,
    project_id: values.project_id,
    status: status === "all" ? undefined : [status],
    unit_type: values.unit_type ? [values.unit_type as UnitType] : undefined,
    bedrooms: values.bedrooms,
    min_price: values.min_price.replace(/[,\s]/g, ""),
    max_price: values.max_price.replace(/[,\s]/g, ""),
    sort,
    page,
    size: PAGE_SIZE,
  });
  const [selected, setSelected] = useState<UnitListItem | null>(null);
  const data = query.data;
  const floor = (u: UnitListItem) => (locale === "en" && u.floor_label_en ? u.floor_label_en : u.floor_label_ar);

  const resetAll = () => {
    setSearch("");
    setMinPrice("");
    setMaxPrice("");
    clear();
  };

  return (
    <>
      <PageHeader title={t("units.title")} description={t("units.description")} />
      <Card className="overflow-hidden">
        <div className="grid gap-3 border-b p-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="relative sm:col-span-2 lg:col-span-1">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("units.searchPlaceholder")} aria-label={t("units.searchPlaceholder")} className="ps-9" dir="ltr" />
          </div>
          <Select value={values.project_id} onChange={(e) => update({ project_id: e.target.value })} aria-label={t("fields.project")}>
            <option value="">{t("units.allProjects")}</option>
            {projects.data?.items.map((p) => <option key={p.id} value={p.id}>{localName(p, locale)}</option>)}
          </Select>
          <Select value={values.status || "available"} onChange={(e) => update({ status: e.target.value === "available" ? null : e.target.value })} aria-label={t("fields.status")}>
            {UNIT_STATUSES.map((s) => <option key={s} value={s}>{t(`unitStatus.${s}`)}</option>)}
            <option value="all">{t("units.allStatuses")}</option>
          </Select>
          <Select value={values.unit_type} onChange={(e) => update({ unit_type: e.target.value })} aria-label={t("fields.unitType")}>
            <option value="">{t("grid.anyType")}</option>
            {UNIT_TYPES.map((v) => <option key={v} value={v}>{t(`unitType.${v}`)}</option>)}
          </Select>
          <Select value={values.bedrooms} onChange={(e) => update({ bedrooms: e.target.value })} aria-label={t("fields.bedrooms")}>
            <option value="">{t("grid.anyBedrooms")}</option>
            {[1, 2, 3, 4].map((n) => <option key={n} value={n}>{t("grid.bedroomsAtLeast", { count: n, n: formatNumber(n, locale) })}</option>)}
          </Select>
          <Input value={minPrice} onChange={(e) => setMinPrice(e.target.value)} placeholder={t("units.minPrice")} aria-label={t("units.minPrice")} inputMode="numeric" dir="ltr" className="text-start" />
          <Input value={maxPrice} onChange={(e) => setMaxPrice(e.target.value)} placeholder={t("units.maxPrice")} aria-label={t("units.maxPrice")} inputMode="numeric" dir="ltr" className="text-start" />
          {active ? (
            <Button variant="ghost" onClick={resetAll} className="justify-self-start">{common("clearFilters")}</Button>
          ) : null}
        </div>

        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState icon={SearchX} title={t("units.noMatches")} action={<Button variant="outline" size="sm" onClick={resetAll}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={LayoutGrid} title={t("units.empty")} description={t("units.emptyHint")} />
          )
        ) : (
          <div className={cn("overflow-x-auto", query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <SortHeader field="code" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.unit")}</SortHeader>
                  <TableHead>{t("fields.project")}</TableHead>
                  <SortHeader field="floor" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.floor")}</SortHeader>
                  <TableHead>{t("fields.unitType")}</TableHead>
                  <SortHeader field="area_m2" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.area")}</SortHeader>
                  <SortHeader field="bedrooms" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.bedrooms")}</SortHeader>
                  <SortHeader field="total_price" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.totalPrice")}</SortHeader>
                  <TableHead>{t("fields.status")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 6 }, (_, i) => (
                      <TableRow key={i}><TableCell colSpan={8}><Skeleton className="h-9 w-full" /></TableCell></TableRow>
                    ))
                  : data.items.map((u) => (
                      <TableRow key={u.id} className="cursor-pointer" onClick={() => setSelected(u)}>
                        <TableCell>
                          <button type="button" className="font-medium text-primary underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" onClick={(e) => { e.stopPropagation(); setSelected(u); }} dir="ltr">
                            {u.code}
                          </button>
                        </TableCell>
                        <TableCell>{locale === "en" && u.project_name_en ? u.project_name_en : u.project_name_ar}</TableCell>
                        <TableCell>
                          {floor(u)}
                          <span className="block text-xs text-muted-foreground">{t("grid.building", { code: u.building_code })}</span>
                        </TableCell>
                        <TableCell>
                          {t(`unitType.${u.unit_type}`)}
                          {u.view ? <span className="block text-xs text-muted-foreground">{t(`unitView.${u.view}`)}</span> : null}
                        </TableCell>
                        <TableCell className="tabular-nums">{formatArea(u.area_m2, locale)}</TableCell>
                        <TableCell className="tabular-nums">{u.bedrooms ?? "—"}</TableCell>
                        <TableCell className="tabular-nums font-medium">{u.total_price ? formatEGP(u.total_price, locale) : "—"}</TableCell>
                        <TableCell><UnitStatusBadge status={u.status} /></TableCell>
                      </TableRow>
                    ))}
              </TableBody>
            </Table>
            {data ? <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} /> : null}
          </div>
        )}
      </Card>
      <UnitDrawer
        unitId={selected?.id ?? null}
        context={selected ? t("grid.context", { building: selected.building_code, floor: floor(selected) }) : undefined}
        onClose={() => setSelected(null)}
      />
    </>
  );
}
