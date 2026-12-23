"use client";

import { Search, SearchX, Wallet } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { SortHeader } from "@/components/sort-header";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePayments } from "@/features/finance/api";
import { PaymentActions } from "@/features/finance/dialogs";
import { ChequeBadge, PaymentKindBadge, day } from "@/features/finance/ui";
import { useProjects } from "@/features/inventory/api";
import { contactName } from "@/features/leads/ui";
import { localName } from "@/features/shell/app-shell";
import { Link, type Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { CHEQUE_STATUSES, PAYMENT_KINDS, PAYMENT_CHANNELS } from "@/lib/api/types";
import { formatDate, formatEGP } from "@/lib/format";
import { useDebouncedValue, useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 25;
const KEYS = ["q", "kind", "method", "cheque_status", "project_id", "date_from", "date_to", "sort"] as const;

export function PaymentsView() {
  const t = useTranslations("finance");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const { values, page, update, clear, active } = useListParams(KEYS);
  const [search, setSearch] = useState(values.q);
  const debounced = useDebouncedValue(search);
  useEffect(() => {
    if (debounced !== values.q) update({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [debounced]);
  const projects = useProjects({ size: 100, sort: "name_ar" });

  const query = usePayments({
    q: values.q || undefined,
    kind: values.kind ? [values.kind] : undefined,
    method: values.method ? [values.method] : undefined,
    cheque_status: values.cheque_status ? [values.cheque_status] : undefined,
    project_id: values.project_id || undefined,
    date_from: values.date_from || undefined,
    date_to: values.date_to || undefined,
    sort: values.sort || undefined,
    page,
    size: PAGE_SIZE,
  });
  const data = query.data;
  const sort = values.sort || "-paid_on";

  return (
    <>
      <PageHeader title={t("payments.pageTitle")} description={t("payments.description")} />
      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b p-4 lg:flex-row lg:flex-wrap lg:items-center">
          <div className="relative lg:w-72">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("payments.search")} aria-label={t("payments.search")} className="ps-9" />
          </div>
          <div className="grid grid-cols-2 gap-3 lg:flex lg:flex-1 lg:flex-wrap">
            <Select value={values.kind} onChange={(e) => update({ kind: e.target.value })} aria-label={t("fields.kind")} className="lg:w-36">
              <option value="">{t("payments.anyKind")}</option>
              {PAYMENT_KINDS.map((k) => <option key={k} value={k}>{t(`paymentKind.${k}`)}</option>)}
            </Select>
            <Select value={values.method} onChange={(e) => update({ method: e.target.value })} aria-label={t("fields.method")} className="lg:w-40">
              <option value="">{t("payments.anyMethod")}</option>
              {PAYMENT_CHANNELS.map((m) => <option key={m} value={m}>{t(`method.${m}`)}</option>)}
            </Select>
            <Select value={values.cheque_status} onChange={(e) => update({ cheque_status: e.target.value })} aria-label={t("fields.chequeStatus")} className="lg:w-40">
              <option value="">{t("payments.anyCheque")}</option>
              {CHEQUE_STATUSES.map((s) => <option key={s} value={s}>{t(`chequeStatus.${s}`)}</option>)}
            </Select>
            <Select value={values.project_id} onChange={(e) => update({ project_id: e.target.value })} aria-label={t("fields.project")} className="lg:w-44">
              <option value="">{t("anyProject")}</option>
              {projects.data?.items.map((p) => <option key={p.id} value={p.id}>{localName(p, locale)}</option>)}
            </Select>
            <Input type="date" value={values.date_from} onChange={(e) => update({ date_from: e.target.value })} aria-label={t("fields.from")} title={t("fields.from")} dir="ltr" className="text-start lg:w-40" />
            <Input type="date" value={values.date_to} onChange={(e) => update({ date_to: e.target.value })} aria-label={t("fields.to")} title={t("fields.to")} dir="ltr" className="text-start lg:w-40" />
          </div>
        </div>
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState icon={SearchX} title={t("noMatches")} action={<Button variant="outline" size="sm" onClick={() => { setSearch(""); clear(); }}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={Wallet} title={t("payments.empty")} description={t("payments.emptyHint")} />
          )
        ) : (
          <div className={cn("overflow-x-auto", query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <SortHeader field="receipt_number" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.receipt")}</SortHeader>
                  <TableHead>{t("fields.client")}</TableHead>
                  <TableHead>{t("fields.contract")}</TableHead>
                  <SortHeader field="paid_on" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.paidOn")}</SortHeader>
                  <TableHead>{t("fields.method")}</TableHead>
                  <SortHeader field="amount" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.amount")}</SortHeader>
                  <TableHead>{t("fields.status")}</TableHead>
                  <TableHead><span className="sr-only">{t("payments.actions")}</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 5 }, (_, i) => <TableRow key={i}><TableCell colSpan={8}><Skeleton className="h-9 w-full" /></TableCell></TableRow>)
                  : data.items.map((p) => (
                      <TableRow key={p.id} className={cn(p.reversed_by_id && "text-muted-foreground")}>
                        <TableCell className="whitespace-nowrap">
                          <span dir="ltr" className={cn("font-medium", p.reversed_by_id && "line-through")}>{p.receipt_number}</span>
                          {p.recorded_by_name ? <p className="text-xs text-muted-foreground">{p.recorded_by_name}</p> : null}
                        </TableCell>
                        <TableCell className="min-w-44">
                          <span className="font-medium">{contactName({ full_name_ar: p.contact_name_ar, full_name_en: p.contact_name_en }, locale)}</span>
                          <p className="text-xs text-muted-foreground"><bdi dir="ltr">{p.unit_code}</bdi>{p.project_name_ar ? ` · ${localName({ name_ar: p.project_name_ar, name_en: p.project_name_en }, locale)}` : ""}</p>
                        </TableCell>
                        <TableCell className="whitespace-nowrap text-sm">
                          {p.contract_id ? (
                            <Link href={`/contracts/${p.contract_id}`} dir="ltr" className="text-primary hover:underline">{p.contract_number}</Link>
                          ) : p.reservation_number ? (
                            <span className="text-muted-foreground"><bdi dir="ltr">{p.reservation_number}</bdi></span>
                          ) : "—"}
                        </TableCell>
                        <TableCell className="whitespace-nowrap text-sm">{formatDate(day(p.paid_on), locale)}</TableCell>
                        <TableCell className="text-sm">
                          {t(`method.${p.method}`)}
                          {p.cheque_number ? <p className="text-xs text-muted-foreground"><bdi dir="ltr">#{p.cheque_number}</bdi>{p.cheque_due_date ? ` · ${formatDate(day(p.cheque_due_date), locale)}` : ""}</p> : null}
                        </TableCell>
                        <TableCell className={cn("whitespace-nowrap text-sm tabular-nums", Number(p.amount) < 0 && "text-destructive")}>{formatEGP(p.amount, locale)}</TableCell>
                        <TableCell>
                          <div className="flex flex-wrap gap-1">
                            <PaymentKindBadge kind={p.kind} />
                            {p.cheque_status ? <ChequeBadge status={p.cheque_status} /> : null}
                            {p.reversed_by_id ? <span className="text-xs">{t("payments.reversedTag")}</span> : null}
                          </div>
                        </TableCell>
                        <TableCell className="text-end"><PaymentActions payment={p} /></TableCell>
                      </TableRow>
                    ))}
              </TableBody>
            </Table>
            {data ? <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} /> : null}
          </div>
        )}
      </Card>
    </>
  );
}
