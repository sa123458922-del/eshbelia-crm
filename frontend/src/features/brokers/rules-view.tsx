"use client";

import { MoreHorizontal, Percent, Plus, SearchX } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Field } from "@/components/ui/field";
import { Input, Select, inputClassName } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useCan } from "@/features/auth/use-session";
import { useBrokerOptions, useDeleteRule, useRules, useSaveRule } from "@/features/brokers/api";
import { fieldErrors } from "@/features/brokers/ui";
import { cairoToday, day } from "@/features/finance/ui";
import { useProjects } from "@/features/inventory/api";
import { formatPct, isMoney, moneyValue } from "@/features/sales/ui";
import { localName } from "@/features/shell/app-shell";
import type { Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import { COMMISSION_BASES, UNIT_TYPES, type CommissionBasis, type RuleOut, type UnitType } from "@/lib/api/types";
import { formatDate } from "@/lib/format";
import { useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 25;
const KEYS = ["project_id", "broker_company_id", "in_effect"] as const;

export function RulesView() {
  const t = useTranslations("brokers");
  const units = useTranslations("inventory.unitType");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const canManage = can("brokers:manage");
  const { values, page, update, clear, active } = useListParams(KEYS);
  const projects = useProjects({ size: 100, sort: "name_ar" });
  const companies = useBrokerOptions();
  const query = useRules({
    project_id: values.project_id || undefined,
    broker_company_id: values.broker_company_id || undefined,
    in_effect: values.in_effect ? values.in_effect === "true" : undefined,
    page,
    size: PAGE_SIZE,
  });
  const remove = useDeleteRule();
  const [editing, setEditing] = useState<RuleOut | "new" | null>(null);
  const [deleting, setDeleting] = useState<RuleOut | null>(null);
  const data = query.data;

  const scope = (r: RuleOut) => [
    r.company_name_ar ? localName({ name_ar: r.company_name_ar, name_en: r.company_name_en }, locale) : t("rules.anyCompany"),
    r.project_name_ar ? localName({ name_ar: r.project_name_ar, name_en: r.project_name_en }, locale) : t("rules.anyProject"),
    r.unit_type ? units(r.unit_type) : t("rules.anyUnitType"),
  ];

  return (
    <>
      <PageHeader
        title={t("rules.title")}
        description={t("rules.description")}
        actions={canManage ? <Button onClick={() => setEditing("new")}><Plus aria-hidden />{t("rules.new")}</Button> : null}
      />
      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b p-4 lg:flex-row lg:items-center">
          <Select value={values.broker_company_id} onChange={(e) => update({ broker_company_id: e.target.value })} aria-label={t("fields.company")} className="lg:w-56">
            <option value="">{t("anyCompany")}</option>
            {companies.data?.map((c) => <option key={c.id} value={c.id}>{localName(c, locale)}</option>)}
          </Select>
          <Select value={values.project_id} onChange={(e) => update({ project_id: e.target.value })} aria-label={t("fields.project")} className="lg:w-52">
            <option value="">{t("anyProject")}</option>
            {projects.data?.items.map((p) => <option key={p.id} value={p.id}>{localName(p, locale)}</option>)}
          </Select>
          <Select value={values.in_effect} onChange={(e) => update({ in_effect: e.target.value })} aria-label={t("rules.validity")} className="lg:w-44">
            <option value="">{t("rules.anyValidity")}</option>
            <option value="true">{t("rules.inEffect")}</option>
            <option value="false">{t("rules.notInEffect")}</option>
          </Select>
        </div>
        <p className="border-b bg-muted/30 px-4 py-2.5 text-xs text-muted-foreground">{t("rules.howMatched")}</p>
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState icon={SearchX} title={t("noMatches")} action={<Button variant="outline" size="sm" onClick={clear}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={Percent} title={t("rules.empty")} description={t("rules.emptyHint")} action={canManage ? <Button size="sm" onClick={() => setEditing("new")}><Plus aria-hidden />{t("rules.new")}</Button> : undefined} />
          )
        ) : (
          <div className={cn("overflow-x-auto", query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>{t("rules.appliesTo")}</TableHead>
                  <TableHead>{t("fields.rate")}</TableHead>
                  <TableHead>{t("fields.eligibleAfter")}</TableHead>
                  <TableHead>{t("rules.validity")}</TableHead>
                  <TableHead>{t("rules.used")}</TableHead>
                  <TableHead><span className="sr-only">{t("actions")}</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 3 }, (_, i) => <TableRow key={i}><TableCell colSpan={6}><Skeleton className="h-9 w-full" /></TableCell></TableRow>)
                  : data.items.map((r) => {
                      const [company, project, unitType] = scope(r);
                      return (
                        <TableRow key={r.id} className={cn(!r.in_effect && "text-muted-foreground")}>
                          <TableCell className="min-w-56">
                            <p className="font-medium">{company}</p>
                            <p className="text-xs text-muted-foreground">{project} · {unitType}</p>
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            <span className="font-semibold tabular-nums">{formatPct(r.rate_pct, locale)}</span>
                            <p className="text-xs text-muted-foreground">{t(`basis.${r.basis}`)}</p>
                          </TableCell>
                          <TableCell className="text-sm tabular-nums">{t("rules.collected", { pct: formatPct(r.eligible_after_collected_pct, locale) })}</TableCell>
                          <TableCell className="whitespace-nowrap text-sm">
                            {formatDate(day(r.effective_from), locale)} – {r.effective_to ? formatDate(day(r.effective_to), locale) : t("rules.openEnded")}
                            {r.in_effect ? <p className="text-xs text-emerald-700 dark:text-emerald-400">{t("rules.inEffect")}</p> : null}
                          </TableCell>
                          <TableCell className="text-sm tabular-nums">{r.commissions}</TableCell>
                          <TableCell className="text-end">
                            {canManage ? (
                              <DropdownMenu>
                                <DropdownMenuTrigger asChild>
                                  <Button variant="ghost" size="icon" aria-label={t("rules.actionsFor", { scope: company })}><MoreHorizontal aria-hidden /></Button>
                                </DropdownMenuTrigger>
                                <DropdownMenuContent align="end">
                                  <DropdownMenuItem onSelect={() => setEditing(r)}>{t("rules.edit")}</DropdownMenuItem>
                                  <DropdownMenuItem onSelect={() => setDeleting(r)} className="text-destructive focus:text-destructive">{t("rules.delete")}</DropdownMenuItem>
                                </DropdownMenuContent>
                              </DropdownMenu>
                            ) : null}
                          </TableCell>
                        </TableRow>
                      );
                    })}
              </TableBody>
            </Table>
            {data ? <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} /> : null}
          </div>
        )}
      </Card>

      {editing ? <RuleDialog rule={editing === "new" ? null : editing} onClose={() => setEditing(null)} /> : null}
      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={t("rules.deleteTitle")}
        description={t("rules.deleteHint")}
        confirmLabel={t("rules.delete")}
        pending={remove.isPending}
        onConfirm={() => {
          if (!deleting) return;
          remove.mutate(
            { id: deleting.id, version: deleting.version },
            {
              onSuccess: () => { toast.success(t("rules.deleted")); setDeleting(null); },
              onError: (error) => { toast.error(errorText(error)); setDeleting(null); },
            },
          );
        }}
      />
    </>
  );
}

