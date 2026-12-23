"use client";

import { Check, Search } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input, Select, inputClassName } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useUnits } from "@/features/inventory/api";
import { useLeads } from "@/features/leads/api";
import { Phone, StageBadge, contactName } from "@/features/leads/ui";
import { useCreateContract, useCreateHold, useCreateReservation } from "@/features/sales/api";
import { formatPct, isMoney, moneyValue } from "@/features/sales/ui";
import { useRouter, type Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import type { PaymentChannel, ReservationOut } from "@/lib/api/types";
import { formatEGP, fromCairoInput, toCairoInput } from "@/lib/format";
import { useDebouncedValue } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

/** A deposit is paid on the spot: no cheques (they would hold the unit before clearing). */
type DepositMethod = Exclude<PaymentChannel, "cheque">;
const DEPOSIT_METHODS: readonly DepositMethod[] = ["cash", "bank_transfer", "card", "instapay"];

export type SaleMode = "hold" | "reserve" | "contract";

export interface SaleUnit {
  id: string;
  code: string;
  project_id: string;
  total_price: string | null;
}

export interface SaleLead {
  id: string;
  name: string;
  project_id: string | null;
  /** The unit this lead holds now, if any: reserving or contracting starts from it. */
  held_unit_id?: string | null;
}

// ---------------- pickers ----------------

function LeadPicker({ projectId, value, onChange }: { projectId: string; value: string; onChange: (id: string) => void }) {
  const t = useTranslations("sales.dialog");
  const locale = useLocale() as Locale;
  const [search, setSearch] = useState("");
  const q = useDebouncedValue(search);
  const leads = useLeads({ q, open_only: "true", project_id: projectId, size: 6, sort: "-last_inquiry_at" });
  return (
    <div className="space-y-2">
      <div className="relative">
        <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
        <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("searchLead")} aria-label={t("searchLead")} className="ps-9" />
      </div>
      <div role="radiogroup" aria-label={t("lead")} className="max-h-56 space-y-1 overflow-y-auto">
        {leads.isLoading ? (
          <Skeleton className="h-24 w-full" />
        ) : leads.data?.items.length ? (
          leads.data.items.map((l) => {
            const selected = l.id === value;
            return (
              <button
                key={l.id}
                type="button"
                role="radio"
                aria-checked={selected}
                onClick={() => onChange(l.id)}
                className={cn(
                  "flex w-full items-center gap-3 rounded-md border px-3 py-2 text-start text-sm transition-colors hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  selected && "border-primary bg-primary/5",
                )}
              >
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{contactName({ full_name_ar: l.contact_name_ar, full_name_en: l.contact_name_en }, locale)}</span>
                  <span className="block text-xs text-muted-foreground"><Phone value={l.primary_phone} />{l.assigned_to_name ? ` · ${l.assigned_to_name}` : ""}</span>
                </span>
                <StageBadge stage={l.stage} />
                {selected ? <Check className="size-4 text-primary" aria-hidden /> : null}
              </button>
            );
          })
        ) : (
          <p className="rounded-md bg-muted/40 p-3 text-sm text-muted-foreground">{t("noLeads")}</p>
        )}
      </div>
    </div>
  );
}

