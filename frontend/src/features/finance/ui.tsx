"use client";

import { useTranslations } from "next-intl";
import type { ReactNode } from "react";

import { Card } from "@/components/ui/card";
import { Pill, type TONE } from "@/features/sales/ui";
import type { ChargeStatus, ChequeStatus, InstallmentStatus, PaymentKind } from "@/lib/api/types";
import { cn } from "@/lib/utils";

type Tone = keyof typeof TONE;

const INSTALLMENT_TONE: Record<InstallmentStatus, Tone> = {
  pending: "info",
  partially_paid: "warn",
  overdue: "bad",
  paid: "good",
  waived: "done",
  cancelled: "done",
};
const CHARGE_TONE: Record<ChargeStatus, Tone> = { open: "warn", paid: "good", waived: "done", cancelled: "done" };
const CHEQUE_TONE: Record<ChequeStatus, Tone> = { pending: "warn", cleared: "good", bounced: "bad" };
const KIND_TONE: Record<PaymentKind, Tone> = { receipt: "good", refund: "warn", reversal: "bad" };

export function InstallmentBadge({ status }: { status: InstallmentStatus }) {
  const t = useTranslations("finance.installmentStatus");
  return <Pill tone={INSTALLMENT_TONE[status]}>{t(status)}</Pill>;
}

export function ChargeBadge({ status }: { status: ChargeStatus }) {
  const t = useTranslations("finance.chargeStatus");
  return <Pill tone={CHARGE_TONE[status]}>{t(status)}</Pill>;
}

export function ChequeBadge({ status }: { status: ChequeStatus }) {
  const t = useTranslations("finance.chequeStatus");
  return <Pill tone={CHEQUE_TONE[status]}>{t(status)}</Pill>;
}

export function PaymentKindBadge({ kind }: { kind: PaymentKind }) {
  const t = useTranslations("finance.paymentKind");
  return <Pill tone={KIND_TONE[kind]}>{t(kind)}</Pill>;
}

/** A labelled figure for summary strips ("Outstanding 1,200,000 EGP"). */
export function Stat({ label, value, tone, hint }: { label: ReactNode; value: ReactNode; tone?: "bad" | "warn" | "good"; hint?: ReactNode }) {
  return (
    <Card className="p-4">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p
        className={cn(
          "mt-1 break-words text-lg font-semibold tabular-nums",
          tone === "bad" && "text-destructive",
          tone === "warn" && "text-warning",
          tone === "good" && "text-emerald-700 dark:text-emerald-400",
        )}
      >
        {value}
      </p>
      {hint ? <p className="mt-0.5 text-xs text-muted-foreground">{hint}</p> : null}
    </Card>
  );
}

/** "2026-12-22" (a calendar day) shown at noon UTC so it never slips a day in Cairo. */
export const day = (iso: string) => `${iso}T12:00:00Z`;

/** Today in Cairo as "YYYY-MM-DD", for date inputs. */
export function cairoToday(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Cairo" }).format(new Date());
}
