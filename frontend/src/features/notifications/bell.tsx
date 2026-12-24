"use client";

import { Bell, CheckCheck, Settings2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { Link, useRouter } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";

import { useMarkNotification, useNotifications, useNotificationSummary, useReadAll } from "./api";
import { NotificationText, useNotificationsBase } from "./ui";

const LATEST = 6;

/** The bell in the top bar: unread count (polled), the latest few, and the way to the rest. */
export function NotificationBell() {
  const t = useTranslations("notifications");
  const errorText = useErrorText();
  const router = useRouter();
  const base = useNotificationsBase();
  const [open, setOpen] = useState(false);
  const summary = useNotificationSummary();
  const latest = useNotifications({ size: LATEST }, { enabled: open });
  const mark = useMarkNotification();
  const readAll = useReadAll();
  const unread = summary.data?.unread ?? 0;
  const label = unread ? t("bellUnread", { count: unread }) : t("bell");

  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" className="relative" aria-label={label} title={label}>
          <Bell aria-hidden />
          {unread ? (
            <span
              className="absolute -top-0.5 end-0 grid h-4 min-w-4 place-items-center rounded-full bg-destructive px-1 text-[10px] font-semibold leading-none text-destructive-foreground tabular-nums"
              aria-hidden
            >
              {unread > 99 ? "99+" : unread}
            </span>
          ) : null}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-[min(24rem,calc(100vw-1.5rem))] p-0">
        <div className="flex items-center justify-between gap-2 border-b px-3 py-2">
          <p className="text-sm font-semibold">{t("title")}</p>
          <Button
            variant="ghost"
            size="sm"
            disabled={!unread || readAll.isPending}
            onClick={() =>
              readAll.mutate(undefined, { onError: (error) => toast.error(errorText(error)) })
            }
          >
            <CheckCheck aria-hidden />
            {t("readAll")}
          </Button>
        </div>
        <div className="max-h-[min(28rem,70vh)] overflow-y-auto py-1">
          {latest.isError ? (
            <p className="px-3 py-6 text-center text-sm text-destructive">{errorText(latest.error)}</p>
          ) : !latest.data ? (
            Array.from({ length: 3 }, (_, i) => <Skeleton key={i} className="mx-3 my-2 h-14" />)
          ) : latest.data.items.length === 0 ? (
            <p className="px-3 py-8 text-center text-sm text-muted-foreground">{t("emptyBell")}</p>
          ) : (
            latest.data.items.map((item) => (
              <DropdownMenuItem
                key={item.id}
                className="items-start gap-0 px-3 py-2.5"
                onSelect={() => {
                  if (!item.read_at) mark.mutate({ id: item.id, read: true });
                  router.push(item.link);
                }}
              >
                <NotificationText item={item} compact />
              </DropdownMenuItem>
            ))
          )}
        </div>
        <DropdownMenuSeparator className="m-0" />
        <div className="flex items-center justify-between gap-2 p-1">
          <DropdownMenuItem asChild className="flex-1 justify-center">
            <Link href={base}>{t("seeAll")}</Link>
          </DropdownMenuItem>
          <DropdownMenuItem asChild>
            <Link href={`${base}/settings`} aria-label={t("settings.title")} title={t("settings.title")}>
              <Settings2 aria-hidden />
            </Link>
          </DropdownMenuItem>
        </div>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
