"use client";

import { ArrowLeftRight, Ban, SearchX } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { day } from "@/features/finance/ui";
import { useProjects } from "@/features/inventory/api";
import { contactName } from "@/features/leads/ui";
import { useCancellations, useTransfers } from "@/features/lifecycle/api";
import { CancellationBadge, TransferBadge, partyNames } from "@/features/lifecycle/ui";
import { formatPct } from "@/features/sales/ui";
import { localName } from "@/features/shell/app-shell";
import { Link, type Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { CANCELLATION_STATUSES, TRANSFER_STATUSES } from "@/lib/api/types";
import { formatDate, formatDateTime, formatEGP } from "@/lib/format";
import { useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 25;
const KEYS = ["status", "project_id"] as const;

function Filters({ statuses, label, values, update }: { statuses: readonly string[]; label: (s: string) => string; values: Record<(typeof KEYS)[number], string>; update: (v: Partial<Record<(typeof KEYS)[number], string>>) => void }) {
  const t = useTranslations("lifecycle");
  const locale = useLocale() as Locale;
  const projects = useProjects({ size: 100, sort: "name_ar" });
  return (
    <div className="grid grid-cols-2 gap-3 border-b p-4 lg:flex">
      <Select value={values.status} onChange={(e) => update({ status: e.target.value })} aria-label={t("fields.status")} className="lg:w-48">
        <option value="">{t("list.allStatuses")}</option>
        {statuses.map((s) => <option key={s} value={s}>{label(s)}</option>)}
      </Select>
      <Select value={values.project_id} onChange={(e) => update({ project_id: e.target.value })} aria-label={t("fields.project")} className="lg:w-48">
        <option value="">{t("list.anyProject")}</option>
        {projects.data?.items.map((p) => <option key={p.id} value={p.id}>{localName(p, locale)}</option>)}
      </Select>
    </div>
  );
}

function SkeletonRows({ cols }: { cols: number }) {
  return <>{Array.from({ length: 5 }, (_, i) => <TableRow key={i}><TableCell colSpan={cols}><Skeleton className="h-8 w-full" /></TableCell></TableRow>)}</>;
}

export function CancellationsView() {
  const t = useTranslations("lifecycle");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const { values, page, update, clear, active } = useListParams(KEYS);
  const query = useCancellations({ status: values.status ? [values.status] : undefined, project_id: values.project_id || undefined, page, size: PAGE_SIZE });
  const data = query.data;
  return (
    <>
      <PageHeader title={t("cancellation.listTitle")} description={t("cancellation.listDescription")} />
      <Card className="overflow-hidden">
        <Filters statuses={CANCELLATION_STATUSES} label={(s) => t(`cancellationStatus.${s as "approved"}`)} values={values} update={update} />
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState icon={SearchX} title={t("list.noMatches")} action={<Button variant="outline" size="sm" onClick={clear}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={Ban} title={t("cancellation.empty")} />
          )
        ) : (
          <div className={cn(query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>{t("fields.contract")}</TableHead>
                  <TableHead>{t("fields.reason")}</TableHead>
                  <TableHead>{t("fields.totalPaid")}</TableHead>
                  <TableHead>{t("fields.refund")}</TableHead>
                  <TableHead>{t("fields.status")}</TableHead>
                  <TableHead>{t("fields.requestedAt")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data ? <SkeletonRows cols={6} /> : data.items.map((x) => (
                  <TableRow key={x.id}>
                    <TableCell className="min-w-48">
                      <Link href={`/contracts/${x.contract_id}`} className="font-medium text-primary hover:underline" dir="ltr">{x.contract_number}</Link>
                      <p className="text-xs text-muted-foreground">
                        {contactName({ full_name_ar: x.contact_name_ar, full_name_en: x.contact_name_en }, locale)} · <bdi dir="ltr">{x.unit_code}</bdi>
                        {x.project_name_ar ? ` · ${localName({ name_ar: x.project_name_ar, name_en: x.project_name_en }, locale)}` : ""}
                      </p>
                    </TableCell>
                    <TableCell className="min-w-36 text-sm">{localName({ name_ar: x.reason_name_ar ?? "—", name_en: x.reason_name_en }, locale)}</TableCell>
                    <TableCell className="whitespace-nowrap tabular-nums">{formatEGP(x.total_paid, locale)}</TableCell>
                    <TableCell className="whitespace-nowrap">
                      <span className="font-semibold tabular-nums">{formatEGP(x.refund_amount, locale)}</span>
                      <p className="text-xs text-muted-foreground">
                        {t("list.penaltyOf", { pct: formatPct(x.penalty_pct, locale) })}
                        {x.status === "approved" || x.status === "refunded" ? ` · ${t("list.refundedSoFar", { amount: formatEGP(x.refunded_amount, locale) })}` : ""}
                      </p>
                    </TableCell>
                    <TableCell><CancellationBadge status={x.status} /></TableCell>
                    <TableCell className="whitespace-nowrap text-sm text-muted-foreground">
                      {formatDateTime(x.requested_at, locale)}
                      <p className="text-xs">{x.requested_by_name ?? ""}</p>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {data ? <div className="border-t p-4"><Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} /></div> : null}
          </div>
        )}
      </Card>
    </>
  );
}

export function TransfersView() {
  const t = useTranslations("lifecycle");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const { values, page, update, clear, active } = useListParams(KEYS);
  const query = useTransfers({ status: values.status ? [values.status] : undefined, project_id: values.project_id || undefined, page, size: PAGE_SIZE });
  const data = query.data;
  return (
    <>
      <PageHeader title={t("transfer.listTitle")} description={t("transfer.listDescription")} />
      <Card className="overflow-hidden">
        <Filters statuses={TRANSFER_STATUSES} label={(s) => t(`transferStatus.${s as "completed"}`)} values={values} update={update} />
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState icon={SearchX} title={t("list.noMatches")} action={<Button variant="outline" size="sm" onClick={clear}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={ArrowLeftRight} title={t("transfer.empty")} />
          )
        ) : (
          <div className={cn(query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>{t("fields.transferNumber")}</TableHead>
                  <TableHead>{t("fields.contract")}</TableHead>
                  <TableHead>{t("fields.fromTo")}</TableHead>
                  <TableHead>{t("fields.transferFee")}</TableHead>
                  <TableHead>{t("fields.effectiveDate")}</TableHead>
                  <TableHead>{t("fields.status")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data ? <SkeletonRows cols={6} /> : data.items.map((x) => (
                  <TableRow key={x.id}>
                    <TableCell className="whitespace-nowrap font-medium" dir="ltr">{x.transfer_number}</TableCell>
                    <TableCell className="min-w-40">
                      <Link href={`/contracts/${x.contract_id}`} className="font-medium text-primary hover:underline" dir="ltr">{x.contract_number}</Link>
                      <p className="text-xs text-muted-foreground">
                        <bdi dir="ltr">{x.unit_code}</bdi>
                        {x.project_name_ar ? ` · ${localName({ name_ar: x.project_name_ar, name_en: x.project_name_en }, locale)}` : ""}
                      </p>
                    </TableCell>
                    <TableCell className="min-w-56 text-sm">
                      <span className="text-muted-foreground">{partyNames(x.from_parties, locale)}</span>
                      <span aria-hidden> {locale === "ar" ? "←" : "→"} </span>
                      <span className="sr-only">{t("transfer.to")}</span>
                      <span className="font-medium">{partyNames(x.to_parties, locale)}</span>
                    </TableCell>
                    <TableCell className="whitespace-nowrap tabular-nums">{formatEGP(x.transfer_fee, locale)}</TableCell>
                    <TableCell className="whitespace-nowrap text-sm">{formatDate(day(x.effective_date), locale)}</TableCell>
                    <TableCell><TransferBadge status={x.status} /></TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {data ? <div className="border-t p-4"><Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} /></div> : null}
          </div>
        )}
      </Card>
    </>
  );
}
