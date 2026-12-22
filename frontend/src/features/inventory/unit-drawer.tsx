"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Pencil, Trash2, Undo2, UserRoundCheck } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState, type ReactNode } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { ErrorState } from "@/components/page";
import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Dialog, DialogDescription, DialogTitle, SheetContent } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input, Select, inputClassName } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useCan } from "@/features/auth/use-session";
import { useDeleteUnit, useLandOwners, useOwnerShare, useUnit, useUpdateUnit } from "@/features/inventory/api";
import { STATUS_STYLE, formatArea } from "@/features/inventory/status";
import { UnitSaleSection } from "@/features/sales/occupancy";
import { displayName } from "@/features/shell/app-shell";
import type { Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { applyServerErrors, useErrorText } from "@/lib/api/errors";
import { FINISHINGS, UNIT_TYPES, UNIT_VIEWS, type UnitOut, type UnitStatus } from "@/lib/api/types";
import { formatEGP, formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";

const EDITABLE: ReadonlySet<UnitStatus> = new Set(["available", "owner_share"]);

export function UnitStatusBadge({ status }: { status: UnitStatus }) {
  const t = useTranslations("inventory.unitStatus");
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium", STATUS_STYLE[status].badge)}>
      <span className={cn("size-2 rounded-full", STATUS_STYLE[status].dot)} aria-hidden />
      {t(status)}
    </span>
  );
}

function Fact({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="text-end font-medium tabular-nums">{children}</dd>
    </div>
  );
}

const DASH = <span className="text-muted-foreground">—</span>;

export function UnitDrawer({
  unitId,
  context,
  onClose,
}: {
  unitId: string | null;
  /** Where the unit is, e.g. "عمارة A · الدور الثالث" (the unit record holds only ids). */
  context?: string;
  onClose: () => void;
}) {
  const t = useTranslations("inventory");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const query = useUnit(unitId);
  const [mode, setMode] = useState<"view" | "edit" | "assign" | "release">("view");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const remove = useDeleteUnit();

  useEffect(() => setMode("view"), [unitId]);

  const unit = query.data;
  const editable = unit ? EDITABLE.has(unit.status) : false;

  const onDelete = async () => {
    if (!unit) return;
    try {
      await remove.mutateAsync(unit.id);
      toast.success(t("unit.deleted", { code: unit.code }));
      setConfirmDelete(false);
      onClose();
    } catch (error) {
      toast.error(errorText(error));
      setConfirmDelete(false);
    }
  };

  return (
    <Dialog open={unitId !== null} onOpenChange={(open) => !open && onClose()}>
      <SheetContent side="end" className="w-[26rem] overflow-y-auto">
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : !unit ? (
          <div className="space-y-4 p-6">
            <DialogTitle className="sr-only">{t("unit.loading")}</DialogTitle>
            <Skeleton className="h-8 w-32" />
            <Skeleton className="h-48 w-full" />
          </div>
        ) : (
          <div className="flex flex-col gap-5 p-6">
            <div className="space-y-2 pe-8">
              <div className="flex flex-wrap items-center gap-2">
                <DialogTitle className="text-xl font-semibold" dir="ltr">
                  {unit.code}
                </DialogTitle>
                <UnitStatusBadge status={unit.status} />
              </div>
              <DialogDescription>{context ?? t(`unitType.${unit.unit_type}`)}</DialogDescription>
            </div>

            {mode === "edit" ? (
              <UnitEditForm unit={unit} onDone={() => setMode("view")} />
            ) : mode === "assign" ? (
              <AssignOwnerForm unit={unit} onDone={() => setMode("view")} />
            ) : mode === "release" ? (
              <ReleaseOwnerForm unit={unit} onDone={() => setMode("view")} />
            ) : (
              <>
                <div className="rounded-lg border bg-muted/40 p-4">
                  <p className="text-xs text-muted-foreground">{t("unit.totalPrice")}</p>
                  <p className="mt-1 text-2xl font-semibold tabular-nums">
                    {unit.total_price ? formatEGP(unit.total_price, locale) : t("unit.notPriced")}
                  </p>
                  {unit.price_per_m2 ? (
                    <p className="mt-1 text-sm text-muted-foreground tabular-nums">
                      {t("unit.perM2", { price: formatEGP(unit.price_per_m2, locale) })}
                    </p>
                  ) : unit.status === "owner_share" ? (
                    <p className="mt-1 text-sm text-muted-foreground">{t("unit.ownerShareNoPrice")}</p>
                  ) : null}
                </div>

                <dl className="divide-y">
                  <Fact label={t("fields.unitType")}>{t(`unitType.${unit.unit_type}`)}</Fact>
                  <Fact label={t("fields.area")}>{formatArea(unit.area_m2, locale)}</Fact>
                  <Fact label={t("fields.netArea")}>{unit.net_area_m2 ? formatArea(unit.net_area_m2, locale) : DASH}</Fact>
                  <Fact label={t("fields.outdoorArea")}>
                    {Number(unit.outdoor_area_m2) > 0 ? formatArea(unit.outdoor_area_m2, locale) : DASH}
                  </Fact>
                  <Fact label={t("fields.rooms")}>
                    {unit.bedrooms !== null
                      ? t("unit.rooms", {
                          bedrooms: unit.bedrooms,
                          bathrooms: unit.bathrooms ?? 0,
                          bn: formatNumber(unit.bedrooms, locale),
                          an: formatNumber(unit.bathrooms ?? 0, locale),
                        })
                      : DASH}
                  </Fact>
                  <Fact label={t("fields.view")}>{unit.view ? t(`unitView.${unit.view}`) : DASH}</Fact>
                  <Fact label={t("fields.finishing")}>{t(`finishing.${unit.finishing}`)}</Fact>
                  {unit.floors_span > 1 ? (
                    <Fact label={t("fields.floorsSpan")}>{formatNumber(unit.floors_span, locale)}</Fact>
                  ) : null}
                  {unit.land_owner ? (
                    <Fact label={t("fields.landOwner")}>
                      {displayName({ full_name_ar: unit.land_owner.full_name_ar, full_name_en: unit.land_owner.full_name_en }, locale)}
                    </Fact>
                  ) : null}
                </dl>
                {unit.notes ? <p className="whitespace-pre-line rounded-md bg-muted/40 p-3 text-sm">{unit.notes}</p> : null}

                <UnitSaleSection unit={unit} onNavigate={onClose} />

                {!editable ? (
                  <p className="text-sm text-muted-foreground">{t("unit.lockedHint")}</p>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    {can("projects:manage") ? (
                      <Button variant="outline" size="sm" onClick={() => setMode("edit")}>
                        <Pencil aria-hidden />
                        {t("unit.edit")}
                      </Button>
                    ) : null}
                    {can("owner_share:manage") && unit.status === "available" ? (
                      <Button variant="outline" size="sm" onClick={() => setMode("assign")}>
                        <UserRoundCheck aria-hidden />
                        {t("unit.assignOwner")}
                      </Button>
                    ) : null}
                    {can("owner_share:manage") && unit.status === "owner_share" ? (
                      <Button variant="outline" size="sm" onClick={() => setMode("release")}>
                        <Undo2 aria-hidden />
                        {t("unit.releaseOwner")}
                      </Button>
                    ) : null}
                    {can("projects:manage") ? (
                      <Button variant="ghost" size="sm" className="text-destructive hover:text-destructive" onClick={() => setConfirmDelete(true)}>
                        <Trash2 aria-hidden />
                        {t("unit.delete")}
                      </Button>
                    ) : null}
                  </div>
                )}
              </>
            )}
          </div>
        )}
        {unit ? (
          <ConfirmDialog
            open={confirmDelete}
            onOpenChange={setConfirmDelete}
            title={t("unit.deleteTitle", { code: unit.code })}
            description={t("unit.deleteDescription")}
            confirmLabel={t("unit.deleteConfirm")}
            pending={remove.isPending}
            onConfirm={() => void onDelete()}
          />
        ) : null}
      </SheetContent>
    </Dialog>
  );
}

