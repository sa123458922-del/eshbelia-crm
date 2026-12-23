"use client";

import { MoreHorizontal } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Field } from "@/components/ui/field";
import { Input, Select, inputClassName } from "@/components/ui/input";
import { useCan } from "@/features/auth/use-session";
import {
  useAddCharge,
  useChequeAction,
  useRecordPayment,
  useRefundDeposit,
  useReversePayment,
  useWaiveCharge,
} from "@/features/finance/api";
import { cairoToday } from "@/features/finance/ui";
import { ReasonDialog, isMoney, moneyValue } from "@/features/sales/ui";
import type { Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import { PAYMENT_CHANNELS, type ChargeOut, type PaymentChannel, type PaymentOut, type ReservationOut } from "@/lib/api/types";
import { formatEGP } from "@/lib/format";
import { cn } from "@/lib/utils";

type Errors = Record<string, string>;

function RootError({ message }: { message?: string }) {
  return message ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{message}</p> : null;
}

/** "Max 1,010,400 EGP" for PAYMENT_TOO_LARGE / REFUND_TOO_LARGE / WAIVE_TOO_LARGE. */
function useLimitText() {
  const t = useTranslations("finance");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  return (error: unknown): string => {
    if (error instanceof ApiError && typeof error.problem.max === "string") {
      return t("validation.max", { max: formatEGP(error.problem.max, locale) });
    }
    return errorText(error);
  };
}

// ---------------- record a payment ----------------

export function PaymentDialog({
  contractId,
  outstanding,
  open,
  onOpenChange,
}: {
  contractId: string;
  outstanding: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("finance");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const limitText = useLimitText();
  const record = useRecordPayment();
  const [amount, setAmount] = useState("");
  const [method, setMethod] = useState<PaymentChannel>("cash");
  const [paidOn, setPaidOn] = useState("");
  const [reference, setReference] = useState("");
  const [chequeNo, setChequeNo] = useState("");
  const [chequeBank, setChequeBank] = useState("");
  const [chequeDue, setChequeDue] = useState("");
  const [notes, setNotes] = useState("");
  const [errors, setErrors] = useState<Errors>({});

  useEffect(() => {
    if (!open) return;
    setAmount("");
    setMethod("cash");
    setPaidOn(cairoToday());
    setReference("");
    setChequeNo("");
    setChequeBank("");
    setChequeDue("");
    setNotes("");
    setErrors({});
  }, [open]);

  const cheque = method === "cheque";
  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const next: Errors = {};
    if (!isMoney(amount, { allowZero: false })) next.amount = t("validation.amount");
    else if (Number(moneyValue(amount)) > Number(outstanding)) next.amount = t("validation.max", { max: formatEGP(outstanding, locale) });
    if (!paidOn) next.paidOn = t("validation.date");
    else if (paidOn > cairoToday()) next.paidOn = t("validation.future");
    if (cheque && !chequeNo.trim()) next.chequeNo = t("validation.chequeNumber");
    setErrors(next);
    if (Object.keys(next).length) return;
    try {
      const out = await record.mutateAsync({
        contractId,
        data: {
          amount: moneyValue(amount),
          method,
          paid_on: paidOn,
          bank_reference: reference.trim() || null,
          cheque_number: cheque ? chequeNo.trim() : null,
          cheque_bank: cheque ? chequeBank.trim() || null : null,
          cheque_due_date: cheque ? chequeDue || null : null,
          notes: notes.trim() || null,
        },
      });
      toast.success(
        out.cheque_status === "pending"
          ? t("payment.chequeRecorded", { number: out.receipt_number })
          : t("payment.recorded", { number: out.receipt_number, amount: formatEGP(out.amount, locale) }),
      );
      onOpenChange(false);
    } catch (error) {
      if (error instanceof ApiError && error.code === "PAYMENT_TOO_LARGE") setErrors({ amount: limitText(error) });
      else setErrors({ root: limitText(error) });
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !record.isPending && onOpenChange(next)}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("payment.title")}</DialogTitle>
          <DialogDescription>{t("payment.hint", { owed: formatEGP(outstanding, locale) })}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          <RootError message={errors.root} />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.amount")} error={errors.amount}>
              {(c) => <Input {...c} value={amount} onChange={(e) => setAmount(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" autoFocus />}
            </Field>
            <Field label={t("fields.method")}>
              {(c) => (
                <Select {...c} value={method} onChange={(e) => setMethod(e.target.value as PaymentChannel)}>
                  {PAYMENT_CHANNELS.map((m) => <option key={m} value={m}>{t(`method.${m}`)}</option>)}
                </Select>
              )}
            </Field>
            <Field label={cheque ? t("fields.receivedOn") : t("fields.paidOn")} error={errors.paidOn}>
              {(c) => <Input {...c} type="date" value={paidOn} max={cairoToday()} onChange={(e) => setPaidOn(e.target.value)} dir="ltr" className="text-start" />}
            </Field>
            {cheque ? (
              <Field label={t("fields.chequeNumber")} error={errors.chequeNo}>
                {(c) => <Input {...c} value={chequeNo} onChange={(e) => setChequeNo(e.target.value)} dir="ltr" className="text-start" maxLength={40} />}
              </Field>
            ) : method !== "cash" ? (
              <Field label={t("fields.reference")} optional={common("optional")}>
                {(c) => <Input {...c} value={reference} onChange={(e) => setReference(e.target.value)} dir="ltr" className="text-start" maxLength={80} />}
              </Field>
            ) : null}
            {cheque ? (
              <>
                <Field label={t("fields.chequeBank")} optional={common("optional")}>
                  {(c) => <Input {...c} value={chequeBank} onChange={(e) => setChequeBank(e.target.value)} maxLength={80} />}
                </Field>
                <Field label={t("fields.chequeDue")} optional={common("optional")}>
                  {(c) => <Input {...c} type="date" value={chequeDue} onChange={(e) => setChequeDue(e.target.value)} dir="ltr" className="text-start" />}
                </Field>
              </>
            ) : null}
          </div>
          {cheque ? <p className="text-xs text-muted-foreground">{t("payment.chequeHint")}</p> : null}
          <Field label={t("fields.notes")} optional={common("optional")}>
            {(c) => <textarea {...c} value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={500} className={cn(inputClassName, "h-auto py-2")} />}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={record.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={record.isPending}>{t("payment.submit")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------- payment row actions ----------------

export function PaymentActions({ payment }: { payment: PaymentOut }) {
  const t = useTranslations("finance");
  const can = useCan();
  const reverse = useReversePayment();
  const [dialog, setDialog] = useState<"reverse" | "clear" | "bounce" | null>(null);
  const pendingCheque = payment.cheque_status === "pending";
  const canReverse =
    can("payments:reverse") && payment.kind !== "reversal" && !payment.reversed_by_id && !pendingCheque && payment.cheque_status !== "bounced";
  const canCheque = can("payments:record") && pendingCheque;
  if (!canReverse && !canCheque) return null;

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon" aria-label={t("payments.actionsFor", { number: payment.receipt_number })}><MoreHorizontal aria-hidden /></Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {canCheque ? <DropdownMenuItem onSelect={() => setDialog("clear")}>{t("cheque.clear")}</DropdownMenuItem> : null}
          {canCheque ? <DropdownMenuItem onSelect={() => setDialog("bounce")} className="text-destructive focus:text-destructive">{t("cheque.bounce")}</DropdownMenuItem> : null}
          {canReverse ? <DropdownMenuItem onSelect={() => setDialog("reverse")} className="text-destructive focus:text-destructive">{t("payments.reverse")}</DropdownMenuItem> : null}
        </DropdownMenuContent>
      </DropdownMenu>
      <ReasonDialog
        open={dialog === "reverse"}
        onOpenChange={(open) => !open && setDialog(null)}
        title={t("payments.reverseTitle", { number: payment.receipt_number })}
        description={t("payments.reverseHint")}
        confirmLabel={t("payments.reverseConfirm")}
        required
        destructive
        onConfirm={async (reason) => {
          const out = await reverse.mutateAsync({ id: payment.id, version: payment.version, reason });
          toast.success(t("payments.reversed", { number: out.receipt_number }));
        }}
      />
      {dialog === "clear" || dialog === "bounce" ? (
        <ChequeDialog payment={payment} action={dialog} onClose={() => setDialog(null)} />
      ) : null}
    </>
  );
}

function ChequeDialog({ payment, action, onClose }: { payment: PaymentOut; action: "clear" | "bounce"; onClose: () => void }) {
  const t = useTranslations("finance");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const run = useChequeAction();
  const [on, setOn] = useState(cairoToday());
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!on || on > cairoToday()) {
      setError(t("validation.future"));
      return;
    }
    try {
      await run.mutateAsync({ id: payment.id, version: payment.version, action, on, reason: reason.trim() || undefined });
      toast.success(action === "clear" ? t("cheque.cleared", { number: payment.cheque_number ?? "" }) : t("cheque.bounced", { number: payment.cheque_number ?? "" }));
      onClose();
    } catch (err) {
      setError(errorText(err));
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !run.isPending && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{action === "clear" ? t("cheque.clearTitle", { number: payment.cheque_number ?? "" }) : t("cheque.bounceTitle", { number: payment.cheque_number ?? "" })}</DialogTitle>
          <DialogDescription>{action === "clear" ? t("cheque.clearHint") : t("cheque.bounceHint")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          <RootError message={error ?? undefined} />
          <Field label={action === "clear" ? t("fields.clearedOn") : t("fields.bouncedOn")}>
            {(c) => <Input {...c} type="date" value={on} min={payment.paid_on} max={cairoToday()} onChange={(e) => setOn(e.target.value)} dir="ltr" className="text-start" />}
          </Field>
          <Field label={t("fields.note")} optional={common("optional")}>
            {(c) => <Input {...c} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300} />}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={run.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={run.isPending} variant={action === "bounce" ? "destructive" : "default"}>
              {action === "clear" ? t("cheque.clear") : t("cheque.bounce")}
            </SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------- waive a charge ----------------

export function WaiveDialog({ charge, onClose }: { charge: ChargeOut | null; onClose: () => void }) {
  const t = useTranslations("finance");
  const locale = useLocale() as Locale;
  const common = useTranslations("common");
  const limitText = useLimitText();
  const waive = useWaiveCharge();
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<Errors>({});

  useEffect(() => {
    if (!charge) return;
    setAmount(String(Number(charge.outstanding)));
    setReason("");
    setErrors({});
  }, [charge]);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!charge) return;
    const next: Errors = {};
    if (!isMoney(amount, { allowZero: false })) next.amount = t("validation.amount");
    else if (Number(moneyValue(amount)) > Number(charge.outstanding)) next.amount = t("validation.max", { max: formatEGP(charge.outstanding, locale) });
    if (!reason.trim()) next.reason = t("validation.reason");
    setErrors(next);
    if (Object.keys(next).length) return;
    try {
      await waive.mutateAsync({ id: charge.id, version: charge.version, amount: moneyValue(amount), reason: reason.trim() });
      toast.success(t("charges.waived", { amount: formatEGP(moneyValue(amount), locale) }));
      onClose();
    } catch (error) {
      setErrors({ root: limitText(error) });
    }
  };

  return (
    <Dialog open={charge !== null} onOpenChange={(open) => !open && !waive.isPending && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("charges.waiveTitle")}</DialogTitle>
          <DialogDescription>{charge?.kind === "late_penalty" ? t("charges.waivePenaltyHint") : t("charges.waiveHint")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          <RootError message={errors.root} />
          <Field label={t("fields.amount")} hint={charge ? t("charges.owed", { amount: formatEGP(charge.outstanding, locale) }) : undefined} error={errors.amount}>
            {(c) => <Input {...c} value={amount} onChange={(e) => setAmount(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" />}
          </Field>
          <Field label={t("fields.reason")} error={errors.reason}>
            {(c) => <textarea {...c} value={reason} onChange={(e) => setReason(e.target.value)} rows={3} maxLength={300} className={cn(inputClassName, "h-auto py-2")} />}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={waive.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={waive.isPending}>{t("charges.waive")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------- add a charge ----------------

export function ChargeDialog({ contractId, open, onOpenChange }: { contractId: string; open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("finance");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const add = useAddCharge();
  const [kind, setKind] = useState<"admin_fee" | "other">("admin_fee");
  const [amount, setAmount] = useState("");
  const [due, setDue] = useState("");
  const [description, setDescription] = useState("");
  const [errors, setErrors] = useState<Errors>({});

  useEffect(() => {
    if (!open) return;
    setKind("admin_fee");
    setAmount("");
    setDue(cairoToday());
    setDescription("");
    setErrors({});
  }, [open]);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const next: Errors = {};
    if (!isMoney(amount, { allowZero: false })) next.amount = t("validation.amount");
    if (!due) next.due = t("validation.date");
    if (!description.trim()) next.description = t("validation.description");
    setErrors(next);
    if (Object.keys(next).length) return;
    try {
      await add.mutateAsync({ contractId, data: { kind, amount: moneyValue(amount), due_date: due, description: description.trim() } });
      toast.success(t("charges.added"));
      onOpenChange(false);
    } catch (error) {
      setErrors({ root: errorText(error) });
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !add.isPending && onOpenChange(next)}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("charges.addTitle")}</DialogTitle>
          <DialogDescription>{t("charges.addHint")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          <RootError message={errors.root} />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.kind")}>
              {(c) => (
                <Select {...c} value={kind} onChange={(e) => setKind(e.target.value as "admin_fee" | "other")}>
                  <option value="admin_fee">{t("chargeKind.admin_fee")}</option>
                  <option value="other">{t("chargeKind.other")}</option>
                </Select>
              )}
            </Field>
            <Field label={t("fields.amount")} error={errors.amount}>
              {(c) => <Input {...c} value={amount} onChange={(e) => setAmount(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.dueDate")} error={errors.due}>
              {(c) => <Input {...c} type="date" value={due} onChange={(e) => setDue(e.target.value)} dir="ltr" className="text-start" />}
            </Field>
          </div>
          <Field label={t("fields.description")} error={errors.description}>
            {(c) => <Input {...c} value={description} onChange={(e) => setDescription(e.target.value)} maxLength={300} />}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={add.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={add.isPending}>{t("charges.add")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------- refund a reservation deposit ----------------

export function RefundDialog({ reservation, onClose }: { reservation: ReservationOut | null; onClose: () => void }) {
  const t = useTranslations("finance");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const limitText = useLimitText();
  const refund = useRefundDeposit();
  const [amount, setAmount] = useState("");
  const [method, setMethod] = useState<PaymentChannel>("cash");
  const [paidOn, setPaidOn] = useState("");
  const [reference, setReference] = useState("");
  const [reason, setReason] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const held = reservation ? Number(reservation.deposit_amount) - Number(reservation.deposit_refunded ?? 0) : 0;

  useEffect(() => {
    if (!reservation) return;
    setAmount(String(Number(reservation.deposit_amount) - Number(reservation.deposit_refunded ?? 0)));
    setMethod("cash");
    setPaidOn(cairoToday());
    setReference("");
    setReason("");
    setErrors({});
  }, [reservation]);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!reservation) return;
    const next: Errors = {};
    if (!isMoney(amount, { allowZero: false })) next.amount = t("validation.amount");
    else if (Number(moneyValue(amount)) > held) next.amount = t("validation.max", { max: formatEGP(held, locale) });
    if (!paidOn || paidOn > cairoToday()) next.paidOn = t("validation.future");
    if (!reason.trim()) next.reason = t("validation.reason");
    setErrors(next);
    if (Object.keys(next).length) return;
    try {
      const out = await refund.mutateAsync({
        reservationId: reservation.id,
        data: { amount: moneyValue(amount), method, paid_on: paidOn, bank_reference: reference.trim() || null, reason: reason.trim() },
      });
      toast.success(t("refund.done", { number: out.receipt_number }));
      onClose();
    } catch (error) {
      if (error instanceof ApiError && error.code === "REFUND_TOO_LARGE") setErrors({ amount: limitText(error) });
      else setErrors({ root: limitText(error) });
    }
  };

  return (
    <Dialog open={reservation !== null} onOpenChange={(open) => !open && !refund.isPending && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("refund.title", { number: reservation?.reservation_number ?? "" })}</DialogTitle>
          <DialogDescription>{t("refund.hint", { held: formatEGP(held, locale) })}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          <RootError message={errors.root} />
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.amount")} error={errors.amount}>
              {(c) => <Input {...c} value={amount} onChange={(e) => setAmount(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.method")}>
              {(c) => (
                <Select {...c} value={method} onChange={(e) => setMethod(e.target.value as PaymentChannel)}>
                  {PAYMENT_CHANNELS.filter((m) => m !== "cheque").map((m) => <option key={m} value={m}>{t(`method.${m}`)}</option>)}
                </Select>
              )}
            </Field>
            <Field label={t("fields.paidOn")} error={errors.paidOn}>
              {(c) => <Input {...c} type="date" value={paidOn} max={cairoToday()} onChange={(e) => setPaidOn(e.target.value)} dir="ltr" className="text-start" />}
            </Field>
            {method !== "cash" ? (
              <Field label={t("fields.reference")} optional={common("optional")}>
                {(c) => <Input {...c} value={reference} onChange={(e) => setReference(e.target.value)} dir="ltr" className="text-start" maxLength={80} />}
              </Field>
            ) : null}
          </div>
          <Field label={t("fields.reason")} error={errors.reason}>
            {(c) => <textarea {...c} value={reason} onChange={(e) => setReason(e.target.value)} rows={2} maxLength={300} className={cn(inputClassName, "h-auto py-2")} />}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={refund.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={refund.isPending}>{t("refund.submit")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
