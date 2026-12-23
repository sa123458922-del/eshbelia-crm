"use client";

import { Loader2, ShieldOff } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, type ReactNode } from "react";

import { LocaleSwitcher } from "@/components/locale-switcher";
import { EmptyState } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ChangePasswordForm } from "@/features/auth/change-password-form";
import { useCan, useSession } from "@/features/auth/use-session";
import { Link, usePathname, useRouter } from "@/i18n/routing";
import type { Me } from "@/lib/api/types";
import { signOut } from "@/lib/auth/session";

import { AppShell, displayName } from "./app-shell";
import { NAVIGATION } from "./navigation";

export function Splash() {
  const t = useTranslations("common");
  return (
    <div className="grid min-h-dvh place-items-center" role="status" aria-live="polite">
      <Loader2 className="size-6 animate-spin text-muted-foreground" aria-hidden />
      <span className="sr-only">{t("loading")}</span>
    </div>
  );
}

export function ForcedPasswordChange({ user }: { user: Me }) {
  const t = useTranslations("auth");
  const locale = useLocale();
  return (
    <div className="flex min-h-dvh flex-col">
      <div className="flex justify-end p-4">
        <LocaleSwitcher />
      </div>
      <div className="flex flex-1 items-start justify-center px-4 pb-16 sm:items-center">
        <Card className="w-full max-w-md">
          <CardHeader>
            <CardTitle>{t("forcedTitle")}</CardTitle>
            <CardDescription>{t("forcedBody", { name: displayName(user, locale) })}</CardDescription>
          </CardHeader>
          <CardContent>
            <ChangePasswordForm
              submitLabel={t("savePasswordContinue")}
              secondaryAction={
                <Button type="button" variant="ghost" onClick={() => void signOut()}>
                  {t("signOut")}
                </Button>
              }
            />
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

/**
 * A page whose navigation entry needs a permission the user lacks gets a clear explanation
 * instead of controls that would only fail. The API refuses those requests regardless.
 */
function RequirePagePermission({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const can = useCan();
  const t = useTranslations("forbidden");
  const item = NAVIGATION.flatMap((section) => section.items).find(
    (entry) => entry.href !== "/" && (pathname === entry.href || pathname.startsWith(`${entry.href}/`)),
  );
  if (!item?.permission || can(item.permission)) return <>{children}</>;
  return (
    <EmptyState
      icon={ShieldOff}
      title={t("title")}
      description={t("description")}
      action={
        <Button asChild variant="outline">
          <Link href="/">{t("home")}</Link>
        </Button>
      }
    />
  );
}

/** Everything inside the app requires a session; temporary passwords must be replaced first. */
export function AppGate({ children }: { children: ReactNode }) {
  const { status, user } = useSession();
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams().toString();

  useEffect(() => {
    if (status !== "anonymous") return;
    const here = `${pathname}${search ? `?${search}` : ""}`;
    router.replace(here === "/" ? "/login" : `/login?next=${encodeURIComponent(here)}`);
  }, [status, pathname, search, router]);

  // Broker logins only have the portal; send them there from any staff page.
  const isBroker = user?.role === "broker";
  useEffect(() => {
    if (status === "authenticated" && isBroker) router.replace("/portal");
  }, [status, isBroker, router]);

  if (status !== "authenticated" || !user || isBroker) return <Splash />;
  if (user.must_change_password) return <ForcedPasswordChange user={user} />;
  return (
    <AppShell>
      <RequirePagePermission>{children}</RequirePagePermission>
    </AppShell>
  );
}
