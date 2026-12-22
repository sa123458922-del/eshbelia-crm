"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Landmark, MoreHorizontal, Pencil, Plus, Search, SearchX, Trash2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Field } from "@/components/ui/field";
import { Input, inputClassName } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useDeleteLandOwner, useLandOwners, useSaveLandOwner } from "@/features/inventory/api";
import { displayName } from "@/features/shell/app-shell";
import { ApiError } from "@/lib/api/client";
import { applyServerErrors, useErrorText } from "@/lib/api/errors";
import type { LandOwnerOut } from "@/lib/api/types";
import { useDebouncedValue, useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 20;
const FIELDS = ["full_name_ar", "full_name_en", "phone", "national_id", "notes"] as const;
const toWestern = (v: string) => v.replace(/[٠-٩]/g, (d) => String(d.charCodeAt(0) - 0x660)).replace(/[۰-۹]/g, (d) => String(d.charCodeAt(0) - 0x6f0));

function OwnerDialog({ open, owner, onOpenChange }: { open: boolean; owner: LandOwnerOut | null; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("inventory");
  const common = useTranslations("common");
  const locale = useLocale();
  const errorText = useErrorText();
  const save = useSaveLandOwner();
  const schema = z.object({
    full_name_ar: z.string().trim().min(2, t("validation.nameAr")),
    full_name_en: z.string().trim().refine((v) => v === "" || v.length >= 2, t("validation.nameEn")),
    phone: z.string().trim().refine((v) => v === "" || (v.match(/\p{Nd}/gu)?.length ?? 0) >= 8, t("validation.phone")),
    national_id: z.string().trim().refine((v) => v === "" || /^[23]\d{13}$/.test(toWestern(v).replace(/[\s-]/g, "")), t("validation.nationalId")),
    notes: z.string().max(2000),
  });
  type Values = z.infer<typeof schema>;
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched" });
  const { errors, isSubmitting, dirtyFields } = form.formState;
  useEffect(() => {
    if (open) form.reset({ full_name_ar: owner?.full_name_ar ?? "", full_name_en: owner?.full_name_en ?? "", phone: owner?.phone_e164 ?? "", national_id: "", notes: owner?.notes ?? "" });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when (re)opened
  }, [open, owner]);

  const onSubmit = form.handleSubmit(async (v) => {
    const payload: Record<string, unknown> = {
      full_name_ar: v.full_name_ar,
      full_name_en: v.full_name_en || null,
      phone: v.phone || null,
      notes: v.notes.trim() || null,
    };
    // An empty ID box on edit means "keep the stored one" (it is never sent back to us).
    if (v.national_id || !owner) payload.national_id = v.national_id || null;
    try {
      if (owner) {
        const changed = Object.fromEntries(Object.entries(payload).filter(([key]) => key in dirtyFields));
        if (Object.keys(changed).length) await save.mutateAsync({ id: owner.id, data: { ...changed, version: owner.version } });
        toast.success(t("owners.saved", { name: displayName(v, locale) }));
      } else {
        await save.mutateAsync({ data: payload as never });
        toast.success(t("owners.created", { name: displayName(v, locale) }));
      }
      onOpenChange(false);
    } catch (error) {
      if (error instanceof ApiError && error.code === "VERSION_CONFLICT") {
        toast.error(errorText(error));
        onOpenChange(false);
        return;
      }
      if (!applyServerErrors(error, form.setError, FIELDS, errorText, { PHONE_INVALID: "phone" })) form.setError("root", { message: errorText(error) });
    }
  });

  return (
    <Dialog open={open} onOpenChange={(next) => !isSubmitting && onOpenChange(next)}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{owner ? t("owners.editTitle", { name: displayName(owner, locale) }) : t("owners.add")}</DialogTitle>
          <DialogDescription>{t("owners.formDescription")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          {errors.root?.message ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root.message}</p> : null}
          <Field label={t("fields.fullNameAr")} error={errors.full_name_ar?.message}>
            {(c) => <Input {...c} {...form.register("full_name_ar")} dir="rtl" lang="ar" autoComplete="off" />}
          </Field>
          <Field label={t("fields.fullNameEn")} optional={common("optional")} error={errors.full_name_en?.message}>
            {(c) => <Input {...c} {...form.register("full_name_en")} dir="ltr" lang="en" className="text-start" autoComplete="off" />}
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.phone")} optional={common("optional")} hint={t("hints.phone")} error={errors.phone?.message}>
              {(c) => <Input {...c} {...form.register("phone")} type="tel" dir="ltr" className="text-start" autoComplete="off" />}
            </Field>
            <Field
              label={t("fields.nationalId")}
              optional={common("optional")}
              hint={owner?.national_id_last4 ? t("hints.nationalIdKept", { last4: owner.national_id_last4 }) : t("hints.nationalId")}
              error={errors.national_id?.message}
            >
              {(c) => <Input {...c} {...form.register("national_id")} inputMode="numeric" dir="ltr" className="text-start" autoComplete="off" />}
            </Field>
          </div>
          <Field label={t("fields.notes")} optional={common("optional")}>
            {(c) => <textarea {...c} {...form.register("notes")} rows={3} className={cn(inputClassName, "h-auto py-2")} />}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={isSubmitting}>{common("cancel")}</Button>
            <SubmitButton pending={isSubmitting}>{owner ? common("saveChanges") : t("owners.add")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function LandOwnersView() {
  const t = useTranslations("inventory");
  const common = useTranslations("common");
  const locale = useLocale();
  const errorText = useErrorText();
  const { values, page, update, clear, active } = useListParams(["q"] as const);
  const [search, setSearch] = useState(values.q);
  const debounced = useDebouncedValue(search);
  useEffect(() => {
    if (debounced !== values.q) update({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [debounced]);
  const query = useLandOwners({ q: values.q, page, size: PAGE_SIZE });
  const remove = useDeleteLandOwner();
  const [dialog, setDialog] = useState<{ owner: LandOwnerOut | null } | null>(null);
  const [deleting, setDeleting] = useState<LandOwnerOut | null>(null);
  const data = query.data;

  const onDelete = async () => {
    if (!deleting) return;
    try {
      await remove.mutateAsync(deleting.id);
      toast.success(t("owners.deleted", { name: displayName(deleting, locale) }));
    } catch (error) {
      toast.error(errorText(error));
    }
    setDeleting(null);
  };

  return (
    <>
      <PageHeader
        title={t("owners.title")}
        description={t("owners.description")}
        actions={<Button onClick={() => setDialog({ owner: null })}><Plus aria-hidden />{t("owners.add")}</Button>}
      />
      <Card className="overflow-hidden">
        <div className="border-b p-4">
          <div className="relative max-w-md">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("owners.searchPlaceholder")} aria-label={t("owners.searchPlaceholder")} className="ps-9" />
          </div>
        </div>
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState icon={SearchX} title={t("owners.noMatches")} action={<Button variant="outline" size="sm" onClick={() => { setSearch(""); clear(); }}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={Landmark} title={t("owners.empty")} description={t("owners.emptyHint")} action={<Button onClick={() => setDialog({ owner: null })}>{t("owners.add")}</Button>} />
          )
        ) : (
          <div className={cn(query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>{t("fields.fullNameAr")}</TableHead>
                  <TableHead>{t("fields.phone")}</TableHead>
                  <TableHead>{t("fields.nationalId")}</TableHead>
                  <TableHead className="w-12"><span className="sr-only">{common("actions")}</span></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 3 }, (_, i) => <TableRow key={i}><TableCell colSpan={4}><Skeleton className="h-9 w-full" /></TableCell></TableRow>)
                  : data.items.map((o) => (
                      <TableRow key={o.id}>
                        <TableCell>
                          <p className="font-medium">{displayName(o, locale)}</p>
                          {o.notes ? <p className="line-clamp-1 text-xs text-muted-foreground">{o.notes}</p> : null}
                        </TableCell>
                        <TableCell><span dir="ltr">{o.phone_e164 ?? "—"}</span></TableCell>
                        <TableCell className="tabular-nums">{o.national_id_last4 ? <span dir="ltr">•••• {o.national_id_last4}</span> : "—"}</TableCell>
                        <TableCell>
                          <DropdownMenu>
                            <DropdownMenuTrigger asChild>
                              <Button variant="ghost" size="icon" aria-label={t("owners.actions", { name: displayName(o, locale) })}><MoreHorizontal aria-hidden /></Button>
                            </DropdownMenuTrigger>
                            <DropdownMenuContent align="end">
                              <DropdownMenuItem onSelect={() => setDialog({ owner: o })}><Pencil aria-hidden />{common("edit")}</DropdownMenuItem>
                              <DropdownMenuSeparator />
                              <DropdownMenuItem onSelect={() => setDeleting(o)} className="text-destructive focus:text-destructive"><Trash2 aria-hidden />{common("delete")}</DropdownMenuItem>
                            </DropdownMenuContent>
                          </DropdownMenu>
                        </TableCell>
                      </TableRow>
                    ))}
              </TableBody>
            </Table>
            {data ? <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} /> : null}
          </div>
        )}
      </Card>
      <OwnerDialog open={dialog !== null} owner={dialog?.owner ?? null} onOpenChange={(open) => !open && setDialog(null)} />
      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={deleting ? t("owners.deleteTitle", { name: displayName(deleting, locale) }) : ""}
        description={t("owners.deleteDescription")}
        confirmLabel={t("owners.deleteConfirm")}
        pending={remove.isPending}
        onConfirm={() => void onDelete()}
      />
    </>
  );
}
