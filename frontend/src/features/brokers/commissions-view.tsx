"use client";

import { Coins, MoreHorizontal, Search, SearchX } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Field } from "@/components/ui/field";
import { Input, Select, inputClassName } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useCan } from "@/features/auth/use-session";
import { useBrokerOptions, useCommissionAction, useCommissionSummary, useCommissions, type CommissionAction } from "@/features/brokers/api";
import { CommissionBadge } from "@/features/brokers/ui";
import { cairoToday, day } from "@/features/finance/ui";
import { useProjects } from "@/features/inventory/api";
import { contactName } from "@/features/leads/ui";
import { DASH, Fact, formatPct, isMoney, moneyValue } from "@/features/sales/ui";
import { localName } from "@/features/shell/app-shell";
import { Link, type Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import { COMMISSION_BASES, COMMISSION_STATUSES, type CommissionBasis, type CommissionOut, type CommissionStatus } from "@/lib/api/types";
import { formatDate, formatEGP } from "@/lib/format";
import { useDebouncedValue, useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 25;
const KEYS = ["q", "status", "broker_company_id", "project_id"] as const;
/** The strip at the top: where the money is in the payout flow. */
const STRIP: readonly CommissionStatus[] = ["pending", "eligible", "approved", "paid"];

type DialogKind = CommissionAction["kind"];

export function CommissionsView() {
  const t = useTranslations("brokers");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const canManage = can("commissions:manage");
  const { values, page, update, clear, active } = useListParams(KEYS);
  const [search, setSearch] = useState(values.q);
  const debounced = useDebouncedValue(search);
  useEffect(() => {
    if (debounced !== values.q) update({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [debounced]);
  const projects = useProjects({ size: 100, sort: "name_ar" });
  const companies = useBrokerOptions();
  const scope = {
    q: values.q || undefined,
    broker_company_id: values.broker_company_id || undefined,
    project_id: values.project_id || undefined,
  };
  const summary = useCommissionSummary(scope);
  const query = useCommissions({
    ...scope,
    status: values.status ? [values.status as CommissionStatus] : undefined,
    page,
    size: PAGE_SIZE,
  });
  const [dialog, setDialog] = useState<{ kind: DialogKind; commission: CommissionOut } | null>(null);
  const data = query.data;
  const totals = new Map(summary.data?.map((row) => [row.status, row]));

  return (
    <>
      <PageHeader title={t("commissions.title")} description={t("commissions.description")} />

      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {STRIP.map((status) => {
          const row = totals.get(status);
          const selected = values.status === status;
          return (
            <button
              key={status}
              type="button"
              onClick={() => update({ status: selected ? null : status })}
              aria-pressed={selected}
              className={cn(
                "rounded-lg border bg-card p-4 text-start transition-colors hover:border-primary/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                selected && "border-primary bg-primary/5",
              )}
            >
              <p className="text-xs text-muted-foreground">{t(`commissionStatus.${status}`)}</p>
              <p className="mt-1 text-lg font-semibold tabular-nums">{summary.data ? formatEGP(row?.amount ?? "0", locale) : <Skeleton className="h-7 w-24" />}</p>
              <p className="text-xs text-muted-foreground">{t("commissions.count", { count: row?.count ?? 0 })}</p>
            </button>
          );
        })}
      </div>

      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b p-4 lg:flex-row lg:flex-wrap lg:items-center">
          <div className="relative lg:w-72">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("commissions.search")} aria-label={t("commissions.search")} className="ps-9" />
          </div>
          <Select value={values.status} onChange={(e) => update({ status: e.target.value })} aria-label={t("fields.status")} className="lg:w-44">
            <option value="">{t("anyStatus")}</option>
            {COMMISSION_STATUSES.map((s) => <option key={s} value={s}>{t(`commissionStatus.${s}`)}</option>)}
          </Select>
          <Select value={values.broker_company_id} onChange={(e) => update({ broker_company_id: e.target.value })} aria-label={t("fields.company")} className="lg:w-52">
            <option value="">{t("anyCompany")}</option>
            {companies.data?.map((c) => <option key={c.id} value={c.id}>{localName(c, locale)}</option>)}
          </Select>
          <Select value={values.project_id} onChange={(e) => update({ project_id: e.target.value })} aria-label={t("fields.project")} className="lg:w-48">
            <option value="">{t("anyProject")}</option>
            {projects.data?.items.map((p) => <option key={p.id} value={p.id}>{localName(p, locale)}</option>)}
          </Select>
        </div>
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState icon={SearchX} title={t("noMatches")} action={<Button variant="outline" size="sm" onClick={() => { setSearch(""); clear(); }}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={Coins} title={t("commissions.empty")} description={t("commissions.emptyHint")} />
          )
        ) : (
          <div className={cn("overflow-x-auto", query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>{t("fields.contract")}</TableHead>
                  <TableHead>{t("fields.company")}</TableHead>
                  <TableHead>{t("fields.amount")}</TableHead>
                  <TableHead>{t("fields.collected")}</TableHead>
                  <TableHead>{t("fields.status")}</TableHead>
                  <TableHead><span className="sr-only">{t("actions")}</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 4 }, (_, i) => <TableRow key={i}><TableCell colSpan={6}><Skeleton className="h-9 w-full" /></TableCell></TableRow>)
                  : data.items.map((c) => (
                      <CommissionRow key={c.id} commission={c} locale={locale} canManage={canManage} onAction={(kind) => setDialog({ kind, commission: c })} />
                    ))}
              </TableBody>
            </Table>
            {data ? <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} /> : null}
          </div>
        )}
      </Card>

      {dialog ? <CommissionDialog kind={dialog.kind} commission={dialog.commission} onClose={() => setDialog(null)} /> : null}
    </>
  );
}

