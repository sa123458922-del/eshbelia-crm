"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { CheckCircle2, Mail, MessageCircle, NotebookPen, Phone, UsersRound, type LucideIcon } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { SubmitButton } from "@/components/submit-button";
import { Field } from "@/components/ui/field";
import { Input, Select, inputClassName } from "@/components/ui/input";
import { useCan, useSession } from "@/features/auth/use-session";
import { useAssignees } from "@/features/leads/api";
import { toWestern } from "@/features/leads/ui";
import { useCreateActivity } from "@/features/pipeline/api";
import { displayName } from "@/features/shell/app-shell";
import { applyServerErrors, useErrorText } from "@/lib/api/errors";
import { CALL_OUTCOMES, LOGGABLE_TYPES, PRIORITIES, type ActivityCreate, type CallOutcome, type Direction, type LoggableType, type Priority } from "@/lib/api/types";
import { fromCairoInput } from "@/lib/format";
import { cn } from "@/lib/utils";

const ICON: Record<LoggableType, LucideIcon> = {
  call: Phone,
  whatsapp: MessageCircle,
  meeting: UsersRound,
  email: Mail,
  note: NotebookPen,
  task: CheckCircle2,
};
const HAS_DIRECTION = new Set<LoggableType>(["call", "whatsapp", "email"]);
const HAS_SUBJECT = new Set<LoggableType>(["email", "meeting", "task"]);

