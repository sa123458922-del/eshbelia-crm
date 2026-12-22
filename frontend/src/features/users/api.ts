"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type {
  Page,
  Role,
  TeamCreate,
  TeamDetail,
  TeamOut,
  TeamUpdate,
  UserCreate,
  UserOut,
  UserUpdate,
} from "@/lib/api/types";

export interface UserFilters {
  q?: string;
  role?: Role | "";
  team_id?: string;
  is_active?: "true" | "false" | "";
  sort?: string;
  page?: number;
  size?: number;
}

export const userKeys = {
  all: ["users"] as const,
  list: (filters: UserFilters) => ["users", "list", filters] as const,
};

export const teamKeys = {
  all: ["teams"] as const,
  list: (filters: Record<string, unknown>) => ["teams", "list", filters] as const,
  detail: (id: string) => ["teams", "detail", id] as const,
};

export function useUsers(filters: UserFilters, enabled = true) {
  return useQuery({
    queryKey: userKeys.list(filters),
    queryFn: ({ signal }) =>
      apiFetch<Page<UserOut>>("/v1/users", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
    enabled,
  });
}

/** Active users with one of the given roles, for pickers (team manager, director). */
export function useUserOptions(role: Role, enabled = true) {
  return useUsers({ role, is_active: "true", size: 100, sort: "full_name_ar" }, enabled);
}

export function useSaveUser() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id?: string; data: UserCreate | UserUpdate }) =>
      id
        ? apiFetch<UserOut>(`/v1/users/${id}`, { method: "PATCH", json: data })
        : apiFetch<UserOut>("/v1/users", { method: "POST", json: data }),
    onSettled: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: userKeys.all }),
        // Team membership counts change with users.
        queryClient.invalidateQueries({ queryKey: teamKeys.all }),
      ]),
  });
}

export function useResetPassword() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, password }: { id: string; password: string }) =>
      apiFetch<UserOut>(`/v1/users/${id}/reset-password`, { method: "POST", json: { password } }),
    onSettled: () => queryClient.invalidateQueries({ queryKey: userKeys.all }),
  });
}

export function useDeleteUser() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => apiFetch<void>(`/v1/users/${id}`, { method: "DELETE" }),
    onSettled: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: userKeys.all }),
        queryClient.invalidateQueries({ queryKey: teamKeys.all }),
      ]),
  });
}

// ---------------- teams ----------------

export function useTeams(
  filters: { q?: string; sort?: string; page?: number; size?: number } = {},
  enabled = true,
) {
  return useQuery({
    queryKey: teamKeys.list(filters),
    queryFn: ({ signal }) =>
      apiFetch<Page<TeamOut>>("/v1/teams", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useTeamDetail(id: string | null) {
  return useQuery({
    queryKey: teamKeys.detail(id ?? ""),
    queryFn: ({ signal }) => apiFetch<TeamDetail>(`/v1/teams/${id}`, { signal }),
    enabled: Boolean(id),
  });
}

export function useSaveTeam() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id?: string; data: TeamCreate | TeamUpdate }) =>
      id
        ? apiFetch<TeamOut>(`/v1/teams/${id}`, { method: "PATCH", json: data })
        : apiFetch<TeamOut>("/v1/teams", { method: "POST", json: data }),
    onSettled: () => queryClient.invalidateQueries({ queryKey: teamKeys.all }),
  });
}

export function useDeleteTeam() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => apiFetch<void>(`/v1/teams/${id}`, { method: "DELETE" }),
    onSettled: () => queryClient.invalidateQueries({ queryKey: teamKeys.all }),
  });
}
