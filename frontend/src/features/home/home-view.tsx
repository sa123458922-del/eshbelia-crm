"use client";

import { ArrowLeft, ArrowRight } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { Badge } from "@/components/ui/badge";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useCan, useSession } from "@/features/auth/use-session";
import { HomeOverview } from "@/features/reports/overview";
import { displayName } from "@/features/shell/app-shell";
import { NAVIGATION } from "@/features/shell/navigation";
import { SystemStatus } from "@/features/system/system-status";
import { Link } from "@/i18n/routing";

export function HomeView() {
  const t = useTranslations("home");
  const nav = useTranslations("nav");
  const roles = useTranslations("roles");
  const locale = useLocale();
  const can = useCan();
  const { user } = useSession();
  if (!user) return null;
  const teamName = locale === "en" && user.team_name_en ? user.team_name_en : user.team_name_ar;

  const shortcuts = NAVIGATION.flatMap((section) => section.items).filter(
    (item) => item.href !== "/" && (!item.permission || can(item.permission)),
  );
  const Arrow = locale === "ar" ? ArrowLeft : ArrowRight;

  return (
    <div className="space-y-10">
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">{t("greeting", { name: displayName(user, locale) })}</h1>
        <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
          <Badge variant="secondary">{roles(user.role)}</Badge>
          {teamName ? <span>{t("team", { team: teamName })}</span> : null}
        </div>
      </div>

      {can("reports:read") ? <HomeOverview /> : null}

      {shortcuts.length > 0 ? (
        <section aria-labelledby="shortcuts" className="space-y-3">
          <h2 id="shortcuts" className="text-sm font-medium text-muted-foreground">
            {t("shortcuts")}
          </h2>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {shortcuts.map(({ href, key, icon: Icon }) => (
              <Link
                key={href}
                href={href}
                className="group rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
              >
                <Card className="h-full transition-colors group-hover:border-primary/40">
                  <CardHeader className="space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="grid size-9 place-items-center rounded-md bg-primary/10 text-primary">
                        <Icon className="size-4" aria-hidden />
                      </span>
                      <Arrow className="size-4 text-muted-foreground" aria-hidden />
                    </div>
                    <CardTitle className="text-base">{nav(key)}</CardTitle>
                    <CardDescription>{t(`descriptions.${key}`)}</CardDescription>
                  </CardHeader>
                </Card>
              </Link>
            ))}
          </div>
        </section>
      ) : (
        <p className="max-w-xl text-sm text-muted-foreground">{t("comingSoon")}</p>
      )}

      {can("users:manage") ? (
        <section aria-labelledby="system" className="space-y-3">
          <h2 id="system" className="text-sm font-medium text-muted-foreground">
            {t("system")}
          </h2>
          <SystemStatus />
        </section>
      ) : null}
    </div>
  );
}
