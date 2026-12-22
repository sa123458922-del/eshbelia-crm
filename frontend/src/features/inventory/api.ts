"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type {
  AvailabilityGrid,
  BuildingCreate,
  BuildingOut,
  BuildingUpdate,
  BulkUnitsCreate,
  BulkUnitsResult,
  LandOwnerCreate,
  LandOwnerOut,
  LandOwnerUpdate,
  Page,
  PartnershipCreate,
  PartnershipOut,
  PlotCreate,
  PlotOut,
  PlotUpdate,
  PriceListDetail,
  PriceListItemOut,
  PriceListOut,
  PricingRulesInput,
  ProjectCreate,
  ProjectOut,
  ProjectSummary,
  ProjectUpdate,
  UnitListItem,
  UnitOut,
  UnitStatus,
  UnitType,
  UnitUpdate,
} from "@/lib/api/types";

/** One root key: any inventory change refreshes every inventory view (they're cheap). */
export const inventoryKeys = {
  all: ["inventory"] as const,
  projects: (filters: object) => ["inventory", "projects", filters] as const,
  project: (id: string) => ["inventory", "project", id] as const,
  grid: (id: string) => ["inventory", "grid", id] as const,
  plots: (projectId: string) => ["inventory", "plots", projectId] as const,
  units: (filters: object) => ["inventory", "units", filters] as const,
  unit: (id: string) => ["inventory", "unit", id] as const,
  owners: (filters: object) => ["inventory", "owners", filters] as const,
  priceLists: (projectId: string) => ["inventory", "price-lists", projectId] as const,
  priceList: (id: string) => ["inventory", "price-list", id] as const,
};

function useInvalidate() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: inventoryKeys.all });
}

// ---------------- projects ----------------

export interface ProjectFilters {
  q?: string;
  status?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export function useProjects(filters: ProjectFilters) {
  return useQuery({
    queryKey: inventoryKeys.projects(filters),
    queryFn: ({ signal }) =>
      apiFetch<Page<ProjectSummary>>("/v1/projects", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useProject(id: string) {
  return useQuery({
    queryKey: inventoryKeys.project(id),
    queryFn: ({ signal }) => apiFetch<ProjectSummary>(`/v1/projects/${id}`, { signal }),
  });
}

export function useAvailability(id: string) {
  return useQuery({
    queryKey: inventoryKeys.grid(id),
    queryFn: ({ signal }) =>
      apiFetch<AvailabilityGrid>(`/v1/projects/${id}/availability`, { signal }),
  });
}

export function useSaveProject() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id?: string; data: ProjectCreate | ProjectUpdate }) =>
      id
        ? apiFetch<ProjectOut>(`/v1/projects/${id}`, { method: "PATCH", json: data })
        : apiFetch<ProjectOut>("/v1/projects", { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useDeleteProject() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (id: string) => apiFetch<void>(`/v1/projects/${id}`, { method: "DELETE" }),
    onSettled: invalidate,
  });
}

// ---------------- plots, partners, buildings ----------------

export function usePlots(projectId: string) {
  return useQuery({
    queryKey: inventoryKeys.plots(projectId),
    queryFn: ({ signal }) => apiFetch<PlotOut[]>(`/v1/projects/${projectId}/plots`, { signal }),
  });
}

export function useSavePlot(projectId: string) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id?: string; data: PlotCreate | PlotUpdate }) =>
      id
        ? apiFetch<PlotOut>(`/v1/plots/${id}`, { method: "PATCH", json: data })
        : apiFetch<PlotOut>(`/v1/projects/${projectId}/plots`, { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useDeletePlot() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (id: string) => apiFetch<void>(`/v1/plots/${id}`, { method: "DELETE" }),
    onSettled: invalidate,
  });
}

export function useAddPartner() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ plotId, data }: { plotId: string; data: PartnershipCreate }) =>
      apiFetch<PartnershipOut>(`/v1/plots/${plotId}/partners`, { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useRemovePartner() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (id: string) =>
      apiFetch<void>(`/v1/plot-partnerships/${id}`, { method: "DELETE" }),
    onSettled: invalidate,
  });
}

export function useSaveBuilding() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({
      id,
      plotId,
      data,
    }: {
      id?: string;
      plotId?: string;
      data: BuildingCreate | BuildingUpdate;
    }) =>
      id
        ? apiFetch<BuildingOut>(`/v1/buildings/${id}`, { method: "PATCH", json: data })
        : apiFetch<BuildingOut>(`/v1/plots/${plotId}/buildings`, { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useDeleteBuilding() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (id: string) => apiFetch<void>(`/v1/buildings/${id}`, { method: "DELETE" }),
    onSettled: invalidate,
  });
}

export function useBulkUnits() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ buildingId, data }: { buildingId: string; data: BulkUnitsCreate }) =>
      apiFetch<BulkUnitsResult>(`/v1/buildings/${buildingId}/units/bulk`, {
        method: "POST",
        json: data,
      }),
    onSettled: invalidate,
  });
}

// ---------------- units ----------------

