"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { UserRound, X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Checkbox, Input, Select, inputClassName } from "@/components/ui/input";
import { useCan } from "@/features/auth/use-session";
import { useBrokerOptions } from "@/features/brokers/api";
import { PhoneMatches, isBlocking, usePhoneMatches, type ShareChoice } from "@/features/contacts/phone-matches";
import { useProjects } from "@/features/inventory/api";
import { useAssignees, useCreateLead } from "@/features/leads/api";
import { contactName, toWestern } from "@/features/leads/ui";
import { displayName, localName } from "@/features/shell/app-shell";
import { Link, useRouter } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { applyServerErrors, useErrorText } from "@/lib/api/errors";
import { LEAD_SOURCES, PAYMENT_METHODS, UNIT_TYPES, type DuplicateMatch, type LeadCreate, type PaymentMethod, type UnitType } from "@/lib/api/types";
import { cn } from "@/lib/utils";

const FIELDS = ["phone", "full_name_ar", "full_name_en", "email", "budget_min", "budget_max", "bedrooms_min", "notes", "broker_company_id", "broker_agent_id"] as const;
const money = (v: string) => toWestern(v).replace(/[,\s٬]/g, "");

type Attached = Pick<DuplicateMatch, "contact_id" | "full_name_ar" | "full_name_en">;

