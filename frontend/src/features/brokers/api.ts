"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type {
  AgentCreate,
  AgentOut,
  AgentUpdate,
  BrokerStatus,
  CommissionBasis,
  CommissionOut,
  CommissionStatus,
  CommissionTotals,
  CompanyCreate,
  CompanyDetail,
  CompanyOption,
  CompanyOut,
  CompanyUpdate,
  Page,
  PortalCommission,
  PortalLead,
  PortalLeadCreate,
  PortalLeadCreated,
  PortalLeadDetail,
  PortalMe,
  PortalProject,
  PortalUnit,
  RuleCreate,
  RuleOut,
  RuleUpdate,
} from "@/lib/api/types";

/**
 * Commissions move with payments and contracts, so they share the "crm" root with the sales
 * and finance data (recording a payment can make a commission eligible).
 */
export const brokerKeys = {
  companies: (filters: object) => ["crm", "broker-companies", filters] as const,
  company: (id: string) => ["crm", "broker-company", id] as const,
  options: ["crm", "broker-options"] as const,
  rules: (filters: object) => ["crm", "commission-rules", filters] as const,
  commissions: (filters: object) => ["crm", "commissions", filters] as const,
  summary: (filters: object) => ["crm", "commissions-summary", filters] as const,
  contract: (contractId: string) => ["crm", "contract-commission", contractId] as const,
  portal: ["crm", "portal"] as const,
};

function useInvalidate() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: ["crm"] });
}

// ---------------- companies & agents ----------------

export interface CompanyFilters {
  q?: string;
  status?: BrokerStatus;
  sort?: string;
  page?: number;
  size?: number;
}

export function useCompanies(filters: CompanyFilters) {
  return useQuery({
    queryKey: brokerKeys.companies(filters),
    queryFn: ({ signal }) => apiFetch<Page<CompanyOut>>("/v1/broker-companies", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useCompany(id: string) {
  return useQuery({
    queryKey: brokerKeys.company(id),
    queryFn: ({ signal }) => apiFetch<CompanyDetail>(`/v1/broker-companies/${id}`, { signal }),
  });
}

/** Active companies with their active agents, for pickers. */
export function useBrokerOptions(enabled = true) {
  return useQuery({
    queryKey: brokerKeys.options,
    queryFn: ({ signal }) => apiFetch<CompanyOption[]>("/v1/broker-companies/options", { signal }),
    staleTime: 60_000,
    enabled,
  });
}

export function useSaveCompany() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id?: string; data: CompanyCreate | CompanyUpdate }) =>
      id
        ? apiFetch<CompanyDetail>(`/v1/broker-companies/${id}`, { method: "PATCH", json: data })
        : apiFetch<CompanyDetail>("/v1/broker-companies", { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useDeleteCompany() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      apiFetch<void>(`/v1/broker-companies/${id}`, { method: "DELETE", query: { version } }),
    onSettled: invalidate,
  });
}

export function useSaveAgent() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ companyId, id, data }: { companyId: string; id?: string; data: AgentCreate | AgentUpdate }) =>
      id
        ? apiFetch<AgentOut>(`/v1/broker-agents/${id}`, { method: "PATCH", json: data })
        : apiFetch<AgentOut>(`/v1/broker-companies/${companyId}/agents`, { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useDeleteAgent() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      apiFetch<void>(`/v1/broker-agents/${id}`, { method: "DELETE", query: { version } }),
    onSettled: invalidate,
  });
}

// ---------------- commission rules ----------------

export interface RuleFilters {
  project_id?: string;
  broker_company_id?: string;
  in_effect?: boolean;
  page?: number;
  size?: number;
}

