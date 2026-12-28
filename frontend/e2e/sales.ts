/**
 * Setup for the contract tests, through the API: a fresh lead of the agent's in a project
 * that has stock and a payment plan, up to a signed contract with installments. Each test
 * builds its own sale, so the tests don't depend on each other or on the order they run in.
 */
import { expect } from "@playwright/test";

import { apiAs, cairoToday, freshPhone } from "./helpers";

type Api = Awaited<ReturnType<typeof apiAs>>;

export interface Page<T> {
  items: T[];
  total?: number;
}
export interface Lead {
  id: string;
  stage: string;
  contact_id: string;
}
export interface Unit {
  id: string;
  code: string;
  status: string;
}
export interface Contract {
  id: string;
  contract_number: string;
  status: string;
  version: number;
  unit_id: string;
  lead_id: string;
  contact_id: string;
  parties: { contact_id: string; valid_to?: string | null }[];
}
export interface Statement {
  contract_status: string;
  fully_paid_at: string | null;
  installments: { status: string; amount: string }[];
  totals: { paid: string; outstanding: string };
}
interface Template {
  id: string;
}

/** A project with an available unit and an active payment plan template. */
export async function saleProject(api: Api): Promise<{ projectId: string; templateId: string }> {
  const projects = await api.get<Page<{ id: string }>>("/projects?size=50");
  for (const project of projects.items) {
    const units = await api.get<Page<Unit>>(`/units?project_id=${project.id}&status=available&size=1`);
    if (!units.items.length) continue;
    const plans = await api.get<Page<Template>>(`/payment-plans?project_id=${project.id}&active=true&size=1`);
    if (plans.items.length) return { projectId: project.id, templateId: plans.items[0]!.id };
  }
  throw new Error("No project has both an available unit and an active payment plan");
}

export async function freshLead(api: Api, projectId: string, label: string): Promise<Lead> {
  return api.post<Lead>("/leads", {
    source: "walk_in",
    interest_project_id: projectId,
    contact: { full_name_ar: `عميل ${label}`, full_name_en: `E2E ${label}`, phones: [{ phone: freshPhone() }] },
  });
}

export async function firstAvailableUnit(api: Api, projectId: string): Promise<Unit> {
  const units = await api.get<Page<Unit>>(`/units?project_id=${projectId}&status=available&size=1`);
  expect(units.items.length, "an available unit").toBeGreaterThan(0);
  return units.items[0]!;
}

/** A direct contract for a fresh lead, on the project's plan template, signed. */
export async function signedContract(api: Api, label: string): Promise<Contract> {
  const { projectId, templateId } = await saleProject(api);
  const lead = await freshLead(api, projectId, label);
  const unit = await firstAvailableUnit(api, projectId);
  let contract = await api.post<Contract>("/contracts", { lead_id: lead.id, unit_id: unit.id });
  await api.put(`/contracts/${contract.id}/payment-plan`, {
    version: contract.version,
    start_date: cairoToday(),
    template_id: templateId,
  });
  contract = await api.get<Contract>(`/contracts/${contract.id}`);
  contract = await api.post<Contract>(`/contracts/${contract.id}/sign`, { version: contract.version });
  expect(contract.status).toBe("signed");
  return contract;
}
