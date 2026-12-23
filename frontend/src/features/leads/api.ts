"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type {
  ApiClientCreated,
  ApiClientOut,
  AssigneeOption,
  ContactCreate,
  ContactDetail,
  ContactListItem,
  ContactOut,
  ContactUpdate,
  LeadCreate,
  LeadDetail,
  LeadListItem,
  LeadSource,
  LeadUpdate,
  MergeResult,
  Page,
  PhoneCheck,
  PhoneKind,
  PhoneNumberOut,
  PhoneOut,
  SettingOut,
} from "@/lib/api/types";

/**
 * Contacts and leads share one cache root: a merge, a new lead or a phone change can alter
 * both lists (lead counts, names, primary phones), and these lists are cheap to refetch.
 */
export const crmKeys = {
  all: ["crm"] as const,
  contacts: (filters: object) => ["crm", "contacts", filters] as const,
  contact: (id: string) => ["crm", "contact", id] as const,
  phoneCheck: (phone: string) => ["crm", "phone-check", phone] as const,
  leads: (filters: object) => ["crm", "leads", filters] as const,
  lead: (id: string) => ["crm", "lead", id] as const,
  assignees: ["crm", "assignees"] as const,
  apiClients: ["crm", "api-clients"] as const,
  setting: (key: string) => ["crm", "setting", key] as const,
};

function useInvalidate() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: crmKeys.all });
}

// ---------------- contacts ----------------

export interface ContactFilters {
  q?: string;
  needs_review?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export function useContacts(filters: ContactFilters, enabled = true) {
  return useQuery({
    queryKey: crmKeys.contacts(filters),
    queryFn: ({ signal }) =>
      apiFetch<Page<ContactListItem>>("/v1/contacts", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useContact(id: string | null) {
  return useQuery({
    queryKey: crmKeys.contact(id ?? ""),
    queryFn: ({ signal }) => apiFetch<ContactDetail>(`/v1/contacts/${id}`, { signal }),
    enabled: Boolean(id),
  });
}

/** Who already uses this number (null while the number is too short to check). */
export function usePhoneCheck(phone: string | null) {
  return useQuery({
    queryKey: crmKeys.phoneCheck(phone ?? ""),
    queryFn: ({ signal }) =>
      apiFetch<PhoneCheck>("/v1/contacts/phone-check", { query: { phone }, signal }),
    enabled: Boolean(phone),
    retry: false,
    staleTime: 10_000,
  });
}

export function useSaveContact() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id?: string; data: ContactCreate | ContactUpdate }) =>
      id
        ? apiFetch<ContactOut>(`/v1/contacts/${id}`, { method: "PATCH", json: data })
        : apiFetch<ContactOut>("/v1/contacts", { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useDeleteContact() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (id: string) => apiFetch<void>(`/v1/contacts/${id}`, { method: "DELETE" }),
    onSettled: invalidate,
  });
}

export function useMergeContacts() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({
      targetId,
      ...body
    }: {
      targetId: string;
      source_contact_id: string;
      source_version: number;
      target_version: number;
    }) => apiFetch<MergeResult>(`/v1/contacts/${targetId}/merge`, { method: "POST", json: body }),
    onSettled: invalidate,
  });
}

export function useAddPhone() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({
      contactId,
      ...body
    }: {
      contactId: string;
      phone: string;
      kind: PhoneKind;
      is_primary: boolean;
      share_reason?: string | null;
    }) => apiFetch<PhoneOut>(`/v1/contacts/${contactId}/phones`, { method: "POST", json: body }),
    onSettled: invalidate,
  });
}

export function useUpdatePhone() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({
      contactId,
      phoneId,
      ...body
    }: {
      contactId: string;
      phoneId: string;
      kind?: PhoneKind;
      is_primary?: true;
    }) =>
      apiFetch<PhoneOut>(`/v1/contacts/${contactId}/phones/${phoneId}`, {
        method: "PATCH",
        json: body,
      }),
    onSettled: invalidate,
  });
}