export function useRules(filters: RuleFilters) {
  return useQuery({
    queryKey: brokerKeys.rules(filters),
    queryFn: ({ signal }) => apiFetch<Page<RuleOut>>("/v1/commission-rules", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useSaveRule() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id?: string; data: RuleCreate | RuleUpdate }) =>
      id
        ? apiFetch<RuleOut>(`/v1/commission-rules/${id}`, { method: "PATCH", json: data })
        : apiFetch<RuleOut>("/v1/commission-rules", { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useDeleteRule() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      apiFetch<void>(`/v1/commission-rules/${id}`, { method: "DELETE", query: { version } }),
    onSettled: invalidate,
  });
}

// ---------------- commissions ----------------

export interface CommissionFilters {
  status?: CommissionStatus[];
  broker_company_id?: string;
  project_id?: string;
  q?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export function useCommissions(filters: CommissionFilters) {
  return useQuery({
    queryKey: brokerKeys.commissions(filters),
    queryFn: ({ signal }) => apiFetch<Page<CommissionOut>>("/v1/commissions", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useCommissionSummary(filters: Omit<CommissionFilters, "status" | "page" | "size" | "sort">) {
  return useQuery({
    queryKey: brokerKeys.summary(filters),
    queryFn: ({ signal }) => apiFetch<CommissionTotals[]>("/v1/commissions/summary", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useContractCommission(contractId: string, enabled = true) {
  return useQuery({
    queryKey: brokerKeys.contract(contractId),
    queryFn: ({ signal }) => apiFetch<CommissionOut | null>(`/v1/contracts/${contractId}/commission`, { signal }),
    enabled,
  });
}

export type CommissionAction =
  | { kind: "approve"; version: number; notes?: string | null }
  | { kind: "pay"; version: number; paid_on: string; payment_reference: string }
  | { kind: "cancel"; version: number; reason: string }
  | { kind: "clawback"; version: number; clawed_back_on: string; clawback_reference: string }
  | { kind: "adjust"; version: number; rate_pct: string; basis?: CommissionBasis | null; reason: string };

export function useCommissionAction() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, action }: { id: string; action: CommissionAction }) => {
      const { kind, ...json } = action;
      return apiFetch<CommissionOut>(`/v1/commissions/${id}/${kind}`, { method: "POST", json });
    },
    onSettled: invalidate,
  });
}

// ---------------- broker portal ----------------

export function usePortalMe() {
  return useQuery({
    queryKey: [...brokerKeys.portal, "me"],
    queryFn: ({ signal }) => apiFetch<PortalMe>("/v1/portal/me", { signal }),
  });
}

export function usePortalProjects() {
  return useQuery({
    queryKey: [...brokerKeys.portal, "projects"],
    queryFn: ({ signal }) => apiFetch<PortalProject[]>("/v1/portal/projects", { signal }),
    staleTime: 60_000,
  });
}

export function usePortalUnits(projectId: string) {
  return useQuery({
    queryKey: [...brokerKeys.portal, "units", projectId],
    queryFn: ({ signal }) => apiFetch<PortalUnit[]>(`/v1/portal/projects/${projectId}/units`, { signal }),
    enabled: Boolean(projectId),
  });
}

export interface PortalLeadFilters {
  q?: string;
  open_only?: boolean;
  page?: number;
  size?: number;
}

export function usePortalLeads(filters: PortalLeadFilters) {
  return useQuery({
    queryKey: [...brokerKeys.portal, "leads", filters],
    queryFn: ({ signal }) => apiFetch<Page<PortalLead>>("/v1/portal/leads", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

export function usePortalLead(id: string) {
  return useQuery({
    queryKey: [...brokerKeys.portal, "lead", id],
    queryFn: ({ signal }) => apiFetch<PortalLeadDetail>(`/v1/portal/leads/${id}`, { signal }),
  });
}

export function useRegisterClient() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (data: PortalLeadCreate) =>
      apiFetch<PortalLeadCreated>("/v1/portal/leads", { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function usePortalCommissions(filters: { status?: CommissionStatus[]; page?: number; size?: number }) {
  return useQuery({
    queryKey: [...brokerKeys.portal, "commissions", filters],
    queryFn: ({ signal }) => apiFetch<Page<PortalCommission>>("/v1/portal/commissions", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}
