"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useTranslations } from "next-intl";
import { useForm } from "react-hook-form";
import { z } from "zod";

import {
  isStrongPassword,
  PasswordInput,
  PasswordRequirements,
} from "@/components/password-input";
import { SubmitButton } from "@/components/submit-button";
import { Field } from "@/components/ui/field";
import { apiFetch } from "@/lib/api/client";
import { applyServerErrors, useErrorText } from "@/lib/api/errors";
import type { TokenResponse } from "@/lib/api/types";
import { applyTokens } from "@/lib/auth/session";

const FIELDS = ["current_password", "new_password", "confirm"] as const;

export function ChangePasswordForm({
  onDone,
  submitLabel,
  secondaryAction,
}: {
  onDone?: () => void;
  submitLabel: string;
  secondaryAction?: React.ReactNode;
}) {
  const t = useTranslations("auth");
  const errorText = useErrorText();

  const schema = z
    .object({
      current_password: z.string().min(1, t("validation.passwordRequired")),
      new_password: z.string().refine(isStrongPassword, t("validation.passwordWeak")),
      confirm: z.string(),
    })
    .refine((v) => v.new_password === v.confirm, {
      path: ["confirm"],
      message: t("validation.passwordMismatch"),
    })
    .refine((v) => v.new_password !== v.current_password, {
      path: ["new_password"],
      message: t("validation.passwordSame"),
    });
  type Values = z.infer<typeof schema>;

  const form = useForm<Values>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: { current_password: "", new_password: "", confirm: "" },
  });
  const newPassword = form.watch("new_password");
  const { errors, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async ({ current_password, new_password }) => {
    try {
      const response = await apiFetch<TokenResponse>("/v1/auth/change-password", {
        method: "POST",
        json: { current_password, new_password },
      });
      applyTokens(response);
      form.reset();
      onDone?.();
    } catch (error) {
      const handled = applyServerErrors(error, form.setError, FIELDS, errorText, {
        PASSWORD_INCORRECT: "current_password",
        PASSWORD_TOO_WEAK: "new_password",
      });
      if (!handled) form.setError("root", { message: errorText(error) });
    }
  });

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      {errors.root?.message ? (
        <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">
          {errors.root.message}
        </p>
      ) : null}
      <Field label={t("currentPassword")} error={errors.current_password?.message}>
        {(control) => (
          <PasswordInput {...control} {...form.register("current_password")} autoComplete="current-password" />
        )}
      </Field>
      <Field label={t("newPassword")} error={errors.new_password?.message}>
        {(control) => (
          <PasswordInput {...control} {...form.register("new_password")} autoComplete="new-password" />
        )}
      </Field>
      <PasswordRequirements value={newPassword} />
      <Field label={t("confirmPassword")} error={errors.confirm?.message}>
        {(control) => (
          <PasswordInput {...control} {...form.register("confirm")} autoComplete="new-password" />
        )}
      </Field>
      <div className="flex flex-col-reverse gap-2 pt-2 sm:flex-row sm:justify-end">
        {secondaryAction}
        <SubmitButton pending={isSubmitting}>
          {submitLabel}
        </SubmitButton>
      </div>
    </form>
  );
}
