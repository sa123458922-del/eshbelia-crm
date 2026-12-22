"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronDown, Filter, ScrollText, SearchX, X } from "lucide-react";
import { useLocale, useMessages, useTranslations } from "next-intl";
import { Fragment, useState } from "react";

import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { Badge, type BadgeProps } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field } from "@/components/ui/field";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { Locale } from "@/i18n/routing";
import { apiFetch } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import type { AuditLogOut, Page } from "@/lib/api/types";
import { cairoDayBoundary, formatDateTime } from "@/lib/format";
import { useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 25;
const FILTERS = ["entity_type", "entity_id", "action", "from", "to"] as const;
const ENTITY_TYPES = ["users", "teams", "system_settings"] as const;
const ACTIONS = [
  "create",
  "update",
  "soft_delete",
  "restore",
  "delete",
  "state_change",
  "login",
  "login_failed",
  "logout",
  "export",
] as const;
type Action = (typeof ACTIONS)[number];

const ACTION_VARIANT: Record<Action, BadgeProps["variant"]> = {
  create: "success",
  update: "secondary",
  soft_delete: "destructive",
  restore: "success",
  delete: "destructive",
  state_change: "default",
  login: "outline",
  login_failed: "warning",
  logout: "outline",
  export: "outline",
};

const MASKED = "***";

function useValueFormatter() {
  const t = useTranslations("audit");
  const roles = useTranslations("roles");
  const messages = useMessages() as unknown as IntlMessages;
  return function formatValue(field: string, value: unknown) {
    if (value === null || value === undefined || value === "") return <span className="text-muted-foreground">—</span>;
    if (value === MASKED) return <span className="text-muted-foreground">{t("masked")}</span>;
    if (typeof value === "boolean") return value ? t("yes") : t("no");
    if (field === "role" && typeof value === "string" && value in messages.roles) {
      return roles(value as keyof IntlMessages["roles"]);
    }
    if (typeof value === "object") {
      return (
        <code dir="ltr" className="block whitespace-pre-wrap break-all text-start text-xs">
          {JSON.stringify(value, null, 1)}
        </code>
      );
    }
    const text = String(value);
    const ltr = /^[\x20-\x7E]*$/.test(text);
    return (
      <span dir={ltr ? "ltr" : undefined} className={cn(ltr && "break-all text-start")}>
        {text}
      </span>
    );
  };
}

function ChangeTable({ entry }: { entry: AuditLogOut }) {
  const t = useTranslations("audit");
  const messages = useMessages() as unknown as IntlMessages;
  const fieldLabels = messages.audit.fields as Record<string, string>;
  const format = useValueFormatter();
  const before = entry.before ?? {};
  const after = entry.after ?? {};
  const keys = entry.changed_fields?.length
    ? entry.changed_fields
    : Array.from(new Set([...Object.keys(before), ...Object.keys(after)]));
  const showBefore = Object.keys(before).length > 0;

  return (
    <div className="space-y-3">
      {keys.length > 0 ? (
        <div className="overflow-x-auto rounded-md border bg-card">
          <table className="w-full text-sm">
            <thead className="bg-muted/50 text-xs text-muted-foreground">
              <tr>
                <th className="px-3 py-2 text-start font-medium">{t("field")}</th>
                {showBefore ? <th className="px-3 py-2 text-start font-medium">{t("before")}</th> : null}
                <th className="px-3 py-2 text-start font-medium">{showBefore ? t("after") : t("value")}</th>
              </tr>
            </thead>
            <tbody>
              {keys.map((key) => (
                <tr key={key} className="border-t align-top">
                  <td className="whitespace-nowrap px-3 py-2 font-medium">
                    {fieldLabels[key] ?? <code dir="ltr">{key}</code>}
                  </td>
                  {showBefore ? <td className="px-3 py-2 text-muted-foreground">{format(key, before[key])}</td> : null}
                  <td className="px-3 py-2">{format(key, after[key])}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      <dl className="flex flex-wrap gap-x-6 gap-y-1 text-xs text-muted-foreground">
        {entry.reason ? (
          <div className="flex gap-1.5">
            <dt>{t("reason")}:</dt>
            <dd className="text-foreground">{entry.reason}</dd>
          </div>
        ) : null}
        {entry.entity_id ? (
          <div className="flex gap-1.5">
            <dt>{t("entityId")}:</dt>
            <dd dir="ltr" className="font-mono">{entry.entity_id}</dd>
          </div>
        ) : null}
        {entry.request_id ? (
          <div className="flex gap-1.5">
            <dt>{t("requestId")}:</dt>
            <dd dir="ltr" className="font-mono">{entry.request_id}</dd>
          </div>
        ) : null}
        {entry.ip ? (
          <div className="flex gap-1.5">
            <dt>{t("ip")}:</dt>
            <dd dir="ltr" className="font-mono">{entry.ip}</dd>
          </div>
        ) : null}
      </dl>
    </div>
  );
}

export function AuditView() {
  const t = useTranslations("audit");
  const common = useTranslations("common");
  const roles = useTranslations("roles");
  const messages = useMessages() as unknown as IntlMessages;
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const { values, page, update, clear, active } = useListParams(FILTERS);
  const [expanded, setExpanded] = useState<number | null>(null);

  const query = useQuery({
    queryKey: ["audit", values, page],
    queryFn: ({ signal }) =>
      apiFetch<Page<AuditLogOut>>("/v1/audit-logs", {
        signal,
        query: {
          entity_type: values.entity_type,
          entity_id: values.entity_id,
          action: values.action,
          occurred_from: values.from ? cairoDayBoundary(values.from, "start") : undefined,
          occurred_to: values.to ? cairoDayBoundary(values.to, "end") : undefined,
          page,
          size: PAGE_SIZE,
        },
      }),
    placeholderData: keepPreviousData,
  });
  const data = query.data;

  const actorLabel = (entry: AuditLogOut) => {
    if (entry.actor_user_id) {
      const name = (locale === "en" && entry.actor_name_en) || entry.actor_name_ar;
      return name ?? t("deletedUser");
    }
    return entry.actor_role ? t("system", { name: entry.actor_role }) : t("anonymous");
  };
  const actorRole = (entry: AuditLogOut) =>
    entry.actor_user_id && entry.actor_role && entry.actor_role in messages.roles
      ? roles(entry.actor_role as keyof IntlMessages["roles"])
      : null;
  const entityLabel = (type: string) =>
    type in messages.audit.entities ? t(`entities.${type as (typeof ENTITY_TYPES)[number]}`) : type;
  const actionLabel = (action: string) =>
    (ACTIONS as readonly string[]).includes(action) ? t(`actions.${action as Action}`) : action;

  return (
    <>
      <PageHeader title={t("title")} description={t("description")} />

      <Card className="overflow-hidden">
        <div className="grid gap-3 border-b p-4 sm:grid-cols-2 lg:grid-cols-4">
          <Field label={t("entityType")}>
            {(c) => (
              <Select {...c} value={values.entity_type} onChange={(e) => update({ entity_type: e.target.value, entity_id: null })}>
                <option value="">{t("allEntities")}</option>
                {ENTITY_TYPES.map((type) => (
                  <option key={type} value={type}>
                    {t(`entities.${type}`)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label={t("action")}>
            {(c) => (
              <Select {...c} value={values.action} onChange={(e) => update({ action: e.target.value })}>
                <option value="">{t("allActions")}</option>
                {ACTIONS.map((action) => (
                  <option key={action} value={action}>
                    {t(`actions.${action}`)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label={t("from")}>
            {(c) => (
              <Input {...c} type="date" value={values.from} max={values.to || undefined} onChange={(e) => update({ from: e.target.value })} />
            )}
          </Field>
          <Field label={t("to")}>
            {(c) => (
              <Input {...c} type="date" value={values.to} min={values.from || undefined} onChange={(e) => update({ to: e.target.value })} />
            )}
          </Field>
        </div>

        {values.entity_id || active ? (
          <div className="flex flex-wrap items-center gap-2 border-b bg-muted/30 px-4 py-2 text-sm">
            {values.entity_id ? (
              <span className="inline-flex items-center gap-1.5 rounded-full border bg-card py-0.5 pe-1 ps-3">
                <Filter className="size-3.5 text-muted-foreground" aria-hidden />
                {t("oneEntity")}
                <button
                  type="button"
                  className="grid size-6 place-items-center rounded-full hover:bg-muted"
                  aria-label={t("removeEntityFilter")}
                  onClick={() => update({ entity_id: null })}
                >
                  <X className="size-3.5" aria-hidden />
                </button>
              </span>
            ) : null}
            <Button variant="ghost" size="sm" className="ms-auto" onClick={clear}>
              {common("clearFilters")}
            </Button>
          </div>
        ) : null}

        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState icon={SearchX} title={t("noMatches")} action={<Button variant="outline" size="sm" onClick={clear}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={ScrollText} title={t("empty")} />
          )
        ) : (
          <div className={query.isPlaceholderData ? "opacity-60 transition-opacity" : undefined}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>{t("when")}</TableHead>
                  <TableHead>{t("who")}</TableHead>
                  <TableHead>{t("action")}</TableHead>
                  <TableHead>{t("what")}</TableHead>
                  <TableHead>{t("changes")}</TableHead>
                  <TableHead className="w-12">
                    <span className="sr-only">{t("details")}</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 8 }, (_, i) => (
                      <TableRow key={i}>
                        <TableCell colSpan={6}>
                          <Skeleton className="h-8 w-full" />
                        </TableCell>
                      </TableRow>
                    ))
                  : data.items.map((entry) => {
                      const open = expanded === entry.id;
                      const detailId = `audit-${entry.id}`;
                      const fields = entry.changed_fields ?? [];
                      const fieldLabels = messages.audit.fields as Record<string, string>;
                      return (
                        <Fragment key={entry.id}>
                          <TableRow data-state={open ? "open" : undefined}>
                            <TableCell className="whitespace-nowrap text-muted-foreground">
                              {formatDateTime(entry.occurred_at, locale)}
                            </TableCell>
                            <TableCell>
                              <p className="font-medium">{actorLabel(entry)}</p>
                              {actorRole(entry) ? <p className="text-xs text-muted-foreground">{actorRole(entry)}</p> : null}
                            </TableCell>
                            <TableCell>
                              <Badge variant={ACTION_VARIANT[entry.action as Action] ?? "outline"}>{actionLabel(entry.action)}</Badge>
                            </TableCell>
                            <TableCell className="whitespace-nowrap">{entityLabel(entry.entity_type)}</TableCell>
                            <TableCell className="max-w-xs">
                              {fields.length > 0 ? (
                                <p className="truncate text-muted-foreground">
                                  {fields.map((f) => fieldLabels[f] ?? f).join("، ")}
                                </p>
                              ) : entry.reason ? (
                                <p className="truncate text-muted-foreground">{entry.reason}</p>
                              ) : null}
                            </TableCell>
                            <TableCell>
                              <Button
                                variant="ghost"
                                size="icon"
                                aria-expanded={open}
                                aria-controls={detailId}
                                aria-label={open ? t("hideDetails") : t("showDetails")}
                                onClick={() => setExpanded(open ? null : entry.id)}
                              >
                                <ChevronDown className={cn("transition-transform motion-reduce:transition-none", open && "rotate-180")} aria-hidden />
                              </Button>
                            </TableCell>
                          </TableRow>
                          {open ? (
                            <TableRow id={detailId} className="bg-muted/30 hover:bg-muted/30">
                              <TableCell colSpan={6}>
                                <ChangeTable entry={entry} />
                              </TableCell>
                            </TableRow>
                          ) : null}
                        </Fragment>
                      );
                    })}
              </TableBody>
            </Table>
            {data ? (
              <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} />
            ) : null}
          </div>
        )}
      </Card>
    </>
  );
}
