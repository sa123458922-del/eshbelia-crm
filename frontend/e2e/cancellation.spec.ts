import { expect, test } from "@playwright/test";

import { apiAs, signIn, users } from "./helpers";
import { signedContract, type Contract, type Unit } from "./sales";

interface Cancellation {
  id: string;
  status: string;
  total_paid: string;
  penalty_amount: string;
  refund_amount: string;
}

test("an agent asks to cancel a contract; it changes nothing until the director approves", async ({
  page,
  request,
  browser,
  baseURL,
}) => {
  // Setup: a signed contract the client has paid 100,000 on.
  const agentApi = await apiAs(request, users.agent);
  const contract = await signedContract(agentApi, "Cancellation");
  const financeApi = await apiAs(request, users.finance);
  await financeApi.post(`/contracts/${contract.id}/payments`, { amount: "100000", method: "cash" });

  // The agent sends the request (first reason, the project's default deduction).
  await signIn(page, users.agent);
  await page.goto(`/en/contracts/${contract.id}`);
  await page.getByRole("button", { name: "Cancel contract" }).click();
  const ask = page.getByRole("dialog", { name: `Cancel contract ${contract.contract_number}?` });
  await expect(ask).toBeVisible();
  const reason = ask.getByLabel("Reason");
  await reason.selectOption({ index: 1 });
  await ask.getByRole("button", { name: "Send for approval" }).click();
  await expect(page.getByText(`Cancellation of ${contract.contract_number} sent for approval.`)).toBeVisible();

  // Still the client's: the contract waits, the unit stays contracted.
  expect((await agentApi.get<Contract>(`/contracts/${contract.id}`)).status).toBe("cancellation_pending");
  expect((await agentApi.get<Unit>(`/units/${contract.unit_id}`)).status).toBe("contracted");
  // The requester can withdraw it but not decide it.
  await expect(page.getByRole("button", { name: "Withdraw request" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve cancellation" })).toHaveCount(0);

  // The director approves it from the contract page.
  const directorContext = await browser.newContext({ baseURL, timezoneId: "Africa/Cairo" });
  const director = await directorContext.newPage();
  await signIn(director, users.director);
  await director.goto(`/en/contracts/${contract.id}`);
  await director.getByRole("button", { name: "Approve cancellation" }).click();
  const approve = director.getByRole("dialog", { name: `Approve the cancellation of ${contract.contract_number}?` });
  await expect(approve).toBeVisible();
  await approve.getByRole("button", { name: "Approve and cancel the contract" }).click();
  await expect(director.getByText(`Contract ${contract.contract_number} cancelled.`)).toBeVisible();
  await directorContext.close();

  // Cancelled, the unit is free again, and the refund is what was paid less the deduction.
  expect((await agentApi.get<Contract>(`/contracts/${contract.id}`)).status).toBe("cancelled");
  expect((await agentApi.get<Unit>(`/units/${contract.unit_id}`)).status).toBe("available");
  const cancellations = await financeApi.get<{ items: Cancellation[] }>(`/cancellations?contract_id=${contract.id}`);
  const done = cancellations.items[0]!;
  expect(done.status).toBe("approved");
  expect(Number(done.total_paid)).toBe(100000);
  expect(Number(done.penalty_amount) + Number(done.refund_amount)).toBe(100000);
});