// ---------------- edit ----------------

const EDIT_FIELDS = ["code", "unit_type", "area_m2", "net_area_m2", "outdoor_area_m2", "bedrooms", "bathrooms", "view", "finishing", "notes"] as const;

function UnitEditForm({ unit, onDone }: { unit: UnitOut; onDone: () => void }) {
  const t = useTranslations("inventory");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const save = useUpdateUnit();
  const positive = z.string().trim().refine((v) => Number(v) > 0, t("validation.positive"));
  const optionalNumber = z.string().trim().refine((v) => v === "" || Number(v) >= 0, t("validation.nonNegative"));
  const schema = z
    .object({
      code: z.string().trim().min(1, t("validation.code")).max(30),
      unit_type: z.enum(UNIT_TYPES),
      area_m2: positive,
      net_area_m2: optionalNumber,
      outdoor_area_m2: optionalNumber,
      bedrooms: optionalNumber,
      bathrooms: optionalNumber,
      view: z.string(),
      finishing: z.enum(FINISHINGS),
      notes: z.string().max(2000),
    })
    .refine((v) => v.net_area_m2 === "" || Number(v.net_area_m2) <= Number(v.area_m2), {
      path: ["net_area_m2"],
      message: t("validation.netArea"),
    });
  type Values = z.infer<typeof schema>;
  const form = useForm<Values>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: {
      code: unit.code,
      unit_type: unit.unit_type,
      area_m2: String(Number(unit.area_m2)),
      net_area_m2: unit.net_area_m2 ? String(Number(unit.net_area_m2)) : "",
      outdoor_area_m2: String(Number(unit.outdoor_area_m2)),
      bedrooms: unit.bedrooms?.toString() ?? "",
      bathrooms: unit.bathrooms?.toString() ?? "",
      view: unit.view ?? "",
      finishing: unit.finishing,
      notes: unit.notes ?? "",
    },
  });
  const { errors, isSubmitting, dirtyFields } = form.formState;

  const onSubmit = form.handleSubmit(async (v) => {
    const payload: Record<string, unknown> = {
      code: v.code,
      unit_type: v.unit_type,
      area_m2: v.area_m2,
      net_area_m2: v.net_area_m2 || null,
      outdoor_area_m2: v.outdoor_area_m2 || "0",
      bedrooms: v.bedrooms === "" ? null : Number(v.bedrooms),
      bathrooms: v.bathrooms === "" ? null : Number(v.bathrooms),
      view: v.view || null,
      finishing: v.finishing,
      notes: v.notes.trim() || null,
    };
    const changed = Object.fromEntries(Object.entries(payload).filter(([key]) => key in dirtyFields));
    try {
      if (Object.keys(changed).length > 0) {
        await save.mutateAsync({ id: unit.id, data: { ...changed, version: unit.version } });
      }
      toast.success(t("unit.saved", { code: v.code.toUpperCase() }));
      onDone();
    } catch (error) {
      if (error instanceof ApiError && error.code === "VERSION_CONFLICT") {
        toast.error(errorText(error));
        onDone();
        return;
      }
      if (!applyServerErrors(error, form.setError, EDIT_FIELDS, errorText, { CODE_TAKEN: "code" })) {
        form.setError("root", { message: errorText(error) });
      }
    }
  });

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      {errors.root?.message ? (
        <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">
          {errors.root.message}
        </p>
      ) : null}
      {unit.total_price ? <p className="rounded-md bg-muted/50 p-3 text-sm text-muted-foreground">{t("unit.repriceHint")}</p> : null}
      <div className="grid grid-cols-2 gap-4">
        <Field label={t("fields.code")} error={errors.code?.message}>
          {(c) => <Input {...c} {...form.register("code")} dir="ltr" className="text-start uppercase" autoComplete="off" />}
        </Field>
        <Field label={t("fields.unitType")}>
          {(c) => (
            <Select {...c} {...form.register("unit_type")}>
              {UNIT_TYPES.map((v) => (
                <option key={v} value={v}>{t(`unitType.${v}`)}</option>
              ))}
            </Select>
          )}
        </Field>
        <Field label={t("fields.area")} hint={t("hints.m2")} error={errors.area_m2?.message}>
          {(c) => <Input {...c} {...form.register("area_m2")} inputMode="decimal" dir="ltr" className="text-start" />}
        </Field>
        <Field label={t("fields.netArea")} error={errors.net_area_m2?.message}>
          {(c) => <Input {...c} {...form.register("net_area_m2")} inputMode="decimal" dir="ltr" className="text-start" />}
        </Field>
        <Field label={t("fields.outdoorArea")} hint={t("hints.outdoor")} error={errors.outdoor_area_m2?.message} className="col-span-2">
          {(c) => <Input {...c} {...form.register("outdoor_area_m2")} inputMode="decimal" dir="ltr" className="text-start" />}
        </Field>
        <Field label={t("fields.bedrooms")} error={errors.bedrooms?.message}>
          {(c) => <Input {...c} {...form.register("bedrooms")} inputMode="numeric" dir="ltr" className="text-start" />}
        </Field>
        <Field label={t("fields.bathrooms")} error={errors.bathrooms?.message}>
          {(c) => <Input {...c} {...form.register("bathrooms")} inputMode="numeric" dir="ltr" className="text-start" />}
        </Field>
        <Field label={t("fields.view")}>
          {(c) => (
            <Select {...c} {...form.register("view")}>
              <option value="">{t("unit.noView")}</option>
              {UNIT_VIEWS.map((v) => (
                <option key={v} value={v}>{t(`unitView.${v}`)}</option>
              ))}
            </Select>
          )}
        </Field>
        <Field label={t("fields.finishing")}>
          {(c) => (
            <Select {...c} {...form.register("finishing")}>
              {FINISHINGS.map((v) => (
                <option key={v} value={v}>{t(`finishing.${v}`)}</option>
              ))}
            </Select>
          )}
        </Field>
      </div>
      <Field label={t("fields.notes")} optional={common("optional")} error={errors.notes?.message}>
        {(c) => <textarea {...c} {...form.register("notes")} rows={3} className={cn(inputClassName, "h-auto py-2")} />}
      </Field>
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onDone} disabled={isSubmitting}>
          {common("cancel")}
        </Button>
        <SubmitButton pending={isSubmitting}>{common("saveChanges")}</SubmitButton>
      </div>
    </form>
  );
}

