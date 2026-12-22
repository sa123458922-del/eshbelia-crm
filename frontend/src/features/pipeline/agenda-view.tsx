"use client";

import { CalendarClock, CheckCircle2, ListTodo } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { toast } from "sonner";

import { EmptyState, ErrorState, PageHeader } from "@/components/page";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useCan, useSession } from "@/features/auth/use-session";
import { Phone, contactName } from "@/features/leads/ui";
import { useActivities, useUpdateActivity, useVisits } from "@/features/pipeline/api";
import { CloseVisitDialog } from "@/features/pipeline/visits";
import { localName } from "@/features/shell/app-shell";
import { Link, type Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import type { ActivityOut, VisitOut } from "@/lib/api/types";
import { cairoDay, formatDate, formatShortDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

const timeOnly = (value: string, locale: Locale) =>
  new Intl.DateTimeFormat(locale === "ar" ? "ar-EG-u-nu-latn" : "en-EG", { timeZone: "Africa/Cairo", hour: "numeric", minute: "2-digit" }).format(new Date(value));

function useDayLabel() {
  const t = useTranslations("pipeline");
  const locale = useLocale() as Locale;
  const today = cairoDay(new Date());
  const tomorrow = cairoDay(new Date(Date.now() + 24 * 3600 * 1000));
  return (day: string) =>
    day < today ? t("timeline.overdue") : day === today ? t("agenda.today") : day === tomorrow ? t("agenda.tomorrow") : formatDate(`${day}T12:00:00Z`, locale);
}

function VisitRow({ visit, team }: { visit: VisitOut; team: boolean }) {
  const t = useTranslations("pipeline.visit");
  const locale = useLocale() as Locale;
  const can = useCan();
  const [closing, setClosing] = useState<"completed" | "no_show" | null>(null);
  const due = new Date(visit.scheduled_at).getTime() <= Date.now();
  return (
    <li className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex min-w-0 gap-3">
        <span className={cn("w-16 shrink-0 pt-0.5 text-sm font-semibold tabular-nums", due && "text-destructive")}>{timeOnly(visit.scheduled_at, locale)}</span>
        <div className="min-w-0 space-y-0.5">
          <Link href={`/leads/${visit.lead_id}`} className="font-medium text-primary underline-offset-4 hover:underline">
            {contactName({ full_name_ar: visit.contact_name_ar, full_name_en: visit.contact_name_en }, locale)}
          </Link>
          <p className="text-xs text-muted-foreground">
            {visit.contact_phone ? <Phone value={visit.contact_phone} /> : null}
            {visit.project_name_ar ? ` · ${localName({ name_ar: visit.project_name_ar, name_en: visit.project_name_en }, locale)}` : ""}
            {` · ${t("minutes", { count: visit.duration_min })}`}
            {team && visit.agent_name ? ` · ${t("with", { name: visit.agent_name })}` : ""}
          </p>
        </div>
      </div>
      {due && can("activities:manage") ? (
        <div className="flex shrink-0 gap-2 ps-[4.75rem] sm:ps-0">
          <Button size="sm" onClick={() => setClosing("completed")}>{t("complete")}</Button>
          <Button size="sm" variant="outline" onClick={() => setClosing("no_show")}>{t("noShow")}</Button>
        </div>
      ) : null}
      <CloseVisitDialog visit={visit} status={closing} onOpenChange={(open) => !open && setClosing(null)} />
    </li>
  );
}

function TaskRow({ task, team }: { task: ActivityOut; team: boolean }) {
  const t = useTranslations("pipeline");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const update = useUpdateActivity();
  const overdue = task.due_at !== null && new Date(task.due_at).getTime() < Date.now();
  const done = async () => {
    try {
      await update.mutateAsync({ id: task.id, data: { version: task.version, completed: true } });
      toast.success(t("timeline.taskDone"));
    } catch (error) {
      toast.error(errorText(error));
    }
  };
  return (
    <li className="flex items-start gap-3 py-3">
      <Button variant="ghost" size="icon" className="-ms-2 size-8 shrink-0 text-muted-foreground hover:text-success" onClick={() => void done()} disabled={update.isPending} aria-label={`${t("timeline.markDone")}: ${task.subject ?? ""}`}>
        <CheckCircle2 aria-hidden />
      </Button>
      <div className="min-w-0 flex-1 space-y-0.5">
        <p className="text-sm font-medium">
          {task.subject}
          {task.priority === "high" ? <Badge variant="destructive" className="ms-2 align-middle">{t("activity.priority.high")}</Badge> : null}
        </p>
        <p className={cn("text-xs", overdue ? "font-medium text-destructive" : "text-muted-foreground")}>
          {task.due_at ? t("timeline.due", { date: formatShortDateTime(task.due_at, locale) }) : null}
          {overdue ? ` · ${t("timeline.overdue")}` : ""}
          {team && task.assigned_to_name ? ` · ${t("timeline.assignedTo", { name: task.assigned_to_name })}` : ""}
        </p>
        {task.contact_name_ar || task.contact_name_en ? (
          <Link href={task.lead_id ? `/leads/${task.lead_id}` : `/contacts/${task.contact_id}`} className="text-xs text-primary hover:underline">
            {contactName({ full_name_ar: task.contact_name_ar, full_name_en: task.contact_name_en }, locale)}
          </Link>
        ) : null}
        {task.body ? <p className="line-clamp-2 text-xs text-muted-foreground">{task.body}</p> : null}
      </div>
    </li>
  );
}

export function AgendaView() {
  const t = useTranslations("pipeline.agenda");
  const errorText = useErrorText();
  const can = useCan();
  const { user } = useSession();
  const canSeeTeam = can("leads:assign");
  const [team, setTeam] = useState(false);
  const dayLabel = useDayLabel();
  const visits = useVisits({ status: ["scheduled"], sort: "scheduled_at", size: 100, agent_id: team ? undefined : user?.id }, Boolean(user));
  const tasks = useActivities({ type: ["task"], task_status: "open", sort: "due_at", size: 100, mine: team ? undefined : "true" });

  const groups = new Map<string, VisitOut[]>();
  for (const visit of visits.data?.items ?? []) {
    const today = cairoDay(new Date());
    const day = cairoDay(visit.scheduled_at);
    const key = day < today ? "0000-overdue" : day;
    groups.set(key, [...(groups.get(key) ?? []), visit]);
  }
  const overdueTasks = (tasks.data?.items ?? []).filter((x) => x.due_at && new Date(x.due_at).getTime() < Date.now()).length;

  return (
    <>
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          canSeeTeam ? (
            <div role="group" aria-label={t("scope")} className="inline-flex rounded-md border p-0.5">
              {[false, true].map((value) => (
                <Button key={String(value)} size="sm" variant={team === value ? "secondary" : "ghost"} aria-pressed={team === value} onClick={() => setTeam(value)} className="h-8">
                  {value ? t("everyone") : t("mine")}
                </Button>
              ))}
            </div>
          ) : null
        }
      />
      <div className="grid gap-4 lg:grid-cols-5">
        <Card className="p-5 lg:col-span-3">
          <h2 className="mb-2 flex items-center gap-2 font-semibold">
            <CalendarClock className="size-4 text-muted-foreground" aria-hidden />
            {t("visits")}
            {visits.data ? <span className="text-sm font-normal text-muted-foreground tabular-nums">({visits.data.total})</span> : null}
          </h2>
          {visits.isError ? (
            <ErrorState message={errorText(visits.error)} onRetry={() => void visits.refetch()} />
          ) : !visits.data ? (
            <div className="space-y-3" aria-busy="true">{Array.from({ length: 3 }, (_, i) => <Skeleton key={i} className="h-12" />)}</div>
          ) : visits.data.total === 0 ? (
            <EmptyState icon={CalendarClock} title={t("noVisits")} description={t("noVisitsHint")} />
          ) : (
            <div className="space-y-4">
              {[...groups.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([day, items]) => (
                <section key={day} aria-label={day === "0000-overdue" ? dayLabel("0000-00-00") : dayLabel(day)}>
                  <h3 className={cn("border-b pb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground", day === "0000-overdue" && "text-destructive")}>
                    {day === "0000-overdue" ? dayLabel("0000-00-00") : dayLabel(day)}
                  </h3>
                  <ul className="divide-y">{items.map((v) => <VisitRow key={v.id} visit={v} team={team} />)}</ul>
                </section>
              ))}
            </div>
          )}
        </Card>
        <Card className="p-5 lg:col-span-2">
          <h2 className="mb-2 flex items-center gap-2 font-semibold">
            <ListTodo className="size-4 text-muted-foreground" aria-hidden />
            {t("tasks")}
            {overdueTasks ? <Badge variant="destructive">{t("overdueCount", { count: overdueTasks })}</Badge> : null}
          </h2>
          {tasks.isError ? (
            <ErrorState message={errorText(tasks.error)} onRetry={() => void tasks.refetch()} />
          ) : !tasks.data ? (
            <div className="space-y-3" aria-busy="true">{Array.from({ length: 3 }, (_, i) => <Skeleton key={i} className="h-12" />)}</div>
          ) : tasks.data.total === 0 ? (
            <EmptyState icon={ListTodo} title={t("noTasks")} description={t("noTasksHint")} />
          ) : (
            <ul className="divide-y">{tasks.data.items.map((task) => <TaskRow key={task.id} task={task} team={team} />)}</ul>
          )}
        </Card>
      </div>
    </>
  );
}
