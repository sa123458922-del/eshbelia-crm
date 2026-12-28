"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useLocale, useTranslations } from "next-intl";
import { useEffect } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { isStrongPassword, PasswordInput, PasswordRequirements } from "@/components/password-input";
import { Button } from "@/components/ui/button";
import { SubmitButton } from "@/components/submit-button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { CheckboxField, Field } from "@/components/ui/field";
import { Input, Select } from "@/components/ui/input";
import { useBrokerOptions } from "@/features/brokers/api";
import { displayName, localName } from "@/features/shell/app-shell";
import { ApiError } from "@/lib/api/client";
import { applyServerErrors, useErrorText } from "@/lib/api/errors";
import { ROLES, SALES_ROLES, type TeamOut, type UserOut } from "@/lib/api/types";

import { useDeleteUser, useResetPassword, useSaveUser } from "./api";

const EG_PHONE = /^[\s\d+()\-٠-٩۰-۹]*$/;

const FIELDS = [
  "full_name_ar",
  "full_name_en",
  "email",
  "phone",
  "role",
  "team_id",
  "broker_agent_id",
  "accepts_leads",
  "locale",
  "is_active",
  "password",
] as const;

function useUserSchema(mode: "create" | "edit") {
  const t = useTranslations("users.validation");
  return z.object({
    full_name_ar: z.string().trim().min(2, t("nameAr")),
    full_name_en: z
      .string()
      .trim()
      .refine((v) => v === "" || v.length >= 2, t("nameEn")),
    email: z.string().trim().min(1, t("emailRequired")).email(t("emailInvalid")),
    phone: z
      .string()
      .trim()
      .refine((v) => EG_PHONE.test(v), t("phone"))
      // Count digits in any script: staff often type Arabic-Indic digits (٠١٠…).
      .refine((v) => v === "" || (v.match(/\p{Nd}/gu)?.length ?? 0) >= 8, t("phone")),
    role: z.enum(ROLES),
    team_id: z.string(),
    broker_agent_id: z.string(),
    accepts_leads: z.boolean(),
    locale: z.enum(["ar", "en"]),
    is_active: z.boolean(),
    password:
      mode === "create"
        ? z.string().refine(isStrongPassword, t("password"))
        : z.string(), // starts empty (toValues); left empty, the password is unchanged
  });
}

type UserValues = z.infer<ReturnType<typeof useUserSchema>>;

function toValues(user: UserOut | null): UserValues {
  return {
    full_name_ar: user?.full_name_ar ?? "",
    full_name_en: user?.full_name_en ?? "",
    email: user?.email ?? "",
    phone: user?.phone_e164 ?? "",
    role: user?.role ?? "sales_agent",
    team_id: user?.team_id ?? "",
    broker_agent_id: user?.broker_agent_id ?? "",
    accepts_leads: user?.accepts_leads ?? true,
    locale: user?.locale ?? "ar",
    is_active: user?.is_active ?? true,
    password: "",
  };
}