function RuleDialog({ rule, onClose }: { rule: RuleOut | null; onClose: () => void }) {
  const t = useTranslations("brokers");
  const units = useTranslations("inventory.unitType");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const save = useSaveRule();
  const projects = useProjects({ size: 100, sort: "name_ar" });
  const companies = useBrokerOptions();
  const [companyId, setCompanyId] = useState(rule?.broker_company_id ?? "");
  const [projectId, setProjectId] = useState(rule?.project_id ?? "");
  const [unitType, setUnitType] = useState<UnitType | "">(rule?.unit_type ?? "");
  const [rate, setRate] = useState(rule ? String(Number(rule.rate_pct)) : "2.5");
  const [basis, setBasis] = useState<CommissionBasis>(rule?.basis ?? "net_price");
  const [eligible, setEligible] = useState(rule ? String(Number(rule.eligible_after_collected_pct)) : "10");
  const [from, setFrom] = useState(rule?.effective_from ?? cairoToday());
  const [to, setTo] = useState(rule?.effective_to ?? "");
  const [notes, setNotes] = useState(rule?.notes ?? "");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const pctIn = (raw: string, min: number) => isMoney(raw) && Number(moneyValue(raw)) >= min && Number(moneyValue(raw)) <= 100;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const next: Record<string, string> = {};
    if (!pctIn(rate, 0) || Number(moneyValue(rate)) === 0) next.rate_pct = t("validation.rate");
    if (!pctIn(eligible, 0)) next.eligible_after_collected_pct = t("validation.pct");
    if (!from) next.effective_from = t("validation.date");
    if (to && from && to < from) next.effective_to = t("validation.effectiveTo");
    setErrors(next);
    if (Object.keys(next).length) return;
    const body = {
      rate_pct: moneyValue(rate),
      basis,
      eligible_after_collected_pct: moneyValue(eligible),
      effective_from: from,
      effective_to: to || null,
      notes: notes.trim() || null,
    };
    try {
      if (rule) await save.mutateAsync({ id: rule.id, data: { version: rule.version, ...body } });
      else await save.mutateAsync({ data: { ...body, project_id: projectId || null, broker_company_id: companyId || null, unit_type: unitType || null } });
      toast.success(rule ? t("rules.saved") : t("rules.created"));
      onClose();
    } catch (error) {
      if (error instanceof ApiError && error.code === "VERSION_CONFLICT") {
        toast.error(errorText(error));
        onClose();
      } else setErrors(fieldErrors(error, errorText(error)));
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{rule ? t("rules.editTitle") : t("rules.new")}</DialogTitle>
          <DialogDescription>{t("rules.dialogHint")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          {errors.root ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root}</p> : null}
          <fieldset className="grid gap-4 sm:grid-cols-3">
            <legend className="mb-2 text-sm font-medium">{t("rules.appliesTo")}</legend>
            <Field label={t("fields.company")} hint={rule ? t("rules.scopeFixed") : undefined}>
              {(c) => (
                <Select {...c} value={companyId} onChange={(e) => setCompanyId(e.target.value)} disabled={Boolean(rule)}>
                  <option value="">{t("rules.anyCompany")}</option>
                  {rule?.broker_company_id && rule.company_name_ar && !companies.data?.some((o) => o.id === rule.broker_company_id) ? (
                    <option value={rule.broker_company_id}>{localName({ name_ar: rule.company_name_ar, name_en: rule.company_name_en }, locale)}</option>
                  ) : null}
                  {companies.data?.map((o) => <option key={o.id} value={o.id}>{localName(o, locale)}</option>)}
                </Select>
              )}
            </Field>
            <Field label={t("fields.project")}>
              {(c) => (
                <Select {...c} value={projectId} onChange={(e) => setProjectId(e.target.value)} disabled={Boolean(rule)}>
                  <option value="">{t("rules.anyProject")}</option>
                  {projects.data?.items.map((p) => <option key={p.id} value={p.id}>{localName(p, locale)}</option>)}
                </Select>
              )}
            </Field>
            <Field label={t("fields.unitType")}>
              {(c) => (
                <Select {...c} value={unitType} onChange={(e) => setUnitType(e.target.value as UnitType | "")} disabled={Boolean(rule)}>
                  <option value="">{t("rules.anyUnitType")}</option>
                  {UNIT_TYPES.map((u) => <option key={u} value={u}>{units(u)}</option>)}
                </Select>
              )}
            </Field>
          </fieldset>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label={t("fields.ratePct")} error={errors.rate_pct}>
              {(c) => <Input {...c} value={rate} onChange={(e) => setRate(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.basis")}>
              {(c) => (
                <Select {...c} value={basis} onChange={(e) => setBasis(e.target.value as CommissionBasis)}>
                  {COMMISSION_BASES.map((b) => <option key={b} value={b}>{t(`basis.${b}`)}</option>)}
                </Select>
              )}
            </Field>
            <Field label={t("fields.eligibleAfterPct")} error={errors.eligible_after_collected_pct} hint={t("rules.eligibleHint")}>
              {(c) => <Input {...c} value={eligible} onChange={(e) => setEligible(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.effectiveFrom")} error={errors.effective_from}>
              {(c) => <Input {...c} type="date" value={from} onChange={(e) => setFrom(e.target.value)} />}
            </Field>
            <Field label={t("fields.effectiveTo")} optional={common("optional")} error={errors.effective_to}>
              {(c) => <Input {...c} type="date" value={to} onChange={(e) => setTo(e.target.value)} />}
            </Field>
          </div>
          <Field label={t("fields.notes")} optional={common("optional")}>
            {(c) => <textarea {...c} value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={300} className={cn(inputClassName, "h-auto py-2")} />}
          </Field>
          {rule && rule.commissions > 0 ? <p className="text-xs text-muted-foreground">{t("rules.existingKept", { count: rule.commissions })}</p> : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={save.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={save.isPending}>{rule ? common("saveChanges") : t("rules.create")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
