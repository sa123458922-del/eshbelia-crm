"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Building, MapPin, Plus, Search, SearchX } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { SubmitButton } from "@/components/submit-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input, Select, inputClassName } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useCan } from "@/features/auth/use-session";
import { useProjects, useSaveProject } from "@/features/inventory/api";
import { STATUS_STYLE, formatCompactEGP } from "@/features/inventory/status";
import { localName } from "@/features/shell/app-shell";
import { Link, useRouter, type Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { applyServerErrors, useErrorText } from "@/lib/api/errors";
import { PROJECT_STATUSES, UNIT_STATUSES, type ProjectOut, type ProjectSummary } from "@/lib/api/types";
import { formatNumber } from "@/lib/format";
import { useDebouncedValue, useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 12;
const FIELDS = ["code", "name_ar", "name_en", "city", "district", "address", "description", "status", "launch_date", "expected_delivery_date"] as const;

export function ProjectStatusBadge({ status }: { status: ProjectOut["status"] }) {
  const t = useTranslations("inventory.projectStatus");
  const variant = status === "delivered" ? "secondary" : status === "planning" ? "outline" : "success";
  return <Badge variant={variant}>{t(status)}</Badge>;
}

/** Stacked bar of unit statuses: how much of the project is still for sale. */
export function StatusBar({ project }: { project: ProjectSummary }) {
  const t = useTranslations("inventory");
  const locale = useLocale() as Locale;
  const total = project.unit_count;
  if (total === 0) return <div className="h-2 rounded-full bg-muted" />;
  return (
    <div className="space-y-1.5">
      <div className="flex h-2 overflow-hidden rounded-full bg-muted" role="img" aria-label={UNIT_STATUSES.filter((s) => project.units_by_status[s]).map((s) => `${t(`unitStatus.${s}`)}: ${formatNumber(project.units_by_status[s], locale)}`).join("، ")}>
        {UNIT_STATUSES.map((s) =>
          project.units_by_status[s] ? (
            <span key={s} className={STATUS_STYLE[s].dot} style={{ width: `${(project.units_by_status[s] / total) * 100}%` }} />
          ) : null,
        )}
      </div>
      <p className="text-xs text-muted-foreground">
        {t("projects.availableOf", {
          available: formatNumber(project.units_by_status.available, locale),
          total: formatNumber(total, locale),
        })}
      </p>
    </div>
  );
}

export function ProjectFormDialog({
  open,
  onOpenChange,
  project,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  project: ProjectOut | null;
}) {
  const t = useTranslations("inventory");
  const common = useTranslations("common");
  const locale = useLocale();
  const router = useRouter();
  const errorText = useErrorText();
  const save = useSaveProject();
  const schema = z
    .object({
      code: z.string().trim().min(1, t("validation.code")).max(20).regex(/^[A-Za-z0-9][A-Za-z0-9\-_/.]*$/, t("validation.codeFormat")),
      name_ar: z.string().trim().min(2, t("validation.nameAr")),
      name_en: z.string().trim().refine((v) => v === "" || v.length >= 2, t("validation.nameEn")),
      city: z.string().trim().min(1, t("validation.required")),
      district: z.string().trim(),
      address: z.string().trim(),
      description: z.string().trim().max(2000),
      status: z.enum(PROJECT_STATUSES),
      launch_date: z.string(),
      expected_delivery_date: z.string(),
    })
    .refine((v) => !v.launch_date || !v.expected_delivery_date || v.expected_delivery_date >= v.launch_date, {
      path: ["expected_delivery_date"],
      message: t("validation.deliveryAfterLaunch"),
    });
  type Values = z.infer<typeof schema>;
  const toValues = (p: ProjectOut | null): Values => ({
    code: p?.code ?? "",
    name_ar: p?.name_ar ?? "",
    name_en: p?.name_en ?? "",
    city: p?.city ?? "مدينة السادات",
    district: p?.district ?? "",
    address: p?.address ?? "",
    description: p?.description ?? "",
    status: p?.status ?? "planning",
    launch_date: p?.launch_date ?? "",
    expected_delivery_date: p?.expected_delivery_date ?? "",
  });
  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched", defaultValues: toValues(project) });
  const { errors, isSubmitting, dirtyFields } = form.formState;

  useEffect(() => {
    if (open) form.reset(toValues(project));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when (re)opened
  }, [open, project]);

  const onSubmit = form.handleSubmit(async (v) => {
    const payload = {
      code: v.code,
      name_ar: v.name_ar,
      name_en: v.name_en || null,
      city: v.city,
      district: v.district || null,
      address: v.address || null,
      description: v.description || null,
      status: v.status,
      launch_date: v.launch_date || null,
      expected_delivery_date: v.expected_delivery_date || null,
    };
    try {
      if (project) {
        const changed = Object.fromEntries(Object.entries(payload).filter(([key]) => key in dirtyFields));
        if (Object.keys(changed).length > 0) {
          await save.mutateAsync({ id: project.id, data: { ...changed, version: project.version } });
        }
        toast.success(t("projects.saved", { name: localName(v, locale) }));
        onOpenChange(false);
      } else {
        const created = await save.mutateAsync({ data: payload });
        toast.success(t("projects.created", { name: localName(v, locale) }));
        onOpenChange(false);
        router.push(`/projects/${created.id}?tab=structure`);
      }
    } catch (error) {
      if (error instanceof ApiError && error.code === "VERSION_CONFLICT") {
        toast.error(errorText(error));
        onOpenChange(false);
        return;
      }
      if (!applyServerErrors(error, form.setError, FIELDS, errorText, { CODE_TAKEN: "code" })) {
        form.setError("root", { message: errorText(error) });
      }
    }
  });

  return (
    <Dialog open={open} onOpenChange={(next) => !isSubmitting && onOpenChange(next)}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{project ? t("projects.editTitle", { name: localName(project, locale) }) : t("projects.createTitle")}</DialogTitle>
          <DialogDescription>{t("projects.formDescription")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          {errors.root?.message ? (
            <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">{errors.root.message}</p>
          ) : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t("fields.nameAr")} error={errors.name_ar?.message} className="sm:col-span-2">
              {(c) => <Input {...c} {...form.register("name_ar")} dir="rtl" lang="ar" autoComplete="off" />}
            </Field>
            <Field label={t("fields.nameEn")} optional={common("optional")} error={errors.name_en?.message} className="sm:col-span-2">
              {(c) => <Input {...c} {...form.register("name_en")} dir="ltr" lang="en" className="text-start" autoComplete="off" />}
            </Field>
            <Field label={t("fields.code")} hint={t("hints.projectCode")} error={errors.code?.message}>
              {(c) => <Input {...c} {...form.register("code")} dir="ltr" className="text-start uppercase" autoComplete="off" />}
            </Field>
            <Field label={t("fields.status")} error={errors.status?.message}>
              {(c) => (
                <Select {...c} {...form.register("status")}>
                  {PROJECT_STATUSES.map((s) => (
                    <option key={s} value={s}>{t(`projectStatus.${s}`)}</option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label={t("fields.city")} error={errors.city?.message}>
              {(c) => <Input {...c} {...form.register("city")} />}
            </Field>
            <Field label={t("fields.district")} optional={common("optional")} error={errors.district?.message}>
              {(c) => <Input {...c} {...form.register("district")} />}
            </Field>
            <Field label={t("fields.address")} optional={common("optional")} error={errors.address?.message} className="sm:col-span-2">
              {(c) => <Input {...c} {...form.register("address")} />}
            </Field>
            <Field label={t("fields.launchDate")} optional={common("optional")} error={errors.launch_date?.message}>
              {(c) => <Input {...c} {...form.register("launch_date")} type="date" dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.deliveryDate")} optional={common("optional")} error={errors.expected_delivery_date?.message}>
              {(c) => <Input {...c} {...form.register("expected_delivery_date")} type="date" dir="ltr" className="text-start" />}
            </Field>
            <Field label={t("fields.description")} optional={common("optional")} error={errors.description?.message} className="sm:col-span-2">
              {(c) => <textarea {...c} {...form.register("description")} rows={3} className={cn(inputClassName, "h-auto py-2")} />}
            </Field>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={isSubmitting}>
              {common("cancel")}
            </Button>
            <SubmitButton pending={isSubmitting}>{project ? common("saveChanges") : t("projects.createSubmit")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function ProjectsView() {
  const t = useTranslations("inventory");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const { values, page, update, clear, active } = useListParams(["q", "status"] as const);
  const [search, setSearch] = useState(values.q);
  const debounced = useDebouncedValue(search);
  useEffect(() => {
    if (debounced !== values.q) update({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [debounced]);
  const query = useProjects({ q: values.q, status: values.status, page, size: PAGE_SIZE });
  const [formOpen, setFormOpen] = useState(false);
  const data = query.data;

  return (
    <>
      <PageHeader
        title={t("projects.title")}
        description={t("projects.description")}
        actions={
          can("projects:manage") ? (
            <Button onClick={() => setFormOpen(true)}>
              <Plus aria-hidden />
              {t("projects.add")}
            </Button>
          ) : null
        }
      />
      <div className="mb-4 flex flex-wrap gap-3">
        <div className="relative w-full max-w-md">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("projects.searchPlaceholder")} aria-label={t("projects.searchPlaceholder")} className="ps-9" />
        </div>
        <Select value={values.status} onChange={(e) => update({ status: e.target.value })} aria-label={t("fields.status")} className="w-48">
          <option value="">{t("projects.anyStatus")}</option>
          {PROJECT_STATUSES.map((s) => (
            <option key={s} value={s}>{t(`projectStatus.${s}`)}</option>
          ))}
        </Select>
      </div>

      {query.isError ? (
        <Card><ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} /></Card>
      ) : !data ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 3 }, (_, i) => <Skeleton key={i} className="h-52" />)}
        </div>
      ) : data.total === 0 ? (
        <Card>
          {active ? (
            <EmptyState icon={SearchX} title={t("projects.noMatches")} action={<Button variant="outline" size="sm" onClick={() => { setSearch(""); clear(); }}>{common("clearFilters")}</Button>} />
          ) : (
            <EmptyState icon={Building} title={t("projects.empty")} description={t("projects.emptyHint")} action={can("projects:manage") ? <Button onClick={() => setFormOpen(true)}>{t("projects.add")}</Button> : null} />
          )}
        </Card>
      ) : (
        <>
          <ul className={cn("grid gap-4 md:grid-cols-2 xl:grid-cols-3", query.isPlaceholderData && "opacity-60")}>
            {data.items.map((project) => (
              <li key={project.id}>
                <Link href={`/projects/${project.id}`} className="group block h-full rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                  <Card className="flex h-full flex-col gap-4 p-5 transition-colors group-hover:border-primary/40">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0 space-y-1">
                        <h2 className="truncate font-semibold">{localName(project, locale)}</h2>
                        <p className="flex items-center gap-1 text-sm text-muted-foreground">
                          <MapPin className="size-3.5 shrink-0" aria-hidden />
                          <span className="truncate">{[project.district, project.city].filter(Boolean).join("، ")}</span>
                        </p>
                      </div>
                      <ProjectStatusBadge status={project.status} />
                    </div>
                    <StatusBar project={project} />
                    <div className="mt-auto flex items-end justify-between gap-2 text-sm">
                      <span className="font-mono text-xs text-muted-foreground" dir="ltr">{project.code}</span>
                      {project.min_price ? (
                        <span className="tabular-nums">
                          {t("projects.priceRange", {
                            min: formatCompactEGP(project.min_price, locale),
                            max: formatCompactEGP(project.max_price ?? project.min_price, locale),
                          })}
                        </span>
                      ) : (
                        <span className="text-muted-foreground">{t("projects.noPrices")}</span>
                      )}
                    </div>
                  </Card>
                </Link>
              </li>
            ))}
          </ul>
          <Pagination className="mt-4 rounded-xl border bg-card" page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} />
        </>
      )}
      <ProjectFormDialog open={formOpen} onOpenChange={setFormOpen} project={null} />
    </>
  );
}
