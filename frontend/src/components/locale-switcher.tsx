"use client";

import { Languages } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { Button } from "@/components/ui/button";
import { Link, usePathname } from "@/i18n/routing";

export function LocaleSwitcher() {
  const t = useTranslations("common");
  const locale = useLocale();
  const pathname = usePathname();
  const next = locale === "ar" ? "en" : "ar";

  return (
    <Button asChild variant="ghost" size="sm">
      <Link href={pathname} locale={next} hrefLang={next} aria-label={t("switchLanguage")}>
        <Languages aria-hidden />
        <span lang={next}>{next === "ar" ? "العربية" : "English"}</span>
      </Link>
    </Button>
  );
}
