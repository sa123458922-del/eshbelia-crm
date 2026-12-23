"use client";

import { ArrowLeft, ArrowRight, KeyRound, MoreHorizontal, Pencil, Plus, Trash2, UserRound } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { EmptyState, ErrorState } from "@/components/page";
import { SubmitButton } from "@/components/submit-button";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { CheckboxField, Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useCan } from "@/features/auth/use-session";
import { useCompany, useDeleteAgent, useDeleteCompany, useSaveAgent } from "@/features/brokers/api";
import { CompanyDialog } from "@/features/brokers/brokers-view";
import { BrokerStatusBadge, fieldErrors } from "@/features/brokers/ui";
import { day } from "@/features/finance/ui";
import { Phone } from "@/features/leads/ui";
import { DASH, Fact } from "@/features/sales/ui";
import { displayName, localName } from "@/features/shell/app-shell";
import { Link, type Locale, useRouter } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import type { AgentOut, CompanyDetail } from "@/lib/api/types";
import { formatDate, formatDateTime, formatEGP, formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";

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

export function CompanyView({ companyId }: { companyId: string }) {
  const t = useTranslations("brokers");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const router = useRouter();
  const query = useCompany(companyId);
  const removeCompany = useDeleteCompany();
  const removeAgent = useDeleteAgent();
  const saveAgent = useSaveAgent();
  const [editing, setEditing] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [agent, setAgent] = useState<AgentOut | "new" | null>(null);
  const [deletingAgent, setDeletingAgent] = useState<AgentOut | null>(null);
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

  const canManage = can("brokers:manage");
  const today = new Date().toISOString().slice(0, 10);
  const ended = c.agreement_end !== null && c.agreement_end < today;

  const toggleAgent = async (a: AgentOut) => {
    try {
      await saveAgent.mutateAsync({ companyId: c.id, id: a.id, data: { version: a.version, is_active: !a.is_active } });
      toast.success(a.is_active ? t("agents.deactivated", { name: displayName(a, locale) }) : t("agents.activated", { name: displayName(a, locale) }));
    } catch (error) {
      toast.error(errorText(error));
    }
  };

  return (
    <>
      <div className="mb-6 space-y-3">
        <Link href="/brokers" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
          <Back className="size-4" aria-hidden />
          {t("companies.title")}
        </Link>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-semibold tracking-tight">{localName(c, locale)}</h1>
          <BrokerStatusBadge status={c.status} />
          {canManage ? (
            <div className="ms-auto flex flex-wrap gap-2">
              <Button variant="outline" onClick={() => setEditing(true)}><Pencil aria-hidden />{t("companies.edit")}</Button>
              <Button variant="outline" className="text-destructive hover:text-destructive" onClick={() => setDeleting(true)}><Trash2 aria-hidden />{t("companies.delete")}</Button>
            </div>
          ) : null}
        </div>
        {c.name_en && locale === "ar" ? <p className="text-sm text-muted-foreground" dir="ltr">{c.name_en}</p> : null}
      </div>

      {c.status === "suspended" || ended ? (
        <Card className="mb-4 border-warning/40 bg-warning/5 p-4 text-sm">
          {c.status === "suspended" ? t("companies.suspendedBanner") : t("companies.endedBanner", { date: formatDate(day(c.agreement_end ?? today), locale) })}
        </Card>
      ) : null}

      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatLink label={t("fields.clients")} value={t("companies.clientsCount", { open: c.stats.open_leads, total: c.stats.leads })} href={`/leads?broker_company_id=${c.id}`} />
        <StatLink label={t("fields.contracts")} value={formatNumber(c.stats.contracts, locale)} />
        <StatLink label={t("fields.commissionsDue")} value={formatEGP(c.stats.commissions_due, locale)} href={can("commissions:manage") || can("brokers:read") ? `/commissions?broker_company_id=${c.id}` : undefined} />
        <StatLink label={t("fields.commissionsPaid")} value={formatEGP(c.stats.commissions_paid, locale)} />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Section
          className="lg:col-span-2"
          title={t("agents.title")}
          action={canManage ? <Button size="sm" variant="outline" onClick={() => setAgent("new")}><Plus aria-hidden />{t("agents.new")}</Button> : null}
        >
          {c.agents.length === 0 ? (
            <EmptyState icon={UserRound} title={t("agents.empty")} description={t("agents.emptyHint")} />
          ) : (
            <div className="-mx-5 overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow className="hover:bg-transparent">
                    <TableHead className="ps-5">{t("fields.agent")}</TableHead>
                    <TableHead>{t("fields.phone")}</TableHead>
                    <TableHead>{t("fields.clients")}</TableHead>
                    <TableHead>{t("agents.portal")}</TableHead>
                    <TableHead className="pe-5"><span className="sr-only">{t("actions")}</span></TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {c.agents.map((a) => (
                    <TableRow key={a.id} className={cn(!a.is_active && "text-muted-foreground")}>
                      <TableCell className="ps-5">
                        <p className="font-medium">{displayName(a, locale)}</p>
                        {!a.is_active ? <p className="text-xs">{t("agents.inactive")}</p> : a.email ? <p className="text-xs text-muted-foreground" dir="ltr">{a.email}</p> : null}
                      </TableCell>
                      <TableCell className="text-sm"><Phone value={a.phone_e164} /></TableCell>
                      <TableCell className="text-sm tabular-nums">{formatNumber(a.leads, locale)}</TableCell>
                      <TableCell className="text-sm">
                        {a.login ? (
                          <span className="inline-flex items-center gap-1.5" title={a.login.last_login_at ? t("agents.lastLogin", { when: formatDateTime(a.login.last_login_at, locale) }) : t("agents.neverLoggedIn")}>
                            <KeyRound className={cn("size-3.5", a.login.is_active ? "text-emerald-600" : "text-muted-foreground")} aria-hidden />
                            <span dir="ltr" className="truncate">{a.login.email}</span>
                            {!a.login.is_active ? <span className="text-xs text-muted-foreground">({t("agents.loginDisabled")})</span> : null}
                          </span>
                        ) : can("users:manage") ? (
                          <Link href="/users" className="text-primary hover:underline">{t("agents.giveLogin")}</Link>
                        ) : DASH}
                      </TableCell>
                      <TableCell className="pe-5 text-end">
                        {canManage ? (
                          <DropdownMenu>
                            <DropdownMenuTrigger asChild>
                              <Button variant="ghost" size="icon" aria-label={t("agents.actionsFor", { name: displayName(a, locale) })}><MoreHorizontal aria-hidden /></Button>
                            </DropdownMenuTrigger>
                            <DropdownMenuContent align="end">
                              <DropdownMenuItem onSelect={() => setAgent(a)}>{t("agents.edit")}</DropdownMenuItem>
                              <DropdownMenuItem onSelect={() => void toggleAgent(a)}>{a.is_active ? t("agents.deactivate") : t("agents.activate")}</DropdownMenuItem>
                              <DropdownMenuItem onSelect={() => setDeletingAgent(a)} className="text-destructive focus:text-destructive">{t("agents.delete")}</DropdownMenuItem>
                            </DropdownMenuContent>
                          </DropdownMenu>
                        ) : null}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </Section>

        <Section title={t("companies.details")}>
          <dl className="divide-y">
            <Fact label={t("fields.registerNo")}>{c.commercial_register_no ? <bdi dir="ltr">{c.commercial_register_no}</bdi> : DASH}</Fact>
            <Fact label={t("fields.taxCard")}>{c.tax_card_no ? <bdi dir="ltr">{c.tax_card_no}</bdi> : DASH}</Fact>
            <Fact label={t("fields.phone")}>{c.phone_e164 ? <Phone value={c.phone_e164} /> : DASH}</Fact>
            <Fact label={t("fields.email")}>{c.email ? <bdi dir="ltr">{c.email}</bdi> : DASH}</Fact>
            <Fact label={t("fields.agreementStart")}>{c.agreement_start ? formatDate(day(c.agreement_start), locale) : DASH}</Fact>
            <Fact label={t("fields.agreementEnd")}>
              <span className={cn(ended && "text-destructive")}>{c.agreement_end ? formatDate(day(c.agreement_end), locale) : DASH}</span>
            </Fact>
            <Fact label={t("fields.address")}>{c.address ?? DASH}</Fact>
            <Fact label={t("fields.createdAt")}>{formatDate(c.created_at, locale)}</Fact>
          </dl>
          {c.notes ? <p className="mt-3 whitespace-pre-line rounded-md bg-muted/40 p-3 text-sm">{c.notes}</p> : null}
        </Section>
      </div>

      {editing ? <CompanyDialog company={c} onClose={() => setEditing(false)} /> : null}
      {agent ? <AgentDialog company={c} agent={agent === "new" ? null : agent} onClose={() => setAgent(null)} /> : null}
      <ConfirmDialog
        open={deleting}
        onOpenChange={setDeleting}
        title={t("companies.deleteTitle", { name: localName(c, locale) })}
        description={t("companies.deleteHint")}
        confirmLabel={t("companies.delete")}
        pending={removeCompany.isPending}
        onConfirm={() => {
          removeCompany.mutate(
            { id: c.id, version: c.version },
            {
              onSuccess: () => { toast.success(t("companies.deleted")); router.push("/brokers"); },
              onError: (error) => { toast.error(errorText(error)); setDeleting(false); },
            },
          );
        }}
      />
      <ConfirmDialog
        open={deletingAgent !== null}
        onOpenChange={(open) => !open && setDeletingAgent(null)}
        title={t("agents.deleteTitle", { name: deletingAgent ? displayName(deletingAgent, locale) : "" })}
        description={t("agents.deleteHint")}
        confirmLabel={t("agents.delete")}
        pending={removeAgent.isPending}
        onConfirm={() => {
          if (!deletingAgent) return;
          removeAgent.mutate(
            { id: deletingAgent.id, version: deletingAgent.version },
            {
              onSuccess: () => { toast.success(t("agents.deleted")); setDeletingAgent(null); },
              onError: (error) => { toast.error(errorText(error)); setDeletingAgent(null); },
            },
          );
        }}
      />
    </>
  );
}

function StatLink({ label, value, href }: { label: ReactNode; value: ReactNode; href?: string }) {
  const body = (
    <>
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="mt-1 text-lg font-semibold tabular-nums">{value}</p>
    </>
  );
  return href ? (
    <Link href={href} className="rounded-lg border bg-card p-4 transition-colors hover:border-primary/40 hover:bg-primary/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">{body}</Link>
  ) : (
    <Card className="p-4">{body}</Card>
  );
}

function AgentDialog({ company, agent, onClose }: { company: CompanyDetail; agent: AgentOut | null; onClose: () => void }) {
  const t = useTranslations("brokers");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const save = useSaveAgent();
  const [form, setForm] = useState({
    full_name_ar: agent?.full_name_ar ?? "",
    full_name_en: agent?.full_name_en ?? "",
    phone: agent?.phone_e164 ?? "",
    email: agent?.email ?? "",
    is_active: agent?.is_active ?? true,
  });
  const [errors, setErrors] = useState<Record<string, string>>({});
  const set = (key: "full_name_ar" | "full_name_en" | "phone" | "email") => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm((f) => ({ ...f, [key]: e.target.value }));

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    const next: Record<string, string> = {};
    if (form.full_name_ar.trim().length < 2) next.full_name_ar = t("validation.name");
    if (!form.phone.trim()) next.phone = t("validation.phone");
    setErrors(next);
    if (Object.keys(next).length) return;
    const body = {
      full_name_ar: form.full_name_ar.trim(),
      full_name_en: form.full_name_en.trim() || null,
      phone: form.phone.trim(),
      email: form.email.trim() || null,
      is_active: form.is_active,
    };
    try {
      const out = agent
        ? await save.mutateAsync({ companyId: company.id, id: agent.id, data: { version: agent.version, ...body } })
        : await save.mutateAsync({ companyId: company.id, data: body });
      toast.success(agent ? t("agents.saved") : t("agents.created", { name: displayName(out, locale) }));
      onClose();
    } catch (error) {
      if (error instanceof ApiError && error.code === "VERSION_CONFLICT") {
        toast.error(errorText(error));
        onClose();
      } else setErrors(fieldErrors(error, errorText(error)));
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{agent ? t("agents.editTitle", { name: displayName(agent, locale) }) : t("agents.new")}</DialogTitle>
          <DialogDescription>{t("agents.dialogHint", { company: localName(company, locale) })}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void submit(e)} noValidate className="space-y-4">
          {errors.root ? <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root}</p> : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.nameAr")} error={errors.full_name_ar}>
              {(c) => <Input {...c} value={form.full_name_ar} onChange={set("full_name_ar")} dir="rtl" maxLength={120} autoFocus />}
            </Field>
            <Field label={t("fields.nameEn")} optional={common("optional")} error={errors.full_name_en}>
              {(c) => <Input {...c} value={form.full_name_en} onChange={set("full_name_en")} dir="ltr" maxLength={120} />}
            </Field>
            <Field label={t("fields.phone")} error={errors.phone} hint={t("agents.phoneHint")}>
              {(c) => <Input {...c} type="tel" value={form.phone} onChange={set("phone")} dir="ltr" className="text-start" maxLength={40} />}
            </Field>
            <Field label={t("fields.email")} optional={common("optional")} error={errors.email}>
              {(c) => <Input {...c} type="email" value={form.email} onChange={set("email")} dir="ltr" className="text-start" maxLength={254} />}
            </Field>
          </div>
          <CheckboxField label={t("agents.active")} hint={t("agents.activeHint")} checked={form.is_active} onChange={(e) => setForm((f) => ({ ...f, is_active: e.target.checked }))} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={save.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={save.isPending}>{agent ? common("saveChanges") : t("agents.create")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
