import { expect, test } from "@playwright/test";

import { apiAs, signIn, users } from "./helpers";
import { signedContract, type Statement, type Unit } from "./sales";

// Handover is allowed on any signed contract (keys often change hands while installments
// still run, PLAN.md §15); this one is paid in full first, to see sold, then delivered.
test("a fully paid unit is sold, then handed over and delivered", async ({ page, request }) => {
  const agentApi = await apiAs(request, users.agent);
  const contract = await signedContract(agentApi, "Handover");
  const api = await apiAs(request, users.finance);

  // The client pays everything still owed: the unit becomes sold.
  const owed = (await api.get<Statement>(`/contracts/${contract.id}/statement`)).totals.outstanding;
  await api.post(`/contracts/${contract.id}/payments`, { amount: owed, method: "bank_transfer", bank_reference: "E2E-FULL" });
  const paid = await api.get<Statement>(`/contracts/${contract.id}/statement`);
  expect(Number(paid.totals.outstanding)).toBe(0);
  expect(paid.fully_paid_at).toBeTruthy();
  expect((await api.get<Unit>(`/units/${contract.unit_id}`)).status).toBe("sold");

  // Finance records the handover, today by default.
  await signIn(page, users.finance);
  await page.goto(`/en/contracts/${contract.id}`);
  await page.getByRole("button", { name: "Hand over unit" }).click();
  const dialog = page.getByRole("dialog", { name: /^Hand over unit / });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Record handover" }).click();
  await expect(page.getByText(/^Unit .+ handed over\.$/)).toBeVisible();

  expect((await api.get<Unit>(`/units/${contract.unit_id}`)).status).toBe("delivered");
  await expect(page.getByRole("button", { name: "Hand over unit" })).toHaveCount(0);
});
