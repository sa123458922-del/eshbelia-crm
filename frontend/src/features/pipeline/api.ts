"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type {
  ActivityCreate,
  ActivityOut,
  ActivityUpdate,
  Board,
  LeadDetail,
  LostReasonCreate,
  LostReasonOut,
  LostReasonUpdate,
  Page,
  StageChange,
  TimelineItem,
  TimelineKind,
  VisitClose,
  VisitCreate,
  VisitOut,
  VisitStatus,
  VisitUpdate,
} from "@/lib/api/types";

/**
 * Everything here lives under the shared "crm" root (see crmKeys in features/leads/api):
 * a stage move, a logged call or a completed visit changes the lead, the board, the lists
 * and the timelines at once, so every mutation invalidates the whole root.
 */
export const pipelineKeys = {
  board: (filters: object) => ["crm", "board", filters] as const,
  lostReasons: (all: boolean) => ["crm", "lost-reasons", all] as const,
  visits: (filters: object) => ["crm", "visits", filters] as const,
  activities: (filters: object) => ["crm", "activities", filters] as const,
  timeline: (owner: "lead" | "contact", id: string, filters: object) =>
    ["crm", "timeline", owner, id, filters] as const,
};

function useInvalidate() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: ["crm"] });
}

// ---------------- board & stages ----------------

export interface BoardFilters {
  q?: string;
  source?: string[];
  temperature?: string[];
  project_id?: string;
  assigned_to_id?: string;
  unassigned?: string;
  team_id?: string;
  sort?: string;
  per_column?: number;
  closed_within_days?: number;
}

export function useBoard(filters: BoardFilters) {
  return useQuery({
    queryKey: pipelineKeys.board(filters),
    queryFn: ({ signal }) => apiFetch<Board>("/v1/pipeline/board", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useChangeStage() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, ...body }: StageChange & { id: string }) =>
      apiFetch<LeadDetail>(`/v1/leads/${id}/stage`, { method: "PATCH", json: body }),
    onSettled: invalidate,
  });
}

export function useLostReasons(includeInactive = false, enabled = true) {
  return useQuery({
    queryKey: pipelineKeys.lostReasons(includeInactive),
    queryFn: ({ signal }) =>
      apiFetch<LostReasonOut[]>("/v1/lost-reasons", {
        query: { include_inactive: includeInactive || undefined },
        signal,
      }),
    enabled,
    staleTime: 60_000,
  });
}

export function useSaveLostReason() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id?: string; data: LostReasonCreate | LostReasonUpdate }) =>
      id
        ? apiFetch<LostReasonOut>(`/v1/lost-reasons/${id}`, { method: "PATCH", json: data })
        : apiFetch<LostReasonOut>("/v1/lost-reasons", { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

// ---------------- site visits ----------------

export interface VisitFilters {
  lead_id?: string;
  agent_id?: string;
  project_id?: string;
  status?: VisitStatus[];
  scheduled_from?: string;
  scheduled_to?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export function useVisits(filters: VisitFilters, enabled = true) {
  return useQuery({
    queryKey: pipelineKeys.visits(filters),
    queryFn: ({ signal }) =>
      apiFetch<Page<VisitOut>>("/v1/site-visits", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useSaveVisit() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id?: string; data: VisitCreate | VisitUpdate }) =>
      id
        ? apiFetch<VisitOut>(`/v1/site-visits/${id}`, { method: "PATCH", json: data })
        : apiFetch<VisitOut>("/v1/site-visits", { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useCloseVisit() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, ...body }: VisitClose & { id: string }) =>
      apiFetch<VisitOut>(`/v1/site-visits/${id}/close`, { method: "POST", json: body }),
    onSettled: invalidate,
  });
}

// ---------------- activities & timelines ----------------

export interface ActivityFilters {
  lead_id?: string;
  contact_id?: string;
  type?: string[];
  assigned_to_id?: string;
  mine?: string;
  task_status?: "open" | "overdue" | "done";
  due_before?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export function useActivities(filters: ActivityFilters, enabled = true) {
  return useQuery({
    queryKey: pipelineKeys.activities(filters),
    queryFn: ({ signal }) =>
      apiFetch<Page<ActivityOut>>("/v1/activities", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useCreateActivity() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (data: ActivityCreate) =>
      apiFetch<ActivityOut>("/v1/activities", { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useUpdateActivity() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: ActivityUpdate }) =>
      apiFetch<ActivityOut>(`/v1/activities/${id}`, { method: "PATCH", json: data }),
    onSettled: invalidate,
  });
}

export function useDeleteActivity() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      apiFetch<void>(`/v1/activities/${id}`, { method: "DELETE", query: { version } }),
    onSettled: invalidate,
  });
}

export function useTimeline(
  owner: "lead" | "contact",
  id: string,
  filters: { kind?: TimelineKind[]; page?: number; size?: number },
) {
  return useQuery({
    queryKey: pipelineKeys.timeline(owner, id, filters),
    queryFn: ({ signal }) =>
      apiFetch<Page<TimelineItem>>(`/v1/${owner === "lead" ? "leads" : "contacts"}/${id}/timeline`, {
        query: { ...filters },
        signal,
      }),
    placeholderData: keepPreviousData,
  });
}