/** Which actions each status allows (mirrors CommissionService). */
export function commissionActions(status: CommissionStatus): DialogKind[] {
  switch (status) {
    case "pending":
      return ["adjust", "cancel"];
    case "eligible":
      return ["approve", "adjust", "cancel"];
    case "approved":
      return ["pay", "cancel"];
    case "clawback_due":
      return ["clawback"];
    default:
      return [];
  }
}

function CommissionRow({
  commission: c,
  locale,
  canManage,
  onAction,
}: {
  commission: CommissionOut;
  locale: Locale;
  canManage: boolean;
  onAction: (kind: DialogKind) => void;
}) {
  const t = useTranslations("brokers");
  const actions = canManage ? commissionActions(c.status) : [];
  const client = c.client_name_ar ? contactName({ full_name_ar: c.client_name_ar, full_name_en: c.client_name_en }, locale) : null;
  const agent = c.agent_name_ar ? (locale === "en" && c.agent_name_en ? c.agent_name_en : c.agent_name_ar) : null;
  return (
    <TableRow className={cn((c.status === "cancelled" || c.status === "clawed_back") && "text-muted-foreground")}>
      <TableCell className="min-w-48">
        <Link href={`/contracts/${c.contract_id}`} className="font-medium text-primary underline-offset-4 hover:underline" dir="ltr">{c.contract_number}</Link>
        <p className="text-xs text-muted-foreground">
          {client ?? "—"} · <bdi dir="ltr">{c.unit_code}</bdi> · {localName({ name_ar: c.project_name_ar, name_en: c.project_name_en }, locale)}
        </p>
      </TableCell>
      <TableCell className="min-w-40 text-sm">
        <Link href={`/brokers/${c.broker_company_id}`} className="hover:underline">{localName({ name_ar: c.company_name_ar, name_en: c.company_name_en }, locale)}</Link>
        {agent ? <p className="text-xs text-muted-foreground">{agent}</p> : null}
      </TableCell>
      <TableCell className="whitespace-nowrap">
        <span className="font-semibold tabular-nums">{formatEGP(c.amount, locale)}</span>
        <p className="text-xs text-muted-foreground">
          {t("commissions.rateOf", { rate: formatPct(c.rate_pct, locale), base: formatEGP(c.base_amount, locale) })}
        </p>
      </TableCell>
      <TableCell className="min-w-36">
        <Progress value={Number(c.collected_pct)} threshold={Number(c.eligible_after_collected_pct)} locale={locale} />
      </TableCell>
      <TableCell>
        <CommissionBadge status={c.status} />
        {c.status === "paid" && c.paid_on ? <p className="mt-1 text-xs text-muted-foreground">{formatDate(day(c.paid_on), locale)}</p> : null}
      </TableCell>
      <TableCell className="text-end">
        {actions.length ? (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon" aria-label={t("commissions.actionsFor", { number: c.contract_number })}><MoreHorizontal aria-hidden /></Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              {actions.map((kind) => (
                <DropdownMenuItem key={kind} onSelect={() => onAction(kind)} className={cn(kind === "cancel" && "text-destructive focus:text-destructive")}>
                  {t(`commissions.${kind}`)}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        ) : null}
      </TableCell>
    </TableRow>
  );
}

