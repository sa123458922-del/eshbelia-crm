"use client";

import { ArrowLeft, ArrowRight, Building2, Coins, Plus, Search, SearchX, ShieldAlert, ShieldCheck, Users } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState, type ReactNode } from "react";

import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { CheckboxField } from "@/components/ui/field";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { usePortalCommissions, usePortalLead, usePortalLeads, usePortalMe, usePortalProjects, usePortalUnits } from "@/features/brokers/api";
import { CommissionBadge } from "@/features/brokers/ui";
import { day, Stat } from "@/features/finance/ui";
import { StageBadge } from "@/features/leads/ui";
import { ContractBadge, DASH, Fact, formatPct } from "@/features/sales/ui";
import { displayName, localName } from "@/features/shell/app-shell";
import { Link, type Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { COMMISSION_STATUSES, type CommissionStatus, type PortalLead, type PortalMe } from "@/lib/api/types";
import { formatDate, formatEGP, formatNumber } from "@/lib/format";
import { useDebouncedValue, useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

import { RegisterClientDialog } from "./register-dialog";

const PAGE_SIZE = 25;

const clientName = (l: { client_name_ar: string | null; client_name_en: string | null }, locale: Locale) =>
  (locale === "en" && l.client_name_en) || l.client_name_ar || l.client_name_en || "—";

const protectedNow = (iso: string) => new Date(iso) > new Date();

/** Can this company register clients today? (The API refuses otherwise.) */
function blockedReason(me: PortalMe | undefined): "suspended" | "ended" | null {
  if (!me) return null;
  if (me.company.status === "suspended") return "suspended";
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Cairo" }).format(new Date());
  if (me.company.agreement_end && me.company.agreement_end < today) return "ended";
  return null;
}

function BlockedBanner({ me }: { me: PortalMe | undefined }) {
  const t = useTranslations("portal");
  const locale = useLocale() as Locale;
  const reason = blockedReason(me);
  if (!reason || !me) return null;
  return (
    <Card className="mb-4 flex gap-3 border-warning/40 bg-warning/5 p-4 text-sm" role="status">
      <ShieldAlert className="mt-0.5 size-5 shrink-0 text-warning" aria-hidden />
      <p>{reason === "suspended" ? t("blocked.suspended") : t("blocked.ended", { date: formatDate(day(me.company.agreement_end ?? ""), locale) })}</p>
    </Card>
  );
}

function RegisterButton({ me, projectId, size, label }: { me: PortalMe | undefined; projectId?: string; size?: "sm"; label?: ReactNode }) {
  const t = useTranslations("portal");
  const [open, setOpen] = useState(false);
  const blocked = blockedReason(me) !== null;
  return (
    <>
      <Button size={size} onClick={() => setOpen(true)} disabled={!me || blocked} title={blocked ? t("blocked.short") : undefined}>
        <Plus aria-hidden />
        {label ?? t("register.title")}
      </Button>
      <RegisterClientDialog open={open} onOpenChange={setOpen} projectId={projectId} />
    </>
  );
}

function Protection({ lead, locale }: { lead: Pick<PortalLead, "protected_until">; locale: Locale }) {
  const t = useTranslations("portal");
  return protectedNow(lead.protected_until) ? (
    <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-400">
      <ShieldCheck className="size-3.5" aria-hidden />
      {t("protection.until", { date: formatDate(lead.protected_until, locale) })}
    </span>
  ) : (
    <span className="text-muted-foreground">{t("protection.ended", { date: formatDate(lead.protected_until, locale) })}</span>
  );
}

// ---------------- dashboard ----------------

export function PortalHome() {
  const t = useTranslations("portal");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const me = usePortalMe();
  const recent = usePortalLeads({ size: 5 });
  const m = me.data;

  if (me.isError) return <Card><ErrorState message={errorText(me.error)} onRetry={() => void me.refetch()} /></Card>;

  return (
    <>
      <PageHeader
        title={m ? t("home.welcome", { name: displayName(m, locale) }) : <Skeleton className="h-8 w-56" />}
        description={m ? localName(m.company, locale) : undefined}
        actions={<RegisterButton me={m} />}
      />
      <BlockedBanner me={m} />
      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label={t("home.openClients")} value={m ? formatNumber(m.open_leads, locale) : "…"} hint={m ? t("home.ofTotal", { total: m.leads }) : undefined} />
        <Stat label={t("home.contracts")} value={m ? formatNumber(m.contracts, locale) : "…"} />
        <Stat label={t("home.commissionsDue")} value={m ? formatEGP(m.commissions_due, locale) : "…"} tone={m && Number(m.commissions_due) > 0 ? "warn" : undefined} />
        <Stat label={t("home.commissionsPaid")} value={m ? formatEGP(m.commissions_paid, locale) : "…"} tone={m && Number(m.commissions_paid) > 0 ? "good" : undefined} />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="p-5 lg:col-span-2">
          <div className="mb-3 flex items-center justify-between gap-2">
            <h2 className="font-semibold">{t("home.recent")}</h2>
            <Link href="/portal/leads" className="text-sm text-primary hover:underline">{t("home.allClients")}</Link>
          </div>
          {recent.data && recent.data.total === 0 ? (
            <EmptyState icon={Users} title={t("clients.empty")} description={t("clients.emptyHint")} />
          ) : (
            <ul className="divide-y">
              {(recent.data?.items ?? Array.from({ length: 3 }, () => null)).map((l, i) =>
                l ? (
                  <li key={l.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm">
                    <div className="min-w-0">
                      <Link href={`/portal/leads/${l.id}`} className="font-medium text-primary hover:underline">{clientName(l, locale)}</Link>
                      <p className="text-xs text-muted-foreground">
                        {l.project_name_ar ? localName({ name_ar: l.project_name_ar, name_en: l.project_name_en }, locale) : "—"} · <Protection lead={l} locale={locale} />
                      </p>
                    </div>
                    <StageBadge stage={l.stage} />
                  </li>
                ) : (
                  <li key={i} className="py-2.5"><Skeleton className="h-9 w-full" /></li>
                ),
              )}
            </ul>
          )}
        </Card>
        <Card className="space-y-3 p-5 text-sm">
          <h2 className="font-semibold">{t("home.rulesTitle")}</h2>
          {m ? <p className="text-muted-foreground">{t("home.rule1", { days: m.protection_days })}</p> : <Skeleton className="h-10 w-full" />}
          <p className="text-muted-foreground">{t("home.rule2")}</p>
          <p className="text-muted-foreground">{t("home.rule3")}</p>
        </Card>
      </div>
    </>
  );
}

// ---------------- clients ----------------

export function PortalLeadsView() {
  const t = useTranslations("portal");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const me = usePortalMe();
  const { values, page, update, clear, active } = useListParams(["q", "open"] as const);
  const [search, setSearch] = useState(values.q);
  const debounced = useDebouncedValue(search);
  useEffect(() => {
    if (debounced !== values.q) update({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [debounced]);
  const query = usePortalLeads({ q: values.q || undefined, open_only: values.open === "1" || undefined, page, size: PAGE_SIZE });
  const data = query.data;

  return (
    <>
      <PageHeader title={t("clients.title")} description={t("clients.description")} actions={<RegisterButton me={me.data} />} />
      <BlockedBanner me={me.data} />
      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b p-4 sm:flex-row sm:items-center">
          <div className="relative sm:w-72">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("clients.search")} aria-label={t("clients.search")} className="ps-9" />
          </div>
          <CheckboxField label={t("clients.openOnly")} checked={values.open === "1"} onChange={(e) => update({ open: e.target.checked ? "1" : null })} />
        </div>
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState icon={SearchX} title={t("noMatches")} action={<Button variant="outline" size="sm" onClick={() => { setSearch(""); clear(); }}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={Users} title={t("clients.empty")} description={t("clients.emptyHint")} />
          )
        ) : (
          <div className={cn("overflow-x-auto", query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>{t("fields.client")}</TableHead>
                  <TableHead>{t("fields.project")}</TableHead>
                  <TableHead>{t("fields.stage")}</TableHead>
                  <TableHead>{t("fields.protection")}</TableHead>
                  <TableHead>{t("fields.registeredBy")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 4 }, (_, i) => <TableRow key={i}><TableCell colSpan={5}><Skeleton className="h-9 w-full" /></TableCell></TableRow>)
                  : data.items.map((l) => (
                      <TableRow key={l.id}>
                        <TableCell className="min-w-44">
                          <Link href={`/portal/leads/${l.id}`} className="font-medium text-primary underline-offset-4 hover:underline">{clientName(l, locale)}</Link>
                          {l.phone_e164 ? <p className="text-xs text-muted-foreground" dir="ltr">{l.phone_e164}</p> : null}
                        </TableCell>
                        <TableCell className="text-sm">{l.project_name_ar ? localName({ name_ar: l.project_name_ar, name_en: l.project_name_en }, locale) : DASH}</TableCell>
                        <TableCell><StageBadge stage={l.stage} /></TableCell>
                        <TableCell className="whitespace-nowrap text-sm"><Protection lead={l} locale={locale} /></TableCell>
                        <TableCell className="text-sm">
                          {l.agent_name_ar ? (locale === "en" && l.agent_name_en ? l.agent_name_en : l.agent_name_ar) : DASH}
                          <p className="text-xs text-muted-foreground">{formatDate(l.registered_at, locale)}</p>
                        </TableCell>
                      </TableRow>
                    ))}
              </TableBody>
            </Table>
            {data ? <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} /> : null}
          </div>
        )}
      </Card>
    </>
  );
}

export function PortalLeadView({ leadId }: { leadId: string }) {
  const t = useTranslations("portal");
  const leads = useTranslations("leads");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const query = usePortalLead(leadId);
  const l = query.data;
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;

  if (query.isError) return <Card><ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} /></Card>;
  if (!l) return <div className="space-y-4" aria-busy="true"><Skeleton className="h-8 w-64" /><Skeleton className="h-64" /></div>;

  return (
    <>
      <div className="mb-6 space-y-3">
        <Link href="/portal/leads" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
          <Back className="size-4" aria-hidden />
          {t("clients.title")}
        </Link>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-semibold tracking-tight">{clientName(l, locale)}</h1>
          <StageBadge stage={l.stage} />
        </div>
        <p className="text-sm"><Protection lead={l} locale={locale} /></p>
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card className="p-5">
          <h2 className="mb-3 font-semibold">{t("client.details")}</h2>
          <dl className="divide-y">
            <Fact label={t("fields.phone")}>{l.phone_e164 ? <bdi dir="ltr">{l.phone_e164}</bdi> : DASH}</Fact>
            <Fact label={t("fields.project")}>{l.project_name_ar ? localName({ name_ar: l.project_name_ar, name_en: l.project_name_en }, locale) : DASH}</Fact>
            <Fact label={t("fields.unitTypes")}>{l.unit_types.length ? l.unit_types.map((u) => leads(`unitType.${u}`)).join("، ") : DASH}</Fact>
            <Fact label={t("fields.budgetMax")}>{l.budget_max ? formatEGP(l.budget_max, locale) : DASH}</Fact>
            <Fact label={t("fields.paymentMethod")}>{l.payment_method ? leads(`payment.${l.payment_method}`) : DASH}</Fact>
            <Fact label={t("fields.registeredBy")}>{l.agent_name_ar ? (locale === "en" && l.agent_name_en ? l.agent_name_en : l.agent_name_ar) : DASH}</Fact>
            <Fact label={t("fields.registeredAt")}>{formatDate(l.registered_at, locale)}</Fact>
            <Fact label={t("fields.salesAgent")}>{l.sales_agent_name ?? t("client.notAssigned")}</Fact>
          </dl>
          {l.notes ? <p className="mt-3 whitespace-pre-line rounded-md bg-muted/40 p-3 text-sm">{l.notes}</p> : null}
        </Card>
        <div className="space-y-4">
          <Card className="p-5">
            <h2 className="mb-3 font-semibold">{t("client.contract")}</h2>
            {l.contract ? (
              <dl className="divide-y">
                <Fact label={t("fields.contractNumber")}><bdi dir="ltr">{l.contract.contract_number}</bdi></Fact>
                <Fact label={t("fields.status")}><ContractBadge status={l.contract.status} /></Fact>
                <Fact label={t("fields.unit")}><bdi dir="ltr">{l.contract.unit_code}</bdi></Fact>
                <Fact label={t("fields.contractDate")}>{formatDate(day(l.contract.contract_date), locale)}</Fact>
                <Fact label={t("fields.price")}>{formatEGP(l.contract.net_price, locale)}</Fact>
              </dl>
            ) : <p className="text-sm text-muted-foreground">{t("client.noContract")}</p>}
          </Card>
          {l.commission ? (
            <Card className="p-5">
              <div className="mb-3 flex items-center justify-between gap-2">
                <h2 className="font-semibold">{t("client.commission")}</h2>
                <CommissionBadge status={l.commission.status} />
              </div>
              <dl className="divide-y">
                <Fact label={t("fields.rate")}>{formatPct(l.commission.rate_pct, locale)}</Fact>
                <Fact label={t("fields.amount")} strong>{formatEGP(l.commission.amount, locale)}</Fact>
                {l.commission.paid_on ? <Fact label={t("fields.paidOn")}>{formatDate(day(l.commission.paid_on), locale)}</Fact> : null}
              </dl>
              <p className="mt-3 text-xs text-muted-foreground">{t(`commissionHint.${l.commission.status}`)}</p>
            </Card>
          ) : null}
        </div>
      </div>
    </>
  );
}

// ---------------- projects ----------------

export function PortalProjectsView() {
  const t = useTranslations("portal");
  const inventory = useTranslations("inventory");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const me = usePortalMe();
  const projects = usePortalProjects();
  const { values, update } = useListParams(["project"] as const);
  const selected = values.project || projects.data?.[0]?.id || "";
  const units = usePortalUnits(selected);
  const project = projects.data?.find((p) => p.id === selected);

  return (
    <>
      <PageHeader title={t("projects.title")} description={t("projects.description")} />
      {projects.isError ? (
        <Card><ErrorState message={errorText(projects.error)} onRetry={() => void projects.refetch()} /></Card>
      ) : projects.data && projects.data.length === 0 ? (
        <Card><EmptyState icon={Building2} title={t("projects.empty")} /></Card>
      ) : (
        <>
          <div className="mb-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {(projects.data ?? Array.from({ length: 2 }, () => null)).map((p, i) =>
              p ? (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => update({ project: p.id })}
                  aria-pressed={p.id === selected}
                  className={cn(
                    "rounded-lg border bg-card p-4 text-start transition-colors hover:border-primary/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                    p.id === selected && "border-primary bg-primary/5",
                  )}
                >
                  <p className="font-semibold">{localName(p, locale)}</p>
                  <p className="text-xs text-muted-foreground">{[p.district, p.city].filter(Boolean).join("، ")}</p>
                  <p className="mt-2 text-sm">
                    {t("projects.available", { count: p.available_units })}
                    {p.price_from ? <span className="text-muted-foreground"> · {t("projects.from", { price: formatEGP(p.price_from, locale) })}</span> : null}
                  </p>
                  {p.expected_delivery_date ? <p className="text-xs text-muted-foreground">{t("projects.delivery", { date: formatDate(day(p.expected_delivery_date), locale) })}</p> : null}
                </button>
              ) : (
                <Skeleton key={i} className="h-28" />
              ),
            )}
          </div>
          {project ? (
            <Card className="overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b p-4">
                <h2 className="font-semibold">{t("projects.unitsIn", { name: localName(project, locale) })}</h2>
                <RegisterButton me={me.data} projectId={project.id} size="sm" label={t("projects.registerFor")} />
              </div>
              {units.isError ? (
                <ErrorState message={errorText(units.error)} onRetry={() => void units.refetch()} />
              ) : units.data && units.data.length === 0 ? (
                <EmptyState icon={Building2} title={t("projects.noUnits")} />
              ) : (
                <div className="overflow-x-auto">
                  <Table>
                    <TableHeader>
                      <TableRow className="hover:bg-transparent">
                        <TableHead>{t("fields.unit")}</TableHead>
                        <TableHead>{t("fields.type")}</TableHead>
                        <TableHead>{t("fields.area")}</TableHead>
                        <TableHead>{t("fields.rooms")}</TableHead>
                        <TableHead>{t("fields.finishing")}</TableHead>
                        <TableHead>{t("fields.price")}</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {!units.data
                        ? Array.from({ length: 4 }, (_, i) => <TableRow key={i}><TableCell colSpan={6}><Skeleton className="h-8 w-full" /></TableCell></TableRow>)
                        : units.data.map((u) => (
                            <TableRow key={u.id}>
                              <TableCell>
                                <bdi dir="ltr" className="font-medium">{u.code}</bdi>
                                <p className="text-xs text-muted-foreground">{u.building_code} · {locale === "en" && u.floor_label_en ? u.floor_label_en : u.floor_label_ar}</p>
                              </TableCell>
                              <TableCell className="text-sm">{inventory(`unitType.${u.unit_type}`)}</TableCell>
                              <TableCell className="text-sm tabular-nums">{t("projects.area", { area: formatNumber(Number(u.area_m2), locale, 0) })}</TableCell>
                              <TableCell className="text-sm tabular-nums">{u.bedrooms !== null ? t("projects.rooms", { beds: u.bedrooms, baths: u.bathrooms ?? 0 }) : DASH}</TableCell>
                              <TableCell className="text-sm">{inventory(`finishing.${u.finishing}`)}</TableCell>
                              <TableCell className="whitespace-nowrap text-sm font-medium tabular-nums">{u.total_price ? formatEGP(u.total_price, locale) : DASH}</TableCell>
                            </TableRow>
                          ))}
                    </TableBody>
                  </Table>
                </div>
              )}
            </Card>
          ) : null}
        </>
      )}
    </>
  );
}

