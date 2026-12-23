"use client";

import { Inbox, Plus, Search, SearchX } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";

import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { SortHeader } from "@/components/sort-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useCan, useSession } from "@/features/auth/use-session";
import { useBrokerOptions } from "@/features/brokers/api";
import { useProjects } from "@/features/inventory/api";
import { useLeads, type LeadFilters } from "@/features/leads/api";
import { LeadDialog } from "@/features/leads/lead-dialog";
import { Phone, StageBadge, TemperatureBadge, contactName } from "@/features/leads/ui";
import { localName } from "@/features/shell/app-shell";
import { Link, useRouter, type Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { LEAD_SOURCES, LEAD_STAGES, TEMPERATURES } from "@/lib/api/types";
import { formatDate, formatEGP } from "@/lib/format";
import { useDebouncedValue, useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 25;
const KEYS = ["q", "stage", "temperature", "source", "project_id", "owner", "broker_company_id", "sort"] as const;

export function LeadsView() {
  const t = useTranslations("leads");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const { user } = useSession();
  const router = useRouter();
  const { values, page, update, clear, active } = useListParams(KEYS);
  const [search, setSearch] = useState(values.q);
  const debounced = useDebouncedValue(search);
  const [creating, setCreating] = useState(false);
  useEffect(() => {
    if (debounced !== values.q) update({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [debounced]);
  const projects = useProjects({ size: 100, sort: "name_ar" });
  const showBrokers = values.source === "broker" || Boolean(values.broker_company_id);
  const brokers = useBrokerOptions(showBrokers && can("brokers:read"));

  // "" = open leads only (the working view); "all" = every stage; otherwise one stage.
  const filters: LeadFilters = {
    q: values.q,
    stage: values.stage && values.stage !== "all" ? [values.stage] : undefined,
    open_only: values.stage ? undefined : "true",
    temperature: values.temperature ? [values.temperature] : undefined,
    source: values.source ? [values.source] : undefined,
    project_id: values.project_id,
    broker_company_id: values.broker_company_id || undefined,
    assigned_to_id: values.owner === "mine" ? user?.id : undefined,
    unassigned: values.owner === "unassigned" ? "true" : undefined,
    sort: values.sort || undefined,
    page,
    size: PAGE_SIZE,
  };
  const query = useLeads(filters);
  const data = query.data;
  const sort = values.sort || "-created_at";
  const canCreate = can("leads:manage");

  return (
    <>
      <PageHeader
        title={t("list.title")}
        description={t("list.description")}
        actions={canCreate ? <Button onClick={() => setCreating(true)}><Plus aria-hidden />{t("new.title")}</Button> : null}
      />
      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b p-4 lg:flex-row lg:flex-wrap lg:items-center">
          <div className="relative lg:w-72">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("list.searchPlaceholder")} aria-label={t("list.searchPlaceholder")} className="ps-9" />
          </div>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:flex lg:flex-1 lg:flex-wrap">
            <Select value={values.stage} onChange={(e) => update({ stage: e.target.value })} aria-label={t("fields.stage")} className="lg:w-40">
              <option value="">{t("list.openStages")}</option>
              <option value="all">{t("list.allStages")}</option>
              {LEAD_STAGES.map((s) => <option key={s} value={s}>{t(`stage.${s}`)}</option>)}
            </Select>
            <Select value={values.temperature} onChange={(e) => update({ temperature: e.target.value })} aria-label={t("fields.temperature")} className="lg:w-36">
              <option value="">{t("list.anyTemperature")}</option>
              {TEMPERATURES.map((s) => <option key={s} value={s}>{t(`temperature.${s}`)}</option>)}
            </Select>
            <Select value={values.source} onChange={(e) => update({ source: e.target.value, ...(e.target.value !== "broker" ? { broker_company_id: null } : {}) })} aria-label={t("fields.source")} className="lg:w-40">
              <option value="">{t("list.anySource")}</option>
              {LEAD_SOURCES.map((s) => <option key={s} value={s}>{t(`source.${s}`)}</option>)}
            </Select>
            {showBrokers ? (
              <Select value={values.broker_company_id} onChange={(e) => update({ broker_company_id: e.target.value })} aria-label={t("fields.brokerCompany")} className="lg:w-48">
                <option value="">{t("list.anyBroker")}</option>
                {values.broker_company_id && brokers.data && !brokers.data.some((b) => b.id === values.broker_company_id) ? (
                  <option value={values.broker_company_id}>{t("list.thisBroker")}</option>
                ) : null}
                {brokers.data?.map((b) => <option key={b.id} value={b.id}>{localName(b, locale)}</option>)}
              </Select>
            ) : null}
            <Select value={values.project_id} onChange={(e) => update({ project_id: e.target.value })} aria-label={t("fields.project")} className="lg:w-44">
              <option value="">{t("list.anyProject")}</option>
              {projects.data?.items.map((p) => <option key={p.id} value={p.id}>{localName(p, locale)}</option>)}
            </Select>
            <Select value={values.owner} onChange={(e) => update({ owner: e.target.value })} aria-label={t("fields.assignedTo")} className="lg:w-40">
              <option value="">{t("list.anyOwner")}</option>
              <option value="mine">{t("list.mine")}</option>
              {can("leads:assign") ? <option value="unassigned">{t("list.unassigned")}</option> : null}
            </Select>
          </div>
        </div>
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState icon={SearchX} title={t("list.noMatches")} action={<Button variant="outline" size="sm" onClick={() => { setSearch(""); clear(); }}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={Inbox} title={t("list.empty")} description={t("list.emptyHint")} action={canCreate ? <Button onClick={() => setCreating(true)}>{t("new.title")}</Button> : undefined} />
          )
        ) : (
          <div className={cn("overflow-x-auto", query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>{t("fields.client")}</TableHead>
                  <TableHead>{t("fields.project")}</TableHead>
                  <TableHead>{t("fields.stage")}</TableHead>
                  <SortHeader field="score" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.score")}</SortHeader>
                  <SortHeader field="budget_max" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.budget")}</SortHeader>
                  <TableHead>{t("fields.assignedTo")}</TableHead>
                  <SortHeader field="last_inquiry_at" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.lastInquiry")}</SortHeader>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 5 }, (_, i) => <TableRow key={i}><TableCell colSpan={7}><Skeleton className="h-9 w-full" /></TableCell></TableRow>)
                  : data.items.map((l) => (
                      <TableRow key={l.id} className="cursor-pointer" onClick={() => router.push(`/leads/${l.id}`)}>
                        <TableCell>
                          <Link href={`/leads/${l.id}`} onClick={(e) => e.stopPropagation()} className="font-medium text-primary underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                            {contactName({ full_name_ar: l.contact_name_ar, full_name_en: l.contact_name_en }, locale)}
                          </Link>
                          <p className="text-xs text-muted-foreground"><Phone value={l.primary_phone} /></p>
                        </TableCell>
                        <TableCell className="text-sm">
                          {l.project_name_ar ? localName({ name_ar: l.project_name_ar, name_en: l.project_name_en }, locale) : <span className="text-muted-foreground">—</span>}
                          <p className="text-xs text-muted-foreground">{t(`source.${l.source}`)}{l.broker_company_name_ar ? ` · ${localName({ name_ar: l.broker_company_name_ar, name_en: l.broker_company_name_en ?? null }, locale)}` : ""}{l.inquiry_count > 1 ? ` · ${t("list.inquiries", { count: l.inquiry_count })}` : ""}</p>
                        </TableCell>
                        <TableCell><StageBadge stage={l.stage} /></TableCell>
                        <TableCell><TemperatureBadge temperature={l.temperature} score={l.score} /></TableCell>
                        <TableCell className="whitespace-nowrap text-sm tabular-nums">{l.budget_max ? formatEGP(l.budget_max, locale) : <span className="text-muted-foreground">—</span>}</TableCell>
                        <TableCell className="text-sm">{l.assigned_to_name ?? <Badge variant="warning">{t("list.unassigned")}</Badge>}</TableCell>
                        <TableCell className="whitespace-nowrap text-sm text-muted-foreground">{formatDate(l.last_inquiry_at, locale)}</TableCell>
                      </TableRow>
                    ))}
              </TableBody>
            </Table>
            {data ? <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} /> : null}
          </div>
        )}
      </Card>
      {canCreate ? <LeadDialog open={creating} onOpenChange={setCreating} /> : null}
    </>
  );
}
