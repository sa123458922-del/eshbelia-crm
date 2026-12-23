"use client";

import { AlertTriangle, ArrowLeft, ArrowRight, BadgeCheck, Ban, Pencil, PenLine, Plus, Search, ShieldAlert, Star, Trash2, X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { toast } from "sonner";

import { ErrorState } from "@/components/page";
import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input, Select, inputClassName } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useCan } from "@/features/auth/use-session";
import { useContractCommission } from "@/features/brokers/api";
import { ContractCommission } from "@/features/brokers/commissions-view";
import { ContractFinance } from "@/features/finance/contract-finance";
import { useContacts } from "@/features/leads/api";
import { useLifecycle } from "@/features/lifecycle/api";
import { LifecycleButtons, LifecyclePanel } from "@/features/lifecycle/contract-lifecycle";
import { Phone, contactName } from "@/features/leads/ui";
import { useContract, useContractAction, useDocuments, useSetSignedDocument, useUpdateContract } from "@/features/sales/api";
import { ApprovalBadge, ContractBadge, DASH, DocumentsCard, Fact, Pill, ReasonDialog, formatPct, isMoney, moneyValue } from "@/features/sales/ui";
import { localName } from "@/features/shell/app-shell";
import { Link, type Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import type { ContractDetail, DocumentKind, PartyIn } from "@/lib/api/types";
import { formatDate, formatDateTime, formatEGP, fromCairoInput, toCairoInput } from "@/lib/format";
import { useDebouncedValue } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const OPEN = new Set(["draft", "pending_approval"]);
const CONTRACT_DOC_KINDS: readonly DocumentKind[] = ["contract_pdf", "receipt", "national_id", "transfer", "cancellation", "handover", "other"];
const day = (iso: string) => `${iso}T12:00:00Z`;

function Section({ title, action, children, className }: { title: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <Card className={cn("p-5", className)}>
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="font-semibold">{title}</h2>
        {action}
      </div>
      {children}
    </Card>
  );
}

export function ContractView({ contractId }: { contractId: string }) {
  const t = useTranslations("sales");
  const errors = useTranslations("errors");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const query = useContract(contractId);
  const commission = useContractCommission(contractId, can("brokers:read"));
  const action = useContractAction();
  const setSigned = useSetSignedDocument();
  const lifecycle = useLifecycle(contractId, Boolean(query.data) && !OPEN.has(query.data?.status ?? "draft"));
  const [dialog, setDialog] = useState<"edit" | "parties" | "sign" | "void" | null>(null);
  const c = query.data;
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;

  if (query.isError) return <Card><ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} /></Card>;
  if (!c) {
    return (
      <div className="space-y-4" aria-busy="true">
        <Skeleton className="h-8 w-64" />
        <div className="grid gap-4 lg:grid-cols-3"><Skeleton className="h-64 lg:col-span-2" /><Skeleton className="h-64" /></div>
      </div>
    );
  }

  const open = OPEN.has(c.status);
  const canManage = can("contracts:manage");
  const client = contactName({ full_name_ar: c.contact_name_ar, full_name_en: c.contact_name_en }, locale);
  const pending = c.approvals.find((a) => a.status === "pending");
  const decided = c.approvals.find((a) => a.id === c.discount_approval_id);
  const rejected = decided?.status === "rejected";
  const deposit = c.deposit_amount ? Number(c.deposit_amount) : 0;
  const blockText =
    c.sign_blocked_reason && errors.has(c.sign_blocked_reason as "NOT_FOUND") ? errors(c.sign_blocked_reason as "NOT_FOUND") : undefined;

  const markSigned = async (documentId: string | null) => {
    try {
      await setSigned.mutateAsync({ id: c.id, version: c.version, document_id: documentId });
      toast.success(documentId ? t("contract.signedScanSet") : t("contract.signedScanCleared"));
    } catch (error) {
      toast.error(errorText(error));
    }
  };

  return (
    <>
      <div className="mb-6 space-y-3">
        <Link href="/contracts" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
          <Back className="size-4" aria-hidden />
          {t("contracts.title")}
        </Link>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-semibold tracking-tight" dir="ltr">{c.contract_number}</h1>
          <ContractBadge status={c.status} />
          {c.handed_over_at ? <Pill tone="good">{t("contract.delivered")}</Pill> : null}
          <div className="ms-auto flex flex-wrap gap-2">
            {open && canManage ? <Button variant="outline" onClick={() => setDialog("edit")}><Pencil aria-hidden />{t("contract.edit")}</Button> : null}
            {open && can("contracts:void") ? <Button variant="outline" className="text-destructive hover:text-destructive" onClick={() => setDialog("void")}><Ban aria-hidden />{t("contract.void")}</Button> : null}
            {c.status === "draft" && canManage ? (
              <Button onClick={() => setDialog("sign")} disabled={!c.can_sign} title={!c.can_sign ? blockText : undefined}>
                <PenLine aria-hidden />{t("contract.sign")}
              </Button>
            ) : null}
            <LifecycleButtons contract={c} lifecycle={lifecycle.data} />
          </div>
        </div>
        <p className="text-sm text-muted-foreground">
          {client} · <bdi dir="ltr">{c.unit_code}</bdi>
          {c.project_name_ar ? ` · ${localName({ name_ar: c.project_name_ar, name_en: c.project_name_en }, locale)}` : ""}
        </p>
      </div>

      {c.status === "pending_approval" ? (
        <Card className="mb-4 flex gap-3 border-warning/40 bg-warning/5 p-4">
          <ShieldAlert className="mt-0.5 size-5 shrink-0 text-warning" aria-hidden />
          <div className="space-y-1 text-sm">
            <p className="font-semibold">{t("contract.pendingTitle", { pct: formatPct(c.discount_pct, locale) })}</p>
            <p className="text-muted-foreground">
              {t("contract.pendingBody", { who: pending?.requested_by_name ?? "—", when: pending ? formatDateTime(pending.requested_at, locale) : "—" })}
            </p>
            {can("contracts:approve_discount") ? <Link href="/approvals" className="text-primary hover:underline">{t("contract.toApprovals")}</Link> : null}
          </div>
        </Card>
      ) : c.status === "draft" && rejected ? (
        <Card className="mb-4 flex gap-3 border-destructive/30 bg-destructive/5 p-4">
          <AlertTriangle className="mt-0.5 size-5 shrink-0 text-destructive" aria-hidden />
          <div className="space-y-1 text-sm">
            <p className="font-semibold">{t("contract.rejectedTitle", { who: decided.decided_by_name ?? "—" })}</p>
            {decided.decision_notes ? <p className="whitespace-pre-line">{decided.decision_notes}</p> : null}
            <p className="text-muted-foreground">{t("contract.rejectedBody")}</p>
          </div>
        </Card>
      ) : c.status === "draft" && !c.can_sign && c.sign_blocked_reason && canManage ? (
        <Card className="mb-4 flex gap-3 border-warning/40 bg-warning/5 p-4 text-sm">
          <ShieldAlert className="mt-0.5 size-5 shrink-0 text-warning" aria-hidden />
          <p>
            {c.sign_blocked_reason === "DISCOUNT_NOT_APPROVED"
              ? t("contract.overYourLimit", { pct: formatPct(c.discount_pct, locale), limit: formatPct(c.my_discount_limit ?? 0, locale) })
              : blockText ?? c.sign_blocked_reason}
          </p>
        </Card>
      ) : c.status === "cancellation_pending" ? (
        <Card className="mb-4 flex gap-3 border-warning/40 bg-warning/5 p-4 text-sm">
          <ShieldAlert className="mt-0.5 size-5 shrink-0 text-warning" aria-hidden />
          <p>{t("contract.cancellationPending")}</p>
        </Card>
      ) : c.status === "cancelled" && c.cancel_reason ? (
        <Card className="mb-4 flex gap-3 border-destructive/30 bg-destructive/5 p-4 text-sm">
          <Ban className="mt-0.5 size-5 shrink-0 text-destructive" aria-hidden />
          <div>
            <p className="font-semibold">{t("contract.cancelledOn", { date: c.cancelled_at ? formatDate(c.cancelled_at, locale) : "—" })}</p>
            <p className="whitespace-pre-line text-muted-foreground">{c.cancel_reason}</p>
          </div>
        </Card>
      ) : null}

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Section title={t("contract.price")}>
            <dl className="divide-y">
              <Fact label={t("fields.listPrice")}>{formatEGP(c.list_price, locale)}</Fact>
              <Fact label={t("fields.discount")}>
                {Number(c.discount_amount) > 0 ? (
                  <span className="text-destructive">− {formatEGP(c.discount_amount, locale)} <span className="text-muted-foreground">({formatPct(c.discount_pct, locale)})</span></span>
                ) : DASH}
              </Fact>
              <Fact label={t("fields.netPrice")} strong>{formatEGP(c.net_price, locale)}</Fact>
              {deposit > 0 ? (
                <Fact label={t("contract.depositPaid", { number: c.reservation_number ?? "" })}>{formatEGP(deposit, locale)}</Fact>
              ) : null}
              {Number(c.maintenance_deposit) > 0 ? <Fact label={t("fields.maintenance")}>{formatEGP(c.maintenance_deposit, locale)}</Fact> : null}
            </dl>
          </Section>

          <Section
            title={t("contract.parties")}
            action={open && canManage ? <Button variant="outline" size="sm" onClick={() => setDialog("parties")}><Pencil aria-hidden />{t("contract.editParties")}</Button> : null}
          >
            <ul className="divide-y">
              {c.parties.map((p) => (
                <li key={p.id} className={cn("flex items-center justify-between gap-3 py-2 text-sm", p.valid_to && "opacity-70")}>
                  <span className="min-w-0">
                    <Link href={`/contacts/${p.contact_id}`} className={cn("inline-flex items-center gap-1.5 font-medium hover:underline", p.valid_to ? "text-muted-foreground" : "text-primary")}>
                      {p.is_primary && !p.valid_to ? <Star className="size-3.5 fill-current" aria-label={t("contract.primary")} /> : null}
                      {contactName({ full_name_ar: p.contact_name_ar, full_name_en: p.contact_name_en }, locale)}
                    </Link>
                    {p.valid_to ? (
                      <span className="block text-xs text-muted-foreground">{t("contract.formerOwner", { date: formatDate(day(p.valid_to), locale) })}</span>
                    ) : null}
                  </span>
                  <span className="tabular-nums text-muted-foreground">{formatPct(p.share_pct, locale)}</span>
                </li>
              ))}
            </ul>
          </Section>

          <DocumentsCard
            owner={{ contract_id: c.id }}
            kinds={CONTRACT_DOC_KINDS}
            defaultKind="contract_pdf"
            canUpload={canManage && c.status !== "cancelled"}
            highlightId={c.signed_document_id}
            rowAction={(doc) =>
              canManage && doc.kind === "contract_pdf" && c.status !== "cancelled" ? (
                c.signed_document_id === doc.id ? (
                  <Button variant="ghost" size="sm" onClick={() => void markSigned(null)} disabled={setSigned.isPending} title={t("contract.unmarkSigned")}>
                    <X aria-hidden /><span className="sr-only">{t("contract.unmarkSigned")}</span>
                  </Button>
                ) : (
                  <Button variant="ghost" size="sm" onClick={() => void markSigned(doc.id)} disabled={setSigned.isPending}>
                    <BadgeCheck aria-hidden />{t("contract.markSigned")}
                  </Button>
                )
              ) : null
            }
          />
        </div>

        <div className="space-y-4">
          <Section title={t("contract.details")}>
            <dl className="divide-y">
              <Fact label={t("fields.client")}><Link href={`/leads/${c.lead_id}`} className="text-primary hover:underline">{client}</Link></Fact>
              {c.contact_phone ? <Fact label={t("fields.phone")}><Phone value={c.contact_phone} /></Fact> : null}
              <Fact label={t("fields.unit")}><bdi dir="ltr">{c.unit_code}</bdi>{c.building_code ? <span className="text-muted-foreground"> · {c.building_code}</span> : null}</Fact>
              <Fact label={t("fields.contractDate")}>{formatDate(day(c.contract_date), locale)}</Fact>
              <Fact label={t("fields.deliveryDate")}>{c.delivery_date ? formatDate(day(c.delivery_date), locale) : DASH}</Fact>
              <Fact label={t("fields.reservation")}>{c.reservation_number ? <bdi dir="ltr">{c.reservation_number}</bdi> : t("contract.direct")}</Fact>
              <Fact label={t("fields.agent")}>{c.agent_name ?? DASH}</Fact>
              {c.signed_at ? <Fact label={t("fields.signedAt")}>{formatDateTime(c.signed_at, locale)}</Fact> : null}
              <Fact label={t("fields.createdAt")}>{formatDateTime(c.created_at, locale)}</Fact>
            </dl>
            {c.notes ? <p className="mt-3 whitespace-pre-line rounded-md bg-muted/40 p-3 text-sm">{c.notes}</p> : null}
          </Section>

          {c.approvals.length ? (
            <Section title={t("contract.approvals")}>
              <ol className="space-y-3">
                {c.approvals.map((a) => (
                  <li key={a.id} className="space-y-1 text-sm">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-medium tabular-nums">
                        {t(`approvals.kind.${a.kind}`)}
                        {a.required_discount_pct ? ` · ${formatPct(a.required_discount_pct, locale)}` : ""}
                      </span>
                      <ApprovalBadge status={a.status} />
                    </div>
                    <p className="text-xs text-muted-foreground">{t("contract.requestedBy", { who: a.requested_by_name ?? "—", when: formatDateTime(a.requested_at, locale) })}</p>
                    {a.request_notes ? <p className="text-xs">{a.request_notes}</p> : null}
                    {a.decided_at ? <p className="text-xs text-muted-foreground">{t("contract.decidedBy", { who: a.decided_by_name ?? "—", when: formatDateTime(a.decided_at, locale) })}</p> : null}
                    {a.decision_notes ? <p className="text-xs">{a.decision_notes}</p> : null}
                  </li>
                ))}
              </ol>
            </Section>
          ) : null}

          {lifecycle.data ? <LifecyclePanel lifecycle={lifecycle.data} /> : null}
          {commission.data ? <ContractCommission commission={commission.data} /> : null}
        </div>
      </div>

      {can("payments:read") ? <div className="mt-4"><ContractFinance contract={c} /></div> : null}

      <ContractEditDialog contract={c} open={dialog === "edit"} onOpenChange={(o) => setDialog(o ? "edit" : null)} />
      <PartiesDialog contract={c} open={dialog === "parties"} onOpenChange={(o) => setDialog(o ? "parties" : null)} />
      <SignDialog contract={c} open={dialog === "sign"} onOpenChange={(o) => setDialog(o ? "sign" : null)} />
      <ReasonDialog
        open={dialog === "void"}
        onOpenChange={(o) => setDialog(o ? "void" : null)}
        title={t("contract.voidTitle", { number: c.contract_number })}
        description={c.reservation_id ? t("contract.voidHintReservation") : t("contract.voidHint")}
        confirmLabel={t("contract.voidConfirm")}
        required
        destructive
        onConfirm={async (reason) => {
          await action.mutateAsync({ id: c.id, action: "void", version: c.version, reason });
          toast.success(t("contract.voided", { number: c.contract_number }));
        }}
      />
    </>
  );
}

