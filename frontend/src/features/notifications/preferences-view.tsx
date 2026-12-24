"use client";

import { ArrowLeft, ArrowRight, Bell, Mail, RotateCcw } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { toast } from "sonner";

import { ErrorState, PageHeader } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Link } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { NOTIFICATION_CATEGORIES, type NotificationPreference } from "@/lib/api/types";

import { useNotificationPreferences, useSavePreferences } from "./api";
import { CATEGORY_ICON, useNotificationsBase } from "./ui";

export function NotificationPreferencesView() {
  const t = useTranslations("notifications");
  const locale = useLocale();
  const errorText = useErrorText();
  const base = useNotificationsBase();
  const query = useNotificationPreferences();
  const save = useSavePreferences();
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;

  const set = (items: NotificationPreference[]) =>
    save.mutate(
      items.map(({ kind, in_app, email }) => ({ kind, in_app, email })),
      { onError: (error) => toast.error(errorText(error)) },
    );
  const prefs = query.data ?? [];
  const changed = prefs.filter((p) => !p.in_app || p.email !== p.default_email);

  return (
    <>
      <PageHeader
        title={t("settings.title")}
        description={t("settings.description")}
        actions={
          <>
            <Button
              variant="outline"
              disabled={changed.length === 0 || save.isPending}
              onClick={() => set(changed.map((p) => ({ ...p, in_app: true, email: p.default_email })))}
            >
              <RotateCcw aria-hidden />
              {t("settings.reset")}
            </Button>
            <Button asChild variant="ghost">
              <Link href={base}>
                <Back aria-hidden />
                {t("title")}
              </Link>
            </Button>
          </>
        }
      />
      {query.isError ? (
        <Card>
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        </Card>
      ) : !query.data ? (
        <Card className="space-y-3 p-4">
          {Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-9 w-full" />)}
        </Card>
      ) : (
        <div className="space-y-6">
          {NOTIFICATION_CATEGORIES.map((category) => {
            const rows = prefs.filter((p) => p.category === category);
            if (rows.length === 0) return null;
            const Icon = CATEGORY_ICON[category];
            const headingId = `prefs-${category}`;
            return (
              <Card key={category} className="overflow-hidden">
                <h2 id={headingId} className="flex items-center gap-2 border-b px-4 py-3 text-sm font-semibold">
                  <Icon className="size-4 text-muted-foreground" aria-hidden />
                  {t(`categories.${category}`)}
                </h2>
                <Table aria-labelledby={headingId}>
                  <TableHeader>
                    <TableRow className="hover:bg-transparent">
                      <TableHead>{t("settings.kind")}</TableHead>
                      <TableHead className="w-28 text-center">
                        <span className="inline-flex items-center gap-1.5">
                          <Bell className="size-3.5" aria-hidden />
                          {t("settings.inApp")}
                        </span>
                      </TableHead>
                      <TableHead className="w-28 text-center">
                        <span className="inline-flex items-center gap-1.5">
                          <Mail className="size-3.5" aria-hidden />
                          {t("settings.email")}
                        </span>
                      </TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {rows.map((pref) => (
                      <TableRow key={pref.kind}>
                        <TableCell className="text-sm">{pref.label}</TableCell>
                        <TableCell className="text-center">
                          <Checkbox
                            checked={pref.in_app}
                            onChange={(e) => set([{ ...pref, in_app: e.target.checked }])}
                            aria-label={t("settings.inAppFor", { kind: pref.label })}
                          />
                        </TableCell>
                        <TableCell className="text-center">
                          <Checkbox
                            checked={pref.email}
                            onChange={(e) => set([{ ...pref, email: e.target.checked }])}
                            aria-label={t("settings.emailFor", { kind: pref.label })}
                          />
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </Card>
            );
          })}
          <p className="text-sm text-muted-foreground">{t("settings.emailHint")}</p>
        </div>
      )}
    </>
  );
}
