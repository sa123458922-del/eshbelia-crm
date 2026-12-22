"use client";

import {
  DndContext,
  DragOverlay,
  MouseSensor,
  TouchSensor,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
  type Announcements,
  type DragEndEvent,
  type DragStartEvent,
} from "@dnd-kit/core";
import { useQueryClient } from "@tanstack/react-query";
import { CalendarClock, ListTodo, Lock, MoreVertical, Search, SearchX } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState, type ReactNode } from "react";
import { toast } from "sonner";

import { EmptyState, ErrorState, PageHeader } from "@/components/page";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useCan, useSession } from "@/features/auth/use-session";
import { useProjects } from "@/features/inventory/api";
import { TemperatureBadge, contactName } from "@/features/leads/ui";
import { pipelineKeys, useBoard, useChangeStage, type BoardFilters } from "@/features/pipeline/api";
import { LostDialog, MANUAL_STAGES, type StageTarget } from "@/features/pipeline/ui";
import { localName } from "@/features/shell/app-shell";
import { Link, useRouter, type Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { TEMPERATURES, type Board, type BoardColumn, type LeadListItem, type LeadStage } from "@/lib/api/types";
import { formatDate, formatEGP, formatShortDateTime } from "@/lib/format";
import { useDebouncedValue, useListParams } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const KEYS = ["q", "project_id", "temperature", "owner"] as const;

/** Solid column markers in the stage colours of StageBadge. */
const STAGE_DOT: Record<LeadStage, string> = {
  new: "bg-sky-500",
  contacted: "bg-indigo-500",
  qualified: "bg-violet-500",
  site_visit: "bg-fuchsia-500",
  negotiation: "bg-amber-500",
  reservation: "bg-orange-500",
  contract: "bg-teal-500",
  won: "bg-emerald-500",
  lost: "bg-muted-foreground",
};

/** Optimistic move: the card jumps to the top of its new column before the server answers. */
function moveCard(board: Board, leadId: string, to: LeadStage): Board {
  let moved: LeadListItem | undefined;
  const columns = board.columns.map((column) => {
    const item = column.items.find((l) => l.id === leadId);
    if (!item) return column;
    moved = { ...item, stage: to, stage_changed_at: new Date().toISOString() };
    return { ...column, total: column.total - 1, items: column.items.filter((l) => l.id !== leadId) };
  });
  if (!moved) return board;
  const card = moved;
  return {
    ...board,
    columns: columns.map((column) =>
      column.stage === to ? { ...column, total: column.total + 1, items: [card, ...column.items] } : column,
    ),
  };
}

const nameOf = (lead: LeadListItem, locale: string) =>
  contactName({ full_name_ar: lead.contact_name_ar, full_name_en: lead.contact_name_en }, locale);

function CardBody({ lead, menu }: { lead: LeadListItem; menu?: ReactNode }) {
  const t = useTranslations("pipeline.board");
  const locale = useLocale() as Locale;
  const now = Date.now();
  const taskOverdue = lead.next_task_due_at ? new Date(lead.next_task_due_at).getTime() < now : false;
  return (
    <>
      <div className="flex items-start justify-between gap-2">
        <Link
          href={`/leads/${lead.id}`}
          className="min-w-0 truncate font-medium underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          {nameOf(lead, locale)}
        </Link>
        {menu}
      </div>
      <p className="truncate text-xs text-muted-foreground">
        {lead.project_name_ar ? localName({ name_ar: lead.project_name_ar, name_en: lead.project_name_en }, locale) : "—"}
        {lead.budget_max ? ` · ${formatEGP(lead.budget_max, locale)}` : ""}
      </p>
      <div className="flex items-center justify-between gap-2">
        <TemperatureBadge temperature={lead.temperature} score={lead.score} />
        <span className="truncate text-xs text-muted-foreground">{lead.assigned_to_name ?? ""}</span>
      </div>
      {lead.next_visit_at || lead.next_task_due_at ? (
        <ul className="space-y-1 border-t pt-2 text-xs">
          {lead.next_visit_at ? (
            <li className="flex items-center gap-1.5 text-fuchsia-800 dark:text-fuchsia-200">
              <CalendarClock className="size-3.5 shrink-0" aria-hidden />
              {t("nextVisit", { date: formatShortDateTime(lead.next_visit_at, locale) })}
            </li>
          ) : null}
          {lead.next_task_due_at ? (
            <li className={cn("flex items-center gap-1.5", taskOverdue ? "font-medium text-destructive" : "text-muted-foreground")}>
              <ListTodo className="size-3.5 shrink-0" aria-hidden />
              {t("nextTask", { date: formatShortDateTime(lead.next_task_due_at, locale) })}
            </li>
          ) : null}
        </ul>
      ) : null}
      <p className="text-[11px] text-muted-foreground">{t("inStage", { date: formatDate(lead.stage_changed_at, locale) })}</p>
    </>
  );
}

function LeadCard({
  lead,
  locked,
  canMove,
  onMove,
}: {
  lead: LeadListItem;
  locked: boolean;
  canMove: boolean;
  onMove: (lead: LeadListItem, to: LeadStage) => void;
}) {
  const t = useTranslations("pipeline.board");
  const stages = useTranslations("leads.stage");
  const locale = useLocale();
  const router = useRouter();
  const draggable = !locked && canMove;
  const { setNodeRef, listeners, isDragging } = useDraggable({ id: lead.id, data: { lead }, disabled: !draggable });
  const stop = (e: React.SyntheticEvent) => e.stopPropagation();

  // The menu is the keyboard and screen-reader path for everything a drag does.
  const menu = (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" className="-me-2 -mt-1 size-7 shrink-0" aria-label={t("cardMenu", { name: nameOf(lead, locale) })} onMouseDown={stop} onTouchStart={stop}>
          <MoreVertical aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem onSelect={() => router.push(`/leads/${lead.id}`)}>{t("openLead")}</DropdownMenuItem>
        {draggable ? (
          <>
            <DropdownMenuSeparator />
            <p className="px-2 py-1 text-xs text-muted-foreground">{t("moveTo")}</p>
            {MANUAL_STAGES.filter((s) => s !== lead.stage).map((s) => (
              <DropdownMenuItem key={s} onSelect={() => onMove(lead, s)} className={s === "lost" ? "text-destructive focus:text-destructive" : undefined}>
                {stages(s)}
              </DropdownMenuItem>
            ))}
          </>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  );

  return (
    <li
      ref={setNodeRef}
      {...(draggable ? listeners : {})}
      className={cn(
        "space-y-2 rounded-lg border bg-card p-3 shadow-sm transition-shadow",
        draggable && "cursor-grab touch-manipulation hover:shadow-md active:cursor-grabbing",
        isDragging && "opacity-40",
      )}
    >
      <CardBody lead={lead} menu={menu} />
    </li>
  );
}

function Column({
  column,
  dragging,
  closedWithin,
  canMove,
  onMove,
}: {
  column: BoardColumn;
  dragging: LeadListItem | null;
  closedWithin: number;
  canMove: boolean;
  onMove: (lead: LeadListItem, to: LeadStage) => void;
}) {
  const t = useTranslations("pipeline.board");
  const stages = useTranslations("leads.stage");
  const locked = column.system_managed;
  const { setNodeRef, isOver } = useDroppable({ id: column.stage, disabled: locked });
  const target = dragging !== null && !locked && dragging.stage !== column.stage;
  const hidden = column.total - column.items.length;
  const titleId = `col-${column.stage}`;

  return (
    <section
      ref={setNodeRef}
      aria-labelledby={titleId}
      className={cn(
        "flex w-72 shrink-0 flex-col rounded-xl border bg-muted/40 transition-colors",
        target && "border-dashed border-primary/50",
        target && isOver && "border-solid border-primary bg-primary/5",
        dragging && locked && "opacity-50",
      )}
    >
      <header className="space-y-1 border-b px-3 py-2.5">
        <div className="flex items-center justify-between gap-2">
          <h2 id={titleId} className="flex items-center gap-2 text-sm font-semibold">
            <span className={cn("size-2.5 rounded-full", STAGE_DOT[column.stage])} aria-hidden />
            {stages(column.stage)}
            {locked ? <Lock className="size-3.5 text-muted-foreground" aria-label={t("locked")} /> : null}
          </h2>
          <span className="rounded-full bg-background px-2 text-xs tabular-nums text-muted-foreground">{column.total}</span>
        </div>
        {locked ? (
          <p className="text-[11px] text-muted-foreground" title={t("lockedHint")}>{t("locked")}</p>
        ) : column.stage === "lost" ? (
          <p className="text-[11px] text-muted-foreground">{t("recent", { days: closedWithin })}</p>
        ) : null}
        {column.stage === "won" ? <p className="text-[11px] text-muted-foreground">{t("recent", { days: closedWithin })}</p> : null}
      </header>
      <ul className="flex min-h-24 flex-1 flex-col gap-2 overflow-y-auto p-2 lg:max-h-[calc(100dvh-17rem)]">
        {column.items.length === 0 ? (
          <li className="px-2 py-6 text-center text-xs text-muted-foreground">{t("emptyColumn")}</li>
        ) : (
          column.items.map((lead) => <LeadCard key={lead.id} lead={lead} locked={locked} canMove={canMove} onMove={onMove} />)
        )}
        {hidden > 0 ? (
          <li>
            <Link href={`/leads?stage=${column.stage}`} className="block rounded-md px-2 py-1.5 text-center text-xs font-medium text-primary hover:bg-background">
              {t("more", { count: hidden })}
            </Link>
          </li>
        ) : null}
      </ul>
    </section>
  );
}

export function BoardView() {
  const t = useTranslations("pipeline.board");
  const leadsT = useTranslations("leads");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const { user } = useSession();
  const queryClient = useQueryClient();
  const { values, update, clear, active } = useListParams(KEYS);
  const [search, setSearch] = useState(values.q);
  const debounced = useDebouncedValue(search);
  useEffect(() => {
    if (debounced !== values.q) update({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [debounced]);
  const projects = useProjects({ size: 100, sort: "name_ar" });

  const filters: BoardFilters = {
    q: values.q || undefined,
    project_id: values.project_id || undefined,
    temperature: values.temperature ? [values.temperature] : undefined,
    assigned_to_id: values.owner === "mine" ? user?.id : undefined,
    unassigned: values.owner === "unassigned" ? "true" : undefined,
  };
  const board = useBoard(filters);
  const change = useChangeStage();
  const stages = useTranslations("leads.stage");
  const [dragging, setDragging] = useState<LeadListItem | null>(null);
  const [losing, setLosing] = useState<StageTarget | null>(null);
  const canMove = can("leads:manage");
  const sensors = useSensors(
    useSensor(MouseSensor, { activationConstraint: { distance: 6 } }),
    useSensor(TouchSensor, { activationConstraint: { delay: 250, tolerance: 8 } }),
  );

  const move = async (lead: LeadListItem, to: LeadStage) => {
    if (lead.stage === to) return;
    const name = nameOf(lead, locale);
    if (to === "lost") {
      setLosing({ id: lead.id, version: lead.version, name });
      return;
    }
    const key = pipelineKeys.board(filters);
    const previous = queryClient.getQueryData<Board>(key);
    if (previous) queryClient.setQueryData<Board>(key, moveCard(previous, lead.id, to));
    try {
      await change.mutateAsync({ id: lead.id, version: lead.version, stage: to });
      toast.success(t("moved", { name, stage: stages(to) }));
    } catch (error) {
      if (previous) queryClient.setQueryData(key, previous);
      toast.error(errorText(error));
    }
  };

  const data = board.data;
  const a11y = useTranslations("pipeline.board.a11y");
  const leadName = (data: unknown) => {
    const lead = (data as { lead?: LeadListItem } | undefined)?.lead;
    return lead ? nameOf(lead, locale) : "";
  };
  const lockedStage = (stage: string) => data?.columns.find((c) => c.stage === stage)?.system_managed ?? false;
  const announcements: Announcements = {
    onDragStart: ({ active }) => a11y("pickedUp", { name: leadName(active.data.current) }),
    onDragOver: ({ active, over }) => {
      if (!over) return undefined;
      const stage = stages(over.id as LeadStage);
      return a11y(lockedStage(String(over.id)) ? "overLocked" : "over", { name: leadName(active.data.current), stage });
    },
    onDragEnd: ({ active, over }) =>
      over ? a11y("dropped", { name: leadName(active.data.current), stage: stages(over.id as LeadStage) }) : a11y("notMoved", { name: leadName(active.data.current) }),
    onDragCancel: ({ active }) => a11y("cancelled", { name: leadName(active.data.current) }),
  };

  const onDragStart = (event: DragStartEvent) => setDragging((event.active.data.current?.lead as LeadListItem) ?? null);
  const onDragEnd = (event: DragEndEvent) => {
    setDragging(null);
    const lead = event.active.data.current?.lead as LeadListItem | undefined;
    const to = event.over?.id as LeadStage | undefined;
    if (lead && to) void move(lead, to);
  };

  const empty = data && data.columns.every((c) => c.total === 0);
  return (
    <>
      <PageHeader title={t("title")} description={t("description")} />
      <Card className="mb-4 flex flex-col gap-3 p-4 lg:flex-row lg:flex-wrap lg:items-center">
        <div className="relative lg:w-72">
          <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("searchPlaceholder")} aria-label={t("searchPlaceholder")} className="ps-9" />
        </div>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:flex lg:flex-1 lg:flex-wrap">
          <Select value={values.project_id} onChange={(e) => update({ project_id: e.target.value })} aria-label={leadsT("fields.project")} className="lg:w-44">
            <option value="">{leadsT("list.anyProject")}</option>
            {projects.data?.items.map((p) => <option key={p.id} value={p.id}>{localName(p, locale)}</option>)}
          </Select>
          <Select value={values.temperature} onChange={(e) => update({ temperature: e.target.value })} aria-label={leadsT("fields.temperature")} className="lg:w-36">
            <option value="">{leadsT("list.anyTemperature")}</option>
            {TEMPERATURES.map((s) => <option key={s} value={s}>{leadsT(`temperature.${s}`)}</option>)}
          </Select>
          <Select value={values.owner} onChange={(e) => update({ owner: e.target.value })} aria-label={leadsT("fields.assignedTo")} className="lg:w-40">
            <option value="">{t("anyOwner")}</option>
            <option value="mine">{leadsT("list.mine")}</option>
            {can("leads:assign") ? <option value="unassigned">{leadsT("list.unassigned")}</option> : null}
          </Select>
        </div>
      </Card>

      {board.isError ? (
        <Card><ErrorState message={errorText(board.error)} onRetry={() => void board.refetch()} /></Card>
      ) : !data ? (
        <div className="flex gap-3 overflow-hidden" aria-busy="true">
          {Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-96 w-72 shrink-0 rounded-xl" />)}
        </div>
      ) : empty && active ? (
        <Card>
          <EmptyState icon={SearchX} title={t("noMatches")} action={<Button variant="outline" size="sm" onClick={() => { setSearch(""); clear(); }}>{common("clearFilters")}</Button>} />
        </Card>
      ) : (
        <DndContext sensors={sensors} accessibility={{ announcements, screenReaderInstructions: { draggable: a11y("instructions") } }} onDragStart={onDragStart} onDragEnd={onDragEnd} onDragCancel={() => setDragging(null)}>
          <div className={cn("-mx-4 flex gap-3 overflow-x-auto px-4 pb-4 sm:-mx-6 sm:px-6 lg:-mx-8 lg:px-8", board.isPlaceholderData && "opacity-60 transition-opacity")}>
            {data.columns.map((column) => (
              <Column key={column.stage} column={column} dragging={dragging} closedWithin={data.closed_within_days} canMove={canMove} onMove={(lead, to) => void move(lead, to)} />
            ))}
          </div>
          <DragOverlay dropAnimation={null}>
            {dragging ? (
              <div className="w-72 rotate-1 cursor-grabbing space-y-2 rounded-lg border bg-card p-3 shadow-lg">
                <CardBody lead={dragging} />
              </div>
            ) : null}
          </DragOverlay>
        </DndContext>
      )}
      {losing ? <LostDialog lead={losing} open onOpenChange={(open) => !open && setLosing(null)} /> : null}
    </>
  );
}