// ---------------- edit the draft ----------------

function ContractEditDialog({ contract: c, open, onOpenChange }: { contract: ContractDetail; open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("sales");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const save = useUpdateContract();
  const [discount, setDiscount] = useState("");
  const [maintenance, setMaintenance] = useState("");
  const [contractDate, setContractDate] = useState("");
  const [delivery, setDelivery] = useState("");
  const [notes, setNotes] = useState("");
  const [approvalNotes, setApprovalNotes] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!open) return;
    setDiscount(String(Number(c.discount_amount)));
    setMaintenance(String(Number(c.maintenance_deposit)));
    setContractDate(c.contract_date);
    setDelivery(c.delivery_date ?? "");
    setNotes(c.notes ?? "");
    setApprovalNotes("");
    setErrors({});
  }, [open, c]);

  const listPrice = Number(c.list_price);
  const pct = isMoney(discount) ? (Number(moneyValue(discount)) * 100) / listPrice : null;
  const limit = c.my_discount_limit !== null ? Number(c.my_discount_limit) : null;
  const discountChanged = isMoney(discount) && Number(moneyValue(discount)) !== Number(c.discount_amount);
  const needsApproval = discountChanged && pct !== null && limit !== null && pct > limit + 1e-9;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const next: Record<string, string> = {};
    if (!isMoney(discount)) next.discount = t("validation.amount");
    else if (Number(moneyValue(discount)) >= listPrice) next.discount = t("validation.discountOverPrice");
    if (!isMoney(maintenance)) next.maintenance = t("validation.amount");
    if (!contractDate) next.contractDate = t("validation.date");
    setErrors(next);
    if (Object.keys(next).length) return;
    const data: Record<string, unknown> = { version: c.version };
    if (discountChanged) data.discount_amount = moneyValue(discount);
    if (Number(moneyValue(maintenance)) !== Number(c.maintenance_deposit)) data.maintenance_deposit = moneyValue(maintenance);
    if (contractDate !== c.contract_date) data.contract_date = contractDate;
    if ((delivery || null) !== c.delivery_date) data.delivery_date = delivery || null;
    if (notes.trim() !== (c.notes ?? "")) data.notes = notes.trim() || null;
    if (needsApproval && approvalNotes.trim()) data.approval_notes = approvalNotes.trim();
    try {
      if (Object.keys(data).length > 1) {
        const out = await save.mutateAsync({ id: c.id, data: data as { version: number } });
        toast.success(out.status === "pending_approval" && c.status !== "pending_approval" ? t("dialog.contractPending", { number: c.contract_number }) : t("contract.saved"));
      }
      onOpenChange(false);
    } catch (error) {
      if (error instanceof ApiError && error.code === "VERSION_CONFLICT") {
        toast.error(errorText(error));
        onOpenChange(false);
        return;
      }
      setErrors({ root: errorText(error) });
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !save.isPending && onOpenChange(next)}>
      <DialogContent className="max-h-[92dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("contract.editTitle", { number: c.contract_number })}</DialogTitle>
          <DialogDescription>{t("contract.editHint", { price: formatEGP(c.list_price, locale) })}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          {errors.root ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root}</p> : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field
              label={t("fields.discount")}
              hint={pct !== null ? t("dialog.discountPct", { pct: formatPct(pct.toFixed(2), locale) }) + (limit !== null ? ` · ${t("contract.yourLimit", { limit: formatPct(limit, locale) })}` : "") : undefined}
              error={errors.discount}
            >
              {(f) => <Input {...f} value={discount} onChange={(e) => setDiscount(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.maintenance")} error={errors.maintenance}>
              {(f) => <Input {...f} value={maintenance} onChange={(e) => setMaintenance(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.contractDate")} error={errors.contractDate}>
              {(f) => <Input {...f} type="date" value={contractDate} onChange={(e) => setContractDate(e.target.value)} dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.deliveryDate")} optional={common("optional")}>
              {(f) => <Input {...f} type="date" value={delivery} onChange={(e) => setDelivery(e.target.value)} dir="ltr" className="text-start" />}
            </Field>
          </div>
          {needsApproval ? (
            <div className="space-y-3 rounded-md bg-warning/10 p-3">
              <p className="text-sm">{t("contract.willNeedApproval")}</p>
              <Field label={t("contract.approvalNotes")} optional={common("optional")}>
                {(f) => <textarea {...f} value={approvalNotes} onChange={(e) => setApprovalNotes(e.target.value)} rows={2} maxLength={1000} className={cn(inputClassName, "h-auto py-2")} />}
              </Field>
            </div>
          ) : null}
          <Field label={t("fields.notes")} optional={common("optional")}>
            {(f) => <textarea {...f} value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={2000} className={cn(inputClassName, "h-auto py-2")} />}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={save.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={save.isPending}>{common("saveChanges")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------- buyers and their shares ----------------

interface Row { contact_id: string; name: string; share: string }

function PartiesDialog({ contract: c, open, onOpenChange }: { contract: ContractDetail; open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("sales");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const save = useUpdateContract();
  const [rows, setRows] = useState<Row[]>([]);
  const [search, setSearch] = useState("");
  const q = useDebouncedValue(search);
  const contacts = useContacts({ q, size: 5 }, open && q.trim().length >= 2);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setRows(c.parties.map((p) => ({ contact_id: p.contact_id, name: contactName({ full_name_ar: p.contact_name_ar, full_name_en: p.contact_name_en }, locale), share: String(Number(p.share_pct)) })));
    setSearch("");
    setError(null);
  }, [open, c, locale]);

  const total = useMemo(() => rows.reduce((sum, r) => sum + (Number(r.share) || 0), 0), [rows]);
  const totalOk = Math.abs(total - 100) < 0.005;

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (rows.some((r) => !(Number(r.share) > 0)) || !totalOk) {
      setError(t("validation.shares"));
      return;
    }
    const parties: PartyIn[] = rows.map((r) => ({ contact_id: r.contact_id, share_pct: r.share }));
    try {
      await save.mutateAsync({ id: c.id, data: { version: c.version, parties } });
      toast.success(t("contract.partiesSaved"));
      onOpenChange(false);
    } catch (err) {
      setError(errorText(err));
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !save.isPending && onOpenChange(next)}>
      <DialogContent className="max-h-[92dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("contract.partiesTitle")}</DialogTitle>
          <DialogDescription>{t("contract.partiesHint")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          {error ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{error}</p> : null}
          <ul className="space-y-2">
            {rows.map((r, i) => (
              <li key={r.contact_id} className="flex items-center gap-2">
                <span className="min-w-0 flex-1 truncate text-sm font-medium">
                  {r.contact_id === c.contact_id ? <Star className="me-1 inline size-3.5 fill-current" aria-label={t("contract.primary")} /> : null}
                  {r.name}
                </span>
                <div className="relative w-28">
                  <Input
                    value={r.share}
                    onChange={(e) => setRows((all) => all.map((x, j) => (j === i ? { ...x, share: e.target.value } : x)))}
                    inputMode="decimal"
                    dir="ltr"
                    className="pe-7 text-start"
                    aria-label={t("contract.shareOf", { name: r.name })}
                  />
                  <span className="pointer-events-none absolute end-3 top-1/2 -translate-y-1/2 text-sm text-muted-foreground">%</span>
                </div>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={() => setRows((all) => all.filter((_, j) => j !== i))}
                  disabled={r.contact_id === c.contact_id}
                  aria-label={t("contract.removeParty", { name: r.name })}
                >
                  <Trash2 aria-hidden />
                </Button>
              </li>
            ))}
          </ul>
          <p className={cn("text-sm tabular-nums", totalOk ? "text-muted-foreground" : "text-destructive")}>{t("contract.sharesTotal", { total: formatPct(total.toFixed(2), locale) })}</p>
          <div className="space-y-2 border-t pt-4">
            <p className="text-sm font-medium">{t("contract.addParty")}</p>
            <div className="relative">
              <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
              <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("contract.searchContact")} aria-label={t("contract.searchContact")} className="ps-9" />
            </div>
            {contacts.data?.items
              .filter((x) => !rows.some((r) => r.contact_id === x.id))
              .map((x) => (
                <button
                  key={x.id}
                  type="button"
                  onClick={() => {
                    setRows((all) => [...all, { contact_id: x.id, name: contactName(x, locale), share: "0" }]);
                    setSearch("");
                  }}
                  className="flex w-full items-center justify-between gap-2 rounded-md border px-3 py-2 text-start text-sm hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <span className="font-medium">{contactName(x, locale)}</span>
                  <span className="inline-flex items-center gap-2 text-xs text-muted-foreground"><Phone value={x.primary_phone} /><Plus className="size-4" aria-hidden /></span>
                </button>
              ))}
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={save.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={save.isPending}>{common("saveChanges")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

// ---------------- signing ----------------

function SignDialog({ contract: c, open, onOpenChange }: { contract: ContractDetail; open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("sales");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const action = useContractAction();
  const docs = useDocuments({ contract_id: c.id }, open);
  const scans = (docs.data ?? []).filter((d) => d.kind === "contract_pdf");
  const [when, setWhen] = useState("");
  const [doc, setDoc] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setWhen(toCairoInput(new Date()));
    setDoc(c.signed_document_id ?? "");
    setError(null);
  }, [open, c]);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!when || new Date(fromCairoInput(when)).getTime() > Date.now() + 5 * 60_000) {
      setError(t("validation.future"));
      return;
    }
    try {
      await action.mutateAsync({ id: c.id, action: "sign", version: c.version, signed_at: fromCairoInput(when), signed_document_id: doc || null });
      toast.success(t("contract.signed", { number: c.contract_number }));
      onOpenChange(false);
    } catch (err) {
      setError(errorText(err));
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !action.isPending && onOpenChange(next)}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("contract.signTitle", { number: c.contract_number })}</DialogTitle>
          <DialogDescription>{t("contract.signHint", { net: formatEGP(c.net_price, locale) })}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          {error ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{error}</p> : null}
          <Field label={t("fields.signedAt")}>
            {(f) => <Input {...f} type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} dir="ltr" className="text-start" />}
          </Field>
          <Field label={t("contract.signedScan")} optional={common("optional")} hint={scans.length ? undefined : t("contract.noScans")}>
            {(f) => (
              <Select {...f} value={doc} onChange={(e) => setDoc(e.target.value)} disabled={!scans.length}>
                <option value="">{t("contract.scanLater")}</option>
                {scans.map((d) => <option key={d.id} value={d.id}>{d.title ?? d.filename}</option>)}
              </Select>
            )}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={action.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={action.isPending}><PenLine aria-hidden />{t("contract.signConfirm")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
