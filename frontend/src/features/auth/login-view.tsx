"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { AlertCircle, Info } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { LocaleSwitcher } from "@/components/locale-switcher";
import { ThemeToggle } from "@/components/theme-toggle";
import { PasswordInput } from "@/components/password-input";
import { SubmitButton } from "@/components/submit-button";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { useRouter } from "@/i18n/routing";
import { apiFetch } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import type { TokenResponse } from "@/lib/api/types";
import { applyTokens } from "@/lib/auth/session";

import { useSession } from "./use-session";

/** Only same-app paths: `next` must never send the user to another site. */
export function safeNext(value: string | null): string {
  return value && value.startsWith("/") && !value.startsWith("//") ? value : "/";
}

export function LoginView() {
  const t = useTranslations("auth");
  const app = useTranslations("app");
  const errorText = useErrorText();
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const { status, user, reason } = useSession();
  const [formError, setFormError] = useState<string | null>(null);

  const schema = z.object({
    email: z.string().trim().min(1, t("validation.emailRequired")).email(t("validation.emailInvalid")),
    password: z.string().min(1, t("validation.passwordRequired")),
  });
  type Values = z.infer<typeof schema>;

  const form = useForm<Values>({
    resolver: zodResolver(schema),
    mode: "onTouched",
    defaultValues: { email: "", password: "" },
  });

  // Already signed in (another tab, or a still-valid cookie): go straight in.
  useEffect(() => {
    if (status === "authenticated" && user) router.replace(next, { locale: user.locale });
  }, [status, user, next, router]);

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null);
    try {
      const response = await apiFetch<TokenResponse>("/v1/auth/login", { method: "POST", json: values });
      applyTokens(response, { announce: true });
    } catch (error) {
      form.resetField("password");
      setFormError(errorText(error));
    }
  });

  const submitting = form.formState.isSubmitting;

  return (
    <div className="grid min-h-dvh lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
      <aside className="relative hidden overflow-hidden bg-primary text-primary-foreground lg:flex lg:flex-col lg:justify-between lg:p-12">
        <div className="flex items-center gap-3">
          <span className="grid size-11 place-items-center rounded-lg bg-primary-foreground/10 text-xl font-bold ring-1 ring-primary-foreground/20" aria-hidden>
            {app("monogram")}
          </span>
          <span className="text-lg font-semibold">{app("name")}</span>
        </div>
        <div className="max-w-md space-y-3">
          <p className="text-3xl font-semibold leading-snug">{t("brandHeadline")}</p>
          <p className="text-primary-foreground/75">{t("brandBody")}</p>
        </div>
        <p className="text-sm text-primary-foreground/60">{app("tagline")}</p>
        {/* Quiet geometric motif: plots on a site plan. */}
        <svg
          aria-hidden
          className="pointer-events-none absolute -bottom-16 -end-16 size-80 text-primary-foreground/10"
          viewBox="0 0 200 200"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
        >
          {[0, 1, 2, 3].map((row) =>
            [0, 1, 2, 3].map((col) => (
              <rect key={`${row}-${col}`} x={10 + col * 46} y={10 + row * 46} width="38" height="38" rx="4" />
            )),
          )}
        </svg>
      </aside>

      <main className="flex flex-col">
        <div className="flex items-center justify-between p-4 sm:p-6">
          <div className="flex items-center gap-2 lg:invisible">
            <span className="grid size-9 place-items-center rounded-md bg-primary font-bold text-primary-foreground" aria-hidden>
              {app("monogram")}
            </span>
            <span className="font-semibold">{app("name")}</span>
          </div>
          <LocaleSwitcher />
          <ThemeToggle />
        </div>

        <div className="flex flex-1 items-center justify-center px-4 pb-16 sm:px-6">
          <div className="w-full max-w-sm space-y-6">
            <div className="space-y-1.5">
              <h1 className="text-2xl font-semibold tracking-tight">{t("signInTitle")}</h1>
              <p className="text-sm text-muted-foreground">{t("signInSubtitle")}</p>
            </div>

            {reason === "expired" && !formError ? (
              <p className="flex items-start gap-2 rounded-md border border-warning/30 bg-warning/10 p-3 text-sm" role="status">
                <Info className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
                {t("sessionExpired")}
              </p>
            ) : null}
            {formError ? (
              <p className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/10 p-3 text-sm text-destructive" role="alert">
                <AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden />
                {formError}
              </p>
            ) : null}

            <form onSubmit={onSubmit} noValidate className="space-y-4">
              <Field label={t("email")} error={form.formState.errors.email?.message}>
                {(control) => (
                  <Input
                    {...control}
                    {...form.register("email")}
                    type="email"
                    dir="ltr"
                    className="text-start"
                    autoComplete="username"
                    inputMode="email"
                    autoFocus
                  />
                )}
              </Field>
              <Field label={t("password")} error={form.formState.errors.password?.message}>
                {(control) => (
                  <PasswordInput {...control} {...form.register("password")} autoComplete="current-password" />
                )}
              </Field>
              <SubmitButton className="w-full" pending={submitting} disabled={submitting || status === "loading"}>
                {t("signIn")}
              </SubmitButton>
            </form>

            <p className="text-xs text-muted-foreground">{t("forgotHint")}</p>
          </div>
        </div>
      </main>
    </div>
  );
}
