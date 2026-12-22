"use client";

import { Building2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useMemo, useState } from "react";

import { EmptyState, ErrorState } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useAvailability } from "@/features/inventory/api";
import { STATUS_STYLE, formatArea, formatCompactEGP } from "@/features/inventory/status";
import { UnitDrawer } from "@/features/inventory/unit-drawer";
import type { Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { UNIT_STATUSES, UNIT_TYPES, type GridBuilding, type GridFloor, type GridUnit, type UnitStatus } from "@/lib/api/types";
import { formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";

interface Filters {
  statuses: ReadonlySet<UnitStatus>;
  type: string;
  bedrooms: string;
}

function matches(unit: GridUnit, f: Filters): boolean {
  if (f.statuses.size > 0 && !f.statuses.has(unit.status)) return false;
  if (f.type && unit.unit_type !== f.type) return false;
  if (f.bedrooms && (unit.bedrooms ?? 0) < Number(f.bedrooms)) return false;
  return true;
}

function floorLabel(floor: { label_ar: string; label_en: string | null }, locale: string) {
  return locale === "en" && floor.label_en ? floor.label_en : floor.label_ar;
}

export function AvailabilityGrid({ projectId }: { projectId: string }) {
  const t = useTranslations("inventory");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const query = useAvailability(projectId);
  const [statuses, setStatuses] = useState<ReadonlySet<UnitStatus>>(new Set());
  const [type, setType] = useState("");
  const [bedrooms, setBedrooms] = useState("");
  const [selected, setSelected] = useState<{ id: string; context: string } | null>(null);
  const filters = useMemo(() => ({ statuses, type, bedrooms }), [statuses, type, bedrooms]);
  const filtering = statuses.size > 0 || type !== "" || bedrooms !== "";

  const matchCount = useMemo(() => {
    if (!query.data) return 0;
    let n = 0;
    for (const b of query.data.buildings) for (const f of b.floors) for (const u of f.units) if (matches(u, filters)) n += 1;
    return n;
  }, [query.data, filters]);

  if (query.isError) return <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />;
  if (!query.data) return <Skeleton className="h-96 w-full" />;
  const grid = query.data;
  const total = UNIT_STATUSES.reduce((sum, s) => sum + grid.units_by_status[s], 0);

  if (total === 0) {
    return (
      <Card>
        <EmptyState icon={Building2} title={t("grid.empty")} description={t("grid.emptyHint")} />
      </Card>
    );
  }

  const toggle = (status: UnitStatus) =>
    setStatuses((prev) => {
      const next = new Set(prev);
      if (next.has(status)) next.delete(status);
      else next.add(status);
      return next;
    });

  return (
    <div className="space-y-4">
      <Card className="space-y-4 p-4">
        <div className="flex flex-wrap gap-2" role="group" aria-label={t("grid.legend")}>
          {UNIT_STATUSES.filter((s) => grid.units_by_status[s] > 0 || s === "available").map((status) => {
            const on = statuses.has(status);
            return (
              <button
                key={status}
                type="button"
                aria-pressed={on}
                onClick={() => toggle(status)}
                className={cn(
                  "inline-flex h-9 items-center gap-2 rounded-full border px-3 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  on ? "border-foreground bg-foreground text-background" : "hover:bg-accent",
                )}
              >
                <span className={cn("size-2.5 rounded-full", STATUS_STYLE[status].dot)} aria-hidden />
                {t(`unitStatus.${status}`)}
                <span className={cn("tabular-nums", on ? "opacity-80" : "text-muted-foreground")}>
                  {formatNumber(grid.units_by_status[status], locale)}
                </span>
              </button>
            );
          })}
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <label className="space-y-1 text-sm">
            <span className="block text-muted-foreground">{t("fields.unitType")}</span>
            <Select value={type} onChange={(e) => setType(e.target.value)} className="w-40">
              <option value="">{t("grid.anyType")}</option>
              {UNIT_TYPES.map((v) => (
                <option key={v} value={v}>{t(`unitType.${v}`)}</option>
              ))}
            </Select>
          </label>
          <label className="space-y-1 text-sm">
            <span className="block text-muted-foreground">{t("fields.bedrooms")}</span>
            <Select value={bedrooms} onChange={(e) => setBedrooms(e.target.value)} className="w-40">
              <option value="">{t("grid.anyBedrooms")}</option>
              {[1, 2, 3, 4].map((n) => (
                <option key={n} value={n}>{t("grid.bedroomsAtLeast", { count: n, n: formatNumber(n, locale) })}</option>
              ))}
            </Select>
          </label>
          <p className="ms-auto text-sm text-muted-foreground" aria-live="polite">
            {filtering
              ? t("grid.matching", { n: formatNumber(matchCount, locale), total: formatNumber(total, locale) })
              : t("grid.total", { total: formatNumber(total, locale) })}
          </p>
          {filtering ? (
            <Button variant="ghost" size="sm" onClick={() => { setStatuses(new Set()); setType(""); setBedrooms(""); }}>
              {t("grid.reset")}
            </Button>
          ) : null}
        </div>
      </Card>

      <div className="grid gap-4 2xl:grid-cols-2">
        {grid.buildings.map((building) => (
          <BuildingGrid
            key={building.id}
            building={building}
            filters={filters}
            filtering={filtering}
            onSelect={(unit, floor) =>
              setSelected({
                id: unit.id,
                context: t("grid.context", { building: building.code, floor: floorLabel(floor, locale) }),
              })
            }
          />
        ))}
      </div>

      <UnitDrawer unitId={selected?.id ?? null} context={selected?.context} onClose={() => setSelected(null)} />
    </div>
  );
}

function BuildingGrid({
  building,
  filters,
  filtering,
  onSelect,
}: {
  building: GridBuilding;
  filters: Filters;
  filtering: boolean;
  onSelect: (unit: GridUnit, floor: GridFloor) => void;
}) {
  const t = useTranslations("inventory");
  const locale = useLocale() as Locale;
  const name = locale === "en" ? building.name_en ?? building.name_ar : building.name_ar ?? building.name_en;

  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-b px-4 py-3">
        <h3 className="font-semibold">
          {t("grid.building", { code: building.code })}
          {name ? <span className="ms-2 text-sm font-normal text-muted-foreground">{name}</span> : null}
        </h3>
        <p className="text-sm text-muted-foreground">
          {t("grid.plot", { code: building.plot_code })} · {t(`buildingStatus.${building.status}`)}
        </p>
      </div>
      <div className="overflow-x-auto p-3">
        <table className="w-full border-separate border-spacing-1.5">
          <tbody>
            {building.floors.map((floor) => (
              <tr key={floor.id}>
                <th scope="row" className="sticky start-0 z-10 w-28 bg-card pe-2 text-start align-middle text-xs font-medium text-muted-foreground">
                  {floorLabel(floor, locale)}
                </th>
                <td className="p-0">
                  {floor.units.length === 0 ? (
                    <div className="h-[4.5rem] rounded-md border border-dashed text-center text-xs leading-[4.5rem] text-muted-foreground">
                      {t("grid.noUnits")}
                    </div>
                  ) : (
                    <div className="flex gap-1.5">
                      {floor.units.map((unit) => {
                        const hit = !filtering || matches(unit, filters);
                        return (
                          <button
                            key={unit.id}
                            type="button"
                            onClick={() => onSelect(unit, floor)}
                            aria-label={t("grid.cellLabel", {
                              code: unit.code,
                              status: t(`unitStatus.${unit.status}`),
                              area: formatArea(unit.area_m2, locale),
                            })}
                            className={cn(
                              "flex h-[4.5rem] w-[7.5rem] shrink-0 flex-col justify-between rounded-md border px-2 py-1.5 text-start text-xs transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1",
                              STATUS_STYLE[unit.status].cell,
                              !hit && "opacity-25 saturate-50",
                            )}
                          >
                            <span className="font-semibold" dir="ltr">{unit.code}</span>
                            <span className="opacity-80">
                              {formatArea(unit.area_m2, locale)}
                              {unit.bedrooms ? ` · ${t("grid.bedroomsShort", { count: unit.bedrooms, n: formatNumber(unit.bedrooms, locale) })}` : ""}
                            </span>
                            <span className="font-medium tabular-nums">
                              {unit.total_price ? formatCompactEGP(unit.total_price, locale) : unit.status === "owner_share" ? t("grid.ownerShort") : "—"}
                            </span>
                          </button>
                        );
                      })}
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
