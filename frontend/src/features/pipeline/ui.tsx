"use client";

import { ChevronDown, Lock } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Field } from "@/components/ui/field";
import { Select, inputClassName } from "@/components/ui/input";
import { useChangeStage, useLostReasons } from "@/features/pipeline/api";
import { localName } from "@/features/shell/app-shell";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import { LEAD_STAGES, SYSTEM_STAGES, type LeadStage } from "@/lib/api/types";
import { cn } from "@/lib/utils";

/** Stages a person may pick by hand, in funnel order (lost last). */
export const MANUAL_STAGES = LEAD_STAGES.filter((s) => !SYSTEM_STAGES.has(s));

/** Seconds -> "3 days" / "5 hours" / "20 minutes", the largest unit that fits. */
export function useDuration(): (seconds: number) => string {
  const t = useTranslations("pipeline.duration");
  return useCallback(
    (seconds: number) => {
      const minutes = Math.max(1, Math.round(seconds / 60));
      if (minutes < 60) return t("minutes", { count: minutes });
      const hours = Math.round(minutes / 60);
      if (hours < 24) return t("hours", { count: hours });
      return t("days", { count: Math.round(hours / 24) });
    },
    [t],
  );
}

export interface StageTarget {
  id: string;
  version: number;
  name: string;
}

/** Marking a lead lost always asks for a reason (the API refuses it without one). */
export function LostDialog({
  lead,
  open,
  onOpenChange,
  onDone,
}: {
  lead: StageTarget;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDone?: () => void;
}) {
  const t = useTranslations("pipeline.stage");
  const common = useTranslations("common");
  const errors = useTranslations("errors");
  const locale = useLocale();
  const errorText = useErrorText();
  const reasons = useLostReasons(false, open);
  const change = useChangeStage();
  const [reason, setReason] = useState("");
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [touched, setTouched] = useState(false);
  useEffect(() => {
    if (open) {
      setReason("");
      setNotes("");
      setError(null);
      setTouched(false);
    }
  }, [open]);

  const missing = !reason;
  const onSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setTouched(true);
    if (missing) return;
    try {
      await change.mutateAsync({ id: lead.id, version: lead.version, stage: "lost", lost_reason_id: reason, lost_notes: notes.trim() || null });
      toast.success(t("lostSaved"));
      onOpenChange(false);
      onDone?.();
    } catch (err) {
      if (err instanceof ApiError && err.code === "VERSION_CONFLICT") {
        toast.error(errorText(err));
        onOpenChange(false);
        return;
      }
      setError(errorText(err));
    }
  };

  const pickable = (reasons.data ?? []).filter((r) => r.is_active && !r.is_system);
  return (
    <Dialog open={open} onOpenChange={(next) => !change.isPending && onOpenChange(next)}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{t("lostTitle", { name: lead.name })}</DialogTitle>
          <DialogDescription>{t("lostDescription")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void onSubmit(e)} noValidate className="space-y-4">
          {error ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{error}</p> : null}
          <Field label={t("reason")} error={touched && missing ? errors("LOST_REASON_REQUIRED") : undefined}>
            {(c) => (
              <Select {...c} value={reason} onChange={(e) => setReason(e.target.value)} onBlur={() => setTouched(true)} autoFocus>
                <option value="">{t("chooseReason")}</option>
                {pickable.map((r) => <option key={r.id} value={r.id}>{localName(r, locale)}</option>)}
              </Select>
            )}
          </Field>
          <Field label={t("notes")} optional={common("optional")}>
            {(c) => <textarea {...c} value={notes} onChange={(e) => setNotes(e.target.value)} maxLength={500} rows={3} className={cn(inputClassName, "h-auto py-2")} />}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={change.isPending}>{common("cancel")}</Button>
            <SubmitButton variant="destructive" pending={change.isPending}>{t("confirmLost")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

/** "Change stage" menu for the lead page; system stages show a lock instead. */
export function StageControl({ lead, stage }: { lead: StageTarget; stage: LeadStage }) {
  const t = useTranslations("pipeline.stage");
  const stages = useTranslations("leads.stage");
  const errorText = useErrorText();
  const change = useChangeStage();
  const [losing, setLosing] = useState(false);

  if (SYSTEM_STAGES.has(stage)) {
    return (
      <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground">
        <Lock className="size-3.5" aria-hidden />
        {t("lockedNote")}
      </span>
    );
  }

  const move = async (to: LeadStage) => {
    if (to === "lost") {
      setLosing(true);
      return;
    }
    try {
      await change.mutateAsync({ id: lead.id, version: lead.version, stage: to });
      toast.success(t("changed", { stage: stages(to) }));
    } catch (error) {
      toast.error(errorText(error));
    }
  };

  const options = MANUAL_STAGES.filter((s) => s !== stage && !(stage === "lost" && s === "lost"));
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="sm" disabled={change.isPending}>
            {stage === "lost" ? t("reopen") : t("change")}
            <ChevronDown aria-hidden />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {options.map((s) => (
            <DropdownMenuItem key={s} onSelect={() => void move(s)} className={s === "lost" ? "text-destructive focus:text-destructive" : undefined}>
              {stages(s)}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
      <LostDialog lead={lead} open={losing} onOpenChange={setLosing} />
    </>
  );
}
