"use client";

import { useTranslations } from "next-intl";

import { Pill, type TONE } from "@/features/sales/ui";
import { ApiError } from "@/lib/api/client";
import type { BrokerStatus, CommissionStatus } from "@/lib/api/types";

type Tone = keyof typeof TONE;

const COMMISSION_TONE: Record<CommissionStatus, Tone> = {
  pending: "info",
  eligible: "warn",
  approved: "warn",
  paid: "good",
  cancelled: "done",
  clawback_due: "bad",
  clawed_back: "done",
};

export function CommissionBadge({ status }: { status: CommissionStatus }) {
  const t = useTranslations("brokers.commissionStatus");
  return <Pill tone={COMMISSION_TONE[status]}>{t(status)}</Pill>;
}

export function BrokerStatusBadge({ status }: { status: BrokerStatus }) {
  const t = useTranslations("brokers.status");
  return <Pill tone={status === "active" ? "good" : "bad"}>{t(status)}</Pill>;
}

/** "2.5" from "2.5000": rates are stored with four decimals. */
export function trimPct(value: string): string {
  return String(Number(value));
}

/**
 * A failed save's messages by form field: request validation (`errors[]`, "body.phone" →
 * "phone") and a business error's `field` extension. Anything else goes under "root".
 */
export function fieldErrors(error: unknown, message: string): Record<string, string> {
  if (!(error instanceof ApiError)) return { root: message };
  const out: Record<string, string> = {};
  if (typeof error.problem.field === "string") out[error.problem.field] = message;
  for (const item of error.problem.errors ?? []) out[item.field.replace(/^body\./, "")] = message;
  return Object.keys(out).length ? out : { root: message };
}
