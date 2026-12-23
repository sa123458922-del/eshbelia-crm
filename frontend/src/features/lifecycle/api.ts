"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { inventoryKeys } from "@/features/inventory/api";
import { apiFetch } from "@/lib/api/client";
import type {
  CancellationApprove,
  CancellationDetail,
  CancellationOut,
  CancellationQuote,
  CancellationReasonCreate,
  CancellationReasonOut,
  CancellationReasonUpdate,
  CancellationRefundCreate,
  CancellationRequest,
  ContractLifecycle,
  HandoverCreate,
  Page,
  TransferOut,
  TransferQuote,
  TransferRequest,
} from "@/lib/api/types";

/**
 * Cancellation, transfer and handover change the contract, its money, the unit and the lead,
 * so every mutation refreshes the whole "crm" root and inventory (the unit's status).
 */
export const lifecycleKeys = {
  lifecycle: (contractId: string) => ["crm", "lifecycle", contractId] as const,
  cancellationQuote: (contractId: string) => ["crm", "cancellation-quote", contractId] as const,
  transferQuote: (contractId: string) => ["crm", "transfer-quote", contractId] as const,
  cancellations: (filters: object) => ["crm", "cancellations", filters] as const,
  transfers: (filters: object) => ["crm", "transfers", filters] as const,
  reasons: (includeInactive: boolean) => ["crm", "cancellation-reasons", includeInactive] as const,
};

function useInvalidate() {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["crm"] }),
      queryClient.invalidateQueries({ queryKey: inventoryKeys.all }),
    ]);
}

export function useLifecycle(contractId: string, enabled = true) {
  return useQuery({
    queryKey: lifecycleKeys.lifecycle(contractId),
    queryFn: ({ signal }) => apiFetch<ContractLifecycle>(`/v1/contracts/${contractId}/lifecycle`, { signal }),
    enabled,
  });
}

// ---------------- cancellation ----------------

export function useCancellationReasons(includeInactive = false, enabled = true) {
  return useQuery({
    queryKey: lifecycleKeys.reasons(includeInactive),
    queryFn: ({ signal }) =>
      apiFetch<CancellationReasonOut[]>("/v1/cancellation-reasons", {
        query: { include_inactive: includeInactive || undefined },
        signal,
      }),
    enabled,
    staleTime: 60_000,
  });
}

export function useSaveCancellationReason() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id?: string; data: CancellationReasonCreate | CancellationReasonUpdate }) =>
      id
        ? apiFetch<CancellationReasonOut>(`/v1/cancellation-reasons/${id}`, { method: "PATCH", json: data })
        : apiFetch<CancellationReasonOut>("/v1/cancellation-reasons", { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useCancellationQuote(contractId: string, enabled: boolean) {
  return useQuery({
    queryKey: lifecycleKeys.cancellationQuote(contractId),
    queryFn: ({ signal }) =>
      apiFetch<CancellationQuote>(`/v1/contracts/${contractId}/cancellation-quote`, { signal }),
    enabled,
  });
}

export function useRequestCancellation() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ contractId, data }: { contractId: string; data: CancellationRequest }) =>
      apiFetch<CancellationDetail>(`/v1/contracts/${contractId}/cancellations`, { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export type CancellationAction =
  | { kind: "approve"; data: CancellationApprove }
  | { kind: "reject"; data: { version: number; notes: string } }
  | { kind: "withdraw"; data: { version: number; reason?: string | null } };

export function useCancellationAction() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, action }: { id: string; action: CancellationAction }) =>
      apiFetch<CancellationDetail>(`/v1/cancellations/${id}/${action.kind}`, { method: "POST", json: action.data }),
    onSettled: invalidate,
  });
}

export function useRecordRefund() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: CancellationRefundCreate }) =>
      apiFetch<CancellationDetail>(`/v1/cancellations/${id}/refunds`, { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export interface LifecycleFilters {
  status?: string[];
  project_id?: string;
  page?: number;
  size?: number;
  sort?: string;
}

export function useCancellations(filters: LifecycleFilters) {
  return useQuery({
    queryKey: lifecycleKeys.cancellations(filters),
    queryFn: ({ signal }) =>
      apiFetch<Page<CancellationOut>>("/v1/cancellations", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

// ---------------- transfer ----------------

export function useTransferQuote(contractId: string, enabled: boolean) {
  return useQuery({
    queryKey: lifecycleKeys.transferQuote(contractId),
    queryFn: ({ signal }) => apiFetch<TransferQuote>(`/v1/contracts/${contractId}/transfer-quote`, { signal }),
    enabled,
  });
}

export function useRequestTransfer() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ contractId, data }: { contractId: string; data: TransferRequest }) =>
      apiFetch<TransferOut>(`/v1/contracts/${contractId}/transfers`, { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useTransferAction() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, kind, version, notes }: { id: string; kind: "approve" | "reject" | "withdraw"; version: number; notes?: string | null }) =>
      apiFetch<TransferOut>(`/v1/transfers/${id}/${kind}`, { method: "POST", json: { version, notes: notes || null } }),
    onSettled: invalidate,
  });
}

export function useTransfers(filters: LifecycleFilters) {
  return useQuery({
    queryKey: lifecycleKeys.transfers(filters),
    queryFn: ({ signal }) => apiFetch<Page<TransferOut>>("/v1/transfers", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

// ---------------- handover ----------------

export function useHandover() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ contractId, data }: { contractId: string; data: HandoverCreate }) =>
      apiFetch<ContractLifecycle>(`/v1/contracts/${contractId}/handover`, { method: "POST", json: data }),
    onSettled: invalidate,
  });
}