export function UserFormDialog({
  open,
  onOpenChange,
  user,
  teams,
  selfId,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** null = create */
  user: UserOut | null;
  teams: TeamOut[];
  selfId: string;
}) {
  const t = useTranslations("users");
  const locale = useLocale();
  const roles = useTranslations("roles");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const mode = user ? "edit" : "create";
  const schema = useUserSchema(mode);
  const save = useSaveUser();
  const isSelf = user?.id === selfId;

  const form = useForm<UserValues>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: toValues(user),
  });
  const { errors, isSubmitting, dirtyFields } = form.formState;
  const role = form.watch("role");
  const password = form.watch("password") ?? "";
  const inLeadPool = SALES_ROLES.has(role);
  const isBroker = role === "broker";
  const brokers = useBrokerOptions(open && isBroker);
  const agentId = form.watch("broker_agent_id") ?? "";
  const agentListed = brokers.data?.some((b) => b.agents.some((a) => a.id === agentId)) ?? false;

  useEffect(() => {
    if (open) form.reset(toValues(user));
  }, [open, user, form]);

  // Only sales roles can take leads automatically (the API refuses otherwise).
  useEffect(() => {
    if (!inLeadPool && form.getValues("accepts_leads")) {
      form.setValue("accepts_leads", false, { shouldDirty: true });
    }
  }, [inLeadPool, form]);

  // Broker logins belong to their company, not to a sales team (the API refuses both).
  useEffect(() => {
    if (isBroker && form.getValues("team_id")) form.setValue("team_id", "", { shouldDirty: true });
  }, [isBroker, form]);

  const onSubmit = form.handleSubmit(async (values) => {
    if (values.role === "broker" && !values.broker_agent_id) {
      form.setError("broker_agent_id", { message: t("validation.brokerAgent") });
      return;
    }
    const payload = {
      full_name_ar: values.full_name_ar,
      full_name_en: values.full_name_en || null,
      email: values.email,
      phone: values.phone || null,
      role: values.role,
      team_id: values.role === "broker" ? null : values.team_id || null,
      broker_agent_id: values.role === "broker" ? values.broker_agent_id || null : null,
      accepts_leads: values.accepts_leads,
      locale: values.locale,
      is_active: values.is_active,
    };
    try {
      if (user) {
        // Send only what changed, with the version we edited (optimistic locking).
        const changed = Object.fromEntries(
          Object.entries(payload).filter(([key]) => key in dirtyFields),
        );
        if (Object.keys(changed).length === 0) {
          onOpenChange(false);
          return;
        }
        await save.mutateAsync({ id: user.id, data: { ...changed, version: user.version } });
        toast.success(t("saved", { name: displayName(values, locale) }));
      } else {
        const { is_active: _ignored, ...create } = payload;
        await save.mutateAsync({ data: { ...create, password: values.password } });
        toast.success(t("created", { name: displayName(values, locale) }));
      }
      onOpenChange(false);
    } catch (error) {
      if (error instanceof ApiError && error.code === "VERSION_CONFLICT") {
        toast.error(errorText(error));
        onOpenChange(false);
        return;
      }
      const handled = applyServerErrors(error, form.setError, FIELDS, errorText, {
        EMAIL_TAKEN: "email",
        PASSWORD_TOO_WEAK: "password",
        PHONE_INVALID: "phone",
        TEAM_NOT_FOUND: "team_id",
        BROKER_AGENT_REQUIRED: "broker_agent_id",
        BROKER_AGENT_NOT_FOUND: "broker_agent_id",
        BROKER_AGENT_HAS_LOGIN: "broker_agent_id",
      });
      if (!handled) form.setError("root", { message: errorText(error) });
    }
  });

  return (
    <Dialog open={open} onOpenChange={(next) => !isSubmitting && onOpenChange(next)}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{user ? t("editTitle", { name: displayName(user, locale) }) : t("createTitle")}</DialogTitle>
          <DialogDescription>{user ? t("editDescription") : t("createDescription")}</DialogDescription>
        </DialogHeader>

        <form onSubmit={onSubmit} noValidate className="space-y-5">
          {errors.root?.message ? (
            <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">
              {errors.root.message}
            </p>
          ) : null}

          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.nameAr")} error={errors.full_name_ar?.message}>
              {(c) => <Input {...c} {...form.register("full_name_ar")} dir="rtl" lang="ar" autoComplete="off" />}
            </Field>
            <Field label={t("fields.nameEn")} optional={common("optional")} error={errors.full_name_en?.message}>
              {(c) => <Input {...c} {...form.register("full_name_en")} dir="ltr" lang="en" className="text-start" autoComplete="off" />}
            </Field>
            <Field label={t("fields.email")} hint={t("hints.email")} error={errors.email?.message}>
              {(c) => (
                <Input {...c} {...form.register("email")} type="email" dir="ltr" className="text-start" autoComplete="off" inputMode="email" />
              )}
            </Field>
            <Field label={t("fields.phone")} optional={common("optional")} hint={t("hints.phone")} error={errors.phone?.message}>
              {(c) => (
                <Input {...c} {...form.register("phone")} type="tel" dir="ltr" className="text-start" autoComplete="off" inputMode="tel" />
              )}
            </Field>
            <Field label={t("fields.role")} hint={isSelf ? t("hints.ownRole") : undefined} error={errors.role?.message}>
              {(c) => (
                <Select {...c} {...form.register("role")} disabled={isSelf}>
                  {ROLES.map((r) => (
                    <option key={r} value={r}>
                      {roles(r)}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            {isBroker ? (
              <Field label={t("fields.brokerAgent")} hint={t("hints.brokerAgent")} error={errors.broker_agent_id?.message}>
                {(c) => (
                  <Select {...c} {...form.register("broker_agent_id")}>
                    <option value="">{t("chooseAgent")}</option>
                    {agentId && brokers.data && !agentListed ? <option value={agentId}>{t("currentAgent")}</option> : null}
                    {brokers.data?.map((b) => (
                      <optgroup key={b.id} label={localName(b, locale)}>
                        {b.agents.map((a) => (
                          <option key={a.id} value={a.id}>
                            {displayName(a, locale)}
                          </option>
                        ))}
                      </optgroup>
                    ))}
                  </Select>
                )}
              </Field>
            ) : (
              <Field label={t("fields.team")} optional={common("optional")} error={errors.team_id?.message}>
                {(c) => (
                  <Select {...c} {...form.register("team_id")}>
                    <option value="">{t("noTeam")}</option>
                    {teams.map((team) => (
                      <option key={team.id} value={team.id}>
                        {localName(team, locale)}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
            )}
            <Field label={t("fields.locale")} hint={t("hints.locale")} error={errors.locale?.message}>
              {(c) => (
                <Select {...c} {...form.register("locale")}>
                  <option value="ar">العربية</option>
                  <option value="en">English</option>
                </Select>
              )}
            </Field>
          </div>

          <fieldset className="space-y-3 rounded-lg border p-4">
            <legend className="px-1 text-sm font-medium">{t("fields.options")}</legend>
            <CheckboxField
              {...form.register("accepts_leads")}
              disabled={!inLeadPool}
              label={t("fields.acceptsLeads")}
              hint={inLeadPool ? t("hints.acceptsLeads") : t("hints.acceptsLeadsDisabled")}
            />
            {user ? (
              <CheckboxField
                {...form.register("is_active")}
                disabled={isSelf}
                label={t("fields.isActive")}
                hint={t("hints.isActive")}
              />
            ) : null}
          </fieldset>

          {!user ? (
            <div className="space-y-3">
              <Field label={t("fields.tempPassword")} hint={t("hints.tempPassword")} error={errors.password?.message}>
                {(c) => (
                  <PasswordInput
                    {...c}
                    {...form.register("password")}
                    autoComplete="new-password"
                    onGenerate={(value) => form.setValue("password", value, { shouldValidate: true, shouldDirty: true })}
                  />
                )}
              </Field>
              <PasswordRequirements value={password} />
            </div>
          ) : null}

          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={isSubmitting}>
              {common("cancel")}
            </Button>
            <SubmitButton pending={isSubmitting}>
              {user ? common("saveChanges") : t("createSubmit")}
            </SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function ResetPasswordDialog({
  user,
  onOpenChange,
}: {
  user: UserOut | null;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("users");
  const locale = useLocale();
  const common = useTranslations("common");
  const errorText = useErrorText();
  const reset = useResetPassword();
  const schema = z.object({ password: z.string().refine(isStrongPassword, t("validation.password")) });
  const form = useForm<{ password: string }>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: { password: "" },
  });
  const { errors, isSubmitting } = form.formState;
  const password = form.watch("password");

  useEffect(() => {
    if (user) form.reset({ password: "" });
  }, [user, form]);

  const onSubmit = form.handleSubmit(async ({ password: value }) => {
    if (!user) return;
    try {
      await reset.mutateAsync({ id: user.id, password: value });
      toast.success(t("passwordReset", { name: displayName(user, locale) }));
      onOpenChange(false);
    } catch (error) {
      if (!applyServerErrors(error, form.setError, ["password"], errorText, { PASSWORD_TOO_WEAK: "password" })) {
        form.setError("root", { message: errorText(error) });
      }
    }
  });

  return (
    <Dialog open={user !== null} onOpenChange={(next) => !isSubmitting && onOpenChange(next)}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("resetTitle", { name: user ? displayName(user, locale) : "" })}</DialogTitle>
          <DialogDescription>{t("resetDescription")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          {errors.root?.message ? (
            <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">
              {errors.root.message}
            </p>
          ) : null}
          <Field label={t("fields.tempPassword")} error={errors.password?.message}>
            {(c) => (
              <PasswordInput
                {...c}
                {...form.register("password")}
                autoComplete="new-password"
                onGenerate={(value) => form.setValue("password", value, { shouldValidate: true })}
              />
            )}
          </Field>
          <PasswordRequirements value={password} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={isSubmitting}>
              {common("cancel")}
            </Button>
            <SubmitButton pending={isSubmitting}>
              {t("resetSubmit")}
            </SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function DeleteUserDialog({
  user,
  onOpenChange,
}: {
  user: UserOut | null;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("users");
  const locale = useLocale();
  const errorText = useErrorText();
  const remove = useDeleteUser();

  return (
    <ConfirmDialog
      open={user !== null}
      onOpenChange={onOpenChange}
      title={t("deleteTitle", { name: user ? displayName(user, locale) : "" })}
      description={
        <>
          <p>{t("deleteBody")}</p>
          <p>{t("deleteAlternative")}</p>
        </>
      }
      confirmLabel={t("deleteConfirm")}
      pending={remove.isPending}
      onConfirm={() => {
        if (!user) return;
        remove.mutate(user.id, {
          onSuccess: () => {
            toast.success(t("deleted", { name: displayName(user, locale) }));
            onOpenChange(false);
          },
          onError: (error) => toast.error(errorText(error)),
        });
      }}
    />
  );
}

