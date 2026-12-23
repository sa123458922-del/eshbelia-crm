"use client";

import { MoreHorizontal, Receipt, Search, SearchX } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { SortHeader } from "@/components/sort-header";
import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Field } from "@/components/ui/field";
import { Input, Select, inputClassName } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useCan } from "@/features/auth/use-session";
import { RefundDialog } from "@/features/finance/dialogs";
import { useProjects } from "@/features/inventory/api";
import { Phone, contactName } from "@/features/leads/ui";
import { useCancelReservation, useReservations, useUpdateReservation } from "@/features/sales/api";
import { SaleDialog } from "@/features/sales/dialogs";
import { ReasonDialog, ReservationBadge, relativeTime } from "@/features/sales/ui";
import { localName } from "@/features/shell/app-shell";
import { Link, type Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import { RESERVATION_STATUSES, type ReservationOut } from "@/lib/api/types";
import { formatDate, formatDateTime, formatEGP, fromCairoInput, toCairoInput } from "@/lib/format";
import { useDebouncedValue, useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 25;
const KEYS = ["q", "status", "project_id", "sort"] as const;

export function ReservationsView() {
  const t = useTranslations("sales");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const { values, page, update, clear, active } = useListParams(KEYS);
  const [search, setSearch] = useState(values.q);
  const debounced = useDebouncedValue(search);
  useEffect(() => {
    if (debounced !== values.q) update({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [debounced]);
  const projects = useProjects({ size: 100, sort: "name_ar" });
  const cancel = useCancelReservation();
  const [editing, setEditing] = useState<ReservationOut | null>(null);
  const [cancelling, setCancelling] = useState<ReservationOut | null>(null);
  const [contracting, setContracting] = useState<ReservationOut | null>(null);
  const [refunding, setRefunding] = useState<ReservationOut | null>(null);

  // "" = active only (the working view); "all" = every status.
  const status = values.status || "active";
  const query = useReservations({
    q: values.q,
    status: status === "all" ? undefined : [status],
    project_id: values.project_id,
    sort: values.sort || undefined,
    page,
    size: PAGE_SIZE,
  });
  const data = query.data;
  const sort = values.sort || "-reserved_at";
  const canManage = can("reservations:manage");

  return (
    <>
      <PageHeader title={t("reservations.title")} description={t("reservations.description")} />
      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b p-4 lg:flex-row lg:flex-wrap lg:items-center">
          <div className="relative lg:w-72">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("reservations.search")} aria-label={t("reservations.search")} className="ps-9" />
          </div>
          <div className="grid grid-cols-2 gap-3 lg:flex lg:flex-1">
            <Select value={values.status} onChange={(e) => update({ status: e.target.value })} aria-label={t("fields.status")} className="lg:w-40">
              <option value="">{t("reservationStatus.active")}</option>
              <option value="all">{t("list.allStatuses")}</option>
              {RESERVATION_STATUSES.filter((s) => s !== "active").map((s) => <option key={s} value={s}>{t(`reservationStatus.${s}`)}</option>)}
            </Select>
            <Select value={values.project_id} onChange={(e) => update({ project_id: e.target.value })} aria-label={t("fields.project")} className="lg:w-44">
              <option value="">{t("list.anyProject")}</option>
              {projects.data?.items.map((p) => <option key={p.id} value={p.id}>{localName(p, locale)}</option>)}
            </Select>
          </div>
        </div>
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState icon={SearchX} title={t("list.noMatches")} action={<Button variant="outline" size="sm" onClick={() => { setSearch(""); clear(); }}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={Receipt} title={t("reservations.empty")} description={t("reservations.emptyHint")} action={<Button asChild variant="outline"><Link href="/units">{t("reservations.toUnits")}</Link></Button>} />
          )
        ) : (
          <div className={cn("overflow-x-auto", query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <SortHeader field="reservation_number" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.number")}</SortHeader>
                  <TableHead>{t("fields.client")}</TableHead>
                  <TableHead>{t("fields.unit")}</TableHead>
                  <SortHeader field="deposit_amount" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.deposit")}</SortHeader>
                  <SortHeader field="reserved_at" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.reservedAt")}</SortHeader>
                  <SortHeader field="expires_at" sort={sort} onSort={(s) => update({ sort: s })}>{t("fields.expiresAt")}</SortHeader>
                  <TableHead>{t("fields.status")}</TableHead>
                  <TableHead><span className="sr-only">{common("actions")}</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 5 }, (_, i) => <TableRow key={i}><TableCell colSpan={8}><Skeleton className="h-9 w-full" /></TableCell></TableRow>)
                  : data.items.map((r) => {
                      const live = r.status === "active";
                      const soon = live && new Date(r.expires_at).getTime() - Date.now() < 2 * 86400_000;
                      return (
                        <TableRow key={r.id}>
                          <TableCell className="whitespace-nowrap font-medium" dir="ltr">{r.reservation_number}</TableCell>
                          <TableCell>
                            <Link href={`/leads/${r.lead_id}`} className="font-medium text-primary underline-offset-4 hover:underline">
                              {contactName({ full_name_ar: r.contact_name_ar, full_name_en: r.contact_name_en }, locale)}
                            </Link>
                            <p className="text-xs text-muted-foreground"><Phone value={r.contact_phone} />{r.agent_name ? ` · ${r.agent_name}` : ""}</p>
                          </TableCell>
                          <TableCell className="text-sm">
                            <span dir="ltr" className="font-medium">{r.unit_code}</span>
                            <p className="text-xs text-muted-foreground">{r.project_name_ar ? localName({ name_ar: r.project_name_ar, name_en: r.project_name_en }, locale) : ""}</p>
                          </TableCell>
                          <TableCell className="whitespace-nowrap text-sm tabular-nums">
                            {formatEGP(r.deposit_amount, locale)}
                            <p className="text-xs text-muted-foreground">{t("reservations.ofPrice", { price: formatEGP(r.unit_price_snapshot, locale) })}</p>
                            {r.deposit_receipt_number ? <p className="text-xs text-muted-foreground" dir="ltr">{r.deposit_receipt_number}</p> : null}
                            {Number(r.deposit_refunded) > 0 ? <p className="text-xs text-warning">{t("reservations.refunded", { amount: formatEGP(r.deposit_refunded, locale) })}</p> : null}
                          </TableCell>
                          <TableCell className="whitespace-nowrap text-sm text-muted-foreground">{formatDate(r.reserved_at, locale)}</TableCell>
                          <TableCell className={cn("whitespace-nowrap text-sm", soon ? "font-medium text-warning" : "text-muted-foreground")} title={formatDateTime(r.expires_at, locale)}>
                            {live ? relativeTime(r.expires_at, locale) : formatDate(r.expires_at, locale)}
                          </TableCell>
                          <TableCell>
                            <ReservationBadge status={r.status} />
                            {r.contract_id ? <Link href={`/contracts/${r.contract_id}`} className="ms-2 text-xs text-primary hover:underline">{t("reservations.openContract")}</Link> : null}
                          </TableCell>
                          <TableCell className="text-end">
                            {!live && (r.status === "cancelled" || r.status === "expired") && can("payments:record") && Number(r.deposit_refunded) < Number(r.deposit_amount) ? (
                              <Button variant="ghost" size="sm" onClick={() => setRefunding(r)}>{t("reservations.refund")}</Button>
                            ) : null}
                            {live && (canManage || can("contracts:manage")) ? (
                              <DropdownMenu>
                                <DropdownMenuTrigger asChild>
                                  <Button variant="ghost" size="icon" aria-label={t("reservations.actionsFor", { number: r.reservation_number })}><MoreHorizontal aria-hidden /></Button>
                                </DropdownMenuTrigger>
                                <DropdownMenuContent align="end">
                                  {can("contracts:manage") ? <DropdownMenuItem onSelect={() => setContracting(r)}>{t("card.draftContract")}</DropdownMenuItem> : null}
                                  {canManage ? <DropdownMenuItem onSelect={() => setEditing(r)}>{t("reservations.edit")}</DropdownMenuItem> : null}
                                  {canManage ? <DropdownMenuItem onSelect={() => setCancelling(r)} className="text-destructive focus:text-destructive">{t("reservations.cancel")}</DropdownMenuItem> : null}
                                </DropdownMenuContent>
                              </DropdownMenu>
                            ) : null}
                          </TableCell>
                        </TableRow>
                      );
                    })}
              </TableBody>
            </Table>
            {data ? <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} /> : null}
          </div>
        )}
      </Card>

      <ReservationEditDialog reservation={editing} onClose={() => setEditing(null)} />
      <ReasonDialog
        open={cancelling !== null}
        onOpenChange={(open) => !open && setCancelling(null)}
        title={t("reservations.cancelTitle", { number: cancelling?.reservation_number ?? "" })}
        description={t("reservations.cancelHint")}
        confirmLabel={t("reservations.cancelConfirm")}
        required
        destructive
        onConfirm={async (reason) => {
          if (!cancelling) return;
          await cancel.mutateAsync({ id: cancelling.id, version: cancelling.version, reason });
          toast.success(t("reservations.cancelled", { number: cancelling.reservation_number }));
        }}
      />
      <RefundDialog reservation={refunding} onClose={() => setRefunding(null)} />
      {contracting ? (
        <SaleDialog mode="contract" open onOpenChange={(open) => !open && setContracting(null)} reservation={contracting} />
      ) : null}
    </>
  );
}

