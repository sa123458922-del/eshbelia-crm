"use client";

import { Languages } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { Link, usePathname } from "@/i18n/routing";
import { apiFetch } from "@/lib/api/client";
import type { Me } from "@/lib/api/types";
import { sessionStore, updateUser } from "@/lib/auth/session";

export function LocaleSwitcher() {
  const t = useTranslations("common");
  const locale = useLocale();
  const pathname = usePathname();
  const search = useSearchParams().toString();
  const next = locale === "ar" ? "en" : "ar";

  // Signed in: remember the choice, so the next sign-in opens in this language.
  const remember = () => {
    if (sessionStore.getSnapshot().status !== "authenticated") return;
    apiFetch<Me>("/v1/auth/me", { method: "PATCH", json: { locale: next } })
      .then(updateUser)
      .catch(() => undefined);
  };

  return (
    <Button asChild variant="ghost" size="sm">
      <Link
        href={search ? `${pathname}?${search}` : pathname}
        locale={next}
        hrefLang={next}
        aria-label={t("switchLanguage")}
        onClick={remember}
      >
        <Languages aria-hidden />
        <span lang={next}>{next === "ar" ? "العربية" : "English"}</span>
      </Link>
    </Button>
  );
}
