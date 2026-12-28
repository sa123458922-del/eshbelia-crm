"use client";

import { Building2, Coins, LayoutDashboard, Users, type LucideIcon } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, type ReactNode } from "react";

import { LocaleSwitcher } from "@/components/locale-switcher";
import { ThemeToggle } from "@/components/theme-toggle";
import { useSession } from "@/features/auth/use-session";
import { ForcedPasswordChange, Splash } from "@/features/shell/app-gate";
import { NotificationBell } from "@/features/notifications/bell";
import { UserMenu } from "@/features/shell/app-shell";
import { Link, usePathname, useRouter } from "@/i18n/routing";
import { cn } from "@/lib/utils";

interface PortalNavItem {
  href: string;
  key: "home" | "clients" | "projects" | "commissions";
  icon: LucideIcon;
}

const PORTAL_NAV: PortalNavItem[] = [
  { href: "/portal", key: "home", icon: LayoutDashboard },
  { href: "/portal/leads", key: "clients", icon: Users },
  { href: "/portal/projects", key: "projects", icon: Building2 },
  { href: "/portal/commissions", key: "commissions", icon: Coins },
];

const active = (pathname: string, href: string) =>
  href === "/portal" ? pathname === href : pathname === href || pathname.startsWith(`${href}/`);

function PortalShell({ children }: { children: ReactNode }) {
  const t = useTranslations("portal");
  const app = useTranslations("app");
  const shell = useTranslations("shell");
  const { user } = useSession();
  const pathname = usePathname();
  if (!user) return null;

  const nav = (className: string) => (
    <nav aria-label={t("nav.label")} className={className}>
      {PORTAL_NAV.map(({ href, key, icon: Icon }) => {
        const current = active(pathname, href);
        return (
          <Link
            key={href}
            href={href}
            aria-current={current ? "page" : undefined}
            className={cn(
              "inline-flex h-9 shrink-0 items-center gap-2 rounded-md px-3 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              current ? "bg-primary/10 font-medium text-primary" : "text-foreground/80 hover:bg-muted hover:text-foreground",
            )}
          >
            <Icon className="size-4" aria-hidden />
            {t(`nav.${key}`)}
          </Link>
        );
      })}
    </nav>
  );

  return (
    <div className="flex min-h-dvh flex-col">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:start-4 focus:top-4 focus:z-[60] focus:rounded-md focus:bg-card focus:px-4 focus:py-2 focus:shadow"
      >
        {shell("skipToContent")}
      </a>
      <header className="sticky top-0 z-30 border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/80">
        <div className="mx-auto flex h-14 max-w-6xl items-center gap-3 px-4 sm:px-6">
          <Link href="/portal" className="flex min-w-0 items-center gap-2.5 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
            <span className="grid size-8 shrink-0 place-items-center rounded-md bg-primary text-base font-bold text-primary-foreground" aria-hidden>
              {app("monogram")}
            </span>
            <span className="min-w-0 leading-tight">
              <span className="block truncate text-sm font-semibold">{app("shortName")}</span>
              <span className="block truncate text-xs text-muted-foreground">{t("tagline")}</span>
            </span>
          </Link>
          {nav("ms-4 hidden items-center gap-1 md:flex")}
          <div className="flex-1" />
          <LocaleSwitcher />
          <ThemeToggle />
          <NotificationBell />
          <UserMenu user={user} />
        </div>
        {nav("flex gap-1 overflow-x-auto border-t px-3 py-1.5 md:hidden")}
      </header>
      <main id="main" tabIndex={-1} className="flex-1 px-4 py-6 outline-none sm:px-6 lg:py-8">
        <div className="mx-auto max-w-6xl">{children}</div>
      </main>
    </div>
  );
}

/** The portal is for broker logins only; staff are sent back to the CRM. */
export function PortalGate({ children }: { children: ReactNode }) {
  const { status, user } = useSession();
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams().toString();
  const isBroker = user?.role === "broker";

  useEffect(() => {
    if (status === "anonymous") {
      const here = `${pathname}${search ? `?${search}` : ""}`;
      router.replace(`/login?next=${encodeURIComponent(here)}`);
    } else if (status === "authenticated" && !isBroker) {
      router.replace("/");
    }
  }, [status, isBroker, pathname, search, router]);

  if (status !== "authenticated" || !user || !isBroker) return <Splash />;
  if (user.must_change_password) return <ForcedPasswordChange user={user} />;
  return <PortalShell>{children}</PortalShell>;
}
