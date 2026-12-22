"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { CheckboxField, Field } from "@/components/ui/field";
import { Input, Select, inputClassName } from "@/components/ui/input";
import { useCan } from "@/features/auth/use-session";
import { PhoneMatches, isBlocking, usePhoneMatches, type ShareChoice } from "@/features/contacts/phone-matches";
import { useSaveContact } from "@/features/leads/api";
import { contactName, toWestern } from "@/features/leads/ui";
import { useRouter } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { applyServerErrors, useErrorText } from "@/lib/api/errors";
import { PHONE_KINDS, type ContactDetail, type PhoneKind } from "@/lib/api/types";
import { cn } from "@/lib/utils";

const FIELDS = ["full_name_ar", "full_name_en", "email", "phone", "national_id", "nationality", "city", "occupation", "notes"] as const;

/** Create a contact (with its first number) or edit one; phones are managed on the contact page. */
export function ContactDialog({ open, contact, onOpenChange }: { open: boolean; contact: ContactDetail | null; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("contacts");
  const common = useTranslations("common");
  const locale = useLocale();
  const errorText = useErrorText();
  const can = useCan();
  const router = useRouter();
  const save = useSaveContact();
  const [choice, setChoice] = useState<ShareChoice>({ share: false, reason: "" });

  const schema = z
    .object({
      full_name_ar: z.string().trim(),
      full_name_en: z.string().trim(),
      phone: z.string(),
      kind: z.enum(PHONE_KINDS),
      email: z.string().trim().refine((v) => v === "" || z.string().email().safeParse(v).success, t("validation.email")),
      national_id: z.string().trim().refine((v) => v === "" || /^[23]\d{13}$/.test(toWestern(v).replace(/[\s-]/g, "")), t("validation.nationalId")),
      nationality: z.string().trim().refine((v) => /^[A-Za-z]{2}$/.test(v), t("validation.country")),
      city: z.string().trim().max(100),
      occupation: z.string().trim().max(100),
      preferred_language: z.enum(["ar", "en"]),
      needs_review: z.boolean(),
      notes: z.string().max(2000),
    })
    .superRefine((v, ctx) => {
      if (v.full_name_ar.length < 2 && v.full_name_en.length < 2) ctx.addIssue({ code: "custom", path: ["full_name_ar"], message: t("validation.name") });
      if (!contact && (toWestern(v.phone).match(/\d/g)?.length ?? 0) < 9) ctx.addIssue({ code: "custom", path: ["phone"], message: t("validation.phone") });
    });
  type Values = z.infer<typeof schema>;
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched" });
  const { errors, isSubmitting, dirtyFields } = form.formState;
  const check = usePhoneMatches(contact ? "" : (form.watch("phone") ?? ""));

  useEffect(() => {
    if (!open) return;
    form.reset({
      full_name_ar: contact?.full_name_ar ?? "",
      full_name_en: contact?.full_name_en ?? "",
      phone: "",
      kind: "mobile",
      email: contact?.email ?? "",
      national_id: "",
      nationality: contact?.nationality ?? "EG",
      city: contact?.city ?? "",
      occupation: contact?.occupation ?? "",
      preferred_language: contact?.preferred_language ?? "ar",
      needs_review: contact?.needs_review ?? false,
      notes: contact?.notes ?? "",
    });
    setChoice({ share: false, reason: "" });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when (re)opened
  }, [open, contact]);

  const onSubmit = form.handleSubmit(async (v) => {
    if (!contact && isBlocking(check.matches, choice)) {
      form.setError("phone", { message: t("validation.phoneTaken") });
      return;
    }
    const fields: Record<string, unknown> = {
      full_name_ar: v.full_name_ar || null,
      full_name_en: v.full_name_en || null,
      email: v.email || null,
      nationality: v.nationality.toUpperCase(),
      city: v.city || null,
      occupation: v.occupation || null,
      preferred_language: v.preferred_language,
      notes: v.notes.trim() || null,
    };
    // An empty ID box on edit means "keep the stored one" (it is never sent back to us).
    if (v.national_id || !contact) fields.national_id = v.national_id ? toWestern(v.national_id).replace(/[\s-]/g, "") : null;
    try {
      if (contact) {
        const changed = Object.fromEntries(Object.entries({ ...fields, needs_review: v.needs_review }).filter(([key]) => key in dirtyFields));
        if (Object.keys(changed).length) await save.mutateAsync({ id: contact.id, data: { ...changed, version: contact.version } });
        toast.success(t("saved", { name: contactName(v, locale) }));
      } else {
        const created = await save.mutateAsync({
          data: { ...fields, phones: [{ phone: toWestern(v.phone), kind: v.kind as PhoneKind, is_primary: true }], share_reason: choice.share ? choice.reason.trim() : null } as never,
        });
        toast.success(t("created", { name: contactName(v, locale) }));
        router.push(`/contacts/${created.id}`);
      }
      onOpenChange(false);
    } catch (error) {
      if (error instanceof ApiError && error.code === "VERSION_CONFLICT") {
        toast.error(errorText(error));
        onOpenChange(false);
        return;
      }
      if (!applyServerErrors(error, form.setError, FIELDS, errorText, { PHONE_INVALID: "phone", CONTACT_PHONE_EXISTS: "phone" })) form.setError("root", { message: errorText(error) });
    }
  });

  const register = form.register;
  return (
    <Dialog open={open} onOpenChange={(next) => !isSubmitting && onOpenChange(next)}>
      <DialogContent className="max-h-[92dvh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{contact ? t("editTitle", { name: contactName(contact, locale) }) : t("add")}</DialogTitle>
          <DialogDescription>{t("formDescription")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          {errors.root?.message ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root.message}</p> : null}
          {!contact ? (
            <>
              <div className="grid gap-4 sm:grid-cols-[1fr_9rem]">
                <Field label={t("fields.phone")} hint={t("hints.phone")} error={errors.phone?.message}>
                  {(c) => <Input {...c} {...register("phone")} type="tel" inputMode="tel" dir="ltr" className="text-start" autoComplete="off" autoFocus />}
                </Field>
                <Field label={t("fields.phoneKind")}>
                  {(c) => <Select {...c} {...register("kind")}>{PHONE_KINDS.map((k) => <option key={k} value={k}>{t(`phoneKind.${k}`)}</option>)}</Select>}
                </Field>
              </div>
              <PhoneMatches check={check} canShare={can("contacts:share_phone")} choice={choice} onChoice={setChoice} />
            </>
          ) : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.nameAr")} error={errors.full_name_ar?.message}>
              {(c) => <Input {...c} {...register("full_name_ar")} dir="rtl" lang="ar" autoComplete="off" />}
            </Field>
            <Field label={t("fields.nameEn")} optional={common("optional")} error={errors.full_name_en?.message}>
              {(c) => <Input {...c} {...register("full_name_en")} dir="ltr" lang="en" className="text-start" autoComplete="off" />}
            </Field>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.email")} optional={common("optional")} error={errors.email?.message}>
              {(c) => <Input {...c} {...register("email")} type="email" dir="ltr" className="text-start" autoComplete="off" />}
            </Field>
            <Field
              label={t("fields.nationalId")}
              optional={common("optional")}
              hint={contact?.national_id_last4 ? t("hints.nationalIdKept", { last4: contact.national_id_last4 }) : t("hints.nationalId")}
              error={errors.national_id?.message}
            >
              {(c) => <Input {...c} {...register("national_id")} inputMode="numeric" dir="ltr" className="text-start" autoComplete="off" />}
            </Field>
          </div>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label={t("fields.city")} optional={common("optional")} error={errors.city?.message}>
              {(c) => <Input {...c} {...register("city")} autoComplete="off" />}
            </Field>
            <Field label={t("fields.occupation")} optional={common("optional")} error={errors.occupation?.message}>
              {(c) => <Input {...c} {...register("occupation")} autoComplete="off" />}
            </Field>
            <Field label={t("fields.nationality")} hint={t("hints.nationality")} error={errors.nationality?.message}>
              {(c) => <Input {...c} {...register("nationality")} dir="ltr" className="text-start uppercase" maxLength={2} autoComplete="off" />}
            </Field>
          </div>
          <Field label={t("fields.language")}>
            {(c) => (
              <Select {...c} {...register("preferred_language")}>
                <option value="ar">العربية</option>
                <option value="en">English</option>
              </Select>
            )}
          </Field>
          <Field label={t("fields.notes")} optional={common("optional")}>
            {(c) => <textarea {...c} {...register("notes")} rows={3} className={cn(inputClassName, "h-auto py-2")} />}
          </Field>
          {contact?.needs_review ? <CheckboxField label={t("fields.needsReview")} hint={t("hints.needsReview")} {...register("needs_review")} /> : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={isSubmitting}>{common("cancel")}</Button>
            <SubmitButton pending={isSubmitting}>{contact ? common("saveChanges") : t("add")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
