"use client";

import { CalendarClock, CalendarPlus, MoreHorizontal } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { CheckboxField, Field } from "@/components/ui/field";
import { Input, Select, inputClassName } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useCan } from "@/features/auth/use-session";
import { useAssignees } from "@/features/leads/api";
import { toWestern } from "@/features/leads/ui";
import { useCloseVisit, useSaveVisit, useVisits } from "@/features/pipeline/api";
import { displayName, localName } from "@/features/shell/app-shell";
import type { Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import type { LeadDetail, VisitOut } from "@/lib/api/types";
import { formatDateTime, fromCairoInput, toCairoInput } from "@/lib/format";
import { cn } from "@/lib/utils";

type CloseStatus = "completed" | "no_show" | "cancelled";

/** Tomorrow at 11:00 Cairo time: the usual first slot for a site visit. */
function defaultSlot(): string {
  const tomorrow = new Date(Date.now() + 24 * 3600 * 1000);
  return `${toCairoInput(tomorrow).slice(0, 10)}T11:00`;
}

export function VisitDialog({
  lead,
  visit,
  open,
  onOpenChange,
}: {
  lead: Pick<LeadDetail, "id" | "assigned_to_id">;
  visit?: VisitOut;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("pipeline.visit");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const canAssign = can("leads:assign");
  const assignees = useAssignees(canAssign && open);
  const save = useSaveVisit();
  const [when, setWhen] = useState("");
  const [duration, setDuration] = useState("60");
  const [agent, setAgent] = useState("");
  const [notes, setNotes] = useState("");
  const [overlap, setOverlap] = useState(false);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<{ when?: string; duration?: string; root?: string }>({});
  useEffect(() => {
    if (!open) return;
    setWhen(visit ? toCairoInput(visit.scheduled_at) : defaultSlot());
    setDuration(String(visit?.duration_min ?? 60));
    setAgent(visit?.agent_id ?? lead.assigned_to_id ?? "");
    setNotes(visit?.notes ?? "");
    setOverlap(false);
    setBusy(false);
    setErrors({});
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when (re)opened
  }, [open]);

  const onSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const minutes = Number(toWestern(duration).trim());
    const next: typeof errors = {};
    if (!when) next.when = t("validation.when");
    if (!Number.isInteger(minutes) || minutes < 15 || minutes > 480) next.duration = t("validation.duration");
    setErrors(next);
    if (next.when || next.duration) return;
    const common = { scheduled_at: fromCairoInput(when), duration_min: minutes, agent_id: agent || null, notes: notes.trim() || null, allow_overlap: overlap };
    try {
      const saved = visit
        ? await save.mutateAsync({ id: visit.id, data: { ...common, version: visit.version } })
        : await save.mutateAsync({ data: { ...common, lead_id: lead.id } });
      toast.success(visit ? t("rescheduled", { date: formatDateTime(saved.scheduled_at, locale) }) : t("scheduled", { date: formatDateTime(saved.scheduled_at, locale) }));
      onOpenChange(false);
    } catch (error) {
      const code = error instanceof ApiError ? error.code : "";
      if (code === "VISIT_AGENT_BUSY") setBusy(true);
      if (code === "VISIT_IN_PAST") setErrors({ when: errorText(error) });
      else setErrors({ root: errorText(error) });
    }
  };

  const options = assignees.data ?? [];
  return (
    <Dialog open={open} onOpenChange={(next) => !save.isPending && onOpenChange(next)}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{visit ? t("editTitle") : t("createTitle")}</DialogTitle>
          <DialogDescription>{t("createDescription")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void onSubmit(e)} noValidate className="space-y-4">
          {errors.root ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root}</p> : null}
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label={t("fields.when")} hint={t("hints.when")} error={errors.when} className="sm:col-span-2">
              {(c) => <Input {...c} type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.duration")} error={errors.duration}>
              {(c) => <Input {...c} value={duration} onChange={(e) => setDuration(e.target.value)} inputMode="numeric" dir="ltr" className="text-start" />}
            </Field>
          </div>
          {canAssign ? (
            <Field label={t("fields.agent")}>
              {(c) => (
                <Select {...c} value={agent} onChange={(e) => { setAgent(e.target.value); setBusy(false); setOverlap(false); }}>
                  {!agent ? <option value="">—</option> : null}
                  {visit && !options.some((o) => o.id === visit.agent_id) ? <option value={visit.agent_id}>{visit.agent_name}</option> : null}
                  {options.map((a) => <option key={a.id} value={a.id}>{displayName(a, locale)}</option>)}
                </Select>
              )}
            </Field>
          ) : null}
          <Field label={t("fields.notes")} optional={common("optional")}>
            {(c) => <textarea {...c} value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} maxLength={1000} className={cn(inputClassName, "h-auto py-2")} />}
          </Field>
          {busy ? <CheckboxField label={t("allowOverlap")} checked={overlap} onChange={(e) => setOverlap(e.target.checked)} /> : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={save.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={save.isPending}>{visit ? t("reschedule") : t("schedule")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function CloseVisitDialog({ visit, status, onOpenChange }: { visit: VisitOut; status: CloseStatus | null; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("pipeline.visit");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const close = useCloseVisit();
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<string | null>(null);
  useEffect(() => {
    setText("");
    setError(null);
    setFieldError(null);
  }, [status]);
  if (!status) return null;
  const cancelling = status === "cancelled";

  const onSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (cancelling && !text.trim()) {
      setFieldError(t("validation.reason"));
      return;
    }
    try {
      await close.mutateAsync({
        id: visit.id,
        version: visit.version,
        status,
        outcome_notes: cancelling ? null : text.trim() || null,
        cancel_reason: cancelling ? text.trim() : null,
      });
      toast.success(t(`closed.${status}`));
      onOpenChange(false);
    } catch (err) {
      setError(errorText(err));
    }
  };

  return (
    <Dialog open onOpenChange={(next) => !close.isPending && onOpenChange(next)}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t(`closeTitle.${status}`)}</DialogTitle>
          <DialogDescription>{t(`closeDescription.${status}`)}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void onSubmit(e)} noValidate className="space-y-4">
          {error ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{error}</p> : null}
          <Field label={cancelling ? t("fields.cancelReason") : t("fields.outcome")} optional={cancelling ? undefined : common("optional")} error={fieldError ?? undefined}>
            {(c) => (
              <textarea
                {...c}
                value={text}
                onChange={(e) => { setText(e.target.value); setFieldError(null); }}
                rows={3}
                maxLength={cancelling ? 300 : 2000}
                autoFocus
                className={cn(inputClassName, "h-auto py-2")}
              />
            )}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={close.isPending}>{common("cancel")}</Button>
            <SubmitButton variant={cancelling ? "destructive" : "default"} pending={close.isPending}>{t(`closeConfirm.${status}`)}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** The lead's scheduled visit with its actions, or a button to book one. */
export function VisitCard({ lead }: { lead: LeadDetail }) {
  const t = useTranslations("pipeline.visit");
  const locale = useLocale() as Locale;
  const can = useCan();
  const query = useVisits({ lead_id: lead.id, status: ["scheduled"], size: 1 });
  // Mode outlives `open` so the dialog keeps its title while it animates closed.
  const [mode, setMode] = useState<"new" | "edit">("new");
  const [dialogOpen, setDialogOpen] = useState(false);
  const setEditing = (next: "new" | "edit") => {
    setMode(next);
    setDialogOpen(true);
  };
  const [closing, setClosing] = useState<CloseStatus | null>(null);
  const visit = query.data?.items[0];
  const canManage = can("activities:manage");
  const closed = lead.stage === "lost" || lead.stage === "won";
  const due = visit ? new Date(visit.scheduled_at).getTime() <= Date.now() : false;

  return (
    <section className="rounded-lg border bg-card p-5 text-card-foreground shadow-sm" aria-labelledby="visit-title">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 id="visit-title" className="font-semibold">{t("title")}</h2>
        {visit && canManage ? (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon" className="size-8" aria-label={t("more")}><MoreHorizontal aria-hidden /></Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={() => setEditing("edit")}>{t("reschedule")}</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => setClosing("no_show")} disabled={!due}>{t("noShow")}</DropdownMenuItem>
              <DropdownMenuItem onSelect={() => setClosing("cancelled")} className="text-destructive focus:text-destructive">{t("cancel")}</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        ) : null}
      </div>
      {query.isPending ? (
        <Skeleton className="h-16 w-full" />
      ) : visit ? (
        <div className="space-y-3">
          <div className="flex gap-3">
            <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-fuchsia-100 text-fuchsia-900 dark:bg-fuchsia-900/50 dark:text-fuchsia-100" aria-hidden>
              <CalendarClock className="size-5" />
            </span>
            <div className="min-w-0 space-y-0.5 text-sm">
              <p className="font-medium">{formatDateTime(visit.scheduled_at, locale)}</p>
              <p className="text-muted-foreground">
                {t("minutes", { count: visit.duration_min })}
                {visit.project_name_ar ? ` · ${localName({ name_ar: visit.project_name_ar, name_en: visit.project_name_en }, locale)}` : ""}
              </p>
              {visit.agent_name ? <p className="text-muted-foreground">{t("with", { name: visit.agent_name })}</p> : null}
              {visit.reschedule_count > 0 ? <p className="text-xs text-muted-foreground">{t("rescheduledCount", { count: visit.reschedule_count })}</p> : null}
            </div>
          </div>
          {visit.notes ? <p className="whitespace-pre-line rounded-md bg-muted/40 p-2.5 text-sm">{visit.notes}</p> : null}
          {canManage ? (
            due ? (
              <div className="grid grid-cols-2 gap-2">
                <Button size="sm" onClick={() => setClosing("completed")}>{t("complete")}</Button>
                <Button size="sm" variant="outline" onClick={() => setClosing("no_show")}>{t("noShow")}</Button>
              </div>
            ) : (
              <Button size="sm" variant="outline" className="w-full" onClick={() => setEditing("edit")}>{t("reschedule")}</Button>
            )
          ) : null}
        </div>
      ) : (
        <div className="space-y-3">
          <p className="text-sm text-muted-foreground">{t("none")}</p>
          {canManage && !closed ? (
            <Button size="sm" variant="outline" className="w-full" onClick={() => setEditing("new")}>
              <CalendarPlus aria-hidden />
              {t("schedule")}
            </Button>
          ) : null}
        </div>
      )}
      <VisitDialog lead={lead} visit={mode === "edit" ? visit : undefined} open={dialogOpen} onOpenChange={setDialogOpen} />
      {visit ? <CloseVisitDialog visit={visit} status={closing} onOpenChange={(open) => !open && setClosing(null)} /> : null}
    </section>
  );
}
