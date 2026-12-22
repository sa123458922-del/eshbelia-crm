"use client";

import { ArrowLeft, ArrowRight, MapPin, Pencil, Trash2 } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState, type KeyboardEvent } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { ErrorState } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useCan } from "@/features/auth/use-session";
import { useDeleteProject, useProject } from "@/features/inventory/api";
import { AvailabilityGrid } from "@/features/inventory/availability-grid";
import { PriceListsTab } from "@/features/inventory/price-lists-tab";
import { ProjectFormDialog, ProjectStatusBadge, StatusBar } from "@/features/inventory/projects-view";
import { formatCompactEGP } from "@/features/inventory/status";
import { StructureTab } from "@/features/inventory/structure-tab";
import { localName } from "@/features/shell/app-shell";
import { Link, useRouter, type Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { formatNumber } from "@/lib/format";
import { useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const TABS = ["availability", "structure", "prices"] as const;
type Tab = (typeof TABS)[number];

export function ProjectView({ projectId }: { projectId: string }) {
  const t = useTranslations("inventory");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const router = useRouter();
  const can = useCan();
  const query = useProject(projectId);
  const remove = useDeleteProject();
  const { values, update } = useListParams(["tab"] as const);
  const tab: Tab = (TABS as readonly string[]).includes(values.tab) ? (values.tab as Tab) : "availability";
  const [editOpen, setEditOpen] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;

  const onTabKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    const step = { ArrowRight: locale === "ar" ? -1 : 1, ArrowLeft: locale === "ar" ? 1 : -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const next = TABS[(TABS.indexOf(tab) + step + TABS.length) % TABS.length];
    update({ tab: next === "availability" ? null : next });
    document.getElementById(`tab-${next}`)?.focus();
  };

  if (query.isError) return <Card><ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} /></Card>;
  const project = query.data;

  const onDelete = async () => {
    if (!project) return;
    try {
      await remove.mutateAsync(project.id);
      toast.success(t("projects.deleted", { name: localName(project, locale) }));
      router.push("/projects");
    } catch (error) {
      toast.error(errorText(error));
      setConfirmDelete(false);
    }
  };

  return (
    <>
      <Link href="/projects" className="mb-4 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
        <Back className="size-4" aria-hidden />
        {t("projects.title")}
      </Link>
      {!project ? (
        <Skeleton className="mb-6 h-24 w-full" />
      ) : (
        <div className="mb-6 space-y-4">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-3">
                <h1 className="text-2xl font-semibold tracking-tight">{localName(project, locale)}</h1>
                <ProjectStatusBadge status={project.status} />
              </div>
              <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
                <span className="inline-flex items-center gap-1">
                  <MapPin className="size-3.5" aria-hidden />
                  {[project.district, project.city].filter(Boolean).join("، ")}
                </span>
                <span className="font-mono text-xs" dir="ltr">{project.code}</span>
              </p>
            </div>
            {can("projects:manage") ? (
              <div className="flex gap-2">
                <Button variant="outline" size="sm" onClick={() => setEditOpen(true)}>
                  <Pencil aria-hidden />
                  {t("projects.edit")}
                </Button>
                <Button variant="ghost" size="sm" className="text-destructive hover:text-destructive" onClick={() => setConfirmDelete(true)}>
                  <Trash2 aria-hidden />
                  {t("projects.delete")}
                </Button>
              </div>
            ) : null}
          </div>
          <dl className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label={t("projects.stats.units")} value={formatNumber(project.unit_count, locale)} />
            <Stat label={t("unitStatus.available")} value={formatNumber(project.units_by_status.available, locale)} />
            <Stat
              label={t("projects.stats.prices")}
              value={project.min_price ? t("projects.priceRange", { min: formatCompactEGP(project.min_price, locale), max: formatCompactEGP(project.max_price ?? project.min_price, locale) }) : "—"}
            />
            <div className="rounded-lg border bg-card p-3">
              <dt className="mb-2 text-xs text-muted-foreground">{t("projects.stats.progress")}</dt>
              <dd><StatusBar project={project} /></dd>
            </div>
          </dl>
        </div>
      )}

      <div role="tablist" aria-label={t("projects.tabsLabel")} className="mb-4 flex gap-1 border-b">
        {TABS.map((key) => (
          <button
            key={key}
            id={`tab-${key}`}
            type="button"
            role="tab"
            aria-selected={tab === key}
            aria-controls={`panel-${key}`}
            tabIndex={tab === key ? 0 : -1}
            onKeyDown={onTabKey}
            onClick={() => update({ tab: key === "availability" ? null : key })}
            className={cn(
              "-mb-px border-b-2 px-4 py-2.5 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              tab === key ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            {t(`projects.tabs.${key}`)}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
        {tab === "availability" ? <AvailabilityGrid projectId={projectId} /> : tab === "structure" ? <StructureTab projectId={projectId} /> : <PriceListsTab projectId={projectId} />}
      </div>

      {project ? (
        <>
          <ProjectFormDialog open={editOpen} onOpenChange={setEditOpen} project={project} />
          <ConfirmDialog
            open={confirmDelete}
            onOpenChange={setConfirmDelete}
            title={t("projects.deleteTitle", { name: localName(project, locale) })}
            description={t("projects.deleteDescription")}
            confirmLabel={t("projects.deleteConfirm")}
            pending={remove.isPending}
            onConfirm={() => void onDelete()}
          />
        </>
      ) : null}
    </>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border bg-card p-3">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="mt-1 text-lg font-semibold tabular-nums">{value}</dd>
    </div>
  );
}