export function useRemovePhone() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ contactId, phoneId }: { contactId: string; phoneId: string }) =>
      apiFetch<void>(`/v1/contacts/${contactId}/phones/${phoneId}`, { method: "DELETE" }),
    onSettled: invalidate,
  });
}

export function useSharePhone() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ phone, reason }: { phone: string; reason: string | null }) =>
      reason === null
        ? apiFetch<PhoneNumberOut>("/v1/phone-numbers/unshare", { method: "POST", json: { phone } })
        : apiFetch<PhoneNumberOut>("/v1/phone-numbers/share", {
            method: "POST",
            json: { phone, reason },
          }),
    onSettled: invalidate,
  });
}

// ---------------- leads ----------------

export interface LeadFilters {
  q?: string;
  stage?: string[];
  source?: string[];
  temperature?: string[];
  project_id?: string;
  broker_company_id?: string;
  assigned_to_id?: string;
  team_id?: string;
  unassigned?: string;
  open_only?: string;
  sort?: string;
  page?: number;
  size?: number;
}

export function useLeads(filters: LeadFilters) {
  return useQuery({
    queryKey: crmKeys.leads(filters),
    queryFn: ({ signal }) =>
      apiFetch<Page<LeadListItem>>("/v1/leads", { query: { ...filters }, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useLead(id: string | null) {
  return useQuery({
    queryKey: crmKeys.lead(id ?? ""),
    queryFn: ({ signal }) => apiFetch<LeadDetail>(`/v1/leads/${id}`, { signal }),
    enabled: Boolean(id),
  });
}

export function useAssignees(enabled = true) {
  return useQuery({
    queryKey: crmKeys.assignees,
    queryFn: ({ signal }) => apiFetch<AssigneeOption[]>("/v1/leads/assignees", { signal }),
    enabled,
    staleTime: 30_000,
  });
}

export function useCreateLead() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (data: LeadCreate) =>
      apiFetch<LeadDetail>("/v1/leads", { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useUpdateLead() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: LeadUpdate }) =>
      apiFetch<LeadDetail>(`/v1/leads/${id}`, { method: "PATCH", json: data }),
    onSettled: invalidate,
  });
}

export function useAssignLead() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({
      id,
      version,
      assigned_to_id,
    }: {
      id: string;
      version: number;
      assigned_to_id: string | null;
    }) =>
      apiFetch<LeadDetail>(`/v1/leads/${id}/assign`, {
        method: "POST",
        json: { version, assigned_to_id },
      }),
    onSettled: invalidate,
  });
}

// ---------------- lead capture (admin) ----------------

export function useApiClients(enabled = true) {
  return useQuery({
    queryKey: crmKeys.apiClients,
    queryFn: ({ signal }) => apiFetch<ApiClientOut[]>("/v1/api-clients", { signal }),
    enabled,
  });
}

export function useCreateApiClient() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (data: {
      name: string;
      default_source: LeadSource;
      signed: boolean;
      notes: string | null;
    }) => apiFetch<ApiClientCreated>("/v1/api-clients", { method: "POST", json: data }),
    onSettled: invalidate,
  });
}

export function useRevokeApiClient() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ id, remove }: { id: string; remove?: boolean }): Promise<unknown> =>
      remove
        ? apiFetch<void>(`/v1/api-clients/${id}`, { method: "DELETE" })
        : apiFetch<ApiClientOut>(`/v1/api-clients/${id}/revoke`, { method: "POST" }),
    onSettled: invalidate,
  });
}

export interface LeadRoutingValue {
  default_team_id: string | null;
  project_teams: Record<string, string>;
  auto_assign: boolean;
}

export function useSetting<T>(key: string, enabled = true) {
  return useQuery({
    queryKey: crmKeys.setting(key),
    queryFn: async ({ signal }) => {
      const all = await apiFetch<SettingOut[]>("/v1/settings", { signal });
      const found = all.find((s) => s.key === key);
      return found ? { ...found, value: found.value as T } : null;
    },
    enabled,
  });
}

export function useSaveSetting<T>(key: string) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (value: T) =>
      apiFetch<SettingOut>(`/v1/settings/${key}`, { method: "PUT", json: { value } }),
    onSettled: invalidate,
  });
}
