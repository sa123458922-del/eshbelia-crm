"use client";

import { FileSignature, Hand, Hourglass, Receipt } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useCan } from "@/features/auth/use-session";
import { useLeadSales, useReleaseHold } from "@/features/sales/api";
import { SaleDialog, type SaleMode } from "@/features/sales/dialogs";
import { ContractBadge, HoldBadge, ReasonDialog, ReservationBadge, relativeTime } from "@/features/sales/ui";
import { Link, type Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import type { HoldOut, LeadDetail, ReservationOut } from "@/lib/api/types";
import { formatDateTime, formatEGP } from "@/lib/format";

const CLOSED_STAGES = new Set(["won", "lost"]);

/** The lead's sale on its page: what it holds or has reserved, its contracts, and the next step. */
export function SaleCard({ lead, name }: { lead: LeadDetail; name: string }) {
  const t = useTranslations("sales");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const query = useLeadSales(lead.id);
  const release = useReleaseHold();
  const [dialog, setDialog] = useState<{ mode: SaleMode; reservation?: ReservationOut } | null>(null);
  const [releasing, setReleasing] = useState<HoldOut | null>(null);

  const data = query.data;
  const hold = data?.holds.find((h) => h.status === "active");
  const reservation = data?.reservations.find((r) => r.status === "active");
  const openContract = data?.contracts.find((c) => c.status !== "cancelled");
  const busy = Boolean(reservation ?? openContract);
  const closed = CLOSED_STAGES.has(lead.stage);
  const saleLead = { id: lead.id, name, project_id: lead.interest_project_id, held_unit_id: hold?.unit_id ?? null };

  const history = [
    ...(data?.reservations.filter((r) => r !== reservation && !r.contract_id) ?? []),
  ];

  return (
    <Card className="p-5">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="font-semibold">{t("card.title")}</h2>
      </div>

      {query.isLoading ? (
        <Skeleton className="h-20 w-full" />
      ) : (
        <div className="space-y-3">
          {hold ? (
            <div className="rounded-md border border-amber-300/60 bg-amber-50 p-3 text-sm dark:border-amber-800 dark:bg-amber-950/30">
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 font-medium"><Hand className="size-4" aria-hidden />{t("card.holding", { unit: hold.unit_code ?? "" })}</span>
                <HoldBadge status={hold.status} />
              </div>
              <p className="mt-1 text-xs text-muted-foreground" title={formatDateTime(hold.expires_at, locale)}>
                {t("card.holdExpires", { when: relativeTime(hold.expires_at, locale) })}
              </p>
              {can("holds:create") ? (
                <div className="mt-2 flex flex-wrap gap-2">
                  {can("reservations:manage") ? <Button size="sm" onClick={() => setDialog({ mode: "reserve" })}>{t("card.reserveIt")}</Button> : null}
                  <Button size="sm" variant="outline" onClick={() => setReleasing(hold)}>{t("card.release")}</Button>
                </div>
              ) : null}
            </div>
          ) : null}

          {reservation ? (
            <div className="rounded-md border bg-sky-50/60 p-3 text-sm dark:bg-sky-950/20">
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 font-medium"><Receipt className="size-4" aria-hidden /><bdi dir="ltr">{reservation.reservation_number}</bdi> · {reservation.unit_code}</span>
                <ReservationBadge status={reservation.status} />
              </div>
              <p className="mt-1 text-xs text-muted-foreground">
                {t("card.deposit", { amount: formatEGP(reservation.deposit_amount, locale) })} · <span title={formatDateTime(reservation.expires_at, locale)}>{t("card.reservationExpires", { when: relativeTime(reservation.expires_at, locale) })}</span>
              </p>
              <div className="mt-2 flex flex-wrap gap-2">
                {can("contracts:manage") ? <Button size="sm" onClick={() => setDialog({ mode: "contract", reservation })}><FileSignature aria-hidden />{t("card.draftContract")}</Button> : null}
                <Button asChild size="sm" variant="outline"><Link href={`/reservations?q=${encodeURIComponent(reservation.reservation_number)}`}>{t("card.openReservation")}</Link></Button>
              </div>
            </div>
          ) : null}

          {data?.contracts.map((c) => (
            <Link
              key={c.id}
              href={`/contracts/${c.id}`}
              className="block rounded-md border p-3 text-sm transition-colors hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 font-medium"><FileSignature className="size-4" aria-hidden /><bdi dir="ltr">{c.contract_number}</bdi> · {c.unit_code}</span>
                <ContractBadge status={c.status} />
              </div>
              <p className="mt-1 text-xs text-muted-foreground tabular-nums">{t("card.net", { amount: formatEGP(c.net_price, locale) })}</p>
            </Link>
          ))}

          {history.length ? (
            <ul className="space-y-1 text-xs text-muted-foreground">
              {history.map((r) => (
                <li key={r.id} className="flex items-center justify-between gap-2">
                  <span><bdi dir="ltr">{r.reservation_number}</bdi> · {r.unit_code}</span>
                  <ReservationBadge status={r.status} />
                </li>
              ))}
            </ul>
          ) : null}

          {!hold && !busy ? (
            closed ? (
              <p className="text-sm text-muted-foreground">{t("card.closed")}</p>
            ) : !lead.interest_project_id ? (
              <p className="text-sm text-muted-foreground">{t("card.needsProject")}</p>
            ) : (
              <>
                <p className="text-sm text-muted-foreground">{t("card.empty")}</p>
                <div className="flex flex-wrap gap-2">
                  {can("holds:create") ? <Button size="sm" variant="outline" onClick={() => setDialog({ mode: "hold" })}><Hourglass aria-hidden />{t("card.hold")}</Button> : null}
                  {can("reservations:manage") ? <Button size="sm" onClick={() => setDialog({ mode: "reserve" })}><Receipt aria-hidden />{t("card.reserve")}</Button> : null}
                  {can("contracts:manage") ? <Button size="sm" variant="ghost" onClick={() => setDialog({ mode: "contract" })}><FileSignature aria-hidden />{t("card.direct")}</Button> : null}
                </div>
              </>
            )
          ) : hold && !busy && can("contracts:manage") ? (
            <Button size="sm" variant="ghost" onClick={() => setDialog({ mode: "contract" })}><FileSignature aria-hidden />{t("card.directFromHold")}</Button>
          ) : null}
        </div>
      )}

      <SaleDialog
        mode={dialog?.mode ?? "hold"}
        open={dialog !== null}
        onOpenChange={(open) => !open && setDialog(null)}
        lead={dialog?.reservation ? undefined : saleLead}
        reservation={dialog?.reservation}
      />
      <ReasonDialog
        open={releasing !== null}
        onOpenChange={(open) => !open && setReleasing(null)}
        title={t("card.releaseTitle", { unit: releasing?.unit_code ?? "" })}
        description={t("card.releaseHint")}
        confirmLabel={t("card.release")}
        onConfirm={async (reason) => {
          if (!releasing) return;
          await release.mutateAsync({ id: releasing.id, version: releasing.version, reason });
          toast.success(t("card.released", { unit: releasing.unit_code ?? "" }));
        }}
      />
      {query.isError ? <p className="mt-2 text-sm text-destructive">{errorText(query.error)}</p> : null}
    </Card>
  );
}
