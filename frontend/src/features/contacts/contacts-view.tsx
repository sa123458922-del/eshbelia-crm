"use client";

import { Contact2, Plus, Search, SearchX } from "lucide-react";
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
import { useCan } from "@/features/auth/use-session";
import { ContactDialog } from "@/features/contacts/contact-dialog";
import { useContacts } from "@/features/leads/api";
import { Phone, contactName } from "@/features/leads/ui";
import { Link, useRouter, type Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { formatDate } from "@/lib/format";
import { useDebouncedValue, useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 25;

export function ContactsView() {
  const t = useTranslations("contacts");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const router = useRouter();
  const { values, page, update, clear, active } = useListParams(["q", "review", "sort"] as const);
  const [search, setSearch] = useState(values.q);
  const debounced = useDebouncedValue(search);
  const [creating, setCreating] = useState(false);
  useEffect(() => {
    if (debounced !== values.q) update({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [debounced]);
  const query = useContacts({ q: values.q, needs_review: values.review || undefined, sort: values.sort || undefined, page, size: PAGE_SIZE });
  const data = query.data;
  const sort = values.sort || "-created_at";
  const canCreate = can("contacts:manage");
  const nameField = locale === "en" ? "full_name_en" : "full_name_ar";

  return (
    <>
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={canCreate ? <Button onClick={() => setCreating(true)}><Plus aria-hidden />{t("add")}</Button> : null}
      />
      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b p-4 sm:flex-row">
          <div className="relative sm:max-w-md sm:flex-1">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("searchPlaceholder")} aria-label={t("searchPlaceholder")} className="ps-9" />
          </div>
          <Select value={values.review} onChange={(e) => update({ review: e.target.value })} aria-label={t("fields.needsReview")} className="sm:w-48">
            <option value="">{t("allContacts")}</option>
            <option value="true">{t("needsReviewOnly")}</option>
          </Select>
        </div>
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState icon={SearchX} title={t("noMatches")} action={<Button variant="outline" size="sm" onClick={() => { setSearch(""); clear(); }}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={Contact2} title={t("empty")} description={t("emptyHint")} action={canCreate ? <Button onClick={() => setCreating(true)}>{t("add")}</Button> : undefined} />
          )
        ) : (
          <div className={cn("overflow-x-auto", query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <SortHeader field={nameField} sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.name")}</SortHeader>
                  <TableHead>{t("fields.phone")}</TableHead>
                  <SortHeader field="city" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.city")}</SortHeader>
                  <TableHead>{t("fields.leads")}</TableHead>
                  <SortHeader field="created_at" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.createdAt")}</SortHeader>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 5 }, (_, i) => <TableRow key={i}><TableCell colSpan={5}><Skeleton className="h-9 w-full" /></TableCell></TableRow>)
                  : data.items.map((c) => (
                      <TableRow key={c.id} className="cursor-pointer" onClick={() => router.push(`/contacts/${c.id}`)}>
                        <TableCell>
                          <div className="flex flex-wrap items-center gap-2">
                            <Link href={`/contacts/${c.id}`} onClick={(e) => e.stopPropagation()} className="font-medium text-primary underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                              {contactName(c, locale)}
                            </Link>
                            {c.needs_review ? <Badge variant="warning">{t("needsReview")}</Badge> : null}
                          </div>
                          {c.email ? <p className="text-xs text-muted-foreground" dir="ltr">{c.email}</p> : null}
                        </TableCell>
                        <TableCell className="text-sm"><Phone value={c.primary_phone} /></TableCell>
                        <TableCell className="text-sm">{c.city ?? <span className="text-muted-foreground">—</span>}</TableCell>
                        <TableCell className="text-sm tabular-nums">
                          {c.lead_count === 0 ? <span className="text-muted-foreground">—</span> : t("leadCounts", { open: c.open_lead_count, total: c.lead_count })}
                        </TableCell>
                        <TableCell className="whitespace-nowrap text-sm text-muted-foreground">{formatDate(c.created_at, locale)}</TableCell>
                      </TableRow>
                    ))}
              </TableBody>
            </Table>
            {data ? <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} /> : null}
          </div>
        )}
      </Card>
      {canCreate ? <ContactDialog open={creating} contact={null} onOpenChange={setCreating} /> : null}
    </>
  );
}
