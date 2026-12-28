"use client";

import { KeyRound, LogOut, Menu } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";

import { LocaleSwitcher } from "@/components/locale-switcher";
import { ThemeToggle } from "@/components/theme-toggle";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  SheetContent,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { ChangePasswordForm } from "@/features/auth/change-password-form";
import { NotificationBell } from "@/features/notifications/bell";
import { useCan, useSession } from "@/features/auth/use-session";
import { Link, usePathname } from "@/i18n/routing";
import type { Me } from "@/lib/api/types";
import { signOut } from "@/lib/auth/session";
import { cn } from "@/lib/utils";

import { isActive, NAVIGATION } from "./navigation";

export function Brand() {
  const app = useTranslations("app");
  return (
    <div className="flex h-14 items-center gap-2.5 border-b px-4">
      <span
        className="grid size-8 place-items-center rounded-md bg-primary text-base font-bold text-primary-foreground"
        aria-hidden
      >
        {app("monogram")}
      </span>
      {/* Short name fits the sidebar in both languages; the full name is the accessible one. */}
      <span className="min-w-0 leading-tight" title={app("name")}>
        <span className="sr-only">{app("name")}</span>
        <span aria-hidden className="block truncate text-sm font-semibold">
          {app("shortName")}
        </span>
        <span aria-hidden className="block truncate text-xs text-muted-foreground">
          {app("tagline")}
        </span>
      </span>
    </div>
  );
}

function SidebarNav({ onNavigate }: { onNavigate?: () => void }) {
  const t = useTranslations("nav");
  const pathname = usePathname();
  const can = useCan();

  return (
    <nav aria-label={t("label")} className="flex-1 space-y-6 overflow-y-auto p-3">
      {NAVIGATION.map((section) => {
        const items = section.items.filter((item) => !item.permission || can(item.permission));
        if (items.length === 0) return null;
        return (
          <div key={section.key} className="space-y-1">
            <p className="px-3 pb-1 text-xs font-medium text-muted-foreground">{t(section.key)}</p>
            {items.map(({ href, key, icon: Icon }) => {
              const active = isActive(pathname, href);
              return (
                <Link
                  key={href}
                  href={href}
                  onClick={onNavigate}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "flex h-9 items-center gap-3 rounded-md px-3 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                    active
                      ? "bg-primary/10 font-medium text-primary"
                      : "text-foreground/80 hover:bg-muted hover:text-foreground",
                  )}
                >
                  <Icon className="size-4 shrink-0" aria-hidden />
                  {t(key)}
                </Link>
              );
            })}
          </div>
        );
      })}
    </nav>
  );
}

export function initials(name: string): string {
  return name.trim().split(/\s+/).slice(0, 2).map((part) => part[0]).join("");
}

export function displayName(user: { full_name_ar: string; full_name_en?: string | null }, locale: string) {
  return locale === "en" && user.full_name_en ? user.full_name_en : user.full_name_ar;
}

/** A team's (or any bilingual record's) name in the interface language, Arabic as fallback. */
export function localName(item: { name_ar: string; name_en?: string | null }, locale: string) {
  return locale === "en" && item.name_en ? item.name_en : item.name_ar;
}

export function UserMenu({ user }: { user: Me }) {
  const t = useTranslations("shell");
  const roles = useTranslations("roles");
  const auth = useTranslations("auth");
  const [passwordOpen, setPasswordOpen] = useState(false);
  const locale = useLocale();
  const name = displayName(user, locale);
  const teamName = locale === "en" && user.team_name_en ? user.team_name_en : user.team_name_ar;

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" className="h-10 gap-2 px-2" aria-label={t("accountMenu", { name })}>
            <span className="grid size-8 place-items-center rounded-full bg-primary/10 text-sm font-semibold text-primary" aria-hidden>
              {initials(name)}
            </span>
            <span className="hidden max-w-[10rem] truncate text-sm font-medium sm:inline">{name}</span>
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-64">
          <DropdownMenuLabel className="space-y-1">
            <p className="font-medium">{name}</p>
            <p className="truncate text-xs text-muted-foreground" dir="ltr">
              {user.email}
            </p>
            <div className="flex flex-wrap gap-1.5 pt-1">
              <Badge variant="secondary">{roles(user.role)}</Badge>
              {teamName ? <Badge variant="outline">{teamName}</Badge> : null}
            </div>
          </DropdownMenuLabel>
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => setPasswordOpen(true)}>
            <KeyRound aria-hidden />
            {auth("changePassword")}
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => void signOut()}>
            <LogOut aria-hidden />
            {auth("signOut")}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      <Dialog open={passwordOpen} onOpenChange={setPasswordOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{auth("changePassword")}</DialogTitle>
            <DialogDescription>{auth("changePasswordHint")}</DialogDescription>
          </DialogHeader>
          <ChangePasswordForm
            submitLabel={auth("savePassword")}
            onDone={() => {
              setPasswordOpen(false);
              toast.success(auth("passwordChanged"));
            }}
          />
        </DialogContent>
      </Dialog>
    </>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const t = useTranslations("shell");
  const { user } = useSession();
  const [drawerOpen, setDrawerOpen] = useState(false);
  if (!user) return null;

  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[15rem_minmax(0,1fr)]">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:start-4 focus:top-4 focus:z-[60] focus:rounded-md focus:bg-card focus:px-4 focus:py-2 focus:shadow"
      >
        {t("skipToContent")}
      </a>

      <aside className="sticky top-0 hidden h-dvh flex-col border-e bg-card lg:flex">
        <Brand />
        <SidebarNav />
      </aside>

      <Dialog open={drawerOpen} onOpenChange={setDrawerOpen}>
        <SheetContent aria-describedby={undefined}>
          <DialogTitle className="sr-only">{t("menu")}</DialogTitle>
          <Brand />
          <SidebarNav onNavigate={() => setDrawerOpen(false)} />
        </SheetContent>
      </Dialog>

      <div className="flex min-w-0 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b bg-background/95 px-3 backdrop-blur supports-[backdrop-filter]:bg-background/80 sm:px-6">
          <Button
            variant="ghost"
            size="icon"
            className="lg:hidden"
            aria-label={t("openMenu")}
            onClick={() => setDrawerOpen(true)}
          >
            <Menu aria-hidden />
          </Button>
          <div className="flex-1" />
          <LocaleSwitcher />
          <ThemeToggle />
          <NotificationBell />
          <UserMenu user={user} />
        </header>
        <main id="main" tabIndex={-1} className="flex-1 px-4 py-6 outline-none sm:px-6 lg:px-8 lg:py-8">
          <div className="mx-auto max-w-6xl">{children}</div>
        </main>
      </div>
    </div>
  );
}
