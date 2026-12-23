"use client";

import { CalendarRange, MoreHorizontal, Plus, Search, SearchX, Trash2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Field } from "@/components/ui/field";
import { Checkbox, Input, Select, inputClassName } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useCan } from "@/features/auth/use-session";
import { useDeleteTemplate, usePlanTemplates, usePreviewTemplate, useSaveTemplate } from "@/features/finance/api";
import { cairoToday, day } from "@/features/finance/ui";
import { useProjects } from "@/features/inventory/api";
import { formatPct, isMoney, moneyValue } from "@/features/sales/ui";
import { localName } from "@/features/shell/app-shell";
import type { Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import {
  FREQUENCIES,
  INSTALLMENT_KINDS,
  PLAN_TYPES,
  type Frequency,
  type InstallmentKind,
  type PlanPreviewOut,
  type PlanType,
  type TemplateOut,
} from "@/lib/api/types";
import { formatDate, formatEGP, formatNumber } from "@/lib/format";
import { useDebouncedValue, useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 25;
const KEYS = ["q", "project_id"] as const;
const ITEM_KINDS = INSTALLMENT_KINDS.filter((k) => k !== "maintenance");

export function PlansView() {
  const t = useTranslations("finance");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const canManage = can("plans:manage");
  const { values, page, update, clear, active } = useListParams(KEYS);
  const [search, setSearch] = useState(values.q);
  const debounced = useDebouncedValue(search);
  useEffect(() => {
    if (debounced !== values.q) update({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [debounced]);
  const projects = useProjects({ size: 100, sort: "name_ar" });
  const query = usePlanTemplates({ q: values.q || undefined, project_id: values.project_id || undefined, page, size: PAGE_SIZE });
  const remove = useDeleteTemplate();
  const [editing, setEditing] = useState<TemplateOut | "new" | null>(null);
  const [deleting, setDeleting] = useState<TemplateOut | null>(null);
  const data = query.data;

  const summary = (tpl: TemplateOut) => {
    if (tpl.plan_type === "cash") return t("plans.cashSummary");
    if (tpl.plan_type === "custom") return t("plans.customSummary", { count: tpl.items.length });
    return t("plans.installmentsSummary", {
      down: formatPct(tpl.down_payment_pct, locale),
      count: tpl.installments_count,
      frequency: tpl.frequency ? t(`frequency.${tpl.frequency}`) : "",
    });
  };

  return (
    <>
      <PageHeader
        title={t("plans.title")}
        description={t("plans.description")}
        actions={canManage ? <Button onClick={() => setEditing("new")}><Plus aria-hidden />{t("plans.new")}</Button> : null}
      />
      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b p-4 lg:flex-row lg:items-center">
          <div className="relative lg:w-72">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("plans.search")} aria-label={t("plans.search")} className="ps-9" />
          </div>
          <Select value={values.project_id} onChange={(e) => update({ project_id: e.target.value })} aria-label={t("fields.project")} className="lg:w-52">
            <option value="">{t("anyProject")}</option>
            {projects.data?.items.map((p) => <option key={p.id} value={p.id}>{localName(p, locale)}</option>)}
          </Select>
        </div>
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState icon={SearchX} title={t("noMatches")} action={<Button variant="outline" size="sm" onClick={() => { setSearch(""); clear(); }}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={CalendarRange} title={t("plans.empty")} description={t("plans.emptyHint")} action={canManage ? <Button size="sm" onClick={() => setEditing("new")}><Plus aria-hidden />{t("plans.new")}</Button> : undefined} />
          )
        ) : (
          <div className={cn("overflow-x-auto", query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>{t("fields.name")}</TableHead>
                  <TableHead>{t("fields.planType")}</TableHead>
                  <TableHead>{t("fields.project")}</TableHead>
                  <TableHead>{t("fields.maintenancePct")}</TableHead>
                  <TableHead>{t("fields.status")}</TableHead>
                  <TableHead><span className="sr-only">{t("payments.actions")}</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 4 }, (_, i) => <TableRow key={i}><TableCell colSpan={6}><Skeleton className="h-9 w-full" /></TableCell></TableRow>)
                  : data.items.map((tpl) => (
                      <TableRow key={tpl.id} className={cn(!tpl.is_active && "text-muted-foreground")}>
                        <TableCell>
                          {canManage ? (
                            <button type="button" onClick={() => setEditing(tpl)} className="text-start font-medium text-primary underline-offset-4 hover:underline">{localName(tpl, locale)}</button>
                          ) : <span className="font-medium">{localName(tpl, locale)}</span>}
                          <p className="text-xs text-muted-foreground">{summary(tpl)}</p>
                        </TableCell>
                        <TableCell className="text-sm">{t(`planType.${tpl.plan_type}`)}</TableCell>
                        <TableCell className="text-sm">{tpl.project_name_ar ? localName({ name_ar: tpl.project_name_ar, name_en: tpl.project_name_en }, locale) : t("plans.allProjects")}</TableCell>
                        <TableCell className="text-sm tabular-nums">{Number(tpl.maintenance_deposit_pct) ? formatPct(tpl.maintenance_deposit_pct, locale) : "—"}</TableCell>
                        <TableCell className="text-sm">{tpl.is_active ? t("plans.active") : t("plans.inactive")}</TableCell>
                        <TableCell className="text-end">
                          {canManage ? (
                            <DropdownMenu>
                              <DropdownMenuTrigger asChild>
                                <Button variant="ghost" size="icon" aria-label={t("plans.actionsFor", { name: localName(tpl, locale) })}><MoreHorizontal aria-hidden /></Button>
                              </DropdownMenuTrigger>
                              <DropdownMenuContent align="end">
                                <DropdownMenuItem onSelect={() => setEditing(tpl)}>{t("plans.edit")}</DropdownMenuItem>
                                <DropdownMenuItem onSelect={() => setDeleting(tpl)} className="text-destructive focus:text-destructive">{t("plans.delete")}</DropdownMenuItem>
                              </DropdownMenuContent>
                            </DropdownMenu>
                          ) : null}
                        </TableCell>
                      </TableRow>
                    ))}
              </TableBody>
            </Table>
            {data ? <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} /> : null}
          </div>
        )}
      </Card>

      {editing ? <TemplateDialog template={editing === "new" ? null : editing} onClose={() => setEditing(null)} /> : null}
      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={t("plans.deleteTitle", { name: deleting ? localName(deleting, locale) : "" })}
        description={t("plans.deleteHint")}
        confirmLabel={t("plans.delete")}
        pending={remove.isPending}
        onConfirm={() => {
          if (!deleting) return;
          remove.mutate(
            { id: deleting.id, version: deleting.version },
            {
              onSuccess: () => { toast.success(t("plans.deleted")); setDeleting(null); },
              onError: (error) => toast.error(errorText(error)),
            },
          );
        }}
      />
    </>
  );
}