function UnitPicker({ projectId, value, heldUnitId, onChange, error }: { projectId: string; value: string; heldUnitId?: string | null; onChange: (id: string, price: string | null) => void; error?: string }) {
  const t = useTranslations("sales.dialog");
  const locale = useLocale() as Locale;
  const units = useUnits({ project_id: projectId, status: heldUnitId ? ["available", "on_hold"] : ["available"], size: 100, sort: "code" });
  const options = (units.data?.items ?? []).filter((u) => u.status === "available" || u.id === heldUnitId);
  // A preselected unit (the one this lead holds) needs its price shown too.
  const selectedPrice = options.find((u) => u.id === value)?.total_price ?? null;
  useEffect(() => {
    if (value && selectedPrice) onChange(value, selectedPrice);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- report once the list has it
  }, [value, selectedPrice]);
  return (
    <Field label={t("unit")} error={error}>
      {(c) => (
        <Select
          {...c}
          value={value}
          onChange={(e) => {
            const unit = options.find((u) => u.id === e.target.value);
            onChange(e.target.value, unit?.total_price ?? null);
          }}
          disabled={units.isLoading}
        >
          <option value="">{units.isLoading ? t("loadingUnits") : options.length ? t("chooseUnit") : t("noUnits")}</option>
          {options.map((u) => (
            <option key={u.id} value={u.id} disabled={!u.total_price}>
              {u.code} — {u.total_price ? formatEGP(u.total_price, locale) : t("notPriced")}
              {u.id === heldUnitId ? ` (${t("heldByLead")})` : ""}
            </option>
          ))}
        </Select>
      )}
    </Field>
  );
}

// ---------------- the dialog ----------------