// ---------------- owner share ----------------

function AssignOwnerForm({ unit, onDone }: { unit: UnitOut; onDone: () => void }) {
  const t = useTranslations("inventory");
  const common = useTranslations("common");
  const locale = useLocale();
  const errorText = useErrorText();
  const owners = useLandOwners({ size: 100, sort: "full_name_ar" });
  const share = useOwnerShare();
  const [ownerId, setOwnerId] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!ownerId) {
      setError(t("validation.landOwner"));
      return;
    }
    try {
      await share.mutateAsync({ id: unit.id, action: "assign", version: unit.version, land_owner_id: ownerId });
      toast.success(t("unit.assigned", { code: unit.code }));
      onDone();
    } catch (err) {
      setError(errorText(err));
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
      <p className="text-sm text-muted-foreground">{t("unit.assignHint")}</p>
      <Field label={t("fields.landOwner")} error={error ?? undefined}>
        {(c) => (
          <Select {...c} value={ownerId} onChange={(e) => { setOwnerId(e.target.value); setError(null); }}>
            <option value="">{t("unit.chooseOwner")}</option>
            {owners.data?.items.map((o) => (
              <option key={o.id} value={o.id}>{displayName(o, locale)}</option>
            ))}
          </Select>
        )}
      </Field>
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onDone} disabled={share.isPending}>
          {common("cancel")}
        </Button>
        <SubmitButton pending={share.isPending}>{t("unit.assignSubmit")}</SubmitButton>
      </div>
    </form>
  );
}

function ReleaseOwnerForm({ unit, onDone }: { unit: UnitOut; onDone: () => void }) {
  const t = useTranslations("inventory");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const share = useOwnerShare();
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (reason.trim().length < 5) {
      setError(t("validation.reason"));
      return;
    }
    try {
      await share.mutateAsync({ id: unit.id, action: "release", version: unit.version, reason: reason.trim() });
      toast.success(t("unit.released", { code: unit.code }));
      onDone();
    } catch (err) {
      setError(errorText(err));
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
      <p className="text-sm text-muted-foreground">{t("unit.releaseHint")}</p>
      <Field label={t("fields.reason")} hint={t("hints.reason")} error={error ?? undefined}>
        {(c) => (
          <textarea
            {...c}
            value={reason}
            onChange={(e) => { setReason(e.target.value); setError(null); }}
            rows={3}
            className={cn(inputClassName, "h-auto py-2")}
          />
        )}
      </Field>
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onDone} disabled={share.isPending}>
          {common("cancel")}
        </Button>
        <SubmitButton pending={share.isPending}>{t("unit.releaseSubmit")}</SubmitButton>
      </div>
    </form>
  );
}
