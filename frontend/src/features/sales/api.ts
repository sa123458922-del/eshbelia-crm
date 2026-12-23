"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { inventoryKeys } from "@/features/inventory/api";
import { apiBlob, apiFetch } from "@/lib/api/client";
import type {
  ApprovalOut,
  ContractCreate,
  ContractDetail,
  ContractOut,
  ContractUpdate,
  DocumentKind,
  DocumentOut,
  HoldCreate,
  HoldOut,
  LeadSales,
  OccupancyOut,
  Page,
  ReservationCreate,
  ReservationOut,
  ReservationUpdate,
} from "@/lib/api/types";

/**
 * Sales data lives under the shared "crm" root: a reservation moves the lead's stage, so the
 * lead, the board and the lists must refresh with it. Every mutation also refreshes inventory,
 * since the unit's status changes in the same transaction.
 */
export const salesKeys = {
  holds: (filters: object) => ["crm", "holds", filters] as const,
  reservations: (filters: object) => ["crm", "reservations", filters] as const,
  reservation: (id: string) => ["crm", "reservation", id] as const,
  contracts: (filters: object) => ["crm", "contracts", filters] as const,
  contract: (id: string) => ["crm", "contract", id] as const,
  approvals: (filters: object) => ["crm", "approvals", filters] as const,
  leadSales: (leadId: string) => ["crm", "lead-sales", leadId] as const,
  occupancy: (unitId: string) => ["crm", "occupancy", unitId] as const,
  documents: (owner: DocumentOwner) => ["crm", "documents", owner] as const,
};

function useInvalidate() {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["crm"] }),
      queryClient.invalidateQueries({ queryKey: inventoryKeys.all }),
    ]);
}

// ---------------- a lead's and a unit's sale ----------------

export function useLeadSales(leadId: string) {
  return useQuery({
    queryKey: salesKeys.leadSales(leadId),
    queryFn: ({ signal }) => apiFetch<LeadSales>(`/v1/leads/${leadId}/sales`, { signal }),
  });
}

export function useOccupancy(unitId: string | null, enabled = true) {
  return useQuery({
    queryKey: salesKeys.occupancy(unitId ?? ""),
    queryFn: ({ signal }) =>
      apiFetch<OccupancyOut | null>(`/v1/units/${unitId}/occupancy`, { signal }),
    enabled: Boolean(unitId) && enabled,
  });
}

// ---------------- holds ----------------

export function useHolds(filters: { status?: string[]; lead_id?: string; held_by_id?: string; size?: number }) {
  return useQuery({
    queryKey: salesKeys.holds(filters),
    queryFn: ({ signal }) => apiFetch<Page<HoldOut>>("/v1/holds", { query: { ...filters }, signal }),
  });
}

export function useCreateHold() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (data: HoldCreate) => apiFetch<HoldOut>("/v1/holds", { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useReleaseHold() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, version, reason }: { id: string; version: number; reason?: string }) =>
      apiFetch<HoldOut>(`/v1/holds/${id}/release`, {
        method: "POST",
        json: { version, reason: reason || null },
      }),
    onSettled: invalidate,
  });
}

// ---------------- reservations ----------------

export interface ReservationFilters {
  q?: string;
  status?: string[];
  project_id?: string;
  lead_id?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export function useReservations(filters: ReservationFilters) {
  return useQuery({
    queryKey: salesKeys.reservations(filters),
    queryFn: ({ signal }) =>
      apiFetch<Page<ReservationOut>>("/v1/reservations", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useCreateReservation() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (data: ReservationCreate) =>
      apiFetch<ReservationOut>("/v1/reservations", { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useUpdateReservation() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: ReservationUpdate }) =>
      apiFetch<ReservationOut>(`/v1/reservations/${id}`, { method: "PATCH", json: data }),
    onSettled: invalidate,
  });
}

export function useCancelReservation() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, version, reason }: { id: string; version: number; reason: string }) =>
      apiFetch<ReservationOut>(`/v1/reservations/${id}/cancel`, {
        method: "POST",
        json: { version, reason },
      }),
    onSettled: invalidate,
  });
}

