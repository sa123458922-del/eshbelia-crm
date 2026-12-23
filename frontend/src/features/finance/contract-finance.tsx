"use client";

import { CalendarRange, Download, FilePlus2, HandCoins, Pencil, Wallet } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState, type ReactNode } from "react";
import { toast } from "sonner";

import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Field } from "@/components/ui/field";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { downloadStatement, usePlanTemplates, usePreviewPlan, useSetPlan, useStatement } from "@/features/finance/api";
import { ChargeDialog, PaymentActions, PaymentDialog, WaiveDialog } from "@/features/finance/dialogs";
import { ChargeBadge, ChequeBadge, InstallmentBadge, PaymentKindBadge, Stat, day } from "@/features/finance/ui";
import { DASH } from "@/features/sales/ui";
import { localName } from "@/features/shell/app-shell";
import type { Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import type { ChargeOut, ContractDetail, InstallmentOut, PlanPreviewOut, Statement } from "@/lib/api/types";
import { formatDate, formatEGP } from "@/lib/format";
import { cn } from "@/lib/utils";

function Section({ title, action, children, flush }: { title: ReactNode; action?: ReactNode; children: ReactNode; flush?: boolean }) {
  return (
    <Card className={cn("overflow-hidden", !flush && "p-5")}>
      <div className={cn("flex flex-wrap items-center justify-between gap-2", flush ? "border-b px-5 py-4" : "mb-3")}>
        <h2 className="font-semibold">{title}</h2>
        {action ? <div className="flex flex-wrap gap-2">{action}</div> : null}
      </div>
      {children}
    </Card>
  );
}

function lineLabel(row: { kind: InstallmentOut["kind"]; label?: string | null }, t: (key: string) => string): string {
  return row.label || t(`installmentKind.${row.kind}`);
}

export function ContractFinance({ contract }: { contract: ContractDetail }) {
  const t = useTranslations("finance");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const query = useStatement(contract.id);
  const [dialog, setDialog] = useState<"plan" | "pay" | "charge" | null>(null);
  const [waiving, setWaiving] = useState<ChargeOut | null>(null);
  const [downloading, setDownloading] = useState(false);
  const s = query.data;

  if (query.isError) return <Card className="p-5 text-sm text-destructive">{errorText(query.error)}</Card>;
  if (!s) return <Skeleton className="h-48 w-full" />;

  const live = s.contract_status === "signed" || s.contract_status === "cancellation_pending";
  const totals = s.totals;

  const download = async (lang: "ar" | "en") => {
    setDownloading(true);
    try {
      await downloadStatement(s.contract_id, s.contract_number, lang);
    } catch (error) {
      toast.error(errorText(error));
    } finally {
      setDownloading(false);
    }
  };

  const planName = s.plan
    ? s.plan.template_name_ar
      ? localName({ name_ar: s.plan.template_name_ar, name_en: s.plan.template_name_en ?? null }, locale)
      : t("plan.custom")
    : null;

  return (
    <div className="space-y-4">
      {live ? (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label={t("totals.paid")} value={formatEGP(totals.paid, locale)} tone="good" hint={t("totals.ofTotal", { total: formatEGP(totals.plan_total, locale) })} />
          <Stat label={t("totals.outstanding")} value={formatEGP(totals.outstanding, locale)} hint={s.fully_paid_at ? (Number(totals.outstanding) > 0 ? t("totals.pricePaid") : t("totals.fullyPaid")) : undefined} />
          <Stat label={t("totals.overdue")} value={formatEGP(totals.overdue, locale)} tone={Number(totals.overdue) > 0 ? "bad" : undefined} hint={Number(totals.penalties_outstanding) > 0 ? t("totals.penalties", { amount: formatEGP(totals.penalties_outstanding, locale) }) : undefined} />
          <Stat
            label={t("totals.nextDue")}
            value={totals.next_due_amount ? formatEGP(totals.next_due_amount, locale) : "—"}
            hint={totals.next_due_date ? formatDate(day(totals.next_due_date), locale) : undefined}
          />
        </div>
      ) : null}

      <Section
        title={t("plan.title")}
        action={
          <>
            {s.can_edit_plan ? (
              <Button variant={s.plan ? "outline" : "default"} size="sm" onClick={() => setDialog("plan")}>
                {s.plan ? <Pencil aria-hidden /> : <CalendarRange aria-hidden />}
                {s.plan ? t("plan.change") : t("plan.choose")}
              </Button>
            ) : null}
            {s.plan ? (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="outline" size="sm" disabled={downloading}><Download aria-hidden />{t("statement.download")}</Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem onSelect={() => void download("ar")}>{t("statement.arabic")}</DropdownMenuItem>
                  <DropdownMenuItem onSelect={() => void download("en")}>{t("statement.english")}</DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            ) : null}
          </>
        }
        flush
      >
        {!s.plan ? (
          <p className="px-5 py-6 text-sm text-muted-foreground">{s.can_edit_plan ? t("plan.noneHint") : t("plan.none")}</p>
        ) : (
          <>
            <p className="px-5 pt-3 text-sm text-muted-foreground">
              {t("plan.summary", {
                name: planName ?? "",
                start: formatDate(day(s.plan.start_date), locale),
                total: formatEGP(s.plan.total_amount, locale),
              })}
              {s.plan.penalty_policy ? ` · ${t("plan.policyFrozen")}` : ""}
            </p>
            <ScheduleTable statement={s} />
          </>
        )}
      </Section>

      {live || s.payments.length ? (
        <Section
          title={t("payments.title")}
          action={
            s.can_record ? (
              <>
                <Button variant="outline" size="sm" onClick={() => setDialog("charge")}><FilePlus2 aria-hidden />{t("charges.add")}</Button>
                <Button size="sm" onClick={() => setDialog("pay")} disabled={Number(totals.outstanding) <= 0}><HandCoins aria-hidden />{t("payment.title")}</Button>
              </>
            ) : null
          }
          flush
        >
          {s.payments.length === 0 ? (
            <p className="px-5 py-6 text-sm text-muted-foreground">{t("payments.none")}</p>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead>{t("fields.receipt")}</TableHead>
                    <TableHead>{t("fields.paidOn")}</TableHead>
                    <TableHead>{t("fields.method")}</TableHead>
                    <TableHead className="text-end">{t("fields.amount")}</TableHead>
                    <TableHead>{t("fields.status")}</TableHead>
                    <TableHead><span className="sr-only">{t("payments.actions")}</span></TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {s.payments.map((p) => (
                    <TableRow key={p.id} className={cn(p.reversed_by_id && "text-muted-foreground")}>
                      <TableCell className="whitespace-nowrap">
                        <span dir="ltr" className={cn("font-medium", p.reversed_by_id && "line-through")}>{p.receipt_number}</span>
                        {p.recorded_by_name ? <p className="text-xs text-muted-foreground">{p.recorded_by_name}</p> : null}
                      </TableCell>
                      <TableCell className="whitespace-nowrap text-sm">{formatDate(day(p.paid_on), locale)}</TableCell>
                      <TableCell className="text-sm">
                        {t(`method.${p.method}`)}
                        {p.cheque_number ? <p className="text-xs text-muted-foreground"><bdi dir="ltr">#{p.cheque_number}</bdi>{p.cheque_bank ? ` · ${p.cheque_bank}` : ""}</p> : null}
                        {p.bank_reference ? <p className="text-xs text-muted-foreground" dir="ltr">{p.bank_reference}</p> : null}
                      </TableCell>
                      <TableCell className={cn("whitespace-nowrap text-end text-sm tabular-nums", Number(p.amount) < 0 && "text-destructive")}>
                        {formatEGP(p.amount, locale)}
                      </TableCell>
                      <TableCell>
                        <div className="flex flex-wrap gap-1">
                          {p.kind !== "receipt" ? <PaymentKindBadge kind={p.kind} /> : null}
                          {p.cheque_status ? <ChequeBadge status={p.cheque_status} /> : null}
                          {p.reversed_by_id ? <span className="text-xs">{t("payments.reversedTag")}</span> : null}
                          {p.reservation_id && !p.contract_id ? <span className="text-xs text-muted-foreground">{t("payments.deposit")}</span> : null}
                        </div>
                      </TableCell>
                      <TableCell className="text-end"><PaymentActions payment={p} /></TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
          {Number(totals.pending_cheques) > 0 || Number(totals.credit) > 0 ? (
            <p className="border-t px-5 py-3 text-xs text-muted-foreground">
              {Number(totals.pending_cheques) > 0 ? t("payments.pendingCheques", { amount: formatEGP(totals.pending_cheques, locale) }) : null}
              {Number(totals.pending_cheques) > 0 && Number(totals.credit) > 0 ? " · " : null}
              {Number(totals.credit) > 0 ? t("payments.credit", { amount: formatEGP(totals.credit, locale) }) : null}
            </p>
          ) : null}
        </Section>
      ) : null}

      {s.charges.length ? (
        <Section title={t("charges.title")} flush>
          <div className="overflow-x-auto">
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>{t("fields.kind")}</TableHead>
                  <TableHead>{t("fields.dueDate")}</TableHead>
                  <TableHead className="text-end">{t("fields.amount")}</TableHead>
                  <TableHead className="text-end">{t("fields.paid")}</TableHead>
                  <TableHead className="text-end">{t("fields.waived")}</TableHead>
                  <TableHead className="text-end">{t("fields.outstanding")}</TableHead>
                  <TableHead>{t("fields.status")}</TableHead>
                  <TableHead><span className="sr-only">{t("payments.actions")}</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {s.charges.map((c) => (
                  <TableRow key={c.id}>
                    <TableCell className="text-sm">
                      {t(`chargeKind.${c.kind}`)}{c.installment_seq ? ` #${c.installment_seq}` : ""}
                      {c.kind === "late_penalty" && c.accrued_through ? (
                        <p className="text-xs text-muted-foreground">{t("charges.accruedThrough", { date: formatDate(day(c.accrued_through), locale) })}</p>
                      ) : c.description ? <p className="text-xs text-muted-foreground">{c.description}</p> : null}
                      {c.waive_reason ? <p className="text-xs text-muted-foreground">{t("charges.waivedBy", { who: c.waived_by_name ?? "—", reason: c.waive_reason })}</p> : null}
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-sm">{formatDate(day(c.due_date), locale)}</TableCell>
                    <TableCell className="text-end text-sm tabular-nums">{formatEGP(c.amount, locale)}</TableCell>
                    <TableCell className="text-end text-sm tabular-nums">{Number(c.paid_amount) ? formatEGP(c.paid_amount, locale) : DASH}</TableCell>
                    <TableCell className="text-end text-sm tabular-nums">{Number(c.waived_amount) ? formatEGP(c.waived_amount, locale) : DASH}</TableCell>
                    <TableCell className="text-end text-sm font-medium tabular-nums">{formatEGP(c.outstanding, locale)}</TableCell>
                    <TableCell><ChargeBadge status={c.status} /></TableCell>
                    <TableCell className="text-end">
                      {s.can_waive && c.status === "open" && Number(c.outstanding) > 0 ? (
                        <Button variant="ghost" size="sm" onClick={() => setWaiving(c)}>{t("charges.waive")}</Button>
                      ) : null}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </Section>
      ) : null}

      {s.can_edit_plan ? <PlanDialog contract={contract} statement={s} open={dialog === "plan"} onOpenChange={(o) => setDialog(o ? "plan" : null)} /> : null}
      <PaymentDialog contractId={s.contract_id} outstanding={totals.outstanding} open={dialog === "pay"} onOpenChange={(o) => setDialog(o ? "pay" : null)} />
      <ChargeDialog contractId={s.contract_id} open={dialog === "charge"} onOpenChange={(o) => setDialog(o ? "charge" : null)} />
      <WaiveDialog charge={waiving} onClose={() => setWaiving(null)} />
    </div>
  );
}

function ScheduleTable({ statement: s }: { statement: Statement }) {
  const t = useTranslations("finance");
  const locale = useLocale() as Locale;
  const tr = t as unknown as (key: string) => string;
  return (
    <div className="mt-2 overflow-x-auto">
      <Table>
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            <TableHead className="w-10">#</TableHead>
            <TableHead>{t("fields.line")}</TableHead>
            <TableHead>{t("fields.dueDate")}</TableHead>
            <TableHead className="text-end">{t("fields.amount")}</TableHead>
            <TableHead className="text-end">{t("fields.paid")}</TableHead>
            <TableHead className="text-end">{t("fields.penalty")}</TableHead>
            <TableHead>{t("fields.status")}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {s.installments.map((i) => (
            <TableRow key={i.id}>
              <TableCell className="text-sm tabular-nums text-muted-foreground">{i.seq}</TableCell>
              <TableCell className="text-sm">{lineLabel(i, tr)}</TableCell>
              <TableCell className={cn("whitespace-nowrap text-sm", i.status === "overdue" && "font-medium text-destructive")}>{formatDate(day(i.due_date), locale)}</TableCell>
              <TableCell className="text-end text-sm tabular-nums">{formatEGP(i.amount, locale)}</TableCell>
              <TableCell className="text-end text-sm tabular-nums">{Number(i.paid_amount) ? formatEGP(i.paid_amount, locale) : DASH}</TableCell>
              <TableCell className="text-end text-sm tabular-nums">{Number(i.penalty_outstanding) ? <span className="text-destructive">{formatEGP(i.penalty_outstanding, locale)}</span> : DASH}</TableCell>
              <TableCell>{s.contract_status === "draft" || s.contract_status === "pending_approval" ? <span className="text-xs text-muted-foreground">{t("plan.notYetDue")}</span> : <InstallmentBadge status={i.status} />}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

// ---------------- choose the plan (unsigned contracts) ----------------

function PlanDialog({ contract, statement, open, onOpenChange }: { contract: ContractDetail; statement: Statement; open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("finance");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const templates = usePlanTemplates({ project_id: contract.project_id ?? undefined, active: true, size: 100 }, open);
  const preview = usePreviewPlan();
  const setPlan = useSetPlan();
  const [templateId, setTemplateId] = useState("");
  const [start, setStart] = useState("");
  const [lines, setLines] = useState<PlanPreviewOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const tr = t as unknown as (key: string) => string;

  useEffect(() => {
    if (!open) return;
    setTemplateId(statement.plan?.template_id ?? "");
    setStart(statement.plan?.start_date ?? contract.contract_date);
    setLines(null);
    setError(null);
  }, [open, statement.plan, contract.contract_date]);

  useEffect(() => {
    const first = templates.data?.items[0];
    if (!open || templateId || !first) return;
    setTemplateId(first.id);
  }, [open, templateId, templates.data]);

  const { mutateAsync: runPreview } = preview;
  useEffect(() => {
    if (!open || !templateId || !start) return;
    let cancelled = false;
    runPreview({ contractId: contract.id, template_id: templateId, start_date: start })
      .then((out) => { if (!cancelled) { setLines(out); setError(null); } })
      .catch((err) => { if (!cancelled) { setLines(null); setError(errorText(err)); } });
    return () => { cancelled = true; };
  }, [open, templateId, start, contract.id, runPreview, errorText]);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!templateId || !start) {
      setError(t("validation.choosePlan"));
      return;
    }
    try {
      await setPlan.mutateAsync({ contractId: contract.id, data: { version: contract.version, template_id: templateId, start_date: start } });
      toast.success(t("plan.saved"));
      onOpenChange(false);
    } catch (err) {
      if (err instanceof ApiError && err.code === "VERSION_CONFLICT") {
        toast.error(errorText(err));
        onOpenChange(false);
        return;
      }
      setError(errorText(err));
    }
  };

  const maintenanceAdded = lines && Number(lines.maintenance) > 0 && Number(contract.maintenance_deposit) === 0;

  return (
    <Dialog open={open} onOpenChange={(next) => !setPlan.isPending && onOpenChange(next)}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{t("plan.dialogTitle", { number: contract.contract_number })}</DialogTitle>
          <DialogDescription>{t("plan.dialogHint")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          {error ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{error}</p> : null}
          <div className="grid gap-4 sm:grid-cols-[2fr_1fr]">
            <Field label={t("fields.template")}>
              {(c) => (
                <Select {...c} value={templateId} onChange={(e) => setTemplateId(e.target.value)} disabled={templates.isLoading}>
                  {!templates.data?.items.length ? <option value="">{t("plan.noTemplates")}</option> : null}
                  {templates.data?.items.map((tpl) => <option key={tpl.id} value={tpl.id}>{localName(tpl, locale)}</option>)}
                </Select>
              )}
            </Field>
            <Field label={t("fields.startDate")}>
              {(c) => <Input {...c} type="date" value={start} onChange={(e) => setStart(e.target.value)} dir="ltr" className="text-start" />}
            </Field>
          </div>
          {lines ? (
            <div className="max-h-72 overflow-y-auto rounded-md border">
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead className="w-10">#</TableHead>
                    <TableHead>{t("fields.line")}</TableHead>
                    <TableHead>{t("fields.dueDate")}</TableHead>
                    <TableHead className="text-end">{t("fields.amount")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {lines.lines.map((ln) => (
                    <TableRow key={ln.seq}>
                      <TableCell className="text-sm tabular-nums text-muted-foreground">{ln.seq}</TableCell>
                      <TableCell className="text-sm">{lineLabel(ln, tr)}</TableCell>
                      <TableCell className="whitespace-nowrap text-sm">{formatDate(day(ln.due_date), locale)}</TableCell>
                      <TableCell className="text-end text-sm tabular-nums">{formatEGP(ln.amount, locale)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          ) : preview.isPending ? <Skeleton className="h-40 w-full" /> : null}
          {lines ? (
            <p className="text-sm">
              <span className="text-muted-foreground">{t("plan.previewTotal")}</span>{" "}
              <span className="font-semibold tabular-nums">{formatEGP(lines.total, locale)}</span>
              {maintenanceAdded ? <span className="block text-xs text-muted-foreground">{t("plan.maintenanceAdded", { amount: formatEGP(lines.maintenance, locale) })}</span> : null}
            </p>
          ) : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={setPlan.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={setPlan.isPending} disabled={!lines}><Wallet aria-hidden />{t("plan.apply")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