function ReservationEditDialog({ reservation, onClose }: { reservation: ReservationOut | null; onClose: () => void }) {
  const t = useTranslations("sales");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const save = useUpdateReservation();
  const [receipt, setReceipt] = useState("");
  const [expires, setExpires] = useState("");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!reservation) return;
    setReceipt(reservation.receipt_number ?? "");
    setExpires(toCairoInput(new Date(reservation.expires_at)));
    setNotes(reservation.notes ?? "");
    setError(null);
  }, [reservation]);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!reservation) return;
    if (!expires || new Date(fromCairoInput(expires)).getTime() <= Date.now()) {
      setError(t("validation.expiryPast"));
      return;
    }
    const data: Record<string, unknown> = { version: reservation.version };
    if (receipt.trim() !== (reservation.receipt_number ?? "")) data.receipt_number = receipt.trim() || null;
    if (fromCairoInput(expires) !== fromCairoInput(toCairoInput(new Date(reservation.expires_at)))) data.expires_at = fromCairoInput(expires);
    if (notes.trim() !== (reservation.notes ?? "")) data.notes = notes.trim() || null;
    try {
      if (Object.keys(data).length > 1) await save.mutateAsync({ id: reservation.id, data: data as { version: number } });
      toast.success(t("reservations.saved", { number: reservation.reservation_number }));
      onClose();
    } catch (err) {
      if (err instanceof ApiError && err.code === "VERSION_CONFLICT") {
        toast.error(errorText(err));
        onClose();
        return;
      }
      setError(errorText(err));
    }
  };

  return (
    <Dialog open={reservation !== null} onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("reservations.editTitle", { number: reservation?.reservation_number ?? "" })}</DialogTitle>
          <DialogDescription>{t("reservations.editHint")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          {error ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{error}</p> : null}
          <Field label={t("fields.expiresAt")}>
            {(c) => <Input {...c} type="datetime-local" value={expires} onChange={(e) => setExpires(e.target.value)} dir="ltr" className="text-start" />}
          </Field>
          <Field label={t("fields.receipt")} optional={common("optional")}>
            {(c) => <Input {...c} value={receipt} onChange={(e) => setReceipt(e.target.value)} dir="ltr" className="text-start" maxLength={40} />}
          </Field>
          <Field label={t("fields.notes")} optional={common("optional")}>
            {(c) => <textarea {...c} value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} maxLength={2000} className={cn(inputClassName, "h-auto py-2")} />}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={save.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={save.isPending}>{common("saveChanges")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
