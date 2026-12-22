"use client";

import { Ban, Lock, Pencil, Plus } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { EmptyState, ErrorState, PageHeader } from "@/components/page";
import { SubmitButton } from "@/components/submit-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { toWestern } from "@/features/leads/ui";
import { useLostReasons, useSaveLostReason } from "@/features/pipeline/api";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import type { LostReasonOut } from "@/lib/api/types";

function ReasonDialog({ reason, open, onOpenChange }: { reason?: LostReasonOut; open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("pipeline.lostReasons");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const save = useSaveLostReason();
  const [nameAr, setNameAr] = useState("");
  const [nameEn, setNameEn] = useState("");
  const [order, setOrder] = useState("100");
  const [errors, setErrors] = useState<{ nameAr?: string; order?: string; root?: string }>({});
  useEffect(() => {
    if (!open) return;
    setNameAr(reason?.name_ar ?? "");
    setNameEn(reason?.name_en ?? "");
    setOrder(String(reason?.sort_order ?? 100));
    setErrors({});
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when (re)opened
  }, [open]);

  const onSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const sort = Number(toWestern(order).trim());
    const next: typeof errors = {};
    if (!nameAr.trim()) next.nameAr = t("validation.nameAr");
    if (!Number.isInteger(sort) || sort < 0 || sort > 10000) next.order = t("validation.sortOrder");
    setErrors(next);
    if (next.nameAr || next.order) return;
    const data = { name_ar: nameAr.trim(), name_en: nameEn.trim() || null, sort_order: sort };
    try {
      if (reason) await save.mutateAsync({ id: reason.id, data: { ...data, version: reason.version } });
      else await save.mutateAsync({ data });
      toast.success(reason ? t("saved") : t("created"));
      onOpenChange(false);
    } catch (error) {
      if (error instanceof ApiError && error.code === "CODE_TAKEN") setErrors({ nameAr: errorText(error) });
      else setErrors({ root: errorText(error) });
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !save.isPending && onOpenChange(next)}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{reason ? t("editTitle") : t("createTitle")}</DialogTitle>
        </DialogHeader>
        <form onSubmit={(e) => void onSubmit(e)} noValidate className="space-y-4">
          {errors.root ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root}</p> : null}
          <Field label={t("fields.nameAr")} error={errors.nameAr}>
            {(c) => <Input {...c} value={nameAr} onChange={(e) => setNameAr(e.target.value)} dir="rtl" maxLength={100} autoFocus />}
          </Field>
          <Field label={t("fields.nameEn")} optional={common("optional")}>
            {(c) => <Input {...c} value={nameEn} onChange={(e) => setNameEn(e.target.value)} dir="ltr" maxLength={100} />}
          </Field>
          <Field label={t("fields.sortOrder")} hint={t("hints.sortOrder")} error={errors.order}>
            {(c) => <Input {...c} value={order} onChange={(e) => setOrder(e.target.value)} inputMode="numeric" dir="ltr" className="w-32 text-start" />}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={save.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={save.isPending}>{reason ? common("saveChanges") : t("add")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function LostReasonsView() {
  const t = useTranslations("pipeline.lostReasons");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const query = useLostReasons(true);
  const save = useSaveLostReason();
  const [editing, setEditing] = useState<LostReasonOut | "new" | null>(null);

  const toggle = async (reason: LostReasonOut) => {
    try {
      await save.mutateAsync({ id: reason.id, data: { version: reason.version, is_active: !reason.is_active } });
      toast.success(reason.is_active ? t("deactivated") : t("activated"));
    } catch (error) {
      toast.error(errorText(error));
    }
  };

  return (
    <>
      <PageHeader title={t("title")} description={t("description")} actions={<Button onClick={() => setEditing("new")}><Plus aria-hidden />{t("add")}</Button>} />
      <Card className="overflow-hidden">
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : query.data && query.data.length === 0 ? (
          <EmptyState icon={Ban} title={t("title")} action={<Button onClick={() => setEditing("new")}>{t("add")}</Button>} />
        ) : (
          <Table>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>{t("fields.nameAr")}</TableHead>
                <TableHead>{t("fields.nameEn")}</TableHead>
                <TableHead className="w-20">{t("fields.sortOrder")}</TableHead>
                <TableHead className="w-28">{t("fields.status")}</TableHead>
                <TableHead className="w-40"><span className="sr-only">{common("actions")}</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {!query.data
                ? Array.from({ length: 5 }, (_, i) => <TableRow key={i}><TableCell colSpan={5}><Skeleton className="h-8 w-full" /></TableCell></TableRow>)
                : query.data.map((r) => (
                    <TableRow key={r.id} className={r.is_active ? undefined : "text-muted-foreground"}>
                      <TableCell className="font-medium" dir="rtl">{r.name_ar}</TableCell>
                      <TableCell dir="ltr" className="text-start">{r.name_en ?? "—"}</TableCell>
                      <TableCell className="tabular-nums">{r.sort_order}</TableCell>
                      <TableCell>
                        {r.is_system ? (
                          <Badge variant="secondary" title={t("systemHint")}><Lock className="size-3" aria-hidden />{t("system")}</Badge>
                        ) : r.is_active ? (
                          <Badge variant="success">{t("active")}</Badge>
                        ) : (
                          <Badge variant="outline">{t("inactive")}</Badge>
                        )}
                      </TableCell>
                      <TableCell>
                        <div className="flex justify-end gap-1">
                          <Button variant="ghost" size="sm" onClick={() => setEditing(r)} aria-label={`${common("edit")}: ${r.name_ar}`}><Pencil aria-hidden /></Button>
                          {!r.is_system ? (
                            <Button variant="ghost" size="sm" onClick={() => void toggle(r)} disabled={save.isPending}>
                              {r.is_active ? t("turnOff") : t("turnOn")}
                            </Button>
                          ) : null}
                        </div>
                      </TableCell>
                    </TableRow>
                  ))}
            </TableBody>
          </Table>
        )}
      </Card>
      <ReasonDialog reason={editing && editing !== "new" ? editing : undefined} open={editing !== null} onOpenChange={(open) => !open && setEditing(null)} />
    </>
  );
}
