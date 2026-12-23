"use client";

import { useTranslations } from "next-intl";

import { Pill, type TONE } from "@/features/sales/ui";
import type { CancellationStatus, TransferParty, TransferStatus } from "@/lib/api/types";
import type { Locale } from "@/i18n/routing";

const CANCELLATION_TONE: Record<CancellationStatus, keyof typeof TONE> = {
  pending_approval: "warn",
  approved: "info",
  refunded: "good",
  rejected: "done",
  withdrawn: "done",
};
const TRANSFER_TONE: Record<TransferStatus, keyof typeof TONE> = {
  pending_approval: "warn",
  completed: "good",
  rejected: "done",
  withdrawn: "done",
};

export function CancellationBadge({ status }: { status: CancellationStatus }) {
  const t = useTranslations("lifecycle.cancellationStatus");
  return <Pill tone={CANCELLATION_TONE[status]}>{t(status)}</Pill>;
}

export function TransferBadge({ status }: { status: TransferStatus }) {
  const t = useTranslations("lifecycle.transferStatus");
  return <Pill tone={TRANSFER_TONE[status]}>{t(status)}</Pill>;
}

/** "Name (60%), Name (40%)" for a transfer's parties. */
export function partyNames(parties: TransferParty[], locale: Locale): string {
  return parties
    .map((p) => {
      const name = (locale === "en" && p.name_en) || p.name_ar || "—";
      return parties.length > 1 ? `${name} (${Number(p.share_pct)}%)` : name;
    })
    .join(locale === "ar" ? "، " : ", ");
}

/** A blocked-reason error code as a sentence, when the errors catalogue has it. */
export function useBlockText() {
  const errors = useTranslations("errors");
  return (code: string | null | undefined): string | undefined =>
    code && errors.has(code as "NOT_FOUND") ? errors(code as "NOT_FOUND") : undefined;
}