/** Log what just happened with the client, or add a follow-up task, in one compact form. */
export function ActivityComposer({ leadId, contactId }: { leadId?: string; contactId?: string }) {
  const t = useTranslations("pipeline.activity");
  const common = useTranslations("common");
  const locale = useLocale();
  const errorText = useErrorText();
  const can = useCan();
  const { user } = useSession();
  const canAssign = can("leads:assign");
  const assignees = useAssignees(canAssign);
  const create = useCreateActivity();

  const schema = z
    .object({
      type: z.enum(LOGGABLE_TYPES),
      direction: z.string(),
      call_outcome: z.string(),
      duration: z.string(),
      subject: z.string().max(200),
      body: z.string().max(5000),
      when: z.string(),
      due: z.string(),
      assignee: z.string(),
      priority: z.string(),
    })
    .superRefine((v, ctx) => {
      if (v.type === "note" && !v.body.trim()) ctx.addIssue({ code: "custom", path: ["body"], message: t("validation.body") });
      if (v.type === "task" && !v.subject.trim()) ctx.addIssue({ code: "custom", path: ["subject"], message: t("validation.subject") });
      if (v.type === "task" && !v.due) ctx.addIssue({ code: "custom", path: ["due"], message: t("validation.due") });
      const minutes = toWestern(v.duration).trim();
      if (v.type === "call" && minutes && !(/^\d+$/.test(minutes) && Number(minutes) >= 1 && Number(minutes) <= 600)) {
        ctx.addIssue({ code: "custom", path: ["duration"], message: t("validation.duration") });
      }
    });
  type Values = z.infer<typeof schema>;
  const blank = (type: LoggableType): Values => ({
    type,
    direction: "outbound",
    call_outcome: "answered",
    duration: "",
    subject: "",
    body: "",
    when: "",
    due: "",
    assignee: "",
    priority: "normal",
  });
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched", defaultValues: blank("call") });
  const { errors, isSubmitting } = form.formState;
  const type = form.watch("type");
  const register = form.register;

  const onSubmit = form.handleSubmit(async (v) => {
    const isTask = v.type === "task";
    const minutes = toWestern(v.duration).trim();
    const body: ActivityCreate = {
      type: v.type,
      lead_id: leadId ?? null,
      contact_id: leadId ? null : (contactId ?? null),
      direction: HAS_DIRECTION.has(v.type) ? (v.direction as Direction) : null,
      call_outcome: v.type === "call" ? (v.call_outcome as CallOutcome) : null,
      duration_sec: v.type === "call" && minutes ? Number(minutes) * 60 : null,
      subject: HAS_SUBJECT.has(v.type) ? v.subject.trim() || null : null,
      body: v.body.trim() || null,
      occurred_at: !isTask && v.when ? fromCairoInput(v.when) : null,
      due_at: isTask ? fromCairoInput(v.due) : null,
      assigned_to_id: isTask && v.assignee ? v.assignee : null,
      priority: (isTask ? v.priority : "normal") as Priority,
    };
    try {
      await create.mutateAsync(body);
      toast.success(isTask ? t("taskAdded") : t("logged", { type: t(`type.${v.type}`) }));
      form.reset(blank(v.type));
    } catch (error) {
      if (!applyServerErrors(error, form.setError, ["subject", "body", "when", "due"], errorText, { ACTIVITY_IN_FUTURE: "when", ASSIGNEE_INVALID: "assignee" })) {
        form.setError("root", { message: errorText(error) });
      }
    }
  });

  const pick = (next: LoggableType) => {
    const current = form.getValues();
    form.reset({ ...blank(next), body: current.body, subject: current.subject });
  };

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-3 rounded-lg border bg-muted/30 p-3" aria-label={t("composerLabel")}>
      <div role="radiogroup" aria-label={t("composerLabel")} className="flex flex-wrap gap-1">
        {LOGGABLE_TYPES.map((value) => {
          const Icon = ICON[value];
          const selected = type === value;
          return (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={selected}
              onClick={() => pick(value)}
              className={cn(
                "inline-flex h-8 items-center gap-1.5 rounded-full border px-3 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                selected ? "border-primary bg-primary text-primary-foreground" : "bg-background hover:bg-accent",
              )}
            >
              <Icon className="size-3.5" aria-hidden />
              {t(`type.${value}`)}
            </button>
          );
        })}
      </div>
      {errors.root?.message ? <p className="rounded-md bg-destructive/10 p-2.5 text-sm text-destructive" role="alert">{errors.root.message}</p> : null}

      {type === "task" ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t("fields.taskTitle")} error={errors.subject?.message} className="sm:col-span-2">
            {(c) => <Input {...c} {...register("subject")} maxLength={200} />}
          </Field>
          <Field label={t("fields.due")} error={errors.due?.message}>
            {(c) => <Input {...c} {...register("due")} type="datetime-local" dir="ltr" className="text-start" />}
          </Field>
          <Field label={t("fields.priority")}>
            {(c) => (
              <Select {...c} {...register("priority")}>
                {PRIORITIES.map((p) => <option key={p} value={p}>{t(`priority.${p}`)}</option>)}
              </Select>
            )}
          </Field>
          {canAssign ? (
            <Field label={t("fields.assignee")} error={errors.assignee?.message} className="sm:col-span-2">
              {(c) => (
                <Select {...c} {...register("assignee")}>
                  <option value="">{t("me")}</option>
                  {assignees.data?.filter((a) => a.id !== user?.id).map((a) => <option key={a.id} value={a.id}>{displayName(a, locale)}</option>)}
                </Select>
              )}
            </Field>
          ) : null}
        </div>
      ) : (
        <div className="grid gap-3 sm:grid-cols-3">
          {HAS_DIRECTION.has(type) ? (
            <Field label={t("fields.direction")}>
              {(c) => (
                <Select {...c} {...register("direction")}>
                  <option value="outbound">{t("direction.outbound")}</option>
                  <option value="inbound">{t("direction.inbound")}</option>
                </Select>
              )}
            </Field>
          ) : null}
          {type === "call" ? (
            <>
              <Field label={t("fields.outcome")}>
                {(c) => (
                  <Select {...c} {...register("call_outcome")}>
                    {CALL_OUTCOMES.map((o) => <option key={o} value={o}>{t(`outcome.${o}`)}</option>)}
                  </Select>
                )}
              </Field>
              <Field label={t("fields.duration")} optional={common("optional")} error={errors.duration?.message}>
                {(c) => <Input {...c} {...register("duration")} inputMode="numeric" dir="ltr" className="text-start" />}
              </Field>
            </>
          ) : null}
          {HAS_SUBJECT.has(type) ? (
            <Field label={t("fields.subject")} optional={common("optional")} error={errors.subject?.message} className={type === "meeting" ? "sm:col-span-3" : "sm:col-span-2"}>
              {(c) => <Input {...c} {...register("subject")} maxLength={200} />}
            </Field>
          ) : null}
        </div>
      )}

      <Field label={type === "task" ? t("fields.taskBody") : t("fields.body")} optional={type === "note" ? undefined : common("optional")} error={errors.body?.message}>
        {(c) => <textarea {...c} {...register("body")} rows={2} maxLength={5000} className={cn(inputClassName, "h-auto py-2")} />}
      </Field>

      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        {type !== "task" ? (
          <Field label={t("fields.when")} optional={common("optional")} hint={t("hints.when")} error={errors.when?.message} className="sm:w-60">
            {(c) => <Input {...c} {...register("when")} type="datetime-local" dir="ltr" className="text-start" />}
          </Field>
        ) : (
          <span />
        )}
        <SubmitButton pending={isSubmitting} className="sm:mb-6">
          {type === "task" ? t("addTask") : t("save", { type: t(`type.${type}`) })}
        </SubmitButton>
      </div>
    </form>
  );
}
