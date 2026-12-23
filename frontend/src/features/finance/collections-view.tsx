"use client";

import { CalendarCheck2, Play, Search, SearchX } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { SortHeader } from "@/components/sort-header";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useCan } from "@/features/auth/use-session";
import { useCollections, useCollectionsSummary, useRunOverdue } from "@/features/finance/api";
import { InstallmentBadge, Stat, day } from "@/features/finance/ui";
import { useProjects } from "@/features/inventory/api";
import { Phone, contactName } from "@/features/leads/ui";
import { localName } from "@/features/shell/app-shell";
import { Link, useRouter, type Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { formatDate, formatEGP, formatNumber } from "@/lib/format";
import { useDebouncedValue, useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 25;
const KEYS = ["q", "status", "project_id", "due_from", "due_to", "sort"] as const;
/** What still needs collecting; "all open" is the default view. */
const OPEN = ["pending", "partially_paid", "overdue"];
const VIEWS = ["overdue", "partially_paid", "pending", "paid"] as const;

export function CollectionsView() {
  const t = useTranslations("finance");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const router = useRouter();
  const can = useCan();
  const { values, page, update, clear, active } = useListParams(KEYS);
  const [search, setSearch] = useState(values.q);
  const debounced = useDebouncedValue(search);
  useEffect(() => {
    if (debounced !== values.q) update({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [debounced]);
  const projects = useProjects({ size: 100, sort: "name_ar" });
  const summary = useCollectionsSummary(values.project_id || undefined);
  const run = useRunOverdue();

  const query = useCollections({
    q: values.q || undefined,
    status: values.status ? [values.status] : OPEN,
    project_id: values.project_id || undefined,
    due_from: values.due_from || undefined,
    due_to: values.due_to || undefined,
    sort: values.sort || undefined,
    page,
    size: PAGE_SIZE,
  });
  const data = query.data;
  const sort = values.sort || "due_date";
  const s = summary.data;

  const runNow = async () => {
    try {
      const out = await run.mutateAsync();
      toast.success(t("collections.ran", { contracts: out.contracts, overdue: out.installments_overdue, penalties: out.penalties_changed }));
    } catch (error) {
      toast.error(errorText(error));
    }
  };

  return (
    <>
      <PageHeader
        title={t("collections.title")}
        description={t("collections.description")}
        actions={can("payments:record") ? (
          <Button variant="outline" onClick={() => void runNow()} disabled={run.isPending} title={t("collections.runHint")}>
            <Play aria-hidden />{t("collections.run")}
          </Button>
        ) : null}
      />

      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {s ? (
          <>
            <Stat label={t("collections.overdue")} value={formatEGP(s.overdue_amount, locale)} tone={s.overdue_count ? "bad" : undefined} hint={t("collections.installments", { count: s.overdue_count })} />
            <Stat label={t("collections.penalties")} value={formatEGP(s.penalties_outstanding, locale)} tone={Number(s.penalties_outstanding) > 0 ? "warn" : undefined} />
            <Stat label={t("collections.pendingCheques")} value={formatEGP(s.pending_cheques_amount, locale)} hint={t("collections.cheques", { count: s.pending_cheques_count })} />
            <Stat label={t("collections.thisMonth")} value={formatEGP(s.collected_this_month, locale)} tone="good" />
          </>
        ) : summary.isError ? null : Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-[88px]" />)}
      </div>

      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b p-4 lg:flex-row lg:flex-wrap lg:items-center">
          <div className="relative lg:w-72">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("collections.search")} aria-label={t("collections.search")} className="ps-9" />
          </div>
          <div className="grid grid-cols-2 gap-3 lg:flex lg:flex-1 lg:flex-wrap">
            <Select value={values.status} onChange={(e) => update({ status: e.target.value })} aria-label={t("fields.status")} className="lg:w-44">
              <option value="">{t("collections.allOpen")}</option>
              {VIEWS.map((v) => <option key={v} value={v}>{t(`installmentStatus.${v}`)}</option>)}
            </Select>
            <Select value={values.project_id} onChange={(e) => update({ project_id: e.target.value })} aria-label={t("fields.project")} className="lg:w-44">
              <option value="">{t("anyProject")}</option>
              {projects.data?.items.map((p) => <option key={p.id} value={p.id}>{localName(p, locale)}</option>)}
            </Select>
            <Input type="date" value={values.due_from} onChange={(e) => update({ due_from: e.target.value })} aria-label={t("fields.dueFrom")} title={t("fields.dueFrom")} dir="ltr" className="text-start lg:w-40" />
            <Input type="date" value={values.due_to} onChange={(e) => update({ due_to: e.target.value })} aria-label={t("fields.dueTo")} title={t("fields.dueTo")} dir="ltr" className="text-start lg:w-40" />
          </div>
        </div>
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState icon={SearchX} title={t("noMatches")} action={<Button variant="outline" size="sm" onClick={() => { setSearch(""); clear(); }}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={CalendarCheck2} title={t("collections.empty")} description={t("collections.emptyHint")} />
          )
        ) : (
          <div className={cn("overflow-x-auto", query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>{t("fields.contract")}</TableHead>
                  <TableHead>{t("fields.client")}</TableHead>
                  <TableHead>{t("fields.line")}</TableHead>
                  <SortHeader field="due_date" sort={sort} onSort={(v) => update({ sort: v })}>{t("fields.dueDate")}</SortHeader>
                  <SortHeader field="amount" sort={sort} onSort={(v) => update({ sort: v })}>{t("fields.amount")}</SortHeader>
                  <SortHeader field="outstanding" sort={sort} onSort={(v) => update({ sort: v })}>{t("fields.outstanding")}</SortHeader>
                  <TableHead>{t("fields.status")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 5 }, (_, i) => <TableRow key={i}><TableCell colSpan={7}><Skeleton className="h-9 w-full" /></TableCell></TableRow>)
                  : data.items.map((r) => {
                      const owed = Number(r.amount) - Number(r.paid_amount);
                      return (
                        <TableRow key={r.id} className="cursor-pointer" onClick={() => router.push(`/contracts/${r.contract_id}`)}>
                          <TableCell className="whitespace-nowrap">
                            <Link href={`/contracts/${r.contract_id}`} onClick={(e) => e.stopPropagation()} dir="ltr" className="font-medium text-primary underline-offset-4 hover:underline">{r.contract_number}</Link>
                            <p className="text-xs text-muted-foreground"><bdi dir="ltr">{r.unit_code}</bdi>{r.project_name_ar ? ` · ${localName({ name_ar: r.project_name_ar, name_en: r.project_name_en }, locale)}` : ""}</p>
                          </TableCell>
                          <TableCell className="min-w-44">
                            <span className="font-medium">{contactName({ full_name_ar: r.contact_name_ar, full_name_en: r.contact_name_en }, locale)}</span>
                            <p className="text-xs text-muted-foreground"><Phone value={r.contact_phone} />{r.agent_name ? ` · ${r.agent_name}` : ""}</p>
                          </TableCell>
                          <TableCell className="text-sm">
                            <span className="tabular-nums text-muted-foreground">#{r.seq}</span> {r.label || t(`installmentKind.${r.kind}`)}
                          </TableCell>
                          <TableCell className={cn("whitespace-nowrap text-sm", r.status === "overdue" && "font-medium text-destructive")}>
                            {formatDate(day(r.due_date), locale)}
                            {r.days_overdue > 0 ? <p className="text-xs">{t("collections.daysLate", { days: formatNumber(r.days_overdue, locale) })}</p> : null}
                          </TableCell>
                          <TableCell className="whitespace-nowrap text-sm tabular-nums">{formatEGP(r.amount, locale)}</TableCell>
                          <TableCell className="whitespace-nowrap text-sm font-medium tabular-nums">
                            {formatEGP(owed, locale)}
                            {Number(r.penalty_outstanding) > 0 ? <p className="text-xs font-normal text-destructive">{t("collections.plusPenalty", { amount: formatEGP(r.penalty_outstanding, locale) })}</p> : null}
                          </TableCell>
                          <TableCell><InstallmentBadge status={r.status} /></TableCell>
                        </TableRow>
                      );
                    })}
              </TableBody>
            </Table>
            {data ? <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} /> : null}
          </div>
        )}
      </Card>
    </>
  );
}