export interface UnitFilters {
  q?: string;
  project_id?: string;
  status?: UnitStatus[];
  unit_type?: UnitType[];
  bedrooms?: string;
  min_price?: string;
  max_price?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export function useUnits(filters: UnitFilters) {
  return useQuery({
    queryKey: inventoryKeys.units(filters),
    queryFn: ({ signal }) =>
      apiFetch<Page<UnitListItem>>("/v1/units", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useUnit(id: string | null) {
  return useQuery({
    queryKey: inventoryKeys.unit(id ?? ""),
    queryFn: ({ signal }) => apiFetch<UnitOut>(`/v1/units/${id}`, { signal }),
    enabled: Boolean(id),
  });
}

export function useUpdateUnit() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: UnitUpdate }) =>
      apiFetch<UnitOut>(`/v1/units/${id}`, { method: "PATCH", json: data }),
    onSettled: invalidate,
  });
}

export function useDeleteUnit() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (id: string) => apiFetch<void>(`/v1/units/${id}`, { method: "DELETE" }),
    onSettled: invalidate,
  });
}

export function useOwnerShare() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (
      args:
        | { id: string; action: "assign"; version: number; land_owner_id: string }
        | { id: string; action: "release"; version: number; reason: string },
    ) => {
      const { id, action, ...body } = args;
      const url =
        action === "assign" ? `/v1/units/${id}/owner-share` : `/v1/units/${id}/owner-share/release`;
      return apiFetch<UnitOut>(url, { method: "POST", json: body });
    },
    onSettled: invalidate,
  });
}

// ---------------- land owners ----------------

export function useLandOwners(
  filters: { q?: string; sort?: string; page?: number; size?: number },
  enabled = true,
) {
  return useQuery({
    queryKey: inventoryKeys.owners(filters),
    queryFn: ({ signal }) =>
      apiFetch<Page<LandOwnerOut>>("/v1/land-owners", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useSaveLandOwner() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id?: string; data: LandOwnerCreate | LandOwnerUpdate }) =>
      id
        ? apiFetch<LandOwnerOut>(`/v1/land-owners/${id}`, { method: "PATCH", json: data })
        : apiFetch<LandOwnerOut>("/v1/land-owners", { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useDeleteLandOwner() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (id: string) => apiFetch<void>(`/v1/land-owners/${id}`, { method: "DELETE" }),
    onSettled: invalidate,
  });
}

// ---------------- price lists ----------------

export function usePriceLists(projectId: string) {
  return useQuery({
    queryKey: inventoryKeys.priceLists(projectId),
    queryFn: ({ signal }) =>
      apiFetch<PriceListOut[]>(`/v1/projects/${projectId}/price-lists`, { signal }),
  });
}

export function usePriceList(id: string) {
  return useQuery({
    queryKey: inventoryKeys.priceList(id),
    queryFn: ({ signal }) => apiFetch<PriceListDetail>(`/v1/price-lists/${id}`, { signal }),
  });
}

export function useCreatePriceList(projectId: string) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (data: { name: string; copy_from_id?: string | null; rules?: PricingRulesInput }) =>
      apiFetch<PriceListOut>(`/v1/projects/${projectId}/price-lists`, {
        method: "POST",
        json: data,
      }),
    onSettled: invalidate,
  });
}

export function useUpdatePriceList() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({
      id,
      data,
    }: {
      id: string;
      data: { version: number; name?: string; notes?: string | null; rules?: PricingRulesInput };
    }) => apiFetch<PriceListOut>(`/v1/price-lists/${id}`, { method: "PATCH", json: data }),
    onSettled: invalidate,
  });
}

export function usePriceListAction() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({
      id,
      action,
      version,
      keepManual,
    }: {
      id: string;
      action: "generate" | "activate";
      version: number;
      keepManual?: boolean;
    }) =>
      apiFetch<PriceListDetail | PriceListOut>(`/v1/price-lists/${id}/${action}`, {
        method: "POST",
        json: action === "generate" ? { version, keep_manual: keepManual ?? true } : { version },
      }),
    onSettled: invalidate,
  });
}

export function useDeletePriceList() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (id: string) => apiFetch<void>(`/v1/price-lists/${id}`, { method: "DELETE" }),
    onSettled: invalidate,
  });
}

export function useSetPrice(listId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ unitId, total }: { unitId: string; total: string }) =>
      apiFetch<PriceListItemOut>(`/v1/price-lists/${listId}/items/${unitId}`, {
        method: "PUT",
        json: { total_price: total },
      }),
    onSuccess: (item) => {
      // Patch the row in place: no table jump while editing prices one after another.
      queryClient.setQueryData<PriceListDetail>(inventoryKeys.priceList(listId), (old) =>
        old
          ? {
              ...old,
              items: old.items.map((row) => (row.unit_id === item.unit_id ? item : row)),
              missing_count: old.items.filter(
                (row) => row.unit_id !== item.unit_id && row.total_price === null,
              ).length,
            }
          : old,
      );
    },
  });
}
