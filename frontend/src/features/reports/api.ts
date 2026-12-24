"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { apiBlob, apiFetch } from "@/lib/api/client";
import type {
  CollectionsReport,
  InventoryReport,
  ReportName,
  ReportOverview,
  SalesReport,
} from "@/lib/api/types";

/** Under the "crm" root: recording a payment or signing a contract refreshes the figures. */
export const reportKeys = {
  overview: ["crm", "reports", "overview"] as const,
  sales: (filters: object) => ["crm", "reports", "sales", filters] as const,
  inventory: (filters: object) => ["crm", "reports", "inventory", filters] as const,
  collections: (filters: object) => ["crm", "reports", "collections", filters] as const,
};

export interface SalesFilters {
  date_from?: string;
  date_to?: string;
  project_id?: string;
  team_id?: string;
}

export interface ProjectFilter {
  project_id?: string;
}

export function useOverview(enabled = true) {
  return useQuery({
    queryKey: reportKeys.overview,
    queryFn: ({ signal }) => apiFetch<ReportOverview>("/v1/reports/overview", { signal }),
    staleTime: 60_000,
    enabled,
  });
}

export function useSalesReport(filters: SalesFilters) {
  return useQuery({
    queryKey: reportKeys.sales(filters),
    queryFn: ({ signal }) =>
      apiFetch<SalesReport>("/v1/reports/sales", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useInventoryReport(filters: ProjectFilter) {
  return useQuery({
    queryKey: reportKeys.inventory(filters),
    queryFn: ({ signal }) =>
      apiFetch<InventoryReport>("/v1/reports/inventory", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useCollectionsReport(filters: ProjectFilter) {
  return useQuery({
    queryKey: reportKeys.collections(filters),
    queryFn: ({ signal }) =>
      apiFetch<CollectionsReport>("/v1/reports/collections", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

/** Save a report as Excel (the API needs the bearer token, so no plain link). */
export async function downloadReport(
  report: ReportName,
  lang: "ar" | "en",
  filters: SalesFilters | ProjectFilter,
): Promise<void> {
  const blob = await apiBlob(`/v1/reports/${report}.xlsx`, { query: { ...filters, lang } });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  const day = new Date().toISOString().slice(0, 10);
  link.download = `eshbelia-${report}-${lang}-${day}.xlsx`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
