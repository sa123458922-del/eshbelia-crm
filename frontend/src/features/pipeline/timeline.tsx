"use client";

import {
  ArrowLeftRight,
  CalendarCheck2,
  CheckCircle2,
  Circle,
  Globe,
  Mail,
  MessageCircle,
  MoreHorizontal,
  NotebookPen,
  PenLine,
  Phone,
  PhoneIncoming,
  PhoneOutgoing,
  UsersRound,
  type LucideIcon,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { Pagination } from "@/components/page";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { useSession } from "@/features/auth/use-session";
import { StageBadge } from "@/features/leads/ui";
import { useDeleteActivity, useTimeline, useUpdateActivity } from "@/features/pipeline/api";
import { useDuration } from "@/features/pipeline/ui";
import { localName } from "@/features/shell/app-shell";
import { Link, type Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import type { ActivityOut, ChangeEvent, StageEvent, TimelineItem, TimelineKind, VisitOut } from "@/lib/api/types";
import { formatDateTime, formatShortDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 20;
const KINDS: TimelineKind[] = ["activity", "stage", "visit", "change"];

const ACTIVITY_ICON: Record<ActivityOut["type"], LucideIcon> = {
  call: Phone,
  whatsapp: MessageCircle,
  meeting: UsersRound,
  email: Mail,
  note: NotebookPen,
  task: CheckCircle2,
  inquiry: Globe,
};

function Dot({ icon: Icon, tone = "default" }: { icon: LucideIcon; tone?: "default" | "primary" | "muted" | "danger" }) {
  return (
    <span
      className={cn(
        "absolute -start-[2.125rem] -top-0.5 grid size-7 place-items-center rounded-full border-2 border-background",
        tone === "primary" && "bg-primary text-primary-foreground",
        tone === "default" && "bg-secondary text-secondary-foreground",
        tone === "muted" && "bg-muted text-muted-foreground",
        tone === "danger" && "bg-destructive/15 text-destructive",
      )}
      aria-hidden
    >
      <Icon className="size-3.5" />
    </span>
  );
}

function Meta({ at, actor }: { at: string; actor: string | null }) {
  const t = useTranslations("pipeline.timeline");
  const locale = useLocale() as Locale;
  return (
    <span className="text-xs font-normal text-muted-foreground">
      {formatDateTime(at, locale)} · {actor ?? t("system")}
    </span>
  );
}

function ActivityEntry({ item, activity, showLead }: { item: TimelineItem; activity: ActivityOut; showLead: boolean }) {
  const t = useTranslations("pipeline");
  const leadsT = useTranslations("leads");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const { user } = useSession();
  const update = useUpdateActivity();
  const remove = useDeleteActivity();
  const [confirming, setConfirming] = useState(false);
  const isTask = activity.type === "task";
  const done = Boolean(activity.completed_at);
  const overdue = isTask && !done && activity.due_at !== null && new Date(activity.due_at).getTime() < Date.now();
  const meta = activity.meta as { source?: string; utm?: Record<string, string>; unknown_project_code?: string };
  const canToggle = isTask && user !== null && (activity.assigned_to_id === user.id || activity.created_by_id === user.id || user.permissions.includes("leads:assign"));
  const canDelete = activity.type !== "inquiry" && user !== null && (activity.created_by_id === user.id || user.permissions.includes("leads:assign"));

  let title: string;
  if (activity.type === "inquiry") {
    const source = meta.source ?? "";
    title = t("timeline.inquiry", { source: leadsT.has(`source.${source}` as "source.website") ? leadsT(`source.${source}` as "source.website") : source });
  } else {
    const parts: string[] = [t(`activity.type.${activity.type}`)];
    if (activity.direction && activity.type !== "note" && activity.type !== "task") parts[0] = `${parts[0]} ${t(`activity.direction.${activity.direction}`)}`;
    if (activity.call_outcome) parts.push(t(`activity.outcome.${activity.call_outcome}`));
    if (activity.duration_sec) parts.push(t("timeline.minutes", { count: Math.max(1, Math.round(activity.duration_sec / 60)) }));
    title = parts.join(" · ");
  }
  const Icon = activity.type === "call" ? (activity.direction === "inbound" ? PhoneIncoming : PhoneOutgoing) : ACTIVITY_ICON[activity.type];

  const toggle = async () => {
    try {
      await update.mutateAsync({ id: activity.id, data: { version: activity.version, completed: !done } });
      toast.success(done ? t("timeline.taskReopened") : t("timeline.taskDone"));
    } catch (error) {
      toast.error(errorText(error));
    }
  };
  const onDelete = async () => {
    try {
      await remove.mutateAsync({ id: activity.id, version: activity.version });
      toast.success(t("timeline.deleted"));
      setConfirming(false);
    } catch (error) {
      toast.error(errorText(error));
    }
  };

  return (
    <li className="relative">
      <Dot icon={Icon} tone={activity.type === "inquiry" ? "primary" : overdue ? "danger" : activity.call_outcome && activity.call_outcome !== "answered" ? "muted" : "default"} />
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0 space-y-1">
          <p className={cn("text-sm font-medium", isTask && done && "text-muted-foreground line-through")}>
            {isTask ? activity.subject : title}
            {isTask && activity.priority === "high" ? <Badge variant="destructive" className="ms-2 align-middle">{t("activity.priority.high")}</Badge> : null}
          </p>
          <Meta at={item.at} actor={item.actor_name} />
          {isTask ? (
            <p className={cn("text-xs", overdue ? "font-medium text-destructive" : "text-muted-foreground")}>
              {done
                ? t("timeline.completedBy", { name: activity.completed_by_name ?? t("timeline.system"), date: formatShortDateTime(activity.completed_at!, locale) })
                : `${t("timeline.due", { date: formatShortDateTime(activity.due_at!, locale) })}${overdue ? ` · ${t("timeline.overdue")}` : ""}`}
              {activity.assigned_to_name ? ` · ${t("timeline.assignedTo", { name: activity.assigned_to_name })}` : ""}
            </p>
          ) : null}
          {!isTask && activity.subject ? <p className="text-sm">{activity.subject}</p> : null}
          {activity.body ? <p className="whitespace-pre-line text-sm text-muted-foreground">{activity.body}</p> : null}
          {meta.utm && Object.keys(meta.utm).length ? (
            <p className="text-xs text-muted-foreground" dir="ltr">{Object.entries(meta.utm).map(([k, v]) => `${k}=${v}`).join(" · ")}</p>
          ) : null}
          {meta.unknown_project_code ? <p className="text-xs text-warning">{t("timeline.unknownProject", { code: meta.unknown_project_code })}</p> : null}
          {showLead && item.lead_id ? <LeadLink id={item.lead_id} /> : null}
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {canToggle ? (
            <Button variant="ghost" size="sm" onClick={() => void toggle()} disabled={update.isPending}>
              {done ? <Circle aria-hidden /> : <CheckCircle2 aria-hidden />}
              {done ? t("timeline.reopenTask") : t("timeline.markDone")}
            </Button>
          ) : null}
          {canDelete ? (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="ghost" size="icon" className="size-8" aria-label={t("timeline.deleteTitle")}>
                  <MoreHorizontal aria-hidden />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                <DropdownMenuItem className="text-destructive focus:text-destructive" onSelect={() => setConfirming(true)}>
                  {t("timeline.deleteConfirm")}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          ) : null}
        </div>
      </div>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        title={t("timeline.deleteTitle")}
        description={t("timeline.deleteDescription")}
        confirmLabel={t("timeline.deleteConfirm")}
        pending={remove.isPending}
        onConfirm={() => void onDelete()}
      />
    </li>
  );
}

function LeadLink({ id }: { id: string }) {
  const t = useTranslations("pipeline.board");
  return (
    <Link href={`/leads/${id}`} className="text-xs font-medium text-primary hover:underline">
      {t("openLead")}
    </Link>
  );
}

function StageEntry({ item, stage, showLead }: { item: TimelineItem; stage: StageEvent; showLead: boolean }) {
  const t = useTranslations("pipeline.timeline");
  const stages = useTranslations("leads.stage");
  const locale = useLocale();
  const duration = useDuration();
  return (
    <li className="relative">
      <Dot icon={ArrowLeftRight} tone={stage.to_stage === "lost" ? "danger" : "default"} />
      <div className="space-y-1">
        <p className="flex flex-wrap items-center gap-1.5 text-sm font-medium">
          {stage.from_stage ? (
            <>
              <span className="sr-only">{t("moved", { from: stages(stage.from_stage), to: stages(stage.to_stage) })}</span>
              <span className="contents" aria-hidden>
                <StageBadge stage={stage.from_stage} />
                <span className="text-muted-foreground">{locale === "ar" ? "←" : "→"}</span>
                <StageBadge stage={stage.to_stage} />
              </span>
            </>
          ) : (
            <>
              {t("created")} <StageBadge stage={stage.to_stage} />
            </>
          )}
          {stage.is_system ? <Badge variant="secondary">{t("auto")}</Badge> : null}
          {stage.seconds_in_prev_stage ? <span className="text-xs font-normal text-muted-foreground">{t("after", { duration: duration(stage.seconds_in_prev_stage) })}</span> : null}
        </p>
        <Meta at={item.at} actor={item.actor_name} />
        {stage.lost_reason ? <p className="text-sm">{localName(stage.lost_reason, locale)}</p> : null}
        {stage.note ? <p className="whitespace-pre-line text-sm text-muted-foreground">{stage.note}</p> : null}
        {showLead && item.lead_id ? <LeadLink id={item.lead_id} /> : null}
      </div>
    </li>
  );
}

function VisitEntry({ item, visit, showLead }: { item: TimelineItem; visit: VisitOut; showLead: boolean }) {
  const t = useTranslations("pipeline");
  const locale = useLocale() as Locale;
  return (
    <li className="relative">
      <Dot icon={CalendarCheck2} tone={visit.status === "completed" ? "primary" : visit.status === "scheduled" ? "default" : "muted"} />
      <div className="space-y-1">
        <p className="text-sm font-medium">{t("timeline.visit", { status: t(`visit.status.${visit.status}`) })}</p>
        <span className="text-xs text-muted-foreground">
          {formatDateTime(visit.scheduled_at, locale)}
          {visit.project_name_ar ? ` · ${localName({ name_ar: visit.project_name_ar, name_en: visit.project_name_en }, locale)}` : ""}
          {visit.agent_name ? ` · ${t("visit.with", { name: visit.agent_name })}` : ""}
        </span>
        {visit.notes ? <p className="whitespace-pre-line text-sm text-muted-foreground">{visit.notes}</p> : null}
        {visit.outcome_notes ? <p className="whitespace-pre-line text-sm">{visit.outcome_notes}</p> : null}
        {visit.cancel_reason ? <p className="text-sm text-muted-foreground">{visit.cancel_reason}</p> : null}
        {showLead && item.lead_id ? <LeadLink id={item.lead_id} /> : null}
      </div>
    </li>
  );
}

function ChangeEntry({ item, change, showLead }: { item: TimelineItem; change: ChangeEvent; showLead: boolean }) {
  const t = useTranslations("pipeline.timeline");
  const assignment = change.fields.includes("assigned_to_id");
  const others = [...new Set(change.fields.filter((f) => f !== "assigned_to_id").map((f) => (t.has(`field.${f}` as "field.notes") ? t(`field.${f}` as "field.notes") : f)))];
  return (
    <li className="relative">
      <Dot icon={PenLine} tone="muted" />
      <div className="space-y-1">
        {assignment ? (
          <p className="text-sm font-medium">
            {!change.assigned_to_name
              ? t("unassigned")
              : change.assigned_from_name
                ? t("reassigned", { from: change.assigned_from_name, to: change.assigned_to_name })
                : t("assigned", { to: change.assigned_to_name })}
          </p>
        ) : null}
        {others.length ? <p className={cn("text-sm", assignment ? "text-muted-foreground" : "font-medium")}>{t("updated", { fields: others.join("، ") })}</p> : null}
        <Meta at={item.at} actor={item.actor_name} />
        {showLead && item.lead_id ? <LeadLink id={item.lead_id} /> : null}
      </div>
    </li>
  );
}

/** One lead's history, or a contact's across their visible leads (showLead links each entry). */
export function Timeline({ owner, id }: { owner: "lead" | "contact"; id: string }) {
  const t = useTranslations("pipeline.timeline");
  const errorText = useErrorText();
  const [kind, setKind] = useState<TimelineKind | null>(null);
  const [page, setPage] = useState(1);
  const query = useTimeline(owner, id, { kind: kind ? [kind] : undefined, page, size: PAGE_SIZE });
  const data = query.data;
  const showLead = owner === "contact";

  return (
    <div className="space-y-4">
      <div role="group" aria-label={t("title")} className="flex flex-wrap gap-1.5">
        {[null, ...KINDS].map((k) => (
          <Button
            key={k ?? "all"}
            variant={kind === k ? "secondary" : "ghost"}
            size="sm"
            aria-pressed={kind === k}
            onClick={() => {
              setKind(k);
              setPage(1);
            }}
          >
            {k ? t(`kind.${k}`) : t("all")}
          </Button>
        ))}
      </div>
      {query.isError ? (
        <p role="alert" className="text-sm text-destructive">{errorText(query.error)}</p>
      ) : !data ? (
        <div className="space-y-3" aria-busy="true">{Array.from({ length: 3 }, (_, i) => <Skeleton key={i} className="h-12 w-full" />)}</div>
      ) : data.total === 0 ? (
        <p className="text-sm text-muted-foreground">{t("empty")}</p>
      ) : (
        <>
          <ol className={cn("ms-3.5 space-y-5 border-s ps-5", query.isPlaceholderData && "opacity-60 transition-opacity")}>
            {data.items.map((item) =>
              item.kind === "activity" && item.activity ? (
                <ActivityEntry key={`a-${item.id}`} item={item} activity={item.activity} showLead={showLead} />
              ) : item.kind === "stage" && item.stage ? (
                <StageEntry key={`s-${item.id}`} item={item} stage={item.stage} showLead={showLead} />
              ) : item.kind === "visit" && item.visit ? (
                <VisitEntry key={`v-${item.id}`} item={item} visit={item.visit} showLead={showLead} />
              ) : item.kind === "change" && item.change ? (
                <ChangeEntry key={`c-${item.id}`} item={item} change={item.change} showLead={showLead} />
              ) : null,
            )}
          </ol>
          {data.pages > 1 ? <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={setPage} className="-mx-5 -mb-5" /> : null}
        </>
      )}
    </div>
  );
}
