"use client";

import { ArrowLeftRight, Ban, Check, KeyRound, Plus, Search, Star, Trash2, Undo2, Wallet, X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { toast } from "sonner";

import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input, Select, inputClassName } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useCan } from "@/features/auth/use-session";
import { cairoToday, day } from "@/features/finance/ui";
import { useContacts } from "@/features/leads/api";
import { Phone, contactName } from "@/features/leads/ui";
import {
  useCancellationAction,
  useCancellationQuote,
  useCancellationReasons,
  useHandover,
  useRecordRefund,
  useRequestCancellation,
  useRequestTransfer,
  useTransferAction,
  useTransferQuote,
} from "@/features/lifecycle/api";
import { CancellationBadge, TransferBadge, partyNames, useBlockText } from "@/features/lifecycle/ui";
import { useDocuments } from "@/features/sales/api";
import { DASH, Fact, ReasonDialog, formatPct, isMoney, moneyValue } from "@/features/sales/ui";
import { localName } from "@/features/shell/app-shell";
import type { Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import {
  PAYMENT_CHANNELS,
  type CancellationDetail,
  type ContractDetail,
  type ContractLifecycle,
  type DocumentKind,
  type PaymentChannel,
  type TransferOut,
} from "@/lib/api/types";
import { formatDate, formatDateTime, formatEGP } from "@/lib/format";
import { useDebouncedValue } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const round2 = (n: number) => Math.round(n * 100) / 100;

/** Penalty and refund for a % of what was received (mirrors split_refund on the server). */
export function splitRefund(total: number, pct: number): { penalty: number; refund: number } {
  const penalty = Math.min(round2((total * pct) / 100), total);
  return { penalty, refund: round2(total - penalty) };
}

function DocumentSelect({ contractId, kind, value, onChange, open }: { contractId: string; kind: DocumentKind; value: string; onChange: (id: string) => void; open: boolean }) {
  const t = useTranslations("lifecycle");
  const common = useTranslations("common");
  const docs = useDocuments({ contract_id: contractId }, open);
  const options = (docs.data ?? []).filter((d) => d.kind === kind);
  return (
    <Field label={t("fields.document")} optional={common("optional")} hint={options.length ? undefined : t("hints.noDocument")}>
      {(f) => (
        <Select {...f} value={value} onChange={(e) => onChange(e.target.value)} disabled={!options.length}>
          <option value="">{t("hints.documentLater")}</option>
          {options.map((d) => <option key={d.id} value={d.id}>{d.title ?? d.filename}</option>)}
        </Select>
      )}
    </Field>
  );
}

function Notes({ label, value, onChange, required, error }: { label: ReactNode; value: string; onChange: (v: string) => void; required?: boolean; error?: string }) {
  const common = useTranslations("common");
  return (
    <Field label={label} optional={required ? undefined : common("optional")} error={error}>
      {(f) => <textarea {...f} value={value} onChange={(e) => onChange(e.target.value)} rows={2} maxLength={1000} className={cn(inputClassName, "h-auto py-2")} />}
    </Field>
  );
}

function RootError({ message }: { message?: string }) {
  return message ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{message}</p> : null;
}

// ---------------- the header buttons ----------------

type Dialogs = "cancel" | "transfer" | "handover" | null;

export function LifecycleButtons({ contract: c, lifecycle }: { contract: ContractDetail; lifecycle?: ContractLifecycle }) {
  const t = useTranslations("lifecycle");
  const can = useCan();
  const blockText = useBlockText();
  const [dialog, setDialog] = useState<Dialogs>(null);
  if (c.status !== "signed" || !lifecycle) return null;
  const buttons: ReactNode[] = [];
  if (can("contracts:request_transfer")) {
    buttons.push(
      <Button key="transfer" variant="outline" onClick={() => setDialog("transfer")} disabled={!lifecycle.can_request_transfer} title={blockText(lifecycle.transfer_blocked_reason)}>
        <ArrowLeftRight aria-hidden />{t("transfer.request")}
      </Button>,
    );
  }
  if (can("contracts:handover") && !lifecycle.handed_over_at) {
    buttons.push(
      <Button key="handover" variant="outline" onClick={() => setDialog("handover")} disabled={!lifecycle.can_handover} title={blockText(lifecycle.handover_blocked_reason)}>
        <KeyRound aria-hidden />{t("handover.action")}
      </Button>,
    );
  }
  if (can("contracts:request_cancellation") && !lifecycle.handed_over_at) {
    buttons.push(
      <Button key="cancel" variant="outline" className="text-destructive hover:text-destructive" onClick={() => setDialog("cancel")} disabled={!lifecycle.can_request_cancellation} title={blockText(lifecycle.cancellation_blocked_reason)}>
        <Ban aria-hidden />{t("cancellation.request")}
      </Button>,
    );
  }
  return (
    <>
      {buttons}
      <CancelRequestDialog contract={c} open={dialog === "cancel"} onOpenChange={(o) => setDialog(o ? "cancel" : null)} />
      <TransferRequestDialog contract={c} open={dialog === "transfer"} onOpenChange={(o) => setDialog(o ? "transfer" : null)} />
      <HandoverDialog contract={c} open={dialog === "handover"} onOpenChange={(o) => setDialog(o ? "handover" : null)} />
    </>
  );
}

// ---------------- request a cancellation ----------------

function CancelRequestDialog({ contract: c, open, onOpenChange }: { contract: ContractDetail; open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("lifecycle");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const blockText = useBlockText();
  const reasons = useCancellationReasons(false, open);
  const quote = useCancellationQuote(c.id, open);
  const request = useRequestCancellation();
  const [reasonId, setReasonId] = useState("");
  const [notes, setNotes] = useState("");
  const [pct, setPct] = useState("");
  const [doc, setDoc] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!open) return;
    setReasonId("");
    setNotes("");
    setDoc("");
    setErrors({});
  }, [open]);
  useEffect(() => {
    if (open && quote.data) setPct(String(Number(quote.data.penalty_pct)));
  }, [open, quote.data]);

  const q = quote.data;
  const total = q ? Number(q.total_paid) : 0;
  const pctOk = isMoney(pct) && Number(moneyValue(pct)) <= 100;
  const split = pctOk ? splitRefund(total, Number(moneyValue(pct))) : null;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const next: Record<string, string> = {};
    if (!reasonId) next.reason = t("validation.reason");
    if (!pctOk) next.pct = t("validation.pct");
    setErrors(next);
    if (Object.keys(next).length) return;
    try {
      await request.mutateAsync({
        contractId: c.id,
        data: {
          contract_version: c.version,
          reason_id: reasonId,
          reason_notes: notes.trim() || null,
          penalty_pct: moneyValue(pct),
          document_id: doc || null,
        },
      });
      toast.success(t("cancellation.requested", { number: c.contract_number }));
      onOpenChange(false);
    } catch (error) {
      setErrors({ root: errorText(error) });
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !request.isPending && onOpenChange(next)}>
      <DialogContent className="max-h-[92dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("cancellation.requestTitle", { number: c.contract_number })}</DialogTitle>
          <DialogDescription>{t("cancellation.requestHint")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          <RootError message={errors.root} />
          {q?.blocked_reason ? <RootError message={blockText(q.blocked_reason) ?? q.blocked_reason} /> : null}
          <Field label={t("fields.reason")} error={errors.reason}>
            {(f) => (
              <Select {...f} value={reasonId} onChange={(e) => setReasonId(e.target.value)} disabled={reasons.isLoading}>
                <option value="">{t("hints.chooseReason")}</option>
                {(reasons.data ?? []).map((r) => <option key={r.id} value={r.id}>{localName({ name_ar: r.name_ar, name_en: r.name_en }, locale)}</option>)}
              </Select>
            )}
          </Field>
          <Notes label={t("fields.reasonNotes")} value={notes} onChange={setNotes} />
          {q ? (
            <>
              <Field label={t("fields.penaltyPct")} hint={t("hints.penaltyPct")} error={errors.pct}>
                {(f) => <Input {...f} value={pct} onChange={(e) => setPct(e.target.value)} inputMode="decimal" dir="ltr" className="w-32 text-start" />}
              </Field>
              <dl className="divide-y rounded-md border px-3">
                <Fact label={t("fields.totalPaid")}>{formatEGP(q.total_paid, locale)}</Fact>
                <Fact label={t("fields.penalty")}>{split ? formatEGP(split.penalty, locale) : DASH}</Fact>
                <Fact label={t("fields.refund")} strong>{split ? formatEGP(split.refund, locale) : DASH}</Fact>
              </dl>
            </>
          ) : (
            <Skeleton className="h-32 w-full" />
          )}
          <DocumentSelect contractId={c.id} kind="cancellation" value={doc} onChange={setDoc} open={open} />
          <p className="rounded-md bg-warning/10 p-3 text-sm">{t("cancellation.needsApproval")}</p>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={request.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={request.isPending} variant="destructive" disabled={!q || Boolean(q.blocked_reason)}>{t("cancellation.requestConfirm")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------- approve a cancellation ----------------

function ApproveCancellationDialog({ cancellation: x, open, onOpenChange }: { cancellation: CancellationDetail; open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("lifecycle");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const act = useCancellationAction();
  const [mode, setMode] = useState<"pct" | "refund">("pct");
  const [pct, setPct] = useState("");
  const [refund, setRefund] = useState("");
  const [notes, setNotes] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!open) return;
    setMode("pct");
    setPct(String(Number(x.penalty_pct)));
    setRefund(String(Number(x.refund_amount)));
    setNotes("");
    setErrors({});
  }, [open, x]);

  const total = Number(x.total_paid);
  const preview =
    mode === "pct"
      ? isMoney(pct) && Number(moneyValue(pct)) <= 100 ? splitRefund(total, Number(moneyValue(pct))) : null
      : isMoney(refund) && Number(moneyValue(refund)) <= total ? { refund: Number(moneyValue(refund)), penalty: round2(total - Number(moneyValue(refund))) } : null;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!preview) {
      setErrors(mode === "pct" ? { pct: t("validation.pct") } : { refund: t("validation.refund", { max: formatEGP(total, locale) }) });
      return;
    }
    const changedPct = mode === "pct" && Number(moneyValue(pct)) !== Number(x.penalty_pct);
    const changedRefund = mode === "refund" && Number(moneyValue(refund)) !== Number(x.refund_amount);
    try {
      await act.mutateAsync({
        id: x.id,
        action: {
          kind: "approve",
          data: {
            version: x.version,
            penalty_pct: changedPct ? moneyValue(pct) : null,
            refund_amount: changedRefund ? moneyValue(refund) : null,
            notes: notes.trim() || null,
          },
        },
      });
      toast.success(t("cancellation.approved", { number: x.contract_number ?? "" }));
      onOpenChange(false);
    } catch (error) {
      if (error instanceof ApiError && error.code === "VERSION_CONFLICT") {
        toast.error(errorText(error));
        onOpenChange(false);
      } else setErrors({ root: errorText(error) });
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !act.isPending && onOpenChange(next)}>
      <DialogContent className="max-h-[92dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("cancellation.approveTitle", { number: x.contract_number ?? "" })}</DialogTitle>
          <DialogDescription>{t("cancellation.approveHint")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          <RootError message={errors.root} />
          <div role="radiogroup" aria-label={t("fields.deduction")} className="grid grid-cols-2 gap-2">
            {(["pct", "refund"] as const).map((m) => (
              <button
                key={m}
                type="button"
                role="radio"
                aria-checked={mode === m}
                onClick={() => setMode(m)}
                className={cn("rounded-md border px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", mode === m && "border-primary bg-primary/5 font-medium")}
              >
                {t(`cancellation.mode.${m}`)}
              </button>
            ))}
          </div>
          {mode === "pct" ? (
            <Field label={t("fields.penaltyPct")} error={errors.pct}>
              {(f) => <Input {...f} value={pct} onChange={(e) => setPct(e.target.value)} inputMode="decimal" dir="ltr" className="w-32 text-start" />}
            </Field>
          ) : (
            <Field label={t("fields.refund")} error={errors.refund}>
              {(f) => <Input {...f} value={refund} onChange={(e) => setRefund(e.target.value)} inputMode="decimal" dir="ltr" className="w-48 text-start" />}
            </Field>
          )}
          <dl className="divide-y rounded-md border px-3">
            <Fact label={t("fields.totalPaid")}>{formatEGP(x.total_paid, locale)}</Fact>
            <Fact label={t("fields.penalty")}>{preview ? formatEGP(preview.penalty, locale) : DASH}</Fact>
            <Fact label={t("fields.refund")} strong>{preview ? formatEGP(preview.refund, locale) : DASH}</Fact>
          </dl>
          <p className="text-xs text-muted-foreground">{t("cancellation.approveEffects")}</p>
          <Notes label={t("fields.decisionNotes")} value={notes} onChange={setNotes} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={act.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={act.isPending} variant="destructive">{t("cancellation.approveConfirm")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------- pay a refund ----------------

function RefundDialog({ cancellation: x, open, onOpenChange }: { cancellation: CancellationDetail; open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("lifecycle");
  const finance = useTranslations("finance");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const record = useRecordRefund();
  const owed = round2(Number(x.refund_amount) - Number(x.refunded_amount));
  const [amount, setAmount] = useState("");
  const [method, setMethod] = useState<PaymentChannel>("bank_transfer");
  const [paidOn, setPaidOn] = useState("");
  const [chequeNumber, setChequeNumber] = useState("");
  const [chequeBank, setChequeBank] = useState("");
  const [reference, setReference] = useState("");
  const [notes, setNotes] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!open) return;
    setAmount(String(owed));
    setMethod("bank_transfer");
    setPaidOn(cairoToday());
    setChequeNumber("");
    setChequeBank("");
    setReference("");
    setNotes("");
    setErrors({});
  }, [open, owed]);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const next: Record<string, string> = {};
    if (!isMoney(amount, { allowZero: false }) || Number(moneyValue(amount)) > owed) next.amount = t("validation.refund", { max: formatEGP(owed, locale) });
    if (!paidOn) next.paidOn = finance("validation.date");
    else if (paidOn > cairoToday()) next.paidOn = t("validation.notFuture");
    if (method === "cheque" && !chequeNumber.trim()) next.chequeNumber = t("validation.chequeNumber");
    setErrors(next);
    if (Object.keys(next).length) return;
    try {
      await record.mutateAsync({
        id: x.id,
        data: {
          amount: moneyValue(amount),
          method,
          paid_on: paidOn,
          bank_reference: reference.trim() || null,
          cheque_number: method === "cheque" ? chequeNumber.trim() : null,
          cheque_bank: method === "cheque" ? chequeBank.trim() || null : null,
          notes: notes.trim() || null,
        },
      });
      toast.success(t("refund.recorded", { amount: formatEGP(moneyValue(amount), locale) }));
      onOpenChange(false);
    } catch (error) {
      setErrors({ root: errorText(error) });
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !record.isPending && onOpenChange(next)}>
      <DialogContent className="max-h-[92dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("refund.title", { number: x.contract_number ?? "" })}</DialogTitle>
          <DialogDescription>{t("refund.hint", { owed: formatEGP(owed, locale) })}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          <RootError message={errors.root} />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={finance("fields.amount")} error={errors.amount}>
              {(f) => <Input {...f} value={amount} onChange={(e) => setAmount(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" />}
            </Field>
            <Field label={finance("fields.paidOn")} error={errors.paidOn}>
              {(f) => <Input {...f} type="date" value={paidOn} max={cairoToday()} onChange={(e) => setPaidOn(e.target.value)} dir="ltr" className="text-start" />}
            </Field>
            <Field label={finance("fields.method")}>
              {(f) => (
                <Select {...f} value={method} onChange={(e) => setMethod(e.target.value as PaymentChannel)}>
                  {PAYMENT_CHANNELS.map((m) => <option key={m} value={m}>{finance(`method.${m}`)}</option>)}
                </Select>
              )}
            </Field>
            {method === "cheque" ? (
              <>
                <Field label={finance("fields.chequeNumber")} error={errors.chequeNumber}>
                  {(f) => <Input {...f} value={chequeNumber} onChange={(e) => setChequeNumber(e.target.value)} dir="ltr" className="text-start" maxLength={30} />}
                </Field>
                <Field label={finance("fields.chequeBank")} optional={common("optional")}>
                  {(f) => <Input {...f} value={chequeBank} onChange={(e) => setChequeBank(e.target.value)} maxLength={100} />}
                </Field>
              </>
            ) : (
              <Field label={finance("fields.reference")} optional={common("optional")}>
                {(f) => <Input {...f} value={reference} onChange={(e) => setReference(e.target.value)} dir="ltr" className="text-start" maxLength={100} />}
              </Field>
            )}
          </div>
          <Notes label={finance("fields.notes")} value={notes} onChange={setNotes} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={record.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={record.isPending}><Wallet aria-hidden />{t("refund.confirm")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------- request a transfer ----------------

interface BuyerRow { contact_id: string; name: string; share: string }

function TransferRequestDialog({ contract: c, open, onOpenChange }: { contract: ContractDetail; open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("lifecycle");
  const sales = useTranslations("sales");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const blockText = useBlockText();
  const quote = useTransferQuote(c.id, open);
  const request = useRequestTransfer();
  const [rows, setRows] = useState<BuyerRow[]>([]);
  const [search, setSearch] = useState("");
  const q = useDebouncedValue(search);
  const contacts = useContacts({ q, size: 5 }, open && q.trim().length >= 2);
  const [effective, setEffective] = useState("");
  const [fee, setFee] = useState("");
  const [notes, setNotes] = useState("");
  const [doc, setDoc] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!open) return;
    setRows([]);
    setSearch("");
    setEffective(cairoToday());
    setNotes("");
    setDoc("");
    setErrors({});
  }, [open]);
  useEffect(() => {
    if (open && quote.data) setFee(String(Number(quote.data.transfer_fee)));
  }, [open, quote.data]);

  const total = useMemo(() => rows.reduce((sum, r) => sum + (Number(r.share) || 0), 0), [rows]);
  const totalOk = Math.abs(total - 100) < 0.005;
  const current = new Set(c.parties.filter((p) => !p.valid_to).map((p) => p.contact_id));
  const qd = quote.data;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const next: Record<string, string> = {};
    if (!rows.length) next.parties = t("validation.buyers");
    else if (rows.some((r) => !(Number(r.share) > 0)) || !totalOk) next.parties = sales("validation.shares");
    if (!effective) next.effective = t("validation.date");
    else if (effective > cairoToday()) next.effective = t("validation.notFuture");
    else if (effective < c.contract_date) next.effective = t("validation.beforeContract");
    if (!isMoney(fee)) next.fee = sales("validation.amount");
    setErrors(next);
    if (Object.keys(next).length) return;
    try {
      await request.mutateAsync({
        contractId: c.id,
        data: {
          contract_version: c.version,
          parties: rows.map((r) => ({ contact_id: r.contact_id, share_pct: r.share })),
          effective_date: effective,
          transfer_fee: qd && Number(moneyValue(fee)) === Number(qd.transfer_fee) ? null : moneyValue(fee),
          document_id: doc || null,
          notes: notes.trim() || null,
        },
      });
      toast.success(t("transfer.requested", { number: c.contract_number }));
      onOpenChange(false);
    } catch (error) {
      setErrors({ root: errorText(error) });
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !request.isPending && onOpenChange(next)}>
      <DialogContent className="max-h-[92dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("transfer.requestTitle", { number: c.contract_number })}</DialogTitle>
          <DialogDescription>{t("transfer.requestHint")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          <RootError message={errors.root} />
          {qd?.blocked_reason ? <RootError message={blockText(qd.blocked_reason) ?? qd.blocked_reason} /> : null}
          <div className="space-y-2">
            <p className="text-sm font-medium">{t("fields.newBuyers")}</p>
            {rows.length ? (
              <ul className="space-y-2">
                {rows.map((r, i) => (
                  <li key={r.contact_id} className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate text-sm font-medium">
                      {i === 0 ? <Star className="me-1 inline size-3.5 fill-current" aria-label={sales("contract.primary")} /> : null}
                      {r.name}
                    </span>
                    <div className="relative w-28">
                      <Input
                        value={r.share}
                        onChange={(e) => setRows((all) => all.map((x, j) => (j === i ? { ...x, share: e.target.value } : x)))}
                        inputMode="decimal"
                        dir="ltr"
                        className="pe-7 text-start"
                        aria-label={sales("contract.shareOf", { name: r.name })}
                      />
                      <span className="pointer-events-none absolute end-3 top-1/2 -translate-y-1/2 text-sm text-muted-foreground">%</span>
                    </div>
                    <Button type="button" variant="ghost" size="icon" onClick={() => setRows((all) => all.filter((_, j) => j !== i))} aria-label={sales("contract.removeParty", { name: r.name })}>
                      <Trash2 aria-hidden />
                    </Button>
                  </li>
                ))}
              </ul>
            ) : null}
            {rows.length ? (
              <p className={cn("text-sm tabular-nums", totalOk ? "text-muted-foreground" : "text-destructive")}>{sales("contract.sharesTotal", { total: formatPct(total.toFixed(2), locale) })}</p>
            ) : null}
            {errors.parties ? <p className="text-sm text-destructive" role="alert">{errors.parties}</p> : null}
            <div className="relative">
              <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
              <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={sales("contract.searchContact")} aria-label={sales("contract.searchContact")} className="ps-9" />
            </div>
            {contacts.data?.items
              .filter((x) => !rows.some((r) => r.contact_id === x.id))
              .map((x) => (
                <button
                  key={x.id}
                  type="button"
                  onClick={() => {
                    setRows((all) => [...all, { contact_id: x.id, name: contactName(x, locale), share: all.length ? "0" : "100" }]);
                    setSearch("");
                  }}
                  className="flex w-full items-center justify-between gap-2 rounded-md border px-3 py-2 text-start text-sm hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <span className="font-medium">
                    {contactName(x, locale)}
                    {current.has(x.id) ? <span className="ms-1 text-xs font-normal text-muted-foreground">({t("transfer.currentBuyer")})</span> : null}
                  </span>
                  <span className="inline-flex items-center gap-2 text-xs text-muted-foreground"><Phone value={x.primary_phone} /><Plus className="size-4" aria-hidden /></span>
                </button>
              ))}
            <p className="text-xs text-muted-foreground">{t("hints.newContact")}</p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.effectiveDate")} error={errors.effective}>
              {(f) => <Input {...f} type="date" value={effective} min={c.contract_date} max={cairoToday()} onChange={(e) => setEffective(e.target.value)} dir="ltr" className="text-start" />}
            </Field>
            <Field
              label={t("fields.transferFee")}
              error={errors.fee}
              hint={qd ? (qd.fee_mode === "pct" ? t("hints.feePct", { pct: formatPct(qd.fee_value, locale) }) : t("hints.feeFixed")) : undefined}
            >
              {(f) => <Input {...f} value={fee} onChange={(e) => setFee(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" />}
            </Field>
          </div>
          {qd ? (
            <dl className="divide-y rounded-md border px-3">
              <Fact label={t("fields.remainingBalance")}>{formatEGP(qd.remaining_balance, locale)}</Fact>
              {Number(qd.overdue_amount) > 0 ? <Fact label={t("fields.overdue")}><span className="text-destructive">{formatEGP(qd.overdue_amount, locale)}</span></Fact> : null}
            </dl>
          ) : (
            <Skeleton className="h-16 w-full" />
          )}
          <DocumentSelect contractId={c.id} kind="transfer" value={doc} onChange={setDoc} open={open} />
          <Notes label={t("fields.notes")} value={notes} onChange={setNotes} />
          <p className="rounded-md bg-warning/10 p-3 text-sm">{t("transfer.needsApproval")}</p>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={request.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={request.isPending} disabled={!qd || Boolean(qd.blocked_reason)}><ArrowLeftRight aria-hidden />{t("transfer.requestConfirm")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------- handover ----------------

function HandoverDialog({ contract: c, open, onOpenChange }: { contract: ContractDetail; open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("lifecycle");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const handover = useHandover();
  const signedOn = c.signed_at ? new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Cairo" }).format(new Date(c.signed_at)) : c.contract_date;
  const [when, setWhen] = useState("");
  const [doc, setDoc] = useState("");
  const [notes, setNotes] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!open) return;
    setWhen(cairoToday());
    setDoc("");
    setNotes("");
    setErrors({});
  }, [open]);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!when || when > cairoToday() || when < signedOn) {
      setErrors({ when: t("validation.handoverDate") });
      return;
    }
    try {
      await handover.mutateAsync({ contractId: c.id, data: { contract_version: c.version, handed_over_on: when, document_id: doc || null, notes: notes.trim() || null } });
      toast.success(t("handover.done", { unit: c.unit_code ?? "" }));
      onOpenChange(false);
    } catch (error) {
      setErrors({ root: errorText(error) });
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !handover.isPending && onOpenChange(next)}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("handover.title", { unit: c.unit_code ?? "" })}</DialogTitle>
          <DialogDescription>{t("handover.hint")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          <RootError message={errors.root} />
          <Field label={t("fields.handedOverOn")} error={errors.when}>
            {(f) => <Input {...f} type="date" value={when} min={signedOn} max={cairoToday()} onChange={(e) => setWhen(e.target.value)} dir="ltr" className="text-start" />}
          </Field>
          <DocumentSelect contractId={c.id} kind="handover" value={doc} onChange={setDoc} open={open} />
          <Notes label={t("fields.notes")} value={notes} onChange={setNotes} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={handover.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={handover.isPending}><KeyRound aria-hidden />{t("handover.confirm")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------- the panel on the contract page ----------------

function Section({ title, action, children }: { title: ReactNode; action?: ReactNode; children: ReactNode }) {
  return (
    <Card className="p-5">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="font-semibold">{title}</h2>
        {action}
      </div>
      {children}
    </Card>
  );
}

type CancelDialog = "approve" | "reject" | "withdraw" | "refund" | null;

function CancellationCard({ cancellation: x }: { cancellation: CancellationDetail }) {
  const t = useTranslations("lifecycle");
  const finance = useTranslations("finance");
  const locale = useLocale() as Locale;
  const act = useCancellationAction();
  const [dialog, setDialog] = useState<CancelDialog>(null);
  const reason = localName({ name_ar: x.reason_name_ar ?? "—", name_en: x.reason_name_en }, locale);
  const owed = round2(Number(x.refund_amount) - Number(x.refunded_amount));
  return (
    <Section title={t("cancellation.cardTitle")} action={<CancellationBadge status={x.status} />}>
      <dl className="divide-y">
        <Fact label={t("fields.reason")}>{reason}</Fact>
        <Fact label={t("fields.totalPaid")}>{formatEGP(x.total_paid, locale)}</Fact>
        <Fact label={t("fields.penalty")}>
          {formatEGP(x.penalty_amount, locale)} <span className="text-muted-foreground">({formatPct(x.penalty_pct, locale)})</span>
        </Fact>
        <Fact label={t("fields.refund")} strong>{formatEGP(x.refund_amount, locale)}</Fact>
        {x.status !== "pending_approval" ? (
          <Fact label={t("fields.refunded")}>
            {formatEGP(x.refunded_amount, locale)}
            {owed > 0 ? <span className="text-warning"> · {t("cancellation.owed", { amount: formatEGP(owed, locale) })}</span> : null}
          </Fact>
        ) : null}
      </dl>
      {x.reason_notes ? <p className="mt-3 whitespace-pre-line rounded-md bg-muted/40 p-3 text-sm">{x.reason_notes}</p> : null}
      <p className="mt-3 text-xs text-muted-foreground">{t("requestedBy", { who: x.requested_by_name ?? "—", when: formatDateTime(x.requested_at, locale) })}</p>
      {x.decided_at ? (
        <p className="text-xs text-muted-foreground">
          {t("decidedBy", { who: x.decided_by_name ?? "—", when: formatDateTime(x.decided_at, locale) })}
          {x.decision_notes ? ` — ${x.decision_notes}` : ""}
        </p>
      ) : null}
      {x.status === "pending_approval" && !x.can_decide && !x.can_withdraw ? <p className="mt-3 rounded-md bg-warning/10 p-3 text-sm">{t("cancellation.awaiting")}</p> : null}
      {x.refunds.length ? (
        <div className="mt-4 space-y-2">
          <h3 className="text-sm font-medium">{t("refund.listTitle")}</h3>
          <ul className="divide-y rounded-md border">
            {x.refunds.map((r) => (
              <li key={r.id} className={cn("flex items-center justify-between gap-3 px-3 py-2 text-sm", r.reversed_by_id && "text-muted-foreground line-through")}>
                <span>
                  <bdi dir="ltr" className="font-medium">{r.receipt_number}</bdi>
                  <span className="text-muted-foreground"> · {formatDate(day(r.paid_on), locale)} · {finance(`method.${r.method}`)}{r.cheque_number ? ` ${r.cheque_number}` : ""}</span>
                </span>
                <span className="tabular-nums">{formatEGP(Math.abs(Number(r.amount)), locale)}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {x.can_decide || x.can_withdraw || x.can_refund ? (
        <div className="mt-4 flex flex-wrap gap-2">
          {x.can_decide ? <Button size="sm" variant="destructive" onClick={() => setDialog("approve")}><Check aria-hidden />{t("cancellation.approve")}</Button> : null}
          {x.can_decide ? <Button size="sm" variant="outline" onClick={() => setDialog("reject")}><X aria-hidden />{t("reject")}</Button> : null}
          {x.can_withdraw ? <Button size="sm" variant="ghost" onClick={() => setDialog("withdraw")}><Undo2 aria-hidden />{t("withdraw")}</Button> : null}
          {x.can_refund && owed > 0 ? <Button size="sm" onClick={() => setDialog("refund")}><Wallet aria-hidden />{t("refund.action")}</Button> : null}
        </div>
      ) : null}
      <ApproveCancellationDialog cancellation={x} open={dialog === "approve"} onOpenChange={(o) => setDialog(o ? "approve" : null)} />
      <RefundDialog cancellation={x} open={dialog === "refund"} onOpenChange={(o) => setDialog(o ? "refund" : null)} />
      <ReasonDialog
        open={dialog === "reject" || dialog === "withdraw"}
        onOpenChange={(o) => !o && setDialog(null)}
        title={dialog === "reject" ? t("cancellation.rejectTitle", { number: x.contract_number ?? "" }) : t("cancellation.withdrawTitle", { number: x.contract_number ?? "" })}
        description={dialog === "reject" ? t("cancellation.rejectHint") : t("cancellation.withdrawHint")}
        confirmLabel={dialog === "reject" ? t("reject") : t("withdraw")}
        label={dialog === "reject" ? undefined : t("fields.notes")}
        required={dialog === "reject"}
        onConfirm={async (text) => {
          if (dialog === "reject") {
            await act.mutateAsync({ id: x.id, action: { kind: "reject", data: { version: x.version, notes: text } } });
            toast.success(t("cancellation.rejected", { number: x.contract_number ?? "" }));
          } else {
            await act.mutateAsync({ id: x.id, action: { kind: "withdraw", data: { version: x.version, reason: text || null } } });
            toast.success(t("cancellation.withdrawn", { number: x.contract_number ?? "" }));
          }
        }}
      />
    </Section>
  );
}

function TransferItem({ transfer: tr, onAction }: { transfer: TransferOut; onAction: (kind: "approve" | "reject" | "withdraw") => void }) {
  const t = useTranslations("lifecycle");
  const locale = useLocale() as Locale;
  return (
    <li className="space-y-1.5 py-3 text-sm first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-medium" dir="ltr">{tr.transfer_number}</span>
        <TransferBadge status={tr.status} />
      </div>
      <p>
        <span className="text-muted-foreground">{partyNames(tr.from_parties, locale)}</span>
        <span aria-hidden> {locale === "ar" ? "←" : "→"} </span>
        <span className="sr-only">{t("transfer.to")}</span>
        <span className="font-medium">{partyNames(tr.to_parties, locale)}</span>
      </p>
      <p className="text-xs text-muted-foreground">
        {t("transfer.summary", { date: formatDate(day(tr.effective_date), locale), fee: formatEGP(tr.transfer_fee, locale), balance: formatEGP(tr.remaining_balance, locale) })}
      </p>
      <p className="text-xs text-muted-foreground">{t("requestedBy", { who: tr.requested_by_name ?? "—", when: formatDateTime(tr.requested_at, locale) })}</p>
      {tr.notes ? <p className="whitespace-pre-line rounded-md bg-muted/40 p-2 text-xs">{tr.notes}</p> : null}
      {tr.decided_at ? (
        <p className="text-xs text-muted-foreground">
          {t("decidedBy", { who: tr.decided_by_name ?? "—", when: formatDateTime(tr.decided_at, locale) })}
          {tr.decision_notes ? ` — ${tr.decision_notes}` : ""}
        </p>
      ) : null}
      {tr.status === "pending_approval" && !tr.can_decide && !tr.can_withdraw ? <p className="text-xs text-warning">{t("transfer.awaiting")}</p> : null}
      {tr.can_decide || tr.can_withdraw ? (
        <div className="flex flex-wrap gap-2 pt-1">
          {tr.can_decide ? <Button size="sm" onClick={() => onAction("approve")}><Check aria-hidden />{t("transfer.approve")}</Button> : null}
          {tr.can_decide ? <Button size="sm" variant="outline" onClick={() => onAction("reject")}><X aria-hidden />{t("reject")}</Button> : null}
          {tr.can_withdraw ? <Button size="sm" variant="ghost" onClick={() => onAction("withdraw")}><Undo2 aria-hidden />{t("withdraw")}</Button> : null}
        </div>
      ) : null}
    </li>
  );
}

export function TransfersCard({ transfers }: { transfers: TransferOut[] }) {
  const t = useTranslations("lifecycle");
  const locale = useLocale() as Locale;
  const act = useTransferAction();
  const [deciding, setDeciding] = useState<{ transfer: TransferOut; kind: "approve" | "reject" | "withdraw" } | null>(null);
  const kind = deciding?.kind;
  const number = deciding?.transfer.transfer_number ?? "";
  return (
    <Section title={t("transfer.cardTitle")}>
      <ul className="divide-y">
        {transfers.map((tr) => <TransferItem key={tr.id} transfer={tr} onAction={(k) => setDeciding({ transfer: tr, kind: k })} />)}
      </ul>
      <ReasonDialog
        open={deciding !== null}
        onOpenChange={(o) => !o && setDeciding(null)}
        title={kind ? t(`transfer.titles.${kind}`, { number }) : ""}
        description={
          kind === "approve" && deciding
            ? t("transfer.hints.approve", { buyers: partyNames(deciding.transfer.to_parties, locale), fee: formatEGP(deciding.transfer.transfer_fee, locale) })
            : kind
              ? t(`transfer.hints.${kind}`)
              : ""
        }
        confirmLabel={kind === "approve" ? t("transfer.approve") : kind === "reject" ? t("reject") : t("withdraw")}
        label={kind === "reject" ? undefined : t("fields.notes")}
        required={kind === "reject"}
        onConfirm={async (notes) => {
          if (!deciding) return;
          await act.mutateAsync({ id: deciding.transfer.id, kind: deciding.kind, version: deciding.transfer.version, notes });
          toast.success(t(`transfer.done.${deciding.kind}`, { number }));
        }}
      />
    </Section>
  );
}

export function LifecyclePanel({ lifecycle: l }: { lifecycle: ContractLifecycle }) {
  const t = useTranslations("lifecycle");
  const locale = useLocale() as Locale;
  const past = l.past_cancellations;
  return (
    <>
      {l.cancellation ? <CancellationCard cancellation={l.cancellation} /> : null}
      {l.handed_over_at ? (
        <Section title={t("handover.cardTitle")} action={<KeyRound className="size-4 text-emerald-600" aria-hidden />}>
          <dl className="divide-y">
            <Fact label={t("fields.handedOverOn")}>{formatDate(l.handed_over_at, locale)}</Fact>
            <Fact label={t("fields.handedOverBy")}>{l.handed_over_by_name ?? DASH}</Fact>
            <Fact label={t("fields.fullyPaid")}>{l.fully_paid_at ? formatDate(l.fully_paid_at, locale) : t("handover.notFullyPaid")}</Fact>
          </dl>
          {l.handover_notes ? <p className="mt-3 whitespace-pre-line rounded-md bg-muted/40 p-3 text-sm">{l.handover_notes}</p> : null}
        </Section>
      ) : null}
      {l.transfers.length ? <TransfersCard transfers={l.transfers} /> : null}
      {past.length ? (
        <Section title={t("cancellation.pastTitle")}>
          <ul className="divide-y">
            {past.map((x) => (
              <li key={x.id} className="space-y-1 py-2 text-sm first:pt-0 last:pb-0">
                <div className="flex items-center justify-between gap-2">
                  <span>{localName({ name_ar: x.reason_name_ar ?? "—", name_en: x.reason_name_en }, locale)}</span>
                  <CancellationBadge status={x.status} />
                </div>
                <p className="text-xs text-muted-foreground">{t("requestedBy", { who: x.requested_by_name ?? "—", when: formatDateTime(x.requested_at, locale) })}</p>
                {x.decision_notes ? <p className="text-xs">{x.decision_notes}</p> : null}
              </li>
            ))}
          </ul>
        </Section>
      ) : null}
    </>
  );
}