// ---------------- create / edit ----------------

interface ItemDraft {
  key: number;
  kind: InstallmentKind;
  pct: string;
  offset: string;
  label_ar: string;
  label_en: string;
}

let nextKey = 1;
const draftItem = (kind: InstallmentKind = "installment", pct = "", offset = "0"): ItemDraft => ({ key: nextKey++, kind, pct, offset, label_ar: "", label_en: "" });
const isInt = (raw: string) => /^\d+$/.test(raw.trim());

function TemplateDialog({ template, onClose }: { template: TemplateOut | null; onClose: () => void }) {
  const t = useTranslations("finance");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const projects = useProjects({ size: 100, sort: "name_ar" });
  const save = useSaveTemplate();
  const preview = usePreviewTemplate();
  const editing = template !== null;
  const [nameAr, setNameAr] = useState(template?.name_ar ?? "");
  const [nameEn, setNameEn] = useState(template?.name_en ?? "");
  const [projectId, setProjectId] = useState(template?.project_id ?? "");
  const [planType, setPlanType] = useState<PlanType>(template?.plan_type ?? "installments");
  const [down, setDown] = useState(template ? String(Number(template.down_payment_pct)) : "10");
  const [count, setCount] = useState(template ? String(template.installments_count) : "12");
  const [frequency, setFrequency] = useState<Frequency>(template?.frequency ?? "quarterly");
  const [firstOffset, setFirstOffset] = useState(template ? String(template.first_due_offset_months) : "3");
  const [maintPct, setMaintPct] = useState(template ? String(Number(template.maintenance_deposit_pct)) : "0");
  const [maintOffset, setMaintOffset] = useState(template ? String(template.maintenance_due_offset_months) : "0");
  const [activeFlag, setActiveFlag] = useState(template?.is_active ?? true);
  const [notes, setNotes] = useState(template?.notes ?? "");
  const [items, setItems] = useState<ItemDraft[]>(() =>
    template?.items.length
      ? template.items.map((i) => ({ ...draftItem(i.kind, String(Number(i.pct)), String(i.offset_months)), label_ar: i.label_ar ?? "", label_en: i.label_en ?? "" }))
      : [draftItem("down_payment", "20", "0"), draftItem("installment", "50", "12"), draftItem("delivery", "30", "24")],
  );
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [sample, setSample] = useState("1000000");
  const [lines, setLines] = useState<PlanPreviewOut | null>(null);

  const itemsTotal = items.reduce((sum, i) => sum + (Number(moneyValue(i.pct)) || 0), 0);
  const pctOk = (raw: string) => isMoney(raw) && Number(moneyValue(raw)) <= 100;

  const validate = (): Record<string, string> => {
    const next: Record<string, string> = {};
    if (!nameAr.trim()) next.nameAr = t("validation.name");
    if (!pctOk(maintPct)) next.maintPct = t("validation.pct");
    if (!isInt(maintOffset)) next.maintOffset = t("validation.months");
    if (planType === "installments") {
      if (!pctOk(down) || Number(down) >= 100) next.down = t("validation.pct");
      if (!isInt(count) || Number(count) < 1) next.count = t("validation.count");
      if (!isInt(firstOffset)) next.firstOffset = t("validation.months");
    }
    if (planType === "custom") {
      if (!items.length) next.items = t("validation.items");
      else if (items.some((i) => !pctOk(i.pct) || Number(moneyValue(i.pct)) <= 0 || !isInt(i.offset))) next.items = t("validation.itemValues");
      else if (Math.abs(itemsTotal - 100) > 1e-6) next.items = t("validation.itemsTotal", { total: formatNumber(itemsTotal, locale, 2) });
    }
    return next;
  };

  const body = () => ({
    name_ar: nameAr.trim(),
    name_en: nameEn.trim() || null,
    down_payment_pct: planType === "installments" ? moneyValue(down) : "0",
    installments_count: planType === "installments" ? Number(count) : 0,
    frequency: planType === "installments" ? frequency : null,
    first_due_offset_months: planType === "installments" ? Number(firstOffset) : 0,
    maintenance_deposit_pct: moneyValue(maintPct),
    maintenance_due_offset_months: Number(maintOffset),
    is_active: activeFlag,
    notes: notes.trim() || null,
    items:
      planType === "custom"
        ? items.map((i) => ({ kind: i.kind, pct: moneyValue(i.pct), offset_months: Number(i.offset), label_ar: i.label_ar.trim() || null, label_en: i.label_en.trim() || null }))
        : [],
  });

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const next = validate();
    setErrors(next);
    if (Object.keys(next).length) return;
    try {
      const out = template
        ? await save.mutateAsync({ id: template.id, data: { version: template.version, ...body() } })
        : await save.mutateAsync({ data: { ...body(), project_id: projectId || null, plan_type: planType } });
      toast.success(editing ? t("plans.saved") : t("plans.created", { name: localName(out, locale) }));
      onClose();
    } catch (error) {
      if (error instanceof ApiError && error.code === "CODE_TAKEN") setErrors({ nameAr: errorText(error) });
      else if (error instanceof ApiError && error.code === "VERSION_CONFLICT") { toast.error(errorText(error)); onClose(); }
      else setErrors({ root: errorText(error) });
    }
  };

  const runPreview = async () => {
    if (!template) return;
    if (!isMoney(sample, { allowZero: false })) {
      setErrors({ sample: t("validation.amount") });
      return;
    }
    try {
      setLines(await preview.mutateAsync({ id: template.id, net_price: moneyValue(sample), start_date: cairoToday() }));
    } catch (error) {
      setErrors({ sample: errorText(error) });
    }
  };

  const setItem = (key: number, patch: Partial<ItemDraft>) => setItems((list) => list.map((i) => (i.key === key ? { ...i, ...patch } : i)));

  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{editing ? t("plans.editTitle", { name: localName(template, locale) }) : t("plans.new")}</DialogTitle>
          <DialogDescription>{t("plans.dialogHint")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          {errors.root ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root}</p> : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.nameAr")} error={errors.nameAr}>
              {(c) => <Input {...c} value={nameAr} onChange={(e) => setNameAr(e.target.value)} dir="rtl" maxLength={120} autoFocus />}
            </Field>
            <Field label={t("fields.nameEn")} optional={common("optional")}>
              {(c) => <Input {...c} value={nameEn} onChange={(e) => setNameEn(e.target.value)} dir="ltr" maxLength={120} />}
            </Field>
            <Field label={t("fields.planType")} hint={editing ? t("plans.fixedAfterCreate") : undefined}>
              {(c) => (
                <Select {...c} value={planType} onChange={(e) => setPlanType(e.target.value as PlanType)} disabled={editing}>
                  {PLAN_TYPES.map((p) => <option key={p} value={p}>{t(`planType.${p}`)}</option>)}
                </Select>
              )}
            </Field>
            <Field label={t("fields.project")} hint={editing ? t("plans.fixedAfterCreate") : undefined}>
              {(c) => (
                <Select {...c} value={projectId} onChange={(e) => setProjectId(e.target.value)} disabled={editing}>
                  <option value="">{t("plans.allProjects")}</option>
                  {projects.data?.items.map((p) => <option key={p.id} value={p.id}>{localName(p, locale)}</option>)}
                </Select>
              )}
            </Field>
          </div>

          {planType === "installments" ? (
            <div className="grid gap-4 sm:grid-cols-4">
              <Field label={t("fields.downPct")} error={errors.down}>
                {(c) => <Input {...c} value={down} onChange={(e) => setDown(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" />}
              </Field>
              <Field label={t("fields.count")} error={errors.count}>
                {(c) => <Input {...c} value={count} onChange={(e) => setCount(e.target.value)} inputMode="numeric" dir="ltr" className="text-start" />}
              </Field>
              <Field label={t("fields.frequency")}>
                {(c) => (
                  <Select {...c} value={frequency} onChange={(e) => setFrequency(e.target.value as Frequency)}>
                    {FREQUENCIES.map((f) => <option key={f} value={f}>{t(`frequency.${f}`)}</option>)}
                  </Select>
                )}
              </Field>
              <Field label={t("fields.firstOffset")} error={errors.firstOffset}>
                {(c) => <Input {...c} value={firstOffset} onChange={(e) => setFirstOffset(e.target.value)} inputMode="numeric" dir="ltr" className="text-start" />}
              </Field>
            </div>
          ) : null}

          {planType === "custom" ? (
            <fieldset className="space-y-2">
              <legend className="text-sm font-medium">{t("plans.items")}</legend>
              {items.map((i, index) => (
                <div key={i.key} className="grid grid-cols-[1fr_5rem_5rem_auto] items-end gap-2 sm:grid-cols-[9rem_5rem_5rem_1fr_auto]">
                  <Select value={i.kind} onChange={(e) => setItem(i.key, { kind: e.target.value as InstallmentKind })} aria-label={t("plans.itemKind", { n: index + 1 })}>
                    {ITEM_KINDS.map((k) => <option key={k} value={k}>{t(`installmentKind.${k}`)}</option>)}
                  </Select>
                  <Input value={i.pct} onChange={(e) => setItem(i.key, { pct: e.target.value })} inputMode="decimal" dir="ltr" className="text-start" aria-label={t("plans.itemPct", { n: index + 1 })} placeholder="%" />
                  <Input value={i.offset} onChange={(e) => setItem(i.key, { offset: e.target.value })} inputMode="numeric" dir="ltr" className="text-start" aria-label={t("plans.itemOffset", { n: index + 1 })} title={t("fields.offsetMonths")} />
                  <Input value={i.label_ar} onChange={(e) => setItem(i.key, { label_ar: e.target.value })} className="hidden sm:block" aria-label={t("plans.itemLabel", { n: index + 1 })} placeholder={t("fields.labelOptional")} maxLength={80} />
                  <Button type="button" variant="ghost" size="icon" onClick={() => setItems((list) => list.filter((x) => x.key !== i.key))} aria-label={t("plans.removeItem", { n: index + 1 })}>
                    <Trash2 aria-hidden />
                  </Button>
                </div>
              ))}
              <div className="flex items-center justify-between gap-2">
                <Button type="button" variant="outline" size="sm" onClick={() => setItems((list) => [...list, draftItem()])} disabled={items.length >= 120}>
                  <Plus aria-hidden />{t("plans.addItem")}
                </Button>
                <span className={cn("text-sm tabular-nums", Math.abs(itemsTotal - 100) > 1e-6 ? "text-destructive" : "text-muted-foreground")}>
                  {t("plans.itemsTotal", { total: formatNumber(itemsTotal, locale, 2) })}
                </span>
              </div>
              <p className="text-xs text-muted-foreground">{t("plans.itemsHint")}</p>
              {errors.items ? <p className="text-sm text-destructive" role="alert">{errors.items}</p> : null}
            </fieldset>
          ) : null}

          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.maintenancePct")} hint={t("plans.maintenanceHint")} error={errors.maintPct}>
              {(c) => <Input {...c} value={maintPct} onChange={(e) => setMaintPct(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.maintenanceOffset")} error={errors.maintOffset}>
              {(c) => <Input {...c} value={maintOffset} onChange={(e) => setMaintOffset(e.target.value)} inputMode="numeric" dir="ltr" className="text-start" />}
            </Field>
          </div>
          <Field label={t("fields.notes")} optional={common("optional")}>
            {(c) => <textarea {...c} value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={2000} className={cn(inputClassName, "h-auto py-2")} />}
          </Field>
          <label className="flex items-center gap-2 text-sm">
            <Checkbox checked={activeFlag} onChange={(e) => setActiveFlag(e.target.checked)} />
            {t("plans.activeLabel")}
          </label>

          {editing ? (
            <div className="space-y-2 rounded-md border p-3">
              <div className="flex flex-wrap items-end gap-2">
                <Field label={t("plans.sampleNet")} error={errors.sample} className="flex-1">
                  {(c) => <Input {...c} value={sample} onChange={(e) => setSample(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" />}
                </Field>
                <Button type="button" variant="outline" onClick={() => void runPreview()} disabled={preview.isPending}>{t("plans.preview")}</Button>
              </div>
              {lines ? (
                <ol className="max-h-48 space-y-1 overflow-y-auto text-sm">
                  {lines.lines.map((ln) => (
                    <li key={ln.seq} className="flex justify-between gap-2 tabular-nums">
                      <span>{ln.seq}. {ln.label || t(`installmentKind.${ln.kind}`)} · <span className="text-muted-foreground">{formatDate(day(ln.due_date), locale)}</span></span>
                      <span>{formatEGP(ln.amount, locale)}</span>
                    </li>
                  ))}
                </ol>
              ) : <p className="text-xs text-muted-foreground">{t("plans.previewHint")}</p>}
            </div>
          ) : null}

          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={save.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={save.isPending}>{editing ? common("saveChanges") : t("plans.create")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