/** New lead; `contact` starts it on a known client (from the contact page). */
export function LeadDialog({ open, contact, onOpenChange }: { open: boolean; contact?: Attached; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("leads");
  const common = useTranslations("common");
  const locale = useLocale();
  const errorText = useErrorText();
  const can = useCan();
  const router = useRouter();
  const create = useCreateLead();
  const canAssign = can("leads:assign");
  const projects = useProjects({ size: 100, sort: "name_ar" });
  const assignees = useAssignees(open && canAssign);
  const brokers = useBrokerOptions(open && can("brokers:read"));
  const [attached, setAttached] = useState<Attached | null>(null);
  const [choice, setChoice] = useState<ShareChoice>({ share: false, reason: "" });
  const [existingLead, setExistingLead] = useState<string | null>(null);

  const number = z.string().trim().refine((v) => v === "" || /^\d+(\.\d{1,2})?$/.test(money(v)), t("validation.amount"));
  const schema = z
    .object({
      phone: z.string(),
      full_name_ar: z.string().trim(),
      full_name_en: z.string().trim(),
      email: z.string().trim().refine((v) => v === "" || z.string().email().safeParse(v).success, t("validation.email")),
      source: z.enum(LEAD_SOURCES),
      interest_project_id: z.string(),
      unit_types: z.array(z.string()),
      bedrooms_min: z.string().refine((v) => v === "" || (/^\d$/.test(toWestern(v)) && Number(toWestern(v)) <= 9), t("validation.bedrooms")),
      budget_min: number,
      budget_max: number,
      payment_method: z.string(),
      assigned_to_id: z.string(),
      broker_company_id: z.string(),
      broker_agent_id: z.string(),
      notes: z.string().max(2000),
    })
    .superRefine((v, ctx) => {
      if (attached) return;
      if ((toWestern(v.phone).match(/\d/g)?.length ?? 0) < 9) ctx.addIssue({ code: "custom", path: ["phone"], message: t("validation.phone") });
      if (v.full_name_ar.length < 2 && v.full_name_en.length < 2) ctx.addIssue({ code: "custom", path: ["full_name_ar"], message: t("validation.name") });
      if (v.budget_min && v.budget_max && Number(money(v.budget_min)) > Number(money(v.budget_max))) ctx.addIssue({ code: "custom", path: ["budget_max"], message: t("validation.budgetRange") });
    });
  type Values = z.infer<typeof schema>;
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched" });
  const { errors, isSubmitting } = form.formState;
  const phone = form.watch("phone") ?? "";
  const check = usePhoneMatches(attached ? "" : phone);
  const source = form.watch("source");
  const brokerCompanyId = form.watch("broker_company_id") ?? "";
  const brokerAgents = brokers.data?.find((b) => b.id === brokerCompanyId)?.agents ?? [];

  useEffect(() => {
    if (!open) return;
    form.reset({ phone: "", full_name_ar: "", full_name_en: "", email: "", source: "walk_in", interest_project_id: "", unit_types: [], bedrooms_min: "", budget_min: "", budget_max: "", payment_method: "", assigned_to_id: "", broker_company_id: "", broker_agent_id: "", notes: "" });
    setAttached(contact ?? null);
    setChoice({ share: false, reason: "" });
    setExistingLead(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when (re)opened
  }, [open]);

  const blocked = !attached && isBlocking(check.matches, choice);

  const onSubmit = form.handleSubmit(async (v) => {
    if (blocked) {
      form.setError("phone", { message: t("validation.phoneTaken") });
      return;
    }
    setExistingLead(null);
    const payload: LeadCreate = {
      source: v.source,
      interest_project_id: v.interest_project_id || null,
      interest_unit_types: v.unit_types as UnitType[],
      bedrooms_min: v.bedrooms_min ? Number(toWestern(v.bedrooms_min)) : null,
      budget_min: v.budget_min ? money(v.budget_min) : null,
      budget_max: v.budget_max ? money(v.budget_max) : null,
      payment_method: (v.payment_method || null) as PaymentMethod | null,
      notes: v.notes.trim() || null,
      assigned_to_id: v.assigned_to_id || null,
      broker_company_id: v.source === "broker" ? v.broker_company_id || null : null,
      broker_agent_id: v.source === "broker" && v.broker_company_id ? v.broker_agent_id || null : null,
      ...(attached?.contact_id
        ? { contact_id: attached.contact_id }
        : {
            contact: {
              full_name_ar: v.full_name_ar || null,
              full_name_en: v.full_name_en || null,
              email: v.email || null,
              nationality: "EG",
              preferred_language: locale === "en" ? "en" : "ar",
              phones: [{ phone: toWestern(v.phone), kind: "mobile", is_primary: true }],
              share_reason: choice.share ? choice.reason.trim() : null,
            },
          }),
    };
    try {
      const lead = await create.mutateAsync(payload);
      const who = lead.assigned_to ? displayName(lead.assigned_to, locale) : null;
      toast.success(who ? t("created.assigned", { name: contactName(lead.contact, locale), agent: who }) : t("created.queued", { name: contactName(lead.contact, locale) }), {
        action: { label: t("created.open"), onClick: () => router.push(`/leads/${lead.id}`) },
      });
      onOpenChange(false);
    } catch (error) {
      if (error instanceof ApiError && error.code === "OPEN_LEAD_EXISTS") {
        const id = error.problem.lead_id;
        setExistingLead(typeof id === "string" ? id : null);
        form.setError("root", { message: errorText(error) });
        return;
      }
      if (!applyServerErrors(error, form.setError, FIELDS, errorText, {
        PHONE_INVALID: "phone",
        CONTACT_PHONE_EXISTS: "phone",
        BROKER_SUSPENDED: "broker_company_id",
        BROKER_COMPANY_NOT_FOUND: "broker_company_id",
        BROKER_AGENT_NOT_FOUND: "broker_agent_id",
        BROKER_AGENT_INACTIVE: "broker_agent_id",
      })) form.setError("root", { message: errorText(error) });
    }
  });

  const register = form.register;
  return (
    <Dialog open={open} onOpenChange={(next) => !isSubmitting && onOpenChange(next)}>
      <DialogContent className="max-h-[92dvh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{t("new.title")}</DialogTitle>
          <DialogDescription>{t("new.description")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={onSubmit} noValidate className="space-y-6">
          {errors.root?.message ? (
            <div className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">
              <p>{errors.root.message}</p>
              {existingLead ? (
                <Link href={`/leads/${existingLead}`} className="mt-1 inline-block font-medium underline underline-offset-4">
                  {t("new.openExisting")}
                </Link>
              ) : null}
            </div>
          ) : null}

          <fieldset className="space-y-4">
            <legend className="mb-3 text-sm font-semibold">{t("new.client")}</legend>
            {attached ? (
              <div className="flex items-center justify-between gap-3 rounded-lg border bg-muted/40 p-3">
                <p className="flex items-center gap-2 text-sm font-medium">
                  <UserRound className="size-4 text-muted-foreground" aria-hidden />
                  {t("new.attachedTo", { name: contactName(attached, locale) })}
                </p>
                <Button type="button" variant="ghost" size="sm" onClick={() => setAttached(null)}>
                  <X aria-hidden />
                  {t("new.detach")}
                </Button>
              </div>
            ) : (
              <>
                <Field label={t("fields.phone")} hint={t("hints.phone")} error={errors.phone?.message}>
                  {(c) => <Input {...c} {...register("phone")} type="tel" inputMode="tel" dir="ltr" className="text-start" autoComplete="off" autoFocus />}
                </Field>
                <PhoneMatches check={check} canShare={can("contacts:share_phone")} choice={choice} onChoice={setChoice} onAttach={(m) => { setAttached(m); form.clearErrors(); }} />
                <div className="grid gap-4 sm:grid-cols-2">
                  <Field label={t("fields.nameAr")} error={errors.full_name_ar?.message}>
                    {(c) => <Input {...c} {...register("full_name_ar")} dir="rtl" lang="ar" autoComplete="off" />}
                  </Field>
                  <Field label={t("fields.nameEn")} optional={common("optional")} error={errors.full_name_en?.message}>
                    {(c) => <Input {...c} {...register("full_name_en")} dir="ltr" lang="en" className="text-start" autoComplete="off" />}
                  </Field>
                </div>
                <Field label={t("fields.email")} optional={common("optional")} error={errors.email?.message}>
                  {(c) => <Input {...c} {...register("email")} type="email" dir="ltr" className="text-start" autoComplete="off" />}
                </Field>
              </>
            )}
          </fieldset>

          <fieldset className="space-y-4">
            <legend className="mb-3 text-sm font-semibold">{t("new.interest")}</legend>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={t("fields.source")}>
                {(c) => (
                  <Select {...c} {...register("source")}>
                    {LEAD_SOURCES.map((s) => <option key={s} value={s}>{t(`source.${s}`)}</option>)}
                  </Select>
                )}
              </Field>
              <Field label={t("fields.project")} optional={common("optional")}>
                {(c) => (
                  <Select {...c} {...register("interest_project_id")}>
                    <option value="">{t("new.anyProject")}</option>
                    {projects.data?.items.map((p) => <option key={p.id} value={p.id}>{localName(p, locale)}</option>)}
                  </Select>
                )}
              </Field>
            </div>
            {source === "broker" ? (
              <div className="grid gap-4 rounded-lg border bg-muted/30 p-3 sm:grid-cols-2">
                <Field label={t("fields.brokerCompany")} hint={t("hints.brokerCompany")} error={errors.broker_company_id?.message}>
                  {(c) => (
                    <Select {...c} {...register("broker_company_id", { onChange: () => form.setValue("broker_agent_id", "") })}>
                      <option value="">{t("new.noBroker")}</option>
                      {brokers.data?.map((b) => <option key={b.id} value={b.id}>{localName(b, locale)}</option>)}
                    </Select>
                  )}
                </Field>
                <Field label={t("fields.brokerAgent")} optional={common("optional")} error={errors.broker_agent_id?.message}>
                  {(c) => (
                    <Select {...c} {...register("broker_agent_id")} disabled={!brokerCompanyId}>
                      <option value="">{t("new.anyAgent")}</option>
                      {brokerAgents.map((a) => <option key={a.id} value={a.id}>{displayName(a, locale)}</option>)}
                    </Select>
                  )}
                </Field>
              </div>
            ) : null}
            <div role="group" aria-labelledby="lead-unit-types" className="space-y-2">
              <p id="lead-unit-types" className="text-sm font-medium">
                {t("fields.unitTypes")} <span className="text-xs font-normal text-muted-foreground">{common("optional")}</span>
              </p>
              <div className="flex flex-wrap gap-2">
                {UNIT_TYPES.map((type) => (
                  <label key={type} className="inline-flex cursor-pointer items-center gap-2 rounded-full border px-3 py-1.5 text-sm has-[:checked]:border-primary has-[:checked]:bg-primary/5">
                    <Checkbox value={type} {...register("unit_types")} />
                    {t(`unitType.${type}`)}
                  </label>
                ))}
              </div>
            </div>
            <div className="grid gap-4 sm:grid-cols-3">
              <Field label={t("fields.budgetMin")} optional={common("optional")} error={errors.budget_min?.message}>
                {(c) => <Input {...c} {...register("budget_min")} inputMode="numeric" dir="ltr" className="text-start" autoComplete="off" />}
              </Field>
              <Field label={t("fields.budgetMax")} optional={common("optional")} error={errors.budget_max?.message}>
                {(c) => <Input {...c} {...register("budget_max")} inputMode="numeric" dir="ltr" className="text-start" autoComplete="off" />}
              </Field>
              <Field label={t("fields.bedroomsMin")} optional={common("optional")} error={errors.bedrooms_min?.message}>
                {(c) => <Input {...c} {...register("bedrooms_min")} inputMode="numeric" dir="ltr" className="text-start" autoComplete="off" />}
              </Field>
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={t("fields.paymentMethod")} optional={common("optional")}>
                {(c) => (
                  <Select {...c} {...register("payment_method")}>
                    <option value="">{t("new.notSaid")}</option>
                    {PAYMENT_METHODS.map((m) => <option key={m} value={m}>{t(`payment.${m}`)}</option>)}
                  </Select>
                )}
              </Field>
              {canAssign ? (
                <Field label={t("fields.assignedTo")} hint={t("hints.autoAssign")}>
                  {(c) => (
                    <Select {...c} {...register("assigned_to_id")}>
                      <option value="">{t("new.autoAssign")}</option>
                      {assignees.data?.map((a) => (
                        <option key={a.id} value={a.id}>
                          {t("new.assigneeOption", { name: displayName(a, locale), count: a.open_leads })}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
              ) : null}
            </div>
            <Field label={t("fields.notes")} optional={common("optional")}>
              {(c) => <textarea {...c} {...register("notes")} rows={3} className={cn(inputClassName, "h-auto py-2")} />}
            </Field>
          </fieldset>

          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={isSubmitting}>{common("cancel")}</Button>
            <SubmitButton pending={isSubmitting}>{t("new.submit")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
