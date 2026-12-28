import { expect, test } from "@playwright/test";

import { apiAs, signIn, users } from "./helpers";
import { firstAvailableUnit, freshLead, saleProject, type Contract, type Lead, type Statement, type Unit } from "./sales";

test("an agent turns a reservation into a signed contract with installments", async ({ page, request }) => {
  // Setup through the API: a fresh lead of the agent's with a reservation.
  const api = await apiAs(request, users.agent);
  const { projectId } = await saleProject(api);
  const lead = await freshLead(api, projectId, "Contract");
  const unit = await firstAvailableUnit(api, projectId);
  await api.post("/reservations", { unit_id: unit.id, lead_id: lead.id, deposit_amount: "50000", deposit_method: "cash" });

  await signIn(page, users.agent);
  await page.goto(`/en/leads/${lead.id}`);

  // Draft the contract from the reservation, at the frozen price, no discount.
  await page.getByRole("button", { name: "Draft contract" }).click();
  const draft = page.getByRole("dialog", { name: "Draft contract" });
  await expect(draft).toBeVisible();
  await draft.getByRole("button", { name: "Create draft" }).click();
  await expect(page.getByText(/Draft .+ created/)).toBeVisible();
  await page.waitForURL(/\/contracts\/[0-9a-f-]{36}$/);
  const contractId = page.url().split("/").pop()!;

  // Pick the project's payment plan (the first one is preselected) and sign.
  await page.getByRole("button", { name: "Choose plan" }).click();
  const plan = page.getByRole("dialog", { name: /Payment plan for/ });
  await expect(plan).toBeVisible();
  await plan.getByRole("button", { name: "Use this plan" }).click();
  await expect(page.getByText("Payment plan saved.")).toBeVisible();
  await expect(plan).toBeHidden();

  await page.getByRole("button", { name: "Sign", exact: true }).click();
  const sign = page.getByRole("dialog", { name: /^Sign .+\?$/ });
  await expect(sign).toBeVisible();
  await sign.getByRole("button", { name: "Sign contract" }).click();
  await expect(page.getByText(/.+ signed$/)).toBeVisible();

  // The contract is signed with its schedule; the unit is contracted and the lead won.
  const contract = await api.get<Contract>(`/contracts/${contractId}`);
  expect(contract.status).toBe("signed");
  const statement = await api.get<Statement>(`/contracts/${contractId}/statement`);
  expect(statement.installments.length).toBeGreaterThan(1);
  expect((await api.get<Unit>(`/units/${unit.id}`)).status).toBe("contracted");
  expect((await api.get<Lead>(`/leads/${lead.id}`)).stage).toBe("won");
});
