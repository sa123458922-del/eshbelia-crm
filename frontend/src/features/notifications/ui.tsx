"use client";

import {
  ArrowLeftRight,
  CalendarClock,
  FileSignature,
  Handshake,
  Users,
  Wallet,
  type LucideIcon,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { useSession } from "@/features/auth/use-session";
import type { NotificationCategory, NotificationOut } from "@/lib/api/types";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

export const CATEGORY_ICON: Record<NotificationCategory, LucideIcon> = {
  leads: Users,
  pipeline: CalendarClock,
  sales: FileSignature,
  finance: Wallet,
  brokers: Handshake,
  lifecycle: ArrowLeftRight,
};

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 365 * 24 * 3600],
  ["month", 30 * 24 * 3600],
  ["week", 7 * 24 * 3600],
  ["day", 24 * 3600],
  ["hour", 3600],
  ["minute", 60],
];

/** "5 minutes ago" / "منذ 5 دقائق"; under a minute is "now". */
export function timeAgo(iso: string, locale: string, now = Date.now()): string {
  const seconds = Math.round((new Date(iso).getTime() - now) / 1000);
  const format = new Intl.RelativeTimeFormat(locale === "ar" ? "ar-EG" : "en", {
    numeric: "auto",
    // Western digits in Arabic too (agreed default).
    ...(locale === "ar" ? { numberingSystem: "latn" } : {}),
  } as Intl.RelativeTimeFormatOptions);
  for (const [unit, size] of UNITS) {
    if (Math.abs(seconds) >= size) return format.format(Math.round(seconds / size), unit);
  }
  return format.format(0, "second");
}

/** Where "see all" and "settings" live: brokers have their own portal pages. */
export function useNotificationsBase(): string {
  const { user } = useSession();
  return user?.role === "broker" ? "/portal/notifications" : "/notifications";
}

export function NotificationText({ item, compact = false }: { item: NotificationOut; compact?: boolean }) {
  const locale = useLocale();
  const t = useTranslations("notifications");
  const Icon = CATEGORY_ICON[item.category];
  const unread = item.read_at === null;
  return (
    <div className="flex min-w-0 flex-1 items-start gap-3">
      <span
        className={cn(
          "mt-0.5 grid size-8 shrink-0 place-items-center rounded-full",
          unread ? "bg-primary/10 text-primary" : "bg-muted text-muted-foreground",
        )}
        aria-hidden
      >
        <Icon className="size-4" />
      </span>
      <span className="min-w-0 flex-1 space-y-0.5">
        <span className={cn("block text-sm", unread ? "font-semibold" : "font-medium")}>
          {unread ? <span className="sr-only">{t("unread")}: </span> : null}
          {item.title}
        </span>
        <span className={cn("block text-sm text-muted-foreground", compact && "line-clamp-2")}>{item.body}</span>
        <time dateTime={item.created_at} title={formatDateTime(item.created_at, locale as "ar" | "en")} className="block text-xs text-muted-foreground">
          {timeAgo(item.created_at, locale)}
        </time>
      </span>
      {unread ? <span className="mt-2 size-2 shrink-0 rounded-full bg-primary" aria-hidden /> : null}
    </div>
  );
}