/** Collected share of the price against the threshold that makes the commission eligible. */
export function Progress({ value, threshold, locale }: { value: number; threshold: number; locale: Locale }) {
  const t = useTranslations("brokers");
  const reached = value + 1e-9 >= threshold;
  const width = Math.min(100, Math.max(0, value));
  return (
    <div className="space-y-1">
      <div className="relative h-1.5 overflow-hidden rounded-full bg-muted" aria-hidden>
        <div className={cn("h-full rounded-full", reached ? "bg-emerald-500" : "bg-sky-500")} style={{ width: `${width}%` }} />
        <div className="absolute inset-y-0 w-0.5 bg-foreground/60" style={{ insetInlineStart: `${Math.min(100, threshold)}%` }} />
      </div>
      <p className="text-xs tabular-nums text-muted-foreground">
        {t("commissions.collectedOf", { value: formatPct(value.toFixed(2), locale), threshold: formatPct(threshold, locale) })}
      </p>
    </div>
  );
}

// ---------------- approve / pay / cancel / adjust ----------------

export function CommissionDialog({ kind, commission: c, onClose }: { kind: DialogKind; commission: CommissionOut; onClose: () => void }) {
  const t = useTranslations("brokers");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const act = useCommissionAction();
  const [notes, setNotes] = useState("");
  const [paidOn, setPaidOn] = useState(cairoToday());
  const [reference, setReference] = useState("");
  const [rate, setRate] = useState(String(Number(c.rate_pct)));
  const [basis, setBasis] = useState<CommissionBasis>(c.basis);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const needsReason = kind === "cancel" || kind === "adjust";

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const next: Record<string, string> = {};
    if (needsReason && notes.trim().length < 5) next.notes = t("validation.reason");
    if (kind === "pay" || kind === "clawback") {
      if (!paidOn) next.paidOn = t("validation.date");
      else if (paidOn > cairoToday()) next.paidOn = t("validation.notFuture");
      if (!reference.trim()) next.reference = t("validation.reference");
    }
    if (kind === "adjust" && (!isMoney(rate) || Number(moneyValue(rate)) > 100)) next.rate = t("validation.pct");
    setErrors(next);
    if (Object.keys(next).length) return;
    const action: CommissionAction =
      kind === "approve"
        ? { kind, version: c.version, notes: notes.trim() || null }
        : kind === "pay"
          ? { kind, version: c.version, paid_on: paidOn, payment_reference: reference.trim() }
          : kind === "clawback"
            ? { kind, version: c.version, clawed_back_on: paidOn, clawback_reference: reference.trim() }
            : kind === "cancel"
              ? { kind, version: c.version, reason: notes.trim() }
              : { kind, version: c.version, rate_pct: moneyValue(rate), basis, reason: notes.trim() };
    try {
      await act.mutateAsync({ id: c.id, action });
      toast.success(t(`commissions.done.${kind}`, { number: c.contract_number }));
      onClose();
    } catch (error) {
      if (error instanceof ApiError && (error.code === "VERSION_CONFLICT" || error.code === "COMMISSION_STATUS_INVALID")) {
        toast.error(errorText(error));
        onClose();
      } else setErrors({ root: errorText(error) });
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !act.isPending && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t(`commissions.titles.${kind}`, { number: c.contract_number })}</DialogTitle>
          <DialogDescription>{t(`commissions.hints.${kind}`)}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          {errors.root ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root}</p> : null}
          <dl className="divide-y rounded-md border px-3">
            <Fact label={t("fields.company")}>{localName({ name_ar: c.company_name_ar, name_en: c.company_name_en }, locale)}</Fact>
            <Fact label={t("fields.base")}>{formatEGP(c.base_amount, locale)} <span className="text-muted-foreground">({t(`basis.${c.basis}`)})</span></Fact>
            <Fact label={t("fields.amount")} strong>{formatEGP(c.amount, locale)} <span className="text-sm font-normal text-muted-foreground">({formatPct(c.rate_pct, locale)})</span></Fact>
            {c.approved_by_name ? <Fact label={t("fields.approvedBy")}>{c.approved_by_name}</Fact> : null}
          </dl>
          {kind === "pay" || kind === "clawback" ? (
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={kind === "clawback" ? t("fields.clawedBackOn") : t("fields.paidOn")} error={errors.paidOn}>
                {(f) => <Input {...f} type="date" value={paidOn} max={cairoToday()} onChange={(e) => setPaidOn(e.target.value)} />}
              </Field>
              <Field label={kind === "clawback" ? t("fields.clawbackReference") : t("fields.paymentReference")} error={errors.reference}>
                {(f) => <Input {...f} value={reference} onChange={(e) => setReference(e.target.value)} dir="ltr" className="text-start" maxLength={100} autoFocus />}
              </Field>
            </div>
          ) : null}
          {kind === "adjust" ? (
            <AdjustFields commission={c} rate={rate} setRate={setRate} basis={basis} setBasis={setBasis} error={errors.rate} locale={locale} />
          ) : null}
          {kind !== "pay" && kind !== "clawback" ? (
            <Field label={needsReason ? t("fields.reason") : t("fields.notes")} optional={needsReason ? undefined : common("optional")} error={errors.notes}>
              {(f) => <textarea {...f} value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} maxLength={500} className={cn(inputClassName, "h-auto py-2")} autoFocus={kind !== "adjust"} />}
            </Field>
          ) : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={act.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={act.isPending} variant={kind === "cancel" ? "destructive" : "default"}>{t(`commissions.confirm.${kind}`)}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function AdjustFields({
  commission: c,
  rate,
  setRate,
  basis,
  setBasis,
  error,
  locale,
}: {
  commission: CommissionOut;
  rate: string;
  setRate: (v: string) => void;
  basis: CommissionBasis;
  setBasis: (v: CommissionBasis) => void;
  error?: string;
  locale: Locale;
}) {
  const t = useTranslations("brokers");
  // The other basis's amount is not on the row, so the preview is shown only for the current basis.
  const preview = isMoney(rate) && basis === c.basis ? (Number(c.base_amount) * Number(moneyValue(rate))) / 100 : null;
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <Field label={t("fields.ratePct")} error={error} hint={preview !== null ? t("commissions.newAmount", { amount: formatEGP(preview.toFixed(2), locale) }) : undefined}>
        {(f) => <Input {...f} value={rate} onChange={(e) => setRate(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" autoFocus />}
      </Field>
      <Field label={t("fields.basis")}>
        {(f) => (
          <Select {...f} value={basis} onChange={(e) => setBasis(e.target.value as CommissionBasis)}>
            {COMMISSION_BASES.map((b) => <option key={b} value={b}>{t(`basis.${b}`)}</option>)}
          </Select>
        )}
      </Field>
    </div>
  );
}

/** The commission card on a contract page. */
export function ContractCommission({ commission: c }: { commission: CommissionOut }) {
  const t = useTranslations("brokers");
  const locale = useLocale() as Locale;
  const can = useCan();
  const [dialog, setDialog] = useState<DialogKind | null>(null);
  const actions = can("commissions:manage") ? commissionActions(c.status) : [];
  const agent = c.agent_name_ar ? (locale === "en" && c.agent_name_en ? c.agent_name_en : c.agent_name_ar) : null;
  return (
    <Card className="p-5">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="font-semibold">{t("commissions.cardTitle")}</h2>
        <CommissionBadge status={c.status} />
      </div>
      <dl className="divide-y">
        <Fact label={t("fields.company")}>
          <Link href={`/brokers/${c.broker_company_id}`} className="text-primary hover:underline">{localName({ name_ar: c.company_name_ar, name_en: c.company_name_en }, locale)}</Link>
        </Fact>
        <Fact label={t("fields.agent")}>{agent ?? DASH}</Fact>
        <Fact label={t("fields.rate")}>{formatPct(c.rate_pct, locale)} <span className="text-muted-foreground">· {t(`basis.${c.basis}`)}</span></Fact>
        <Fact label={t("fields.amount")} strong>{formatEGP(c.amount, locale)}</Fact>
        {c.paid_on ? <Fact label={t("fields.paidOn")}>{formatDate(day(c.paid_on), locale)} · <bdi dir="ltr">{c.payment_reference}</bdi></Fact> : null}
        {c.clawed_back_on ? <Fact label={t("fields.clawedBackOn")}>{formatDate(day(c.clawed_back_on), locale)} · <bdi dir="ltr">{c.clawback_reference}</bdi></Fact> : null}
      </dl>
      {c.status === "clawback_due" ? <p className="mt-3 rounded-md bg-warning/10 p-3 text-sm">{t("commissions.clawbackDueHint")}</p> : null}
      {c.status === "pending" || c.status === "eligible" ? (
        <div className="mt-3"><Progress value={Number(c.collected_pct)} threshold={Number(c.eligible_after_collected_pct)} locale={locale} /></div>
      ) : null}
      {c.cancel_reason ? <p className="mt-3 whitespace-pre-line rounded-md bg-muted/40 p-3 text-sm">{c.cancel_reason}</p> : null}
      {Number(c.rate_pct) === 0 && c.status === "pending" ? <p className="mt-3 text-xs text-warning">{t("commissions.noRule")}</p> : null}
      {actions.length ? (
        <div className="mt-4 flex flex-wrap gap-2">
          {actions.map((kind) => (
            <Button key={kind} size="sm" variant={kind === "approve" || kind === "pay" || kind === "clawback" ? "default" : "outline"} className={cn(kind === "cancel" && "text-destructive hover:text-destructive")} onClick={() => setDialog(kind)}>
              {t(`commissions.${kind}`)}
            </Button>
          ))}
        </div>
      ) : null}
      {dialog ? <CommissionDialog kind={dialog} commission={c} onClose={() => setDialog(null)} /> : null}
    </Card>
  );
}
