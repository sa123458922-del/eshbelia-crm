"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Building2, Handshake, LayoutGrid, MoreHorizontal, Pencil, Plus, Trash2, X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useState } from "react";
import { useFieldArray, useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { EmptyState, ErrorState } from "@/components/page";
import { SubmitButton } from "@/components/submit-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { CheckboxField, Field } from "@/components/ui/field";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useCan } from "@/features/auth/use-session";
import {
  useAddPartner,
  useBulkUnits,
  useDeleteBuilding,
  useDeletePlot,
  useLandOwners,
  usePlots,
  useRemovePartner,
  useSaveBuilding,
  useSavePlot,
} from "@/features/inventory/api";
import { formatArea } from "@/features/inventory/status";
import { displayName } from "@/features/shell/app-shell";
import type { Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { applyServerErrors, useErrorText } from "@/lib/api/errors";
import { BUILDING_STATUSES, UNIT_TYPES, UNIT_VIEWS, type BuildingBrief, type PartnershipOut, type PlotOut } from "@/lib/api/types";
import { formatNumber } from "@/lib/format";

type Confirm =
  | { kind: "plot"; plot: PlotOut }
  | { kind: "building"; building: BuildingBrief }
  | { kind: "partner"; partner: PartnershipOut }
  | null;

export function StructureTab({ projectId }: { projectId: string }) {
  const t = useTranslations("inventory");
  const errorText = useErrorText();
  const can = useCan();
  const canManage = can("projects:manage");
  const canPartners = can("owner_share:manage");
  const query = usePlots(projectId);
  const [plotDialog, setPlotDialog] = useState<{ plot: PlotOut | null } | null>(null);
  const [buildingDialog, setBuildingDialog] = useState<{ plotId: string; building: BuildingBrief | null } | null>(null);
  const [bulkFor, setBulkFor] = useState<BuildingBrief | null>(null);
  const [partnerFor, setPartnerFor] = useState<PlotOut | null>(null);
  const [confirm, setConfirm] = useState<Confirm>(null);
  const deletePlot = useDeletePlot();
  const deleteBuilding = useDeleteBuilding();
  const removePartner = useRemovePartner();
  const pending = deletePlot.isPending || deleteBuilding.isPending || removePartner.isPending;

  const runConfirm = async () => {
    if (!confirm) return;
    try {
      if (confirm.kind === "plot") await deletePlot.mutateAsync(confirm.plot.id);
      else if (confirm.kind === "building") await deleteBuilding.mutateAsync(confirm.building.id);
      else await removePartner.mutateAsync(confirm.partner.id);
      toast.success(t(`structure.removed.${confirm.kind}`));
    } catch (error) {
      toast.error(errorText(error));
    }
    setConfirm(null);
  };

  if (query.isError) return <Card><ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} /></Card>;
  if (!query.data) return <Skeleton className="h-64 w-full" />;
  const plots = query.data;

  return (
    <div className="space-y-4">
      {canManage ? (
        <div className="flex justify-end">
          <Button onClick={() => setPlotDialog({ plot: null })}>
            <Plus aria-hidden />
            {t("structure.addPlot")}
          </Button>
        </div>
      ) : null}
      {plots.length === 0 ? (
        <Card>
          <EmptyState icon={LayoutGrid} title={t("structure.empty")} description={t("structure.emptyHint")} action={canManage ? <Button onClick={() => setPlotDialog({ plot: null })}>{t("structure.addPlot")}</Button> : null} />
        </Card>
      ) : (
        plots.map((plot) => (
          <PlotCard
            key={plot.id}
            plot={plot}
            canManage={canManage}
            canPartners={canPartners}
            onEdit={() => setPlotDialog({ plot })}
            onDelete={() => setConfirm({ kind: "plot", plot })}
            onAddBuilding={() => setBuildingDialog({ plotId: plot.id, building: null })}
            onEditBuilding={(building) => setBuildingDialog({ plotId: plot.id, building })}
            onDeleteBuilding={(building) => setConfirm({ kind: "building", building })}
            onBulk={setBulkFor}
            onAddPartner={() => setPartnerFor(plot)}
            onRemovePartner={(partner) => setConfirm({ kind: "partner", partner })}
          />
        ))
      )}

      <PlotDialog projectId={projectId} state={plotDialog} onClose={() => setPlotDialog(null)} />
      <BuildingDialog state={buildingDialog} onClose={() => setBuildingDialog(null)} />
      <BulkUnitsDialog building={bulkFor} onClose={() => setBulkFor(null)} />
      <PartnerDialog plot={partnerFor} onClose={() => setPartnerFor(null)} />
      <ConfirmDialog
        open={confirm !== null}
        onOpenChange={(open) => !open && setConfirm(null)}
        title={
          confirm?.kind === "plot"
            ? t("structure.confirm.plotTitle", { code: confirm.plot.code })
            : confirm?.kind === "building"
              ? t("structure.confirm.buildingTitle", { code: confirm.building.code })
              : confirm?.kind === "partner"
                ? t("structure.confirm.partnerTitle", { name: confirm.partner.land_owner.full_name_ar })
                : ""
        }
        description={confirm ? t(`structure.confirm.${confirm.kind}Description`) : ""}
        confirmLabel={confirm?.kind === "partner" ? t("structure.confirm.remove") : t("structure.confirm.delete")}
        pending={pending}
        onConfirm={() => void runConfirm()}
      />
    </div>
  );
}

function floorsSummary(b: BuildingBrief, t: ReturnType<typeof useTranslations<"inventory">>, locale: Locale) {
  const parts = [t("structure.ground")];
  if (b.floors_above > 0) parts.push(t("structure.upper", { n: formatNumber(b.floors_above, locale) }));
  if (b.has_roof) parts.push(t("structure.roof"));
  const text = parts.join(" + ");
  return b.floors_below > 0 ? `${t("structure.basements", { n: formatNumber(b.floors_below, locale) })} + ${text}` : text;
}

function PlotCard({
  plot,
  canManage,
  canPartners,
  onEdit,
  onDelete,
  onAddBuilding,
  onEditBuilding,
  onDeleteBuilding,
  onBulk,
  onAddPartner,
  onRemovePartner,
}: {
  plot: PlotOut;
  canManage: boolean;
  canPartners: boolean;
  onEdit: () => void;
  onDelete: () => void;
  onAddBuilding: () => void;
  onEditBuilding: (b: BuildingBrief) => void;
  onDeleteBuilding: (b: BuildingBrief) => void;
  onBulk: (b: BuildingBrief) => void;
  onAddPartner: () => void;
  onRemovePartner: (p: PartnershipOut) => void;
}) {
  const t = useTranslations("inventory");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const totalShare = plot.partnerships.reduce((sum, p) => sum + Number(p.owner_share_pct), 0);

  return (
    <Card className="overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b px-4 py-3">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h3 className="font-semibold">{t("structure.plotTitle", { code: plot.code })}</h3>
          {plot.plot_number ? <span className="text-sm text-muted-foreground">{t("structure.plotNumber", { n: plot.plot_number })}</span> : null}
          <span className="text-sm text-muted-foreground">{formatArea(plot.area_m2, locale)}</span>
          <Badge variant={plot.ownership === "partnership" ? "warning" : "secondary"}>{t(`ownership.${plot.ownership}`)}</Badge>
        </div>
        {canManage ? (
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={onAddBuilding}>
              <Plus aria-hidden />
              {t("structure.addBuilding")}
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="ghost" size="icon" aria-label={t("structure.plotActions", { code: plot.code })}>
                  <MoreHorizontal aria-hidden />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem onSelect={onEdit}>
                  <Pencil aria-hidden />
                  {common("edit")}
                </DropdownMenuItem>
                <DropdownMenuSeparator />
                <DropdownMenuItem onSelect={onDelete} className="text-destructive focus:text-destructive">
                  <Trash2 aria-hidden />
                  {common("delete")}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        ) : null}
      </div>

      {canPartners && plot.ownership === "partnership" ? (
        <div className="space-y-3 border-b bg-muted/30 px-4 py-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="flex items-center gap-2 text-sm font-medium">
              <Handshake className="size-4 text-muted-foreground" aria-hidden />
              {t("structure.partners", { pct: formatNumber(totalShare, locale, 2) })}
            </p>
            <Button variant="outline" size="sm" onClick={onAddPartner}>
              <Plus aria-hidden />
              {t("structure.addPartner")}
            </Button>
          </div>
          {plot.partnerships.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t("structure.noPartners")}</p>
          ) : (
            <ul className="divide-y rounded-md border bg-card">
              {plot.partnerships.map((p) => (
                <li key={p.id} className="flex flex-wrap items-center justify-between gap-3 px-3 py-2 text-sm">
                  <span className="font-medium">{displayName(p.land_owner, locale)}</span>
                  <span className="flex items-center gap-4 text-muted-foreground">
                    <span className="tabular-nums">{formatNumber(Number(p.owner_share_pct), locale, 2)}%</span>
                    <span>{t("structure.shareUnits", { count: p.owner_share_units, n: formatNumber(p.owner_share_units, locale) })}</span>
                    <Button variant="ghost" size="icon" className="size-8" aria-label={t("structure.removePartner", { name: displayName(p.land_owner, locale) })} onClick={() => onRemovePartner(p)}>
                      <X className="size-4" aria-hidden />
                    </Button>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}

      {plot.buildings.length === 0 ? (
        <EmptyState icon={Building2} title={t("structure.noBuildings")} description={canManage ? t("structure.noBuildingsHint") : undefined} />
      ) : (
        <Table>
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead>{t("fields.building")}</TableHead>
              <TableHead>{t("fields.floors")}</TableHead>
              <TableHead>{t("fields.status")}</TableHead>
              <TableHead>{t("fields.units")}</TableHead>
              <TableHead>{t("fields.deliveryDate")}</TableHead>
              {canManage ? <TableHead className="w-12"><span className="sr-only">{common("actions")}</span></TableHead> : null}
            </TableRow>
          </TableHeader>
          <TableBody>
            {plot.buildings.map((b) => (
              <TableRow key={b.id}>
                <TableCell className="font-medium">
                  <span dir="ltr">{b.code}</span>
                  {b.name_ar || b.name_en ? <span className="ms-2 text-muted-foreground">{locale === "en" ? b.name_en ?? b.name_ar : b.name_ar ?? b.name_en}</span> : null}
                </TableCell>
                <TableCell>{floorsSummary(b, t, locale)}</TableCell>
                <TableCell>{t(`buildingStatus.${b.status}`)}</TableCell>
                <TableCell className="tabular-nums">{formatNumber(b.unit_count, locale)}</TableCell>
                <TableCell className="tabular-nums">{b.delivery_date ?? "—"}</TableCell>
                {canManage ? (
                  <TableCell>
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button variant="ghost" size="icon" aria-label={t("structure.buildingActions", { code: b.code })}>
                          <MoreHorizontal aria-hidden />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                        <DropdownMenuItem onSelect={() => onBulk(b)}>
                          <LayoutGrid aria-hidden />
                          {t("structure.addUnits")}
                        </DropdownMenuItem>
                        <DropdownMenuItem onSelect={() => onEditBuilding(b)}>
                          <Pencil aria-hidden />
                          {common("edit")}
                        </DropdownMenuItem>
                        <DropdownMenuSeparator />
                        <DropdownMenuItem onSelect={() => onDeleteBuilding(b)} className="text-destructive focus:text-destructive">
                          <Trash2 aria-hidden />
                          {common("delete")}
                        </DropdownMenuItem>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </TableCell>
                ) : null}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </Card>
  );
}

// ---------------- plot dialog ----------------

function PlotDialog({ projectId, state, onClose }: { projectId: string; state: { plot: PlotOut | null } | null; onClose: () => void }) {
  const t = useTranslations("inventory");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const save = useSavePlot(projectId);
  const plot = state?.plot ?? null;
  const schema = z.object({
    code: z.string().trim().min(1, t("validation.code")).max(20).regex(/^[A-Za-z0-9][A-Za-z0-9\-_/.]*$/, t("validation.codeFormat")),
    plot_number: z.string().trim().max(40),
    area_m2: z.string().trim().refine((v) => Number(v) > 0, t("validation.positive")),
    ownership: z.enum(["owned", "partnership"]),
  });
  type Values = z.infer<typeof schema>;
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched" });
  const { errors, isSubmitting } = form.formState;
  useEffect(() => {
    if (state) form.reset({ code: plot?.code ?? "", plot_number: plot?.plot_number ?? "", area_m2: plot ? String(Number(plot.area_m2)) : "", ownership: plot?.ownership ?? "owned" });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when (re)opened
  }, [state]);

  const onSubmit = form.handleSubmit(async (v) => {
    const data = { code: v.code, plot_number: v.plot_number || null, area_m2: v.area_m2, ownership: v.ownership };
    try {
      await save.mutateAsync(plot ? { id: plot.id, data: { ...data, version: plot.version } } : { data });
      toast.success(t(plot ? "structure.plotSaved" : "structure.plotCreated", { code: v.code.toUpperCase() }));
      onClose();
    } catch (error) {
      if (error instanceof ApiError && error.code === "PLOT_HAS_PARTNERS") {
        form.setError("ownership", { message: errorText(error) });
        return;
      }
      if (!applyServerErrors(error, form.setError, ["code", "plot_number", "area_m2", "ownership"], errorText, { CODE_TAKEN: "code" })) {
        form.setError("root", { message: errorText(error) });
      }
    }
  });

  return (
    <Dialog open={state !== null} onOpenChange={(open) => !open && !isSubmitting && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{plot ? t("structure.editPlot", { code: plot.code }) : t("structure.addPlot")}</DialogTitle>
          <DialogDescription>{t("structure.plotDescription")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          {errors.root?.message ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root.message}</p> : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.code")} hint={t("hints.plotCode")} error={errors.code?.message}>
              {(c) => <Input {...c} {...form.register("code")} dir="ltr" className="text-start uppercase" autoComplete="off" />}
            </Field>
            <Field label={t("fields.plotNumber")} optional={common("optional")} error={errors.plot_number?.message}>
              {(c) => <Input {...c} {...form.register("plot_number")} autoComplete="off" />}
            </Field>
            <Field label={t("fields.area")} hint={t("hints.m2")} error={errors.area_m2?.message}>
              {(c) => <Input {...c} {...form.register("area_m2")} inputMode="decimal" dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.ownership")} error={errors.ownership?.message}>
              {(c) => (
                <Select {...c} {...form.register("ownership")}>
                  <option value="owned">{t("ownership.owned")}</option>
                  <option value="partnership">{t("ownership.partnership")}</option>
                </Select>
              )}
            </Field>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={isSubmitting}>{common("cancel")}</Button>
            <SubmitButton pending={isSubmitting}>{plot ? common("saveChanges") : t("structure.addPlot")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------- building dialog ----------------

function BuildingDialog({ state, onClose }: { state: { plotId: string; building: BuildingBrief | null } | null; onClose: () => void }) {
  const t = useTranslations("inventory");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const save = useSaveBuilding();
  const building = state?.building ?? null;
  const count = (max: number) => z.string().trim().refine((v) => /^\d+$/.test(v) && Number(v) <= max, t("validation.range", { max }));
  const schema = z.object({
    code: z.string().trim().min(1, t("validation.code")).max(20).regex(/^[A-Za-z0-9][A-Za-z0-9\-_/.]*$/, t("validation.codeFormat")),
    name_ar: z.string().trim().max(120),
    floors_above: count(60),
    floors_below: count(5),
    has_roof: z.boolean(),
    status: z.enum(BUILDING_STATUSES),
    delivery_date: z.string(),
  });
  type Values = z.infer<typeof schema>;
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched" });
  const { errors, isSubmitting } = form.formState;
  useEffect(() => {
    if (state)
      form.reset({
        code: building?.code ?? "",
        name_ar: building?.name_ar ?? "",
        floors_above: String(building?.floors_above ?? 5),
        floors_below: String(building?.floors_below ?? 0),
        has_roof: building?.has_roof ?? true,
        status: building?.status ?? "planned",
        delivery_date: building?.delivery_date ?? "",
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when (re)opened
  }, [state]);

  const onSubmit = form.handleSubmit(async (v) => {
    const data = {
      code: v.code,
      name_ar: v.name_ar || null,
      floors_above: Number(v.floors_above),
      floors_below: Number(v.floors_below),
      has_roof: v.has_roof,
      status: v.status,
      delivery_date: v.delivery_date || null,
    };
    try {
      await save.mutateAsync(building ? { id: building.id, data: { ...data, version: building.version } } : { plotId: state?.plotId, data });
      toast.success(t(building ? "structure.buildingSaved" : "structure.buildingCreated", { code: v.code.toUpperCase() }));
      onClose();
    } catch (error) {
      if (error instanceof ApiError && error.code === "FLOOR_HAS_UNITS") {
        form.setError("floors_above", { message: errorText(error) });
        return;
      }
      if (!applyServerErrors(error, form.setError, ["code", "name_ar", "floors_above", "floors_below", "status", "delivery_date"], errorText, { CODE_TAKEN: "code" })) {
        form.setError("root", { message: errorText(error) });
      }
    }
  });

  return (
    <Dialog open={state !== null} onOpenChange={(open) => !open && !isSubmitting && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{building ? t("structure.editBuilding", { code: building.code }) : t("structure.addBuilding")}</DialogTitle>
          <DialogDescription>{t("structure.buildingDescription")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          {errors.root?.message ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root.message}</p> : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.code")} hint={t("hints.buildingCode")} error={errors.code?.message}>
              {(c) => <Input {...c} {...form.register("code")} dir="ltr" className="text-start uppercase" autoComplete="off" />}
            </Field>
            <Field label={t("fields.buildingName")} optional={common("optional")} error={errors.name_ar?.message}>
              {(c) => <Input {...c} {...form.register("name_ar")} autoComplete="off" />}
            </Field>
            <Field label={t("fields.floorsAbove")} hint={t("hints.floorsAbove")} error={errors.floors_above?.message}>
              {(c) => <Input {...c} {...form.register("floors_above")} inputMode="numeric" dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.floorsBelow")} error={errors.floors_below?.message}>
              {(c) => <Input {...c} {...form.register("floors_below")} inputMode="numeric" dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.status")}>
              {(c) => (
                <Select {...c} {...form.register("status")}>
                  {BUILDING_STATUSES.map((s) => <option key={s} value={s}>{t(`buildingStatus.${s}`)}</option>)}
                </Select>
              )}
            </Field>
            <Field label={t("fields.deliveryDate")} optional={common("optional")}>
              {(c) => <Input {...c} {...form.register("delivery_date")} type="date" dir="ltr" className="text-start" />}
            </Field>
          </div>
          <CheckboxField {...form.register("has_roof")} className="rounded-lg border p-4" label={t("fields.hasRoof")} hint={t("hints.hasRoof")} />
          {building ? <p className="text-sm text-muted-foreground">{t("structure.floorsSyncHint")}</p> : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={isSubmitting}>{common("cancel")}</Button>
            <SubmitButton pending={isSubmitting}>{building ? common("saveChanges") : t("structure.addBuilding")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------- bulk units ----------------

function levelToken(level: number, roofLevel: number | null) {
  if (level === roofLevel) return "R";
  if (level === 0) return "G";
  return level < 0 ? `B${-level}` : String(level);
}

function BulkUnitsDialog({ building, onClose }: { building: BuildingBrief | null; onClose: () => void }) {
  const t = useTranslations("inventory");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const bulk = useBulkUnits();
  const roofLevel = building?.has_roof ? building.floors_above + 1 : null;
  const levels = useMemo(() => {
    if (!building) return [];
    const out: number[] = [];
    for (let l = -building.floors_below; l <= building.floors_above; l += 1) out.push(l);
    if (roofLevel !== null) out.push(roofLevel);
    return out;
  }, [building, roofLevel]);
  const levelName = (l: number) => (l === roofLevel ? t("structure.roof") : l === 0 ? t("structure.ground") : l < 0 ? t("structure.basementN", { n: -l }) : t("structure.floorN", { n: formatNumber(l, locale) }));

  const unitRow = z.object({
    suffix: z.string().trim().regex(/^\w{1,6}$/, t("validation.suffix")),
    area_m2: z.string().trim().refine((v) => Number(v) > 0, t("validation.positive")),
    outdoor_area_m2: z.string().trim().refine((v) => v === "" || Number(v) >= 0, t("validation.nonNegative")),
    bedrooms: z.string().trim().refine((v) => v === "" || (/^\d+$/.test(v) && Number(v) <= 10), t("validation.range", { max: 10 })),
    unit_type: z.enum(UNIT_TYPES),
    view: z.string(),
  });
  const schema = z
    .object({ from_level: z.string(), to_level: z.string(), units: z.array(unitRow).min(1) })
    .refine((v) => Number(v.to_level) >= Number(v.from_level), { path: ["to_level"], message: t("validation.levelOrder") })
    .refine((v) => new Set(v.units.map((u) => u.suffix)).size === v.units.length, { path: ["units"], message: t("validation.suffixUnique") });
  type Values = z.infer<typeof schema>;
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched" });
  const rows = useFieldArray({ control: form.control, name: "units" });
  const { errors, isSubmitting } = form.formState;

  useEffect(() => {
    if (building) {
      const first = building.floors_above > 0 ? 1 : 0;
      form.reset({
        from_level: String(first),
        to_level: String(building.floors_above),
        units: ["01", "02", "03", "04"].map((suffix) => ({ suffix, area_m2: "", outdoor_area_m2: "", bedrooms: "3", unit_type: "apartment" as const, view: "" })),
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when (re)opened
  }, [building]);

  const watched = form.watch();
  const preview = building && watched.units?.length
    ? [Number(watched.from_level), Number(watched.to_level)]
        .filter((l, i, arr) => arr.indexOf(l) === i)
        .flatMap((l) => watched.units.slice(0, 2).map((u) => `${building.code}-${levelToken(l, roofLevel)}${u.suffix}`.toUpperCase()))
    : [];
  const floorsCount = Math.max(0, levels.filter((l) => l >= Number(watched.from_level) && l <= Number(watched.to_level)).length);

  const onSubmit = form.handleSubmit(async (v) => {
    if (!building) return;
    try {
      const result = await bulk.mutateAsync({
        buildingId: building.id,
        data: {
          from_level: Number(v.from_level),
          to_level: Number(v.to_level),
          code_pattern: "{building}-{floor}{unit}",
          skip_existing: true,
          units: v.units.map((u) => ({
            suffix: u.suffix,
            area_m2: u.area_m2,
            outdoor_area_m2: u.outdoor_area_m2 || "0",
            bedrooms: u.bedrooms === "" ? null : Number(u.bedrooms),
            unit_type: u.unit_type,
            view: (u.view || null) as (typeof UNIT_VIEWS)[number] | null,
            floors_span: 1,
            finishing: "semi_finished" as const,
          })),
        },
      });
      toast.success(t("structure.bulkDone", { created: result.created, n: formatNumber(result.created, locale) }), {
        description: result.skipped_codes.length ? t("structure.bulkSkipped", { codes: result.skipped_codes.slice(0, 6).join("، ") }) : undefined,
      });
      onClose();
    } catch (error) {
      form.setError("root", { message: errorText(error) });
    }
  });

  return (
    <Dialog open={building !== null} onOpenChange={(open) => !open && !isSubmitting && onClose()}>
      <DialogContent className="sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>{building ? t("structure.bulkTitle", { code: building.code }) : ""}</DialogTitle>
          <DialogDescription>{t("structure.bulkDescription")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          {errors.root?.message ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root.message}</p> : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.fromFloor")}>
              {(c) => <Select {...c} {...form.register("from_level")}>{levels.map((l) => <option key={l} value={l}>{levelName(l)}</option>)}</Select>}
            </Field>
            <Field label={t("fields.toFloor")} error={errors.to_level?.message}>
              {(c) => <Select {...c} {...form.register("to_level")}>{levels.map((l) => <option key={l} value={l}>{levelName(l)}</option>)}</Select>}
            </Field>
          </div>
          <fieldset className="space-y-2">
            <legend className="mb-2 text-sm font-medium">{t("structure.typicalFloor")}</legend>
            {errors.units?.root?.message || errors.units?.message ? <p className="text-sm text-destructive" role="alert">{errors.units?.root?.message ?? errors.units?.message}</p> : null}
            <div className="overflow-x-auto">
              <table className="w-full min-w-[40rem] text-sm">
                <thead>
                  <tr className="text-start text-xs text-muted-foreground">
                    <th className="pb-1 text-start font-medium">{t("fields.suffix")}</th>
                    <th className="pb-1 text-start font-medium">{t("fields.area")}</th>
                    <th className="pb-1 text-start font-medium">{t("fields.outdoorArea")}</th>
                    <th className="pb-1 text-start font-medium">{t("fields.bedrooms")}</th>
                    <th className="pb-1 text-start font-medium">{t("fields.unitType")}</th>
                    <th className="pb-1 text-start font-medium">{t("fields.view")}</th>
                    <th className="w-10"><span className="sr-only">{common("actions")}</span></th>
                  </tr>
                </thead>
                <tbody>
                  {rows.fields.map((row, i) => {
                    const e = errors.units?.[i];
                    const label = (name: string) => t("structure.rowField", { row: i + 1, field: name });
                    return (
                      <tr key={row.id} className="align-top">
                        <td className="p-1"><Input {...form.register(`units.${i}.suffix`)} aria-label={label(t("fields.suffix"))} aria-invalid={Boolean(e?.suffix)} dir="ltr" className="w-20 text-start" /></td>
                        <td className="p-1"><Input {...form.register(`units.${i}.area_m2`)} aria-label={label(t("fields.area"))} aria-invalid={Boolean(e?.area_m2)} inputMode="decimal" dir="ltr" className="w-24 text-start" /></td>
                        <td className="p-1"><Input {...form.register(`units.${i}.outdoor_area_m2`)} aria-label={label(t("fields.outdoorArea"))} inputMode="decimal" dir="ltr" className="w-24 text-start" /></td>
                        <td className="p-1"><Input {...form.register(`units.${i}.bedrooms`)} aria-label={label(t("fields.bedrooms"))} aria-invalid={Boolean(e?.bedrooms)} inputMode="numeric" dir="ltr" className="w-16 text-start" /></td>
                        <td className="p-1">
                          <Select {...form.register(`units.${i}.unit_type`)} aria-label={label(t("fields.unitType"))}>
                            {UNIT_TYPES.map((v) => <option key={v} value={v}>{t(`unitType.${v}`)}</option>)}
                          </Select>
                        </td>
                        <td className="p-1">
                          <Select {...form.register(`units.${i}.view`)} aria-label={label(t("fields.view"))}>
                            <option value="">{t("unit.noView")}</option>
                            {UNIT_VIEWS.map((v) => <option key={v} value={v}>{t(`unitView.${v}`)}</option>)}
                          </Select>
                        </td>
                        <td className="p-1">
                          <Button type="button" variant="ghost" size="icon" disabled={rows.fields.length <= 1} onClick={() => rows.remove(i)} aria-label={t("structure.removeRow", { row: i + 1 })}>
                            <X className="size-4" aria-hidden />
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {errors.units && Array.isArray(errors.units) && errors.units.some(Boolean) ? (
              <p className="text-sm text-destructive" role="alert">{t("validation.rowsInvalid")}</p>
            ) : null}
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={rows.fields.length >= 20}
              onClick={() => rows.append({ suffix: String(rows.fields.length + 1).padStart(2, "0"), area_m2: "", outdoor_area_m2: "", bedrooms: "", unit_type: "apartment", view: "" })}
            >
              <Plus aria-hidden />
              {t("structure.addRow")}
            </Button>
          </fieldset>
          <p className="rounded-md bg-muted/50 p-3 text-sm text-muted-foreground">
            {t("structure.bulkPreview", {
              n: formatNumber(floorsCount * (watched.units?.length ?? 0), locale),
              codes: preview.join("، "),
            })}
          </p>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={isSubmitting}>{common("cancel")}</Button>
            <SubmitButton pending={isSubmitting}>{t("structure.bulkSubmit")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------- partner dialog ----------------

function PartnerDialog({ plot, onClose }: { plot: PlotOut | null; onClose: () => void }) {
  const t = useTranslations("inventory");
  const common = useTranslations("common");
  const locale = useLocale();
  const errorText = useErrorText();
  const owners = useLandOwners({ size: 100, sort: "full_name_ar" }, plot !== null);
  const add = useAddPartner();
  const used = Number(plot?.partnerships.reduce((s, p) => s + Number(p.owner_share_pct), 0) ?? 0);
  const schema = z.object({
    land_owner_id: z.string().min(1, t("validation.landOwner")),
    owner_share_pct: z.string().trim().refine((v) => Number(v) > 0 && Number(v) <= 100 - used, t("validation.share", { max: 100 - used })),
    agreement_date: z.string(),
  });
  type Values = z.infer<typeof schema>;
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched" });
  const { errors, isSubmitting } = form.formState;
  useEffect(() => {
    if (plot) form.reset({ land_owner_id: "", owner_share_pct: "", agreement_date: "" });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when (re)opened
  }, [plot]);
  const taken = new Set(plot?.partnerships.map((p) => p.land_owner.id));

  const onSubmit = form.handleSubmit(async (v) => {
    if (!plot) return;
    try {
      await add.mutateAsync({ plotId: plot.id, data: { land_owner_id: v.land_owner_id, owner_share_pct: v.owner_share_pct, agreement_date: v.agreement_date || null } });
      toast.success(t("structure.partnerAdded"));
      onClose();
    } catch (error) {
      if (!applyServerErrors(error, form.setError, ["land_owner_id", "owner_share_pct"], errorText, { CONFLICT: "land_owner_id" })) {
        form.setError("root", { message: errorText(error) });
      }
    }
  });

  return (
    <Dialog open={plot !== null} onOpenChange={(open) => !open && !isSubmitting && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{plot ? t("structure.addPartnerTitle", { code: plot.code }) : ""}</DialogTitle>
          <DialogDescription>{t("structure.partnerDescription")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          {errors.root?.message ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root.message}</p> : null}
          <Field label={t("fields.landOwner")} hint={t("hints.landOwnerMissing")} error={errors.land_owner_id?.message}>
            {(c) => (
              <Select {...c} {...form.register("land_owner_id")}>
                <option value="">{t("unit.chooseOwner")}</option>
                {owners.data?.items.filter((o) => !taken.has(o.id)).map((o) => <option key={o.id} value={o.id}>{displayName(o, locale)}</option>)}
              </Select>
            )}
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.sharePct")} hint={t("hints.shareLeft", { pct: 100 - used })} error={errors.owner_share_pct?.message}>
              {(c) => <Input {...c} {...form.register("owner_share_pct")} inputMode="decimal" dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.agreementDate")} optional={common("optional")}>
              {(c) => <Input {...c} {...form.register("agreement_date")} type="date" dir="ltr" className="text-start" />}
            </Field>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={isSubmitting}>{common("cancel")}</Button>
            <SubmitButton pending={isSubmitting}>{t("structure.addPartner")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