// ---------------- contracts ----------------

export interface ContractFilters {
  q?: string;
  status?: string[];
  project_id?: string;
  lead_id?: string;
  contact_id?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export function useContracts(filters: ContractFilters, enabled = true) {
  return useQuery({
    queryKey: salesKeys.contracts(filters),
    queryFn: ({ signal }) =>
      apiFetch<Page<ContractOut>>("/v1/contracts", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useContract(id: string) {
  return useQuery({
    queryKey: salesKeys.contract(id),
    queryFn: ({ signal }) => apiFetch<ContractDetail>(`/v1/contracts/${id}`, { signal }),
  });
}

export function useCreateContract() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (data: ContractCreate) =>
      apiFetch<ContractDetail>("/v1/contracts", { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useUpdateContract() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: ContractUpdate }) =>
      apiFetch<ContractDetail>(`/v1/contracts/${id}`, { method: "PATCH", json: data }),
    onSettled: invalidate,
  });
}

type ContractAction =
  | { action: "sign"; version: number; signed_at?: string | null; signed_document_id?: string | null }
  | { action: "void"; version: number; reason: string };

export function useContractAction() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string } & ContractAction) => {
      const { action, ...json } = body;
      return apiFetch<ContractDetail>(`/v1/contracts/${id}/${action}`, { method: "POST", json });
    },
    onSettled: invalidate,
  });
}

export function useSetSignedDocument() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, version, document_id }: { id: string; version: number; document_id: string | null }) =>
      apiFetch<ContractDetail>(`/v1/contracts/${id}/signed-document`, {
        method: "PUT",
        json: { version, document_id },
      }),
    onSettled: invalidate,
  });
}

// ---------------- approvals ----------------

export function useApprovals(filters: { status?: string[]; mine?: boolean; kind?: string; page?: number; size?: number }) {
  return useQuery({
    queryKey: salesKeys.approvals(filters),
    queryFn: ({ signal }) =>
      apiFetch<Page<ApprovalOut>>("/v1/approvals", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useDecideApproval() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, decision, version, notes }: { id: string; decision: "approve" | "reject"; version: number; notes?: string }) =>
      apiFetch<ApprovalOut>(`/v1/approvals/${id}/${decision}`, {
        method: "POST",
        json: { version, notes: notes || null },
      }),
    onSettled: invalidate,
  });
}

// ---------------- documents ----------------

export type DocumentOwner =
  | { contract_id: string }
  | { reservation_id: string }
  | { contact_id: string }
  | { unit_id: string }
  | { plot_id: string };

export function useDocuments(owner: DocumentOwner, enabled = true) {
  return useQuery({
    queryKey: salesKeys.documents(owner),
    queryFn: ({ signal }) =>
      apiFetch<DocumentOut[]>("/v1/documents", { query: { ...owner }, signal }),
    enabled,
  });
}

export function useUploadDocument() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ owner, kind, file, title }: { owner: DocumentOwner; kind: DocumentKind; file: File; title?: string }) => {
      const form = new FormData();
      form.set("file", file);
      form.set("kind", kind);
      if (title) form.set("title", title);
      for (const [key, value] of Object.entries(owner)) form.set(key, value as string);
      return apiFetch<DocumentOut>("/v1/documents", { method: "POST", form });
    },
    onSettled: invalidate,
  });
}

export function useDeleteDocument() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (id: string) => apiFetch<void>(`/v1/documents/${id}`, { method: "DELETE" }),
    onSettled: invalidate,
  });
}

/** Open a document in a new tab, or save it (the API needs the bearer token, so no plain link). */
export async function openDocument(doc: DocumentOut, download = false): Promise<void> {
  const blob = await apiBlob(`/v1/documents/${doc.id}/file`, { query: { download } });
  const url = URL.createObjectURL(blob);
  if (download) {
    const link = document.createElement("a");
    link.href = url;
    link.download = doc.filename;
    link.click();
  } else {
    window.open(url, "_blank", "noopener");
  }
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
