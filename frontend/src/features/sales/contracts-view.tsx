"use client";

import { FileSignature, Search, SearchX } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { SortHeader } from "@/components/sort-header";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useProjects } from "@/features/inventory/api";
import { Phone, contactName } from "@/features/leads/ui";
import { useContracts } from "@/features/sales/api";
import { ContractBadge, formatPct } from "@/features/sales/ui";
import { localName } from "@/features/shell/app-shell";
import { Link, useRouter, type Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { CONTRACT_STATUSES } from "@/lib/api/types";
import { formatDate, formatEGP } from "@/lib/format";
import { useDebouncedValue, useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 25;
const KEYS = ["q", "status", "project_id", "sort"] as const;

export function ContractsView() {
  const t = useTranslations("sales");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const router = useRouter();
  const { values, page, update, clear, active } = useListParams(KEYS);
  const [search, setSearch] = useState(values.q);
  const debounced = useDebouncedValue(search);
  useEffect(() => {
    if (debounced !== values.q) update({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [debounced]);
  const projects = useProjects({ size: 100, sort: "name_ar" });

  const query = useContracts({
    q: values.q,
    status: values.status ? [values.status] : undefined,
    project_id: values.project_id,
    sort: values.sort || undefined,
    page,
    size: PAGE_SIZE,
  });
  const data = query.data;
  const sort = values.sort || "-created_at";

  return (
    <>
      <PageHeader title={t("contracts.title")} description={t("contracts.description")} />
      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b p-4 lg:flex-row lg:flex-wrap lg:items-center">
          <div className="relative lg:w-72">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("contracts.search")} aria-label={t("contracts.search")} className="ps-9" />
          </div>
          <div className="grid grid-cols-2 gap-3 lg:flex lg:flex-1">
            <Select value={values.status} onChange={(e) => update({ status: e.target.value })} aria-label={t("fields.status")} className="lg:w-44">
              <option value="">{t("list.allStatuses")}</option>
              {CONTRACT_STATUSES.map((s) => <option key={s} value={s}>{t(`contractStatus.${s}`)}</option>)}
            </Select>
            <Select value={values.project_id} onChange={(e) => update({ project_id: e.target.value })} aria-label={t("fields.project")} className="lg:w-44">
              <option value="">{t("list.anyProject")}</option>
              {projects.data?.items.map((p) => <option key={p.id} value={p.id}>{localName(p, locale)}</option>)}
            </Select>
          </div>
        </div>
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState icon={SearchX} title={t("list.noMatches")} action={<Button variant="outline" size="sm" onClick={() => { setSearch(""); clear(); }}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={FileSignature} title={t("contracts.empty")} description={t("contracts.emptyHint")} />
          )
        ) : (
          <div className={cn("overflow-x-auto", query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <SortHeader field="contract_number" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.number")}</SortHeader>
                  <TableHead>{t("fields.client")}</TableHead>
                  <TableHead>{t("fields.unit")}</TableHead>
                  <SortHeader field="net_price" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.netPrice")}</SortHeader>
                  <SortHeader field="contract_date" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.contractDate")}</SortHeader>
                  <TableHead>{t("fields.status")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 5 }, (_, i) => <TableRow key={i}><TableCell colSpan={6}><Skeleton className="h-9 w-full" /></TableCell></TableRow>)
                  : data.items.map((c) => (
                      <TableRow key={c.id} className="cursor-pointer" onClick={() => router.push(`/contracts/${c.id}`)}>
                        <TableCell className="whitespace-nowrap">
                          <Link href={`/contracts/${c.id}`} onClick={(e) => e.stopPropagation()} dir="ltr" className="font-medium text-primary underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                            {c.contract_number}
                          </Link>
                        </TableCell>
                        <TableCell>
                          <span className="font-medium">{contactName({ full_name_ar: c.contact_name_ar, full_name_en: c.contact_name_en }, locale)}</span>
                          <p className="text-xs text-muted-foreground"><Phone value={c.contact_phone} />{c.agent_name ? ` · ${c.agent_name}` : ""}</p>
                        </TableCell>
                        <TableCell className="text-sm">
                          <span dir="ltr" className="font-medium">{c.unit_code}</span>
                          <p className="text-xs text-muted-foreground">{c.project_name_ar ? localName({ name_ar: c.project_name_ar, name_en: c.project_name_en }, locale) : ""}</p>
                        </TableCell>
                        <TableCell className="whitespace-nowrap text-sm tabular-nums">
                          {formatEGP(c.net_price, locale)}
                          {Number(c.discount_amount) > 0 ? <p className="text-xs text-muted-foreground">{t("contracts.discountOff", { pct: formatPct(c.discount_pct, locale) })}</p> : null}
                        </TableCell>
                        <TableCell className="whitespace-nowrap text-sm text-muted-foreground">{formatDate(`${c.contract_date}T12:00:00Z`, locale)}</TableCell>
                        <TableCell><ContractBadge status={c.status} /></TableCell>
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
