"use client";

import { Handshake, Plus, Search, SearchX } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input, Select, inputClassName } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useCan } from "@/features/auth/use-session";
import { useCompanies, useSaveCompany } from "@/features/brokers/api";
import { BrokerStatusBadge, fieldErrors } from "@/features/brokers/ui";
import { day } from "@/features/finance/ui";
import { DASH } from "@/features/sales/ui";
import { localName } from "@/features/shell/app-shell";
import { Link, type Locale, useRouter } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import { BROKER_STATUSES, type BrokerStatus, type CompanyDetail, type CompanyOut } from "@/lib/api/types";
import { formatDate, formatEGP, formatNumber } from "@/lib/format";
import { useDebouncedValue, useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 25;
const KEYS = ["q", "status"] as const;

export function BrokersView() {
  const t = useTranslations("brokers");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const router = useRouter();
  const canManage = can("brokers:manage");
  const { values, page, update, clear, active } = useListParams(KEYS);
  const [search, setSearch] = useState(values.q);
  const debounced = useDebouncedValue(search);
  useEffect(() => {
    if (debounced !== values.q) update({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [debounced]);
  const query = useCompanies({
    q: values.q || undefined,
    status: (values.status || undefined) as BrokerStatus | undefined,
    page,
    size: PAGE_SIZE,
  });
  const [creating, setCreating] = useState(false);
  const data = query.data;

  return (
    <>
      <PageHeader
        title={t("companies.title")}
        description={t("companies.description")}
        actions={canManage ? <Button onClick={() => setCreating(true)}><Plus aria-hidden />{t("companies.new")}</Button> : null}
      />
      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b p-4 lg:flex-row lg:items-center">
          <div className="relative lg:w-80">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("companies.search")} aria-label={t("companies.search")} className="ps-9" />
          </div>
          <Select value={values.status} onChange={(e) => update({ status: e.target.value })} aria-label={t("fields.status")} className="lg:w-44">
            <option value="">{t("anyStatus")}</option>
            {BROKER_STATUSES.map((s) => <option key={s} value={s}>{t(`status.${s}`)}</option>)}
          </Select>
        </div>
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState icon={SearchX} title={t("noMatches")} action={<Button variant="outline" size="sm" onClick={() => { setSearch(""); clear(); }}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={Handshake} title={t("companies.empty")} description={t("companies.emptyHint")} action={canManage ? <Button size="sm" onClick={() => setCreating(true)}><Plus aria-hidden />{t("companies.new")}</Button> : undefined} />
          )
        ) : (
          <div className={cn("overflow-x-auto", query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>{t("fields.company")}</TableHead>
                  <TableHead>{t("fields.agents")}</TableHead>
                  <TableHead>{t("fields.clients")}</TableHead>
                  <TableHead>{t("fields.contracts")}</TableHead>
                  <TableHead>{t("fields.commissionsDue")}</TableHead>
                  <TableHead>{t("fields.agreementEnd")}</TableHead>
                  <TableHead>{t("fields.status")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 4 }, (_, i) => <TableRow key={i}><TableCell colSpan={7}><Skeleton className="h-9 w-full" /></TableCell></TableRow>)
                  : data.items.map((c) => <CompanyRow key={c.id} company={c} locale={locale} />)}
              </TableBody>
            </Table>
            {data ? <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} /> : null}
          </div>
        )}
      </Card>
      {creating ? (
        <CompanyDialog
          company={null}
          onClose={() => setCreating(false)}
          onSaved={(saved) => router.push(`/brokers/${saved.id}`)}
        />
      ) : null}
    </>
  );
}

function CompanyRow({ company: c, locale }: { company: CompanyOut; locale: Locale }) {
  const t = useTranslations("brokers");
  const ended = c.agreement_end !== null && c.agreement_end < new Date().toISOString().slice(0, 10);
  return (
    <TableRow className={cn(c.status === "suspended" && "text-muted-foreground")}>
      <TableCell className="min-w-52">
        <Link href={`/brokers/${c.id}`} className="font-medium text-primary underline-offset-4 hover:underline">{localName(c, locale)}</Link>
        {c.commercial_register_no ? <p className="text-xs text-muted-foreground" dir="ltr">{c.commercial_register_no}</p> : null}
      </TableCell>
      <TableCell className="text-sm tabular-nums">{t("companies.agentsCount", { active: c.stats.active_agents, total: c.stats.agents })}</TableCell>
      <TableCell className="text-sm tabular-nums">{t("companies.clientsCount", { open: c.stats.open_leads, total: c.stats.leads })}</TableCell>
      <TableCell className="text-sm tabular-nums">{formatNumber(c.stats.contracts, locale)}</TableCell>
      <TableCell className="whitespace-nowrap text-sm tabular-nums">{Number(c.stats.commissions_due) ? formatEGP(c.stats.commissions_due, locale) : DASH}</TableCell>
      <TableCell className={cn("whitespace-nowrap text-sm", ended && "text-destructive")}>
        {c.agreement_end ? formatDate(day(c.agreement_end), locale) : DASH}
        {ended ? <span className="sr-only"> ({t("companies.agreementEnded")})</span> : null}
      </TableCell>
      <TableCell><BrokerStatusBadge status={c.status} /></TableCell>
    </TableRow>
  );
}

