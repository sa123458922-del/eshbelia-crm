"use client";

import { BellOff, CheckCheck, Mail, MailOpen, SearchX, Settings2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Link } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { NOTIFICATION_CATEGORIES, type NotificationOut } from "@/lib/api/types";
import { useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

import { useMarkNotification, useNotifications, useNotificationSummary, useReadAll } from "./api";
import { NotificationText, useNotificationsBase } from "./ui";

const PAGE_SIZE = 20;
const KEYS = ["show", "category"] as const;

function Row({ item }: { item: NotificationOut }) {
  const t = useTranslations("notifications");
  const errorText = useErrorText();
  const mark = useMarkNotification();
  const unread = item.read_at === null;
  const toggle = () =>
    mark.mutate({ id: item.id, read: unread }, { onError: (error) => toast.error(errorText(error)) });
  return (
    <li className={cn("flex items-start gap-2 px-4 py-3", unread && "bg-primary/[0.03]")}>
      <Link
        href={item.link}
        onClick={() => {
          if (unread) mark.mutate({ id: item.id, read: true });
        }}
        className="-m-1 flex min-w-0 flex-1 rounded-md p-1 hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        <NotificationText item={item} />
      </Link>
      <Button
        variant="ghost"
        size="icon"
        className="shrink-0"
        disabled={mark.isPending}
        onClick={toggle}
        aria-label={unread ? t("markRead") : t("markUnread")}
        title={unread ? t("markRead") : t("markUnread")}
      >
        {unread ? <MailOpen aria-hidden /> : <Mail aria-hidden />}
      </Button>
    </li>
  );
}

export function NotificationsView() {
  const t = useTranslations("notifications");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const base = useNotificationsBase();
  const { values, page, update, clear, active } = useListParams(KEYS);
  const unreadOnly = values.show === "unread";
  const query = useNotifications(
    { unread_only: unreadOnly, category: values.category || undefined, page, size: PAGE_SIZE },
    { poll: true },
  );
  const readAll = useReadAll();
  const summary = useNotificationSummary();
  const data = query.data;
  const broker = base.startsWith("/portal");

  return (
    <>
      <PageHeader
        title={t("title")}
        description={broker ? t("descriptionBroker") : t("description")}
        actions={
          <>
            <Button
              variant="outline"
              disabled={readAll.isPending || summary.data?.unread === 0}
              onClick={() =>
                readAll.mutate(values.category || undefined, {
                  onSuccess: (out) => toast.success(t("markedRead", { count: out.marked })),
                  onError: (error) => toast.error(errorText(error)),
                })
              }
            >
              <CheckCheck aria-hidden />
              {values.category ? t("readAllCategory") : t("readAll")}
            </Button>
            <Button asChild variant="ghost">
              <Link href={`${base}/settings`}>
                <Settings2 aria-hidden />
                {t("settings.title")}
              </Link>
            </Button>
          </>
        }
      />
      <Card className="overflow-hidden">
        <div className="flex flex-wrap items-center gap-3 border-b p-4">
          <div role="group" aria-label={t("show")} className="inline-flex rounded-md border p-0.5">
            {(["all", "unread"] as const).map((key) => {
              const on = key === "unread" ? unreadOnly : !unreadOnly;
              return (
                <Button
                  key={key}
                  size="sm"
                  variant={on ? "secondary" : "ghost"}
                  aria-pressed={on}
                  className="h-7"
                  onClick={() => update({ show: key === "unread" ? "unread" : null })}
                >
                  {t(`filter.${key}`)}
                </Button>
              );
            })}
          </div>
          {/* Brokers only ever hear about their commissions: nothing to filter by. */}
          {broker ? null : <Select
            value={values.category}
            onChange={(e) => update({ category: e.target.value })}
            aria-label={t("category")}
            className="w-auto min-w-44"
          >
            <option value="">{t("allCategories")}</option>
            {NOTIFICATION_CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {t(`categories.${c}`)}
              </option>
            ))}
          </Select>}
        </div>
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState
              icon={SearchX}
              title={unreadOnly && !values.category ? t("allCaughtUp") : t("noMatches")}
              action={<Button variant="outline" size="sm" onClick={clear}>{common("clearFilters")}</Button>}
            />
          ) : (
            <EmptyState icon={BellOff} title={t("empty")} description={broker ? t("emptyHintBroker") : t("emptyHint")} />
          )
        ) : (
          <div className={cn(query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <ul className="divide-y">
              {!data
                ? Array.from({ length: 5 }, (_, i) => (
                    <li key={i} className="px-4 py-3">
                      <Skeleton className="h-14 w-full" />
                    </li>
                  ))
                : data.items.map((item) => <Row key={item.id} item={item} />)}
            </ul>
            {data ? (
              <div className="border-t p-4">
                <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} />
              </div>
            ) : null}
          </div>
        )}
      </Card>
    </>
  );
}
