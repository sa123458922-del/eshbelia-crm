"use client";

import { CheckCircle2, ShieldAlert } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Checkbox, Input, Select, inputClassName } from "@/components/ui/input";
import { usePortalProjects, useRegisterClient } from "@/features/brokers/api";
import { fieldErrors } from "@/features/brokers/ui";
import { toWestern } from "@/features/leads/ui";
import { localName } from "@/features/shell/app-shell";
import { Link, type Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import { PAYMENT_METHODS, UNIT_TYPES, type PaymentMethod, type PortalLeadCreated, type UnitType } from "@/lib/api/types";
import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";

const money = (v: string) => toWestern(v).replace(/[,\s٬]/g, "");

const EMPTY = { name: "", phone: "", email: "", project_id: "", unit_types: [] as UnitType[], budget_max: "", payment_method: "", notes: "" };

export function RegisterClientDialog({
  open,
  onOpenChange,
  projectId,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Start with this project chosen (from the projects page). */
  projectId?: string;
}) {
  const t = useTranslations("portal");
  const leads = useTranslations("leads");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const projects = usePortalProjects();
  const register = useRegisterClient();
  const [form, setForm] = useState(EMPTY);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [taken, setTaken] = useState(false);
  const [result, setResult] = useState<PortalLeadCreated | null>(null);

  useEffect(() => {
    if (!open) return;
    setForm({ ...EMPTY, project_id: projectId ?? "" });
    setErrors({});
    setTaken(false);
    setResult(null);
  }, [open, projectId]);

  const set = (key: "name" | "phone" | "email" | "project_id" | "budget_max" | "payment_method" | "notes") =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) => {
      setForm((f) => ({ ...f, [key]: e.target.value }));
      setTaken(false);
    };
  const toggleType = (type: UnitType) =>
    setForm((f) => ({ ...f, unit_types: f.unit_types.includes(type) ? f.unit_types.filter((u) => u !== type) : [...f.unit_types, type] }));

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const next: Record<string, string> = {};
    if (form.name.trim().length < 2) next.name = t("validation.name");
    if ((toWestern(form.phone).match(/\d/g)?.length ?? 0) < 9) next.phone = t("validation.phone");
    if (!form.project_id) next.project_id = t("validation.project");
    if (form.budget_max && !/^\d+(\.\d{1,2})?$/.test(money(form.budget_max))) next.budget_max = t("validation.amount");
    setErrors(next);
    setTaken(false);
    if (Object.keys(next).length) return;
    try {
      const out = await register.mutateAsync({
        name: form.name.trim(),
        phone: toWestern(form.phone),
        email: form.email.trim() || null,
        project_id: form.project_id,
        unit_types: form.unit_types,
        budget_max: form.budget_max ? money(form.budget_max) : null,
        payment_method: (form.payment_method || null) as PaymentMethod | null,
        notes: form.notes.trim() || null,
      });
      setResult(out);
    } catch (error) {
      if (error instanceof ApiError && error.code === "CLIENT_ALREADY_REGISTERED") setTaken(true);
      else if (error instanceof ApiError && error.code === "PHONE_INVALID") setErrors({ phone: errorText(error) });
      else setErrors(fieldErrors(error, errorText(error)));
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !register.isPending && onOpenChange(next)}>
      <DialogContent className="max-h-[92dvh] overflow-y-auto sm:max-w-xl">
        {result ? (
          <>
            <DialogHeader>
              <DialogTitle className="flex items-center gap-2">
                <CheckCircle2 className="size-5 text-emerald-600" aria-hidden />
                {t("register.doneTitle")}
              </DialogTitle>
              <DialogDescription>
                {result.status === "taken_over" ? t("register.takenOver") : t("register.registered")}
              </DialogDescription>
            </DialogHeader>
            <p className="rounded-md bg-emerald-50 p-3 text-sm text-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-100">
              {t("register.protectedUntil", { date: formatDate(result.protected_until, locale) })}
            </p>
            <DialogFooter>
              <Button variant="outline" onClick={() => { setResult(null); setForm({ ...EMPTY, project_id: form.project_id }); }}>
                {t("register.another")}
              </Button>
              <Button asChild>
                <Link href={`/portal/leads/${result.reference}`} onClick={() => onOpenChange(false)}>{t("register.open")}</Link>
              </Button>
            </DialogFooter>
          </>
        ) : (
          <>
            <DialogHeader>
              <DialogTitle>{t("register.title")}</DialogTitle>
              <DialogDescription>{t("register.description")}</DialogDescription>
            </DialogHeader>
            <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
              {taken ? (
                <div className="flex gap-3 rounded-md border border-warning/40 bg-warning/10 p-3 text-sm" role="alert">
                  <ShieldAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
                  <div className="space-y-1">
                    <p className="font-medium">{t("register.takenTitle")}</p>
                    <p className="text-muted-foreground">{t("register.takenBody")}</p>
                  </div>
                </div>
              ) : null}
              {errors.root ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root}</p> : null}
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label={t("fields.clientName")} error={errors.name}>
                  {(c) => <Input {...c} value={form.name} onChange={set("name")} maxLength={120} autoComplete="off" autoFocus />}
                </Field>
                <Field label={t("fields.phone")} hint={t("register.phoneHint")} error={errors.phone}>
                  {(c) => <Input {...c} type="tel" value={form.phone} onChange={set("phone")} dir="ltr" className="text-start" inputMode="tel" autoComplete="off" maxLength={40} />}
                </Field>
                <Field label={t("fields.project")} error={errors.project_id} hint={t("register.projectHint")}>
                  {(c) => (
                    <Select {...c} value={form.project_id} onChange={set("project_id")}>
                      <option value="">{t("register.chooseProject")}</option>
                      {projects.data?.map((p) => <option key={p.id} value={p.id}>{localName(p, locale)}</option>)}
                    </Select>
                  )}
                </Field>
                <Field label={t("fields.email")} optional={common("optional")} error={errors.email}>
                  {(c) => <Input {...c} type="email" value={form.email} onChange={set("email")} dir="ltr" className="text-start" autoComplete="off" maxLength={254} />}
                </Field>
              </div>
              <div role="group" aria-labelledby="portal-unit-types" className="space-y-2">
                <p id="portal-unit-types" className="text-sm font-medium">
                  {t("fields.unitTypes")} <span className="text-xs font-normal text-muted-foreground">{common("optional")}</span>
                </p>
                <div className="flex flex-wrap gap-2">
                  {UNIT_TYPES.map((type) => (
                    <label key={type} className="inline-flex cursor-pointer items-center gap-2 rounded-full border px-3 py-1.5 text-sm has-[:checked]:border-primary has-[:checked]:bg-primary/5">
                      <Checkbox checked={form.unit_types.includes(type)} onChange={() => toggleType(type)} />
                      {leads(`unitType.${type}`)}
                    </label>
                  ))}
                </div>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label={t("fields.budgetMax")} optional={common("optional")} error={errors.budget_max}>
                  {(c) => <Input {...c} value={form.budget_max} onChange={set("budget_max")} inputMode="numeric" dir="ltr" className="text-start" />}
                </Field>
                <Field label={t("fields.paymentMethod")} optional={common("optional")}>
                  {(c) => (
                    <Select {...c} value={form.payment_method} onChange={set("payment_method")}>
                      <option value="">{leads("new.notSaid")}</option>
                      {PAYMENT_METHODS.map((m) => <option key={m} value={m}>{leads(`payment.${m}`)}</option>)}
                    </Select>
                  )}
                </Field>
              </div>
              <Field label={t("fields.notes")} optional={common("optional")} error={errors.notes}>
                {(c) => <textarea {...c} value={form.notes} onChange={set("notes")} rows={2} maxLength={1000} className={cn(inputClassName, "h-auto py-2")} />}
              </Field>
              <DialogFooter>
                <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={register.isPending}>{common("cancel")}</Button>
                <SubmitButton pending={register.isPending}>{t("register.submit")}</SubmitButton>
              </DialogFooter>
            </form>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