// ---------------- create / edit ----------------

export function CompanyDialog({
  company,
  onClose,
  onSaved,
}: {
  company: CompanyDetail | null;
  onClose: () => void;
  onSaved?: (company: CompanyDetail) => void;
}) {
  const t = useTranslations("brokers");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const save = useSaveCompany();
  const [form, setForm] = useState({
    name_ar: company?.name_ar ?? "",
    name_en: company?.name_en ?? "",
    commercial_register_no: company?.commercial_register_no ?? "",
    tax_card_no: company?.tax_card_no ?? "",
    phone: company?.phone_e164 ?? "",
    email: company?.email ?? "",
    address: company?.address ?? "",
    status: company?.status ?? ("active" as BrokerStatus),
    agreement_start: company?.agreement_start ?? "",
    agreement_end: company?.agreement_end ?? "",
    notes: company?.notes ?? "",
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const next: Record<string, string> = {};
    if (form.name_ar.trim().length < 2) next.name_ar = t("validation.name");
    if (form.agreement_start && form.agreement_end && form.agreement_end < form.agreement_start) next.agreement_end = t("validation.agreementEnd");
    setErrors(next);
    if (Object.keys(next).length) return;
    const body = {
      name_ar: form.name_ar.trim(),
      name_en: form.name_en.trim() || null,
      commercial_register_no: form.commercial_register_no.trim() || null,
      tax_card_no: form.tax_card_no.trim() || null,
      phone: form.phone.trim() || null,
      email: form.email.trim() || null,
      address: form.address.trim() || null,
      status: form.status,
      agreement_start: form.agreement_start || null,
      agreement_end: form.agreement_end || null,
      notes: form.notes.trim() || null,
    };
    try {
      const saved = company
        ? await save.mutateAsync({ id: company.id, data: { version: company.version, ...body } })
        : await save.mutateAsync({ data: body });
      toast.success(company ? t("companies.saved") : t("companies.created", { name: localName(saved, locale) }));
      onClose();
      onSaved?.(saved);
    } catch (error) {
      if (error instanceof ApiError && error.code === "VERSION_CONFLICT") {
        toast.error(errorText(error));
        onClose();
      } else setErrors(fieldErrors(error, errorText(error)));
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{company ? t("companies.editTitle", { name: localName(company, locale) }) : t("companies.new")}</DialogTitle>
          <DialogDescription>{t("companies.dialogHint")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          {errors.root ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root}</p> : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.nameAr")} error={errors.name_ar}>
              {(c) => <Input {...c} value={form.name_ar} onChange={set("name_ar")} dir="rtl" maxLength={200} autoFocus />}
            </Field>
            <Field label={t("fields.nameEn")} optional={common("optional")} error={errors.name_en}>
              {(c) => <Input {...c} value={form.name_en} onChange={set("name_en")} dir="ltr" maxLength={200} />}
            </Field>
            <Field label={t("fields.registerNo")} optional={common("optional")} error={errors.commercial_register_no}>
              {(c) => <Input {...c} value={form.commercial_register_no} onChange={set("commercial_register_no")} dir="ltr" className="text-start" maxLength={40} />}
            </Field>
            <Field label={t("fields.taxCard")} optional={common("optional")} error={errors.tax_card_no}>
              {(c) => <Input {...c} value={form.tax_card_no} onChange={set("tax_card_no")} dir="ltr" className="text-start" maxLength={40} />}
            </Field>
            <Field label={t("fields.phone")} optional={common("optional")} error={errors.phone}>
              {(c) => <Input {...c} type="tel" value={form.phone} onChange={set("phone")} dir="ltr" className="text-start" maxLength={40} />}
            </Field>
            <Field label={t("fields.email")} optional={common("optional")} error={errors.email}>
              {(c) => <Input {...c} type="email" value={form.email} onChange={set("email")} dir="ltr" className="text-start" maxLength={254} />}
            </Field>
            <Field label={t("fields.agreementStart")} optional={common("optional")} error={errors.agreement_start}>
              {(c) => <Input {...c} type="date" value={form.agreement_start} onChange={set("agreement_start")} />}
            </Field>
            <Field label={t("fields.agreementEnd")} optional={common("optional")} error={errors.agreement_end}>
              {(c) => <Input {...c} type="date" value={form.agreement_end} onChange={set("agreement_end")} />}
            </Field>
            <Field label={t("fields.address")} optional={common("optional")} className="sm:col-span-2" error={errors.address}>
              {(c) => <Input {...c} value={form.address} onChange={set("address")} maxLength={300} />}
            </Field>
            {company ? (
              <Field label={t("fields.status")} hint={t("companies.suspendHint")}>
                {(c) => (
                  <Select {...c} value={form.status} onChange={set("status")}>
                    {BROKER_STATUSES.map((s) => <option key={s} value={s}>{t(`status.${s}`)}</option>)}
                  </Select>
                )}
              </Field>
            ) : null}
            <Field label={t("fields.notes")} optional={common("optional")} className="sm:col-span-2">
              {(c) => <textarea {...c} value={form.notes} onChange={set("notes")} rows={2} maxLength={2000} className={cn(inputClassName, "h-auto")} />}
            </Field>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={save.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={save.isPending}>{company ? common("saveChanges") : t("companies.create")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
