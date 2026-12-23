"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowLeft, ArrowRight, Mail, Pencil, UserRound, XCircle } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState, type ReactNode } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { ErrorState } from "@/components/page";
import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Checkbox, Input, Select, inputClassName } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useCan } from "@/features/auth/use-session";
import { useProjects } from "@/features/inventory/api";
import { useBrokerOptions } from "@/features/brokers/api";
import { useAssignLead, useAssignees, useLead, useUpdateLead } from "@/features/leads/api";
import { Phone, ScoreBar, StageBadge, TemperatureBadge, contactName, toWestern } from "@/features/leads/ui";
import { ActivityComposer } from "@/features/pipeline/activity-composer";
import { Timeline } from "@/features/pipeline/timeline";
import { StageControl } from "@/features/pipeline/ui";
import { VisitCard } from "@/features/pipeline/visits";
import { SaleCard } from "@/features/sales/sale-card";
import { displayName, localName } from "@/features/shell/app-shell";
import { Link, type Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { applyServerErrors, useErrorText } from "@/lib/api/errors";
import { PAYMENT_METHODS, UNIT_TYPES, type LeadDetail, type LeadUpdate, type PaymentMethod, type UnitType } from "@/lib/api/types";
import { formatDate, formatDateTime, formatEGP } from "@/lib/format";
import { cn } from "@/lib/utils";

const DASH = <span className="text-muted-foreground">—</span>;
const money = (v: string) => toWestern(v).replace(/[,\s٬]/g, "");

function Fact({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="text-end font-medium">{children}</dd>
    </div>
  );
}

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

function InterestDialog({ lead, open, onOpenChange }: { lead: LeadDetail; open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("leads");
  const common = useTranslations("common");
  const locale = useLocale();
  const errorText = useErrorText();
  const save = useUpdateLead();
  const projects = useProjects({ size: 100, sort: "name_ar" });
  const can = useCan();
  const brokerLead = lead.source === "broker";
  const brokers = useBrokerOptions(open && brokerLead && can("brokers:read"));
  const amount = z.string().trim().refine((v) => v === "" || /^\d+(\.\d{1,2})?$/.test(money(v)), t("validation.amount"));
  const schema = z
    .object({
      interest_project_id: z.string(),
      unit_types: z.array(z.string()),
      bedrooms_min: z.string().refine((v) => v === "" || (/^\d$/.test(toWestern(v))), t("validation.bedrooms")),
      budget_min: amount,
      budget_max: amount,
      payment_method: z.string(),
      expected_close_date: z.string(),
      notes: z.string().max(2000),
      broker_company_id: z.string(),
      broker_agent_id: z.string(),
    })
    .refine((v) => !v.budget_min || !v.budget_max || Number(money(v.budget_min)) <= Number(money(v.budget_max)), { path: ["budget_max"], message: t("validation.budgetRange") });
  type Values = z.infer<typeof schema>;
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched" });
  const { errors, isSubmitting, dirtyFields } = form.formState;
  useEffect(() => {
    if (open)
      form.reset({
        interest_project_id: lead.interest_project_id ?? "",
        unit_types: lead.interest_unit_types,
        bedrooms_min: lead.bedrooms_min?.toString() ?? "",
        budget_min: lead.budget_min ? String(Number(lead.budget_min)) : "",
        budget_max: lead.budget_max ? String(Number(lead.budget_max)) : "",
        payment_method: lead.payment_method ?? "",
        expected_close_date: lead.expected_close_date ?? "",
        notes: lead.notes ?? "",
        broker_company_id: lead.broker_company_id ?? "",
        broker_agent_id: lead.broker_agent_id ?? "",
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when (re)opened
  }, [open]);

  const onSubmit = form.handleSubmit(async (v) => {
    const all: Omit<LeadUpdate, "version"> = {
      interest_project_id: v.interest_project_id || null,
      interest_unit_types: v.unit_types as UnitType[],
      bedrooms_min: v.bedrooms_min ? Number(toWestern(v.bedrooms_min)) : null,
      budget_min: v.budget_min ? money(v.budget_min) : null,
      budget_max: v.budget_max ? money(v.budget_max) : null,
      payment_method: (v.payment_method || null) as PaymentMethod | null,
      expected_close_date: v.expected_close_date || null,
      notes: v.notes.trim() || null,
      broker_company_id: v.broker_company_id || null,
      broker_agent_id: v.broker_company_id ? v.broker_agent_id || null : null,
    };
    const keyOf: Record<string, keyof typeof all> = { unit_types: "interest_unit_types" };
    const changed = Object.fromEntries(Object.keys(dirtyFields).map((k) => [keyOf[k] ?? k, all[(keyOf[k] ?? k) as keyof typeof all]]));
    try {
      if (Object.keys(changed).length) {
        const updated = await save.mutateAsync({ id: lead.id, data: { ...changed, version: lead.version } });
        toast.success(updated.score !== lead.score ? t("detail.savedScore", { score: updated.score }) : t("detail.saved"));
      }
      onOpenChange(false);
    } catch (error) {
      if (error instanceof ApiError && error.code === "VERSION_CONFLICT") {
        toast.error(errorText(error));
        onOpenChange(false);
        return;
      }
      if (!applyServerErrors(error, form.setError, ["budget_min", "budget_max", "bedrooms_min", "notes", "broker_company_id", "broker_agent_id"], errorText, {
          BROKER_SUSPENDED: "broker_company_id",
          BROKER_LOCKED: "broker_company_id",
          BROKER_AGENT_NOT_FOUND: "broker_agent_id",
          BROKER_AGENT_INACTIVE: "broker_agent_id",
        })) form.setError("root", { message: errorText(error) });
    }
  });

  const register = form.register;
  const companyId = form.watch("broker_company_id") ?? "";
  const companyOptions = brokers.data ?? [];
  // A suspended company is not in the options; keep the current one selectable.
  const currentMissing = lead.broker_company && !companyOptions.some((b) => b.id === lead.broker_company?.id);
  const agentOptions = companyOptions.find((b) => b.id === companyId)?.agents ?? [];
  return (
    <Dialog open={open} onOpenChange={(next) => !isSubmitting && onOpenChange(next)}>
      <DialogContent className="max-h-[92dvh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{t("detail.editInterest")}</DialogTitle>
          <DialogDescription>{t("detail.editInterestHint")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          {errors.root?.message ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root.message}</p> : null}
          <Field label={t("fields.project")} optional={common("optional")}>
            {(c) => (
              <Select {...c} {...register("interest_project_id")}>
                <option value="">{t("new.anyProject")}</option>
                {projects.data?.items.map((p) => <option key={p.id} value={p.id}>{localName(p, locale)}</option>)}
              </Select>
            )}
          </Field>
          <div role="group" aria-labelledby="edit-unit-types" className="space-y-2">
            <p id="edit-unit-types" className="text-sm font-medium">{t("fields.unitTypes")}</p>
            <div className="flex flex-wrap gap-2">
              {UNIT_TYPES.map((type) => (
                <label key={type} className="inline-flex cursor-pointer items-center gap-2 rounded-full border px-3 py-1.5 text-sm has-[:checked]:border-primary has-[:checked]:bg-primary/5">
                  <Checkbox value={type} {...register("unit_types")} />
                  {t(`unitType.${type}`)}
                </label>
              ))}
            </div>
          </div>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label={t("fields.budgetMin")} optional={common("optional")} error={errors.budget_min?.message}>
              {(c) => <Input {...c} {...register("budget_min")} inputMode="numeric" dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.budgetMax")} optional={common("optional")} error={errors.budget_max?.message}>
              {(c) => <Input {...c} {...register("budget_max")} inputMode="numeric" dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.bedroomsMin")} optional={common("optional")} error={errors.bedrooms_min?.message}>
              {(c) => <Input {...c} {...register("bedrooms_min")} inputMode="numeric" dir="ltr" className="text-start" />}
            </Field>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.paymentMethod")} optional={common("optional")}>
              {(c) => (
                <Select {...c} {...register("payment_method")}>
                  <option value="">{t("new.notSaid")}</option>
                  {PAYMENT_METHODS.map((m) => <option key={m} value={m}>{t(`payment.${m}`)}</option>)}
                </Select>
              )}
            </Field>
            <Field label={t("fields.expectedClose")} optional={common("optional")}>
              {(c) => <Input {...c} {...register("expected_close_date")} type="date" dir="ltr" className="text-start" />}
            </Field>
          </div>
          {brokerLead && can("brokers:read") ? (
            <div className="grid gap-4 rounded-lg border bg-muted/30 p-3 sm:grid-cols-2">
              <Field label={t("fields.brokerCompany")} error={errors.broker_company_id?.message}>
                {(c) => (
                  <Select {...c} {...register("broker_company_id", { onChange: () => form.setValue("broker_agent_id", "", { shouldDirty: true }) })}>
                    <option value="">{t("new.noBroker")}</option>
                    {currentMissing && lead.broker_company ? <option value={lead.broker_company.id}>{localName(lead.broker_company, locale)}</option> : null}
                    {companyOptions.map((b) => <option key={b.id} value={b.id}>{localName(b, locale)}</option>)}
                  </Select>
                )}
              </Field>
              <Field label={t("fields.brokerAgent")} optional={common("optional")} error={errors.broker_agent_id?.message}>
                {(c) => (
                  <Select {...c} {...register("broker_agent_id")} disabled={!companyId}>
                    <option value="">{t("new.anyAgent")}</option>
                    {lead.broker_agent && companyId === lead.broker_company_id && !agentOptions.some((a) => a.id === lead.broker_agent?.id) ? (
                      <option value={lead.broker_agent.id}>{displayName(lead.broker_agent, locale)}</option>
                    ) : null}
                    {agentOptions.map((a) => <option key={a.id} value={a.id}>{displayName(a, locale)}</option>)}
                  </Select>
                )}
              </Field>
            </div>
          ) : null}
          <Field label={t("fields.notes")} optional={common("optional")}>
            {(c) => <textarea {...c} {...register("notes")} rows={3} className={cn(inputClassName, "h-auto py-2")} />}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={isSubmitting}>{common("cancel")}</Button>
            <SubmitButton pending={isSubmitting}>{common("saveChanges")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function AssignmentCard({ lead }: { lead: LeadDetail }) {
  const t = useTranslations("leads");
  const locale = useLocale();
  const errorText = useErrorText();
  const can = useCan();
  const canAssign = can("leads:assign");
  const assignees = useAssignees(canAssign);
  const assign = useAssignLead();
  const [target, setTarget] = useState(lead.assigned_to_id ?? "");
  useEffect(() => setTarget(lead.assigned_to_id ?? ""), [lead.assigned_to_id]);

  const onAssign = async () => {
    try {
      const updated = await assign.mutateAsync({ id: lead.id, version: lead.version, assigned_to_id: target || null });
      toast.success(updated.assigned_to ? t("detail.assigned", { name: displayName(updated.assigned_to, locale) }) : t("detail.returnedToQueue"));
    } catch (error) {
      toast.error(errorText(error));
    }
  };

  const options = assignees.data ?? [];
  const current = lead.assigned_to;
  return (
    <Section title={t("detail.assignment")}>
      <dl className="divide-y">
        <Fact label={t("fields.assignedTo")}>{current ? displayName(current, locale) : <span className="text-warning">{t("list.unassigned")}</span>}</Fact>
        <Fact label={t("fields.team")}>{lead.team ? localName(lead.team, locale) : DASH}</Fact>
        <Fact label={t("fields.assignedAt")}>{lead.assigned_at ? formatDateTime(lead.assigned_at, locale as Locale) : DASH}</Fact>
      </dl>
      {canAssign ? (
        <div className="mt-3 flex gap-2">
          <Select value={target} onChange={(e) => setTarget(e.target.value)} aria-label={t("detail.assignTo")} className="flex-1">
            <option value="">{t("detail.queue")}</option>
            {current && !options.some((o) => o.id === current.id) ? <option value={current.id}>{displayName(current, locale)}</option> : null}
            {options.map((a) => <option key={a.id} value={a.id}>{t("new.assigneeOption", { name: displayName(a, locale), count: a.open_leads })}</option>)}
          </Select>
          <Button variant="outline" onClick={() => void onAssign()} disabled={assign.isPending || target === (lead.assigned_to_id ?? "")}>
            {t("detail.assign")}
          </Button>
        </div>
      ) : null}
    </Section>
  );
}

export function LeadView({ leadId }: { leadId: string }) {
  const t = useTranslations("leads");
  const pipelineT = useTranslations("pipeline");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const query = useLead(leadId);
  const [editing, setEditing] = useState(false);
  const lead = query.data;
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;

  if (query.isError) return <Card><ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} /></Card>;
  if (!lead) {
    return (
      <div className="space-y-4" aria-busy="true">
        <Skeleton className="h-8 w-64" />
        <div className="grid gap-4 lg:grid-cols-3"><Skeleton className="h-64 lg:col-span-2" /><Skeleton className="h-64" /></div>
      </div>
    );
  }

  const breakdown = Object.entries(lead.score_breakdown as Record<string, number>);
  const name = contactName(lead.contact, locale);
  return (
    <>
      <div className="mb-6 space-y-3">
        <Link href="/leads" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
          <Back className="size-4" aria-hidden />
          {t("list.title")}
        </Link>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-semibold tracking-tight">{name}</h1>
          <StageBadge stage={lead.stage} />
          <TemperatureBadge temperature={lead.temperature} score={lead.score} />
          {can("leads:manage") ? (
            <div className="ms-auto">
              <StageControl lead={{ id: lead.id, version: lead.version, name }} stage={lead.stage} />
            </div>
          ) : null}
        </div>
        <p className="text-sm text-muted-foreground">
          {t("detail.subtitle", { source: t(`source.${lead.source}`), date: formatDate(lead.created_at, locale) })}
          {lead.inquiry_count > 1 ? ` · ${t("list.inquiries", { count: lead.inquiry_count })}` : ""}
        </p>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          {lead.stage === "lost" ? (
            <Card className="flex gap-3 border-destructive/30 bg-destructive/5 p-4">
              <XCircle className="mt-0.5 size-5 shrink-0 text-destructive" aria-hidden />
              <div className="space-y-1 text-sm">
                <p className="font-semibold">
                  {pipelineT("stage.lostReason")}: {lead.lost_reason ? localName(lead.lost_reason, locale) : "—"}
                </p>
                {lead.lost_notes ? <p className="whitespace-pre-line text-muted-foreground">{lead.lost_notes}</p> : null}
                <p className="text-xs text-muted-foreground">{pipelineT("stage.lostOn", { date: formatDate(lead.stage_changed_at, locale) })}</p>
              </div>
            </Card>
          ) : null}
          <Section
            title={t("detail.interest")}
            action={can("leads:manage") ? <Button variant="outline" size="sm" onClick={() => setEditing(true)}><Pencil aria-hidden />{t("detail.edit")}</Button> : null}
          >
            <dl className="grid gap-x-8 sm:grid-cols-2 [&>div]:border-b">
              <Fact label={t("fields.project")}>{lead.project ? localName(lead.project, locale) : t("new.anyProject")}</Fact>
              <Fact label={t("fields.unitTypes")}>{lead.interest_unit_types.length ? lead.interest_unit_types.map((u) => t(`unitType.${u}`)).join("، ") : DASH}</Fact>
              <Fact label={t("fields.budget")}>
                <span className="tabular-nums">
                  {lead.budget_min && lead.budget_max
                    ? t("detail.budgetRange", { min: formatEGP(lead.budget_min, locale), max: formatEGP(lead.budget_max, locale) })
                    : lead.budget_max
                      ? t("detail.budgetUpTo", { max: formatEGP(lead.budget_max, locale) })
                      : lead.budget_min
                        ? t("detail.budgetFrom", { min: formatEGP(lead.budget_min, locale) })
                        : DASH}
                </span>
              </Fact>
              <Fact label={t("fields.bedroomsMin")}>{lead.bedrooms_min ?? DASH}</Fact>
              <Fact label={t("fields.paymentMethod")}>{lead.payment_method ? t(`payment.${lead.payment_method}`) : DASH}</Fact>
              <Fact label={t("fields.expectedClose")}>{lead.expected_close_date ? formatDate(`${lead.expected_close_date}T12:00:00Z`, locale) : DASH}</Fact>
            </dl>
            {lead.notes ? <p className="mt-4 whitespace-pre-line rounded-md bg-muted/40 p-3 text-sm">{lead.notes}</p> : null}
          </Section>

          <Section title={pipelineT("timeline.title")}>
            <div className="space-y-5">
              {can("activities:manage") ? <ActivityComposer leadId={lead.id} /> : null}
              <Timeline owner="lead" id={lead.id} />
            </div>
          </Section>
        </div>

        <div className="space-y-4">
          <Section title={t("detail.score")}>
            <div className="mb-3 flex items-baseline justify-between">
              <span className="text-3xl font-semibold tabular-nums">{lead.score}</span>
              <TemperatureBadge temperature={lead.temperature} />
            </div>
            <ScoreBar score={lead.score} temperature={lead.temperature} />
            <dl className="mt-3 divide-y">
              {breakdown.map(([part, points]) => (
                <Fact key={part} label={t.has(`scorePart.${part}` as "scorePart.source") ? t(`scorePart.${part}` as "scorePart.source") : part}>
                  <span className="tabular-nums text-success">+{points}</span>
                </Fact>
              ))}
            </dl>
          </Section>

          <SaleCard lead={lead} name={name} />

          <VisitCard lead={lead} />

          <AssignmentCard lead={lead} />

          <Section
            title={t("detail.client")}
            action={<Button asChild variant="ghost" size="sm"><Link href={`/contacts/${lead.contact.id}`}><UserRound aria-hidden />{t("detail.openContact")}</Link></Button>}
          >
            <ul className="space-y-1.5 text-sm">
              {lead.contact.phones.map((p) => (
                <li key={p.id} className="flex items-center justify-between gap-2">
                  <a href={`tel:${p.phone_e164}`} className="font-medium text-primary underline-offset-4 hover:underline"><Phone value={p.phone_e164} /></a>
                  <span className="text-xs text-muted-foreground">
                    {t(`phoneKind.${p.kind}`)}
                    {p.is_shared ? ` · ${t("detail.shared")}` : ""}
                  </span>
                </li>
              ))}
              {lead.contact.email ? (
                <li className="flex items-center gap-1.5 pt-1 text-muted-foreground">
                  <Mail className="size-4" aria-hidden />
                  <a href={`mailto:${lead.contact.email}`} dir="ltr" className="truncate hover:text-foreground">{lead.contact.email}</a>
                </li>
              ) : null}
            </ul>
          </Section>

          <Section title={t("detail.record")}>
            <dl className="divide-y">
              <Fact label={t("fields.source")}>{t(`source.${lead.source}`)}</Fact>
              {lead.broker_company ? (
                <>
                  <Fact label={t("fields.brokerCompany")}>
                    {can("brokers:read") ? <Link href={`/brokers/${lead.broker_company.id}`} className="text-primary hover:underline">{localName(lead.broker_company, locale)}</Link> : localName(lead.broker_company, locale)}
                  </Fact>
                  {lead.broker_agent ? <Fact label={t("fields.brokerAgent")}>{displayName(lead.broker_agent, locale)}</Fact> : null}
                  {lead.broker_protected_until ? (
                    <Fact label={t("detail.brokerProtection")}>
                      {new Date(lead.broker_protected_until) > new Date()
                        ? t("detail.protectedUntil", { date: formatDate(lead.broker_protected_until, locale) })
                        : <span className="text-muted-foreground">{t("detail.protectionEnded", { date: formatDate(lead.broker_protected_until, locale) })}</span>}
                    </Fact>
                  ) : null}
                </>
              ) : null}
              {lead.api_client_name ? <Fact label={t("detail.viaForm")}>{lead.api_client_name}</Fact> : null}
              {lead.referred_by ? <Fact label={t("detail.referredBy")}><Link href={`/contacts/${lead.referred_by.id}`} className="text-primary hover:underline">{contactName(lead.referred_by, locale)}</Link></Fact> : null}
              <Fact label={t("detail.createdBy")}>{lead.created_by_name ?? DASH}</Fact>
              <Fact label={t("detail.createdAt")}>{formatDateTime(lead.created_at, locale)}</Fact>
              <Fact label={t("fields.lastInquiry")}>{formatDateTime(lead.last_inquiry_at, locale)}</Fact>
              <Fact label={t("fields.lastActivity")}>{lead.last_activity_at ? formatDateTime(lead.last_activity_at, locale) : DASH}</Fact>
            </dl>
          </Section>
        </div>
      </div>
      <InterestDialog lead={lead} open={editing} onOpenChange={setEditing} />
    </>
  );
}
