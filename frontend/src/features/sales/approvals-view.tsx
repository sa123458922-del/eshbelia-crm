"use client";

import { ArrowUpRight, Check, ShieldCheck, X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { toast } from "sonner";

import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useCan } from "@/features/auth/use-session";
import { contactName } from "@/features/leads/ui";
import { useApprovals, useDecideApproval } from "@/features/sales/api";
import { ApprovalBadge, ReasonDialog, formatPct } from "@/features/sales/ui";
import { localName } from "@/features/shell/app-shell";
import { Link, type Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { APPROVAL_KINDS, APPROVAL_STATUSES, type ApprovalOut } from "@/lib/api/types";
import { formatDateTime, formatEGP } from "@/lib/format";
import { useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 20;
const KEYS = ["status", "mine", "kind"] as const;

export function ApprovalsView() {
  const t = useTranslations("sales");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const { values, page, update } = useListParams(KEYS);
  const decide = useDecideApproval();
  const [deciding, setDeciding] = useState<{ approval: ApprovalOut; decision: "approve" | "reject" } | null>(null);

  const status = values.status || "pending";
  const query = useApprovals({
    status: status === "all" ? undefined : [status],
    mine: values.mine === "true" ? true : undefined,
    kind: values.kind || undefined,
    page,
    size: PAGE_SIZE,
  });
  const data = query.data;
  const approver = can("contracts:approve_discount") || can("contracts:approve_cancellation") || can("contracts:approve_transfer");

  return (
    <>
      <PageHeader title={t("approvals.title")} description={approver ? t("approvals.description") : t("approvals.descriptionRequester")} />
      <div className="mb-4 flex flex-wrap gap-3">
        <Select value={values.status} onChange={(e) => update({ status: e.target.value })} aria-label={t("fields.status")} className="w-auto min-w-40">
          <option value="">{t("approvalStatus.pending")}</option>
          <option value="all">{t("list.allStatuses")}</option>
          {APPROVAL_STATUSES.filter((s) => s !== "pending").map((s) => <option key={s} value={s}>{t(`approvalStatus.${s}`)}</option>)}
        </Select>
        <Select value={values.mine} onChange={(e) => update({ mine: e.target.value })} aria-label={t("approvals.whose")} className="w-auto min-w-40">
          <option value="">{t("approvals.everyone")}</option>
          <option value="true">{t("approvals.mine")}</option>
        </Select>
        <Select value={values.kind} onChange={(e) => update({ kind: e.target.value })} aria-label={t("approvals.kindLabel")} className="w-auto min-w-40">
          <option value="">{t("approvals.allKinds")}</option>
          {APPROVAL_KINDS.map((k) => <option key={k} value={k}>{t(`approvals.kind.${k}`)}</option>)}
        </Select>
      </div>

      {query.isError ? (
        <Card><ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} /></Card>
      ) : !data ? (
        <div className="space-y-3">{Array.from({ length: 3 }, (_, i) => <Skeleton key={i} className="h-32 w-full" />)}</div>
      ) : data.total === 0 ? (
        <Card><EmptyState icon={ShieldCheck} title={status === "pending" ? t("approvals.emptyPending") : t("approvals.empty")} /></Card>
      ) : (
        <div className={cn("space-y-3", query.isPlaceholderData && "opacity-60 transition-opacity")}>
          {data.items.map((a) => (
            <Card key={a.id} className="p-5">
              <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
                <div className="min-w-0 flex-1 space-y-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <Link href={`/contracts/${a.contract_id}`} className="font-semibold text-primary hover:underline" dir="ltr">{a.contract_number}</Link>
                    <ApprovalBadge status={a.status} />
                    <span className="text-sm text-muted-foreground">{t(`approvals.kind.${a.kind}`)}</span>
                  </div>
                  <p className="text-sm">
                    {contactName({ full_name_ar: a.contact_name_ar, full_name_en: a.contact_name_en }, locale)} · <bdi dir="ltr">{a.unit_code}</bdi>
                    {a.project_name_ar ? <span className="text-muted-foreground"> · {localName({ name_ar: a.project_name_ar, name_en: a.project_name_en }, locale)}</span> : null}
                  </p>
                  {a.kind === "contract_discount" ? (
                  <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-sm sm:grid-cols-4">
                    <div><dt className="text-xs text-muted-foreground">{t("fields.listPrice")}</dt><dd className="tabular-nums">{a.list_price ? formatEGP(a.list_price, locale) : "—"}</dd></div>
                    <div><dt className="text-xs text-muted-foreground">{t("fields.discount")}</dt><dd className="tabular-nums">{a.discount_amount ? formatEGP(a.discount_amount, locale) : "—"}</dd></div>
                    <div><dt className="text-xs text-muted-foreground">{t("approvals.pct")}</dt><dd className="font-semibold tabular-nums">{a.required_discount_pct ? formatPct(a.required_discount_pct, locale) : "—"}</dd></div>
                    <div><dt className="text-xs text-muted-foreground">{t("fields.netPrice")}</dt><dd className="tabular-nums">{a.net_price ? formatEGP(a.net_price, locale) : "—"}</dd></div>
                  </dl>
                  ) : (
                    <p className="text-sm text-muted-foreground">{t("fields.netPrice")}: <span className="tabular-nums text-foreground">{a.net_price ? formatEGP(a.net_price, locale) : "—"}</span></p>
                  )}
                  <p className="text-xs text-muted-foreground">{t("contract.requestedBy", { who: a.requested_by_name ?? "—", when: formatDateTime(a.requested_at, locale) })}</p>
                  {a.request_notes ? <p className="whitespace-pre-line rounded-md bg-muted/40 p-2 text-sm">{a.request_notes}</p> : null}
                  {a.decided_at ? (
                    <p className="text-xs text-muted-foreground">
                      {t("contract.decidedBy", { who: a.decided_by_name ?? "—", when: formatDateTime(a.decided_at, locale) })}
                      {a.decision_notes ? ` — ${a.decision_notes}` : ""}
                    </p>
                  ) : null}
                </div>
                {a.status === "pending" && a.kind !== "contract_discount" ? (
                  <Button asChild variant={a.can_decide ? "default" : "outline"} className="shrink-0">
                    <Link href={`/contracts/${a.contract_id}`}>{a.can_decide ? t("approvals.decideOnContract") : t("approvals.openContract")}<ArrowUpRight aria-hidden /></Link>
                  </Button>
                ) : a.status === "pending" && approver ? (
                  a.can_decide ? (
                    <div className="flex shrink-0 gap-2">
                      <Button variant="outline" className="text-destructive hover:text-destructive" onClick={() => setDeciding({ approval: a, decision: "reject" })}><X aria-hidden />{t("approvals.reject")}</Button>
                      <Button onClick={() => setDeciding({ approval: a, decision: "approve" })}><Check aria-hidden />{t("approvals.approve")}</Button>
                    </div>
                  ) : (
                    <p className="max-w-56 shrink-0 text-xs text-muted-foreground">{t("approvals.cantDecide")}</p>
                  )
                ) : null}
              </div>
            </Card>
          ))}
          <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} />
        </div>
      )}

      <ReasonDialog
        open={deciding !== null}
        onOpenChange={(open) => !open && setDeciding(null)}
        title={deciding?.decision === "reject" ? t("approvals.rejectTitle", { number: deciding.approval.contract_number ?? "" }) : t("approvals.approveTitle", { number: deciding?.approval.contract_number ?? "" })}
        description={
          deciding?.decision === "reject"
            ? t("approvals.rejectHint")
            : t("approvals.approveHint", { pct: deciding?.approval.required_discount_pct ? formatPct(deciding.approval.required_discount_pct, locale) : "—" })
        }
        confirmLabel={deciding?.decision === "reject" ? t("approvals.reject") : t("approvals.approve")}
        label={deciding?.decision === "reject" ? undefined : t("approvals.note")}
        required={deciding?.decision === "reject"}
        destructive={deciding?.decision === "reject"}
        onConfirm={async (notes) => {
          if (!deciding) return;
          const { approval, decision } = deciding;
          await decide.mutateAsync({ id: approval.id, decision, version: approval.version, notes });
          toast.success(decision === "approve" ? t("approvals.approved", { number: approval.contract_number ?? "" }) : t("approvals.rejected", { number: approval.contract_number ?? "" }));
        }}
      />
    </>
  );
}
