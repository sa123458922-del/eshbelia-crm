"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { inventoryKeys } from "@/features/inventory/api";
import { apiBlob, apiFetch } from "@/lib/api/client";
import type {
  ChargeOut,
  CollectionRow,
  CollectionsSummary,
  OverdueRunOut,
  Page,
  PaymentCreate,
  PaymentDetail,
  PaymentOut,
  PlanPreviewOut,
  PlanSet,
  Statement,
  TemplateCreate,
  TemplateOut,
  TemplateUpdate,
} from "@/lib/api/types";

/**
 * Money lives under the shared "crm" root with the sales data: paying the last installment
 * moves the unit to sold, and a deposit refund changes the reservation list.
 */
export const financeKeys = {
  templates: (filters: object) => ["crm", "plan-templates", filters] as const,
  statement: (contractId: string) => ["crm", "statement", contractId] as const,
  payments: (filters: object) => ["crm", "payments", filters] as const,
  payment: (id: string) => ["crm", "payment", id] as const,
  collections: (filters: object) => ["crm", "collections", filters] as const,
  summary: (projectId: string | undefined) => ["crm", "collections-summary", projectId ?? ""] as const,
};

function useInvalidate() {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["crm"] }),
      queryClient.invalidateQueries({ queryKey: inventoryKeys.all }),
    ]);
}

// ---------------- templates ----------------

export interface TemplateFilters {
  project_id?: string;
  active?: boolean;
  q?: string;
  page?: number;
  size?: number;
}

export function usePlanTemplates(filters: TemplateFilters, enabled = true) {
  return useQuery({
    queryKey: financeKeys.templates(filters),
    queryFn: ({ signal }) =>
      apiFetch<Page<TemplateOut>>("/v1/payment-plans", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useSaveTemplate() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id?: string; data: TemplateCreate | TemplateUpdate }) =>
      id
        ? apiFetch<TemplateOut>(`/v1/payment-plans/${id}`, { method: "PATCH", json: data })
        : apiFetch<TemplateOut>("/v1/payment-plans", { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useDeleteTemplate() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      apiFetch<void>(`/v1/payment-plans/${id}`, { method: "DELETE", query: { version } }),
    onSettled: invalidate,
  });
}

export function usePreviewTemplate() {
  return useMutation({
    mutationFn: ({ id, net_price, start_date }: { id: string; net_price: string; start_date: string }) =>
      apiFetch<PlanPreviewOut>(`/v1/payment-plans/${id}/preview`, {
        method: "POST",
        json: { net_price, start_date },
      }),
  });
}

// ---------------- a contract's money ----------------

export function useStatement(contractId: string, enabled = true) {
  return useQuery({
    queryKey: financeKeys.statement(contractId),
    queryFn: ({ signal }) => apiFetch<Statement>(`/v1/contracts/${contractId}/statement`, { signal }),
    enabled,
  });
}

export function usePreviewPlan() {
  return useMutation({
    mutationFn: ({ contractId, template_id, start_date }: { contractId: string; template_id: string; start_date: string }) =>
      apiFetch<PlanPreviewOut>(`/v1/contracts/${contractId}/payment-plan/preview`, {
        method: "POST",
        json: { template_id, start_date },
      }),
  });
}

export function useSetPlan() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ contractId, data }: { contractId: string; data: PlanSet }) =>
      apiFetch<Statement>(`/v1/contracts/${contractId}/payment-plan`, { method: "PUT", json: data }),
    onSettled: invalidate,
  });
}

export function useRecordPayment() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ contractId, data }: { contractId: string; data: PaymentCreate }) =>
      apiFetch<PaymentDetail>(`/v1/contracts/${contractId}/payments`, { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useAddCharge() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ contractId, data }: { contractId: string; data: { kind: "admin_fee" | "other"; amount: string; due_date: string; description: string } }) =>
      apiFetch<ChargeOut>(`/v1/contracts/${contractId}/charges`, { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useWaiveCharge() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, version, amount, reason }: { id: string; version: number; amount?: string; reason: string }) =>
      apiFetch<ChargeOut>(`/v1/charges/${id}/waive`, {
        method: "POST",
        json: { version, amount: amount || null, reason },
      }),
    onSettled: invalidate,
  });
}

/** Save the client statement PDF (the API needs the bearer token, so no plain link). */
export async function downloadStatement(contractId: string, number: string, lang: "ar" | "en"): Promise<void> {
  const blob = await apiBlob(`/v1/contracts/${contractId}/statement.pdf`, { query: { lang } });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${number}-statement-${lang}.pdf`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

// ---------------- payments ----------------

export interface PaymentFilters {
  q?: string;
  kind?: string[];
  method?: string[];
  cheque_status?: string[];
  project_id?: string;
  contract_id?: string;
  date_from?: string;
  date_to?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export function usePayments(filters: PaymentFilters) {
  return useQuery({
    queryKey: financeKeys.payments(filters),
    queryFn: ({ signal }) => apiFetch<Page<PaymentOut>>("/v1/payments", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

export function usePayment(id: string | null) {
  return useQuery({
    queryKey: financeKeys.payment(id ?? ""),
    queryFn: ({ signal }) => apiFetch<PaymentDetail>(`/v1/payments/${id}`, { signal }),
    enabled: Boolean(id),
  });
}

export function useReversePayment() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, version, reason }: { id: string; version: number; reason: string }) =>
      apiFetch<PaymentDetail>(`/v1/payments/${id}/reverse`, { method: "POST", json: { version, reason } }),
    onSettled: invalidate,
  });
}

export function useChequeAction() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, version, action, on, reason }: { id: string; version: number; action: "clear" | "bounce"; on?: string; reason?: string }) =>
      apiFetch<PaymentDetail>(`/v1/payments/${id}/cheque`, {
        method: "POST",
        json: { version, action, on: on || null, reason: reason || null },
      }),
    onSettled: invalidate,
  });
}

export function useRefundDeposit() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ reservationId, data }: { reservationId: string; data: { amount: string; method: string; paid_on?: string | null; bank_reference?: string | null; reason: string } }) =>
      apiFetch<PaymentDetail>(`/v1/reservations/${reservationId}/refund`, { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

// ---------------- collections ----------------

export interface CollectionFilters {
  q?: string;
  status?: string[];
  project_id?: string;
  due_from?: string;
  due_to?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export function useCollections(filters: CollectionFilters) {
  return useQuery({
    queryKey: financeKeys.collections(filters),
    queryFn: ({ signal }) => apiFetch<Page<CollectionRow>>("/v1/collections", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useCollectionsSummary(projectId?: string) {
  return useQuery({
    queryKey: financeKeys.summary(projectId),
    queryFn: ({ signal }) =>
      apiFetch<CollectionsSummary>("/v1/collections/summary", { query: { project_id: projectId }, signal }),
  });
}

export function useRunOverdue() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: () => apiFetch<OverdueRunOut>("/v1/collections/run-overdue", { method: "POST" }),
    onSettled: invalidate,
  });
}