export function SaleDialog({
  mode,
  open,
  onOpenChange,
  unit,
  lead,
  reservation,
}: {
  mode: SaleMode;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Starting from a unit: pick the lead. */
  unit?: SaleUnit;
  /** Starting from a lead: pick the unit. */
  lead?: SaleLead;
  /** A contract from this reservation (its frozen price). */
  reservation?: ReservationOut;
}) {
  const t = useTranslations("sales");
  const fin = useTranslations("finance");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const router = useRouter();
  const hold = useCreateHold();
  const reserve = useCreateReservation();
  const contract = useCreateContract();

  const [leadId, setLeadId] = useState("");
  const [unitId, setUnitId] = useState("");
  const [price, setPrice] = useState<string | null>(null);
  const [deposit, setDeposit] = useState("");
  const [receipt, setReceipt] = useState("");
  const [depositMethod, setDepositMethod] = useState<DepositMethod>("cash");
  const [depositReference, setDepositReference] = useState("");
  const [when, setWhen] = useState("");
  const [discount, setDiscount] = useState("");
  const [maintenance, setMaintenance] = useState("");
  const [contractDate, setContractDate] = useState("");
  const [delivery, setDelivery] = useState("");
  const [notes, setNotes] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [pending, setPending] = useState(false);

  useEffect(() => {
    if (!open) return;
    setLeadId(lead?.id ?? reservation?.lead_id ?? "");
    const startUnit = unit?.id ?? reservation?.unit_id ?? lead?.held_unit_id ?? "";
    setUnitId(startUnit);
    setPrice(reservation?.unit_price_snapshot ?? unit?.total_price ?? null);
    setDeposit("");
    setReceipt("");
    setDepositMethod("cash");
    setDepositReference("");
    setWhen(toCairoInput(new Date()));
    setDiscount("");
    setMaintenance("");
    setContractDate(toCairoInput(new Date()).slice(0, 10));
    setDelivery("");
    setNotes("");
    setErrors({});
  }, [open, lead, unit, reservation]);

  const projectId = unit?.project_id ?? lead?.project_id ?? "";
  const listPrice = price ? Number(price) : null;
  const discountPct = useMemo(() => {
    if (!listPrice || !isMoney(discount) || !moneyValue(discount)) return null;
    return (Number(moneyValue(discount)) * 100) / listPrice;
  }, [discount, listPrice]);

  const titles: Record<SaleMode, string> = {
    hold: t("dialog.holdTitle"),
    reserve: t("dialog.reserveTitle"),
    contract: t("dialog.contractTitle"),
  };
  const subject = unit ? unit.code : lead ? lead.name : reservation ? reservation.reservation_number : "";

  const validate = (): boolean => {
    const next: Record<string, string> = {};
    if (!reservation && !leadId) next.lead = t("validation.lead");
    if (!reservation && !unitId) next.unit = t("validation.unit");
    if (mode === "reserve") {
      if (!isMoney(deposit, { allowZero: false })) next.deposit = t("validation.amount");
      else if (listPrice && Number(moneyValue(deposit)) > listPrice) next.deposit = t("validation.depositOverPrice");
      if (when && new Date(fromCairoInput(when)).getTime() > Date.now() + 5 * 60_000) next.when = t("validation.future");
    }
    if (mode === "contract") {
      if (discount && !isMoney(discount)) next.discount = t("validation.amount");
      else if (listPrice && discount && Number(moneyValue(discount)) >= listPrice) next.discount = t("validation.discountOverPrice");
      if (maintenance && !isMoney(maintenance)) next.maintenance = t("validation.amount");
      if (!contractDate) next.contractDate = t("validation.date");
    }
    setErrors(next);
    return Object.keys(next).length === 0;
  };

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!validate()) return;
    setPending(true);
    try {
      if (mode === "hold") {
        await hold.mutateAsync({ unit_id: unitId, lead_id: leadId, notes: notes.trim() || null });
        toast.success(t("dialog.held"));
      } else if (mode === "reserve") {
        const out = await reserve.mutateAsync({
          unit_id: unitId,
          lead_id: leadId,
          deposit_amount: moneyValue(deposit),
          receipt_number: receipt.trim() || null,
          deposit_method: depositMethod,
          deposit_reference: depositMethod === "cash" ? null : depositReference.trim() || null,
          reserved_at: when ? fromCairoInput(when) : null,
          notes: notes.trim() || null,
        });
        toast.success(t("dialog.reserved", { number: out.reservation_number }));
      } else {
        const out = await contract.mutateAsync({
          ...(reservation ? { reservation_id: reservation.id } : { lead_id: leadId, unit_id: unitId }),
          discount_amount: moneyValue(discount) || "0",
          maintenance_deposit: moneyValue(maintenance) || "0",
          contract_date: contractDate,
          delivery_date: delivery || null,
          notes: notes.trim() || null,
        });
        toast.success(out.status === "pending_approval" ? t("dialog.contractPending", { number: out.contract_number }) : t("dialog.contractDrafted", { number: out.contract_number }));
        router.push(`/contracts/${out.id}`);
      }
      onOpenChange(false);
    } catch (error) {
      const field: Record<string, string> = {
        deposit_amount: "deposit",
        receipt_number: "receipt",
        deposit_reference: "depositReference",
        reserved_at: "when",
        discount_amount: "discount",
        maintenance_deposit: "maintenance",
      };
      let target: string | undefined;
      if (error instanceof ApiError) {
        const raw = error.code === "CODE_TAKEN" ? "receipt_number" : error.problem.field ?? error.problem.errors?.[0]?.field;
        target = typeof raw === "string" ? field[raw.replace(/^body\./, "")] : undefined;
      }
      setErrors(target ? { [target]: errorText(error) } : { root: errorText(error) });
    } finally {
      setPending(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !pending && onOpenChange(next)}>
      <DialogContent className="max-h-[92dvh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{titles[mode]}{subject ? <span className="text-muted-foreground"> · <bdi>{subject}</bdi></span> : null}</DialogTitle>
          <DialogDescription>{t(`dialog.${mode}Hint`)}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          {errors.root ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root}</p> : null}

          {!reservation && unit ? (
            <div className="space-y-1.5">
              <p className="text-sm font-medium">{t("dialog.lead")}</p>
              <LeadPicker projectId={projectId} value={leadId} onChange={(id) => { setLeadId(id); setErrors((e) => ({ ...e, lead: "" })); }} />
              {errors.lead ? <p className="text-sm text-destructive" role="alert">{errors.lead}</p> : null}
            </div>
          ) : null}
          {!reservation && lead ? (
            projectId ? (
              <UnitPicker
                projectId={projectId}
                value={unitId}
                heldUnitId={mode === "hold" ? null : lead.held_unit_id}
                onChange={(id, p) => { setUnitId(id); setPrice(p); setErrors((e) => ({ ...e, unit: "" })); }}
                error={errors.unit || undefined}
              />
            ) : (
              <p className="rounded-md bg-warning/10 p-3 text-sm">{t("dialog.needsProject")}</p>
            )
          ) : null}

          {listPrice ? (
            <div className="flex items-baseline justify-between rounded-md bg-muted/40 px-3 py-2 text-sm">
              <span className="text-muted-foreground">{reservation ? t("dialog.frozenPrice") : t("dialog.price")}</span>
              <span className="font-semibold tabular-nums">{formatEGP(listPrice, locale)}</span>
            </div>
          ) : null}

          {mode === "reserve" ? (
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={t("fields.deposit")} error={errors.deposit || undefined}>
                {(c) => <Input {...c} value={deposit} onChange={(e) => setDeposit(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" autoFocus={Boolean(lead)} />}
              </Field>
              <Field label={t("fields.receipt")} optional={common("optional")} error={errors.receipt || undefined}>
                {(c) => <Input {...c} value={receipt} onChange={(e) => setReceipt(e.target.value)} dir="ltr" className="text-start" maxLength={40} />}
              </Field>
              <Field label={fin("fields.method")}>
                {(c) => (
                  <Select {...c} value={depositMethod} onChange={(e) => setDepositMethod(e.target.value as DepositMethod)}>
                    {DEPOSIT_METHODS.map((m) => <option key={m} value={m}>{fin(`method.${m}`)}</option>)}
                  </Select>
                )}
              </Field>
              {depositMethod !== "cash" ? (
                <Field label={fin("fields.reference")} optional={common("optional")} error={errors.depositReference || undefined}>
                  {(c) => <Input {...c} value={depositReference} onChange={(e) => setDepositReference(e.target.value)} dir="ltr" className="text-start" maxLength={80} />}
                </Field>
              ) : <div className="hidden sm:block" />}
              <Field label={t("fields.reservedAt")} error={errors.when || undefined} className="sm:col-span-2">
                {(c) => <Input {...c} type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} dir="ltr" className="text-start" />}
              </Field>
            </div>
          ) : null}

          {mode === "contract" ? (
            <div className="grid gap-4 sm:grid-cols-2">
              <Field
                label={t("fields.discount")}
                optional={common("optional")}
                hint={discountPct !== null ? t("dialog.discountPct", { pct: formatPct(discountPct.toFixed(2), locale) }) : t("dialog.discountHint")}
                error={errors.discount || undefined}
              >
                {(c) => <Input {...c} value={discount} onChange={(e) => setDiscount(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" />}
              </Field>
              <Field label={t("fields.maintenance")} optional={common("optional")} error={errors.maintenance || undefined}>
                {(c) => <Input {...c} value={maintenance} onChange={(e) => setMaintenance(e.target.value)} inputMode="decimal" dir="ltr" className="text-start" />}
              </Field>
              <Field label={t("fields.contractDate")} error={errors.contractDate || undefined}>
                {(c) => <Input {...c} type="date" value={contractDate} onChange={(e) => setContractDate(e.target.value)} dir="ltr" className="text-start" />}
              </Field>
              <Field label={t("fields.deliveryDate")} optional={common("optional")}>
                {(c) => <Input {...c} type="date" value={delivery} onChange={(e) => setDelivery(e.target.value)} dir="ltr" className="text-start" />}
              </Field>
              {listPrice && discountPct !== null ? (
                <p className="text-sm text-muted-foreground sm:col-span-2">
                  {t("dialog.net", { net: formatEGP(listPrice - Number(moneyValue(discount)), locale) })}
                </p>
              ) : null}
            </div>
          ) : null}

          <Field label={t("fields.notes")} optional={common("optional")}>
            {(c) => <textarea {...c} value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={mode === "hold" ? 300 : 2000} className={cn(inputClassName, "h-auto py-2")} />}
          </Field>

          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={pending}>{common("cancel")}</Button>
            <SubmitButton pending={pending}>{t(`dialog.${mode}Submit`)}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
