"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { FileSpreadsheet, Plus } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { EmptyState, ErrorState } from "@/components/page";
import { SubmitButton } from "@/components/submit-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useCan } from "@/features/auth/use-session";
import { useCreatePriceList, usePriceLists } from "@/features/inventory/api";
import { Link, useRouter, type Locale } from "@/i18n/routing";
import { applyServerErrors, useErrorText } from "@/lib/api/errors";
import type { PriceListOut, PriceListStatus } from "@/lib/api/types";
import { formatDateTime, formatNumber } from "@/lib/format";

export function PriceListStatusBadge({ status }: { status: PriceListStatus }) {
  const t = useTranslations("inventory.priceListStatus");
  const variant = status === "active" ? "success" : status === "draft" ? "warning" : "secondary";
  return <Badge variant={variant}>{t(status)}</Badge>;
}

export function PriceListsTab({ projectId }: { projectId: string }) {
  const t = useTranslations("inventory");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const query = usePriceLists(projectId);
  const [createOpen, setCreateOpen] = useState(false);

  if (query.isError) return <Card><ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} /></Card>;
  if (!query.data) return <Skeleton className="h-48 w-full" />;
  const lists = query.data;
  const canPrice = can("prices:manage");

  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <p className="max-w-2xl text-sm text-muted-foreground">{t("priceLists.description")}</p>
        {canPrice ? (
          <Button onClick={() => setCreateOpen(true)}>
            <Plus aria-hidden />
            {t("priceLists.add")}
          </Button>
        ) : null}
      </div>
      <Card className="overflow-hidden">
        {lists.length === 0 ? (
          <EmptyState icon={FileSpreadsheet} title={t("priceLists.empty")} description={canPrice ? t("priceLists.emptyHint") : undefined} action={canPrice ? <Button onClick={() => setCreateOpen(true)}>{t("priceLists.add")}</Button> : null} />
        ) : (
          <Table>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>{t("fields.priceList")}</TableHead>
                <TableHead>{t("fields.status")}</TableHead>
                <TableHead>{t("fields.effective")}</TableHead>
                <TableHead>{t("fields.units")}</TableHead>
                <TableHead>{t("fields.approvedBy")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {lists.map((pl) => (
                <TableRow key={pl.id}>
                  <TableCell>
                    <Link href={`/price-lists/${pl.id}`} className="font-medium text-primary underline-offset-4 hover:underline">
                      {t("priceLists.name", { number: pl.number, name: pl.name })}
                    </Link>
                  </TableCell>
                  <TableCell><PriceListStatusBadge status={pl.status} /></TableCell>
                  <TableCell className="tabular-nums">
                    {pl.effective_from ? (pl.effective_to ? t("priceLists.range", { from: pl.effective_from, to: pl.effective_to }) : t("priceLists.since", { from: pl.effective_from })) : "—"}
                  </TableCell>
                  <TableCell className="tabular-nums">{formatNumber(pl.item_count, locale)}</TableCell>
                  <TableCell>
                    {pl.approved_by_name ? (
                      <span>
                        {pl.approved_by_name}
                        {pl.approved_at ? <span className="block text-xs text-muted-foreground">{formatDateTime(pl.approved_at, locale)}</span> : null}
                      </span>
                    ) : "—"}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Card>
      <CreatePriceListDialog projectId={projectId} lists={lists} open={createOpen} onOpenChange={setCreateOpen} />
    </div>
  );
}

function CreatePriceListDialog({
  projectId,
  lists,
  open,
  onOpenChange,
}: {
  projectId: string;
  lists: PriceListOut[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("inventory");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const router = useRouter();
  const create = useCreatePriceList(projectId);
  const schema = z.object({ name: z.string().trim().min(2, t("validation.name")).max(120), copy_from_id: z.string() });
  type Values = z.infer<typeof schema>;
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched" });
  const { errors, isSubmitting } = form.formState;
  const active = lists.find((pl) => pl.status === "active");
  useEffect(() => {
    if (open) form.reset({ name: "", copy_from_id: active?.id ?? lists[0]?.id ?? "" });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when (re)opened
  }, [open]);

  const onSubmit = form.handleSubmit(async (v) => {
    try {
      const created = await create.mutateAsync({ name: v.name, copy_from_id: v.copy_from_id || null });
      toast.success(t("priceLists.created", { number: created.number }));
      onOpenChange(false);
      router.push(`/price-lists/${created.id}`);
    } catch (error) {
      if (!applyServerErrors(error, form.setError, ["name", "copy_from_id"], errorText)) form.setError("root", { message: errorText(error) });
    }
  });

  return (
    <Dialog open={open} onOpenChange={(next) => !isSubmitting && onOpenChange(next)}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("priceLists.add")}</DialogTitle>
          <DialogDescription>{t("priceLists.createDescription")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          {errors.root?.message ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root.message}</p> : null}
          <Field label={t("fields.listName")} hint={t("hints.listName")} error={errors.name?.message}>
            {(c) => <Input {...c} {...form.register("name")} autoComplete="off" />}
          </Field>
          <Field label={t("fields.copyFrom")} hint={t("hints.copyFrom")}>
            {(c) => (
              <Select {...c} {...form.register("copy_from_id")}>
                <option value="">{t("priceLists.startEmpty")}</option>
                {lists.map((pl) => (
                  <option key={pl.id} value={pl.id}>
                    {t("priceLists.name", { number: pl.number, name: pl.name })} · {t(`priceListStatus.${pl.status}`)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={isSubmitting}>{common("cancel")}</Button>
            <SubmitButton pending={isSubmitting}>{t("priceLists.createSubmit")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