// ---------------- commissions ----------------

export function PortalCommissionsView() {
  const t = useTranslations("portal");
  const brokers = useTranslations("brokers");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const me = usePortalMe();
  const { values, page, update } = useListParams(["status"] as const);
  const query = usePortalCommissions({ status: values.status ? [values.status as CommissionStatus] : undefined, page, size: PAGE_SIZE });
  const data = query.data;

  return (
    <>
      <PageHeader title={t("commissions.title")} description={t("commissions.description")} />
      <div className="mb-4 grid grid-cols-2 gap-3">
        <Stat label={t("home.commissionsDue")} value={me.data ? formatEGP(me.data.commissions_due, locale) : "…"} hint={t("commissions.dueHint")} />
        <Stat label={t("home.commissionsPaid")} value={me.data ? formatEGP(me.data.commissions_paid, locale) : "…"} tone="good" />
      </div>
      <Card className="overflow-hidden">
        <div className="border-b p-4">
          <Select value={values.status} onChange={(e) => update({ status: e.target.value })} aria-label={t("fields.status")} className="sm:w-48">
            <option value="">{brokers("anyStatus")}</option>
            {COMMISSION_STATUSES.map((s) => <option key={s} value={s}>{brokers(`commissionStatus.${s}`)}</option>)}
          </Select>
        </div>
        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          <EmptyState icon={Coins} title={t("commissions.empty")} description={t("commissions.emptyHint")} />
        ) : (
          <div className={cn("overflow-x-auto", query.isPlaceholderData && "opacity-60 transition-opacity")}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>{t("fields.client")}</TableHead>
                  <TableHead>{t("fields.contractNumber")}</TableHead>
                  <TableHead>{t("fields.amount")}</TableHead>
                  <TableHead>{t("fields.status")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 3 }, (_, i) => <TableRow key={i}><TableCell colSpan={4}><Skeleton className="h-9 w-full" /></TableCell></TableRow>)
                  : data.items.map((c) => (
                      <TableRow key={c.id}>
                        <TableCell className="min-w-44">
                          <Link href={`/portal/leads/${c.lead_id}`} className="font-medium text-primary hover:underline">{clientName(c, locale)}</Link>
                          <p className="text-xs text-muted-foreground">{localName({ name_ar: c.project_name_ar, name_en: c.project_name_en }, locale)} · <bdi dir="ltr">{c.unit_code}</bdi></p>
                        </TableCell>
                        <TableCell className="text-sm">
                          <bdi dir="ltr">{c.contract_number}</bdi>
                          <p className="text-xs text-muted-foreground">{formatDate(day(c.contract_date), locale)}</p>
                        </TableCell>
                        <TableCell className="whitespace-nowrap">
                          <span className="font-semibold tabular-nums">{formatEGP(c.amount, locale)}</span>
                          <p className="text-xs text-muted-foreground">{formatPct(c.rate_pct, locale)}</p>
                        </TableCell>
                        <TableCell>
                          <CommissionBadge status={c.status} />
                          {c.paid_on ? <p className="mt-1 text-xs text-muted-foreground">{formatDate(day(c.paid_on), locale)}</p> : null}
                        </TableCell>
                      </TableRow>
                    ))}
              </TableBody>
            </Table>
            {data ? <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} /> : null}
          </div>
        )}
      </Card>
    </>
  );
}
