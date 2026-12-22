"use client";

import { FileSignature, Hourglass, Receipt } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useCan } from "@/features/auth/use-session";
import { contactName } from "@/features/leads/ui";
import { useOccupancy, useReleaseHold } from "@/features/sales/api";
import { SaleDialog, type SaleMode } from "@/features/sales/dialogs";
import { ReasonDialog, relativeTime } from "@/features/sales/ui";
import { Link, type Locale } from "@/i18n/routing";
import type { UnitOut } from "@/lib/api/types";
import { formatDateTime, formatEGP } from "@/lib/format";

const SALE_STAGES = new Set(["on_hold", "reserved", "contracted", "sold", "delivered"]);

/** Who has the unit (hold, reservation or contract) and the sale actions for a free one. */
export function UnitSaleSection({ unit, onNavigate }: { unit: UnitOut; onNavigate?: () => void }) {
  const t = useTranslations("sales");
  const locale = useLocale() as Locale;
  const can = useCan();
  const occupied = SALE_STAGES.has(unit.status);
  const query = useOccupancy(unit.id, occupied);
  const release = useReleaseHold();
  const [mode, setMode] = useState<SaleMode | null>(null);
  const [releasing, setReleasing] = useState(false);

  if (unit.status === "available") {
    const canHold = can("holds:create");
    const canReserve = can("reservations:manage");
    if (!canHold && !canReserve) return null;
    return (
      <div className="space-y-2 rounded-lg border border-dashed p-4">
        <p className="text-sm font-medium">{t("unit.sellTitle")}</p>
        {unit.total_price ? (
          <div className="flex flex-wrap gap-2">
            {canHold ? <Button size="sm" variant="outline" onClick={() => setMode("hold")}><Hourglass aria-hidden />{t("unit.hold")}</Button> : null}
            {canReserve ? <Button size="sm" onClick={() => setMode("reserve")}><Receipt aria-hidden />{t("unit.reserve")}</Button> : null}
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">{t("unit.notPriced")}</p>
        )}
        <SaleDialog
          mode={mode ?? "hold"}
          open={mode !== null}
          onOpenChange={(open) => !open && setMode(null)}
          unit={{ id: unit.id, code: unit.code, project_id: unit.project_id, total_price: unit.total_price }}
        />
      </div>
    );
  }
  if (!occupied) return null;

  const occ = query.data;
  return (
    <div className="space-y-2 rounded-lg border p-4 text-sm">
      <p className="font-medium">{t(`unit.stage.${unit.status as "on_hold"}`)}</p>
      {query.isLoading ? (
        <Skeleton className="h-12 w-full" />
      ) : !occ ? null : !occ.visible ? (
        <p className="text-muted-foreground">{t("unit.hidden", { since: formatDateTime(occ.since, locale) })}</p>
      ) : (
        <>
          <dl className="space-y-1">
            <div className="flex justify-between gap-3">
              <dt className="text-muted-foreground">{t("fields.client")}</dt>
              <dd className="text-end font-medium">
                {occ.lead_id ? (
                  <Link href={`/leads/${occ.lead_id}`} onClick={onNavigate} className="text-primary hover:underline">
                    {contactName({ full_name_ar: occ.contact_name_ar, full_name_en: occ.contact_name_en }, locale)}
                  </Link>
                ) : "—"}
              </dd>
            </div>
            {occ.agent_name ? (
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">{t("fields.agent")}</dt>
                <dd className="font-medium">{occ.agent_name}</dd>
              </div>
            ) : null}
            {occ.hold ? (
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">{t("unit.holdUntil")}</dt>
                <dd className="font-medium" title={formatDateTime(occ.hold.expires_at, locale)}>{relativeTime(occ.hold.expires_at, locale)}</dd>
              </div>
            ) : null}
            {occ.reservation ? (
              <>
                <div className="flex justify-between gap-3">
                  <dt className="text-muted-foreground">{t("fields.reservation")}</dt>
                  <dd className="font-medium" dir="ltr">{occ.reservation.reservation_number}</dd>
                </div>
                <div className="flex justify-between gap-3">
                  <dt className="text-muted-foreground">{t("fields.deposit")}</dt>
                  <dd className="font-medium tabular-nums">{formatEGP(occ.reservation.deposit_amount, locale)}</dd>
                </div>
                {!occ.contract ? (
                  <div className="flex justify-between gap-3">
                    <dt className="text-muted-foreground">{t("fields.expiresAt")}</dt>
                    <dd className="font-medium" title={formatDateTime(occ.reservation.expires_at, locale)}>{relativeTime(occ.reservation.expires_at, locale)}</dd>
                  </div>
                ) : null}
              </>
            ) : null}
            {occ.contract ? (
              <div className="flex justify-between gap-3">
                <dt className="text-muted-foreground">{t("fields.contract")}</dt>
                <dd className="font-medium">
                  <Link href={`/contracts/${occ.contract.id}`} onClick={onNavigate} className="text-primary hover:underline" dir="ltr">{occ.contract.contract_number}</Link>
                </dd>
              </div>
            ) : null}
          </dl>
          {occ.hold && can("holds:create") ? (
            <Button size="sm" variant="outline" onClick={() => setReleasing(true)}>{t("card.release")}</Button>
          ) : null}
          {occ.reservation && !occ.contract && can("contracts:manage") ? (
            <Button size="sm" onClick={() => setMode("contract")}><FileSignature aria-hidden />{t("card.draftContract")}</Button>
          ) : null}
          {occ.reservation ? (
            <SaleDialog mode="contract" open={mode === "contract"} onOpenChange={(open) => !open && setMode(null)} reservation={occ.reservation} />
          ) : null}
          {occ.hold ? (
            <ReasonDialog
              open={releasing}
              onOpenChange={setReleasing}
              title={t("card.releaseTitle", { unit: unit.code })}
              description={t("card.releaseHint")}
              confirmLabel={t("card.release")}
              onConfirm={async (reason) => {
                if (!occ.hold) return;
                await release.mutateAsync({ id: occ.hold.id, version: occ.hold.version, reason });
                toast.success(t("card.released", { unit: unit.code }));
              }}
            />
          ) : null}
        </>
      )}
    </div>
  );
}
