import { expect, test } from "@playwright/test";

import { apiAs, signIn, users } from "./helpers";

interface Page<T> {
  items: T[];
}
interface Contract {
  id: string;
  contract_number: string;
}
interface Statement {
  totals: { paid: string; outstanding: string };
}

test("Finance records a cash payment against a signed contract", async ({ page, request }) => {
  const api = await apiAs(request, users.finance);
  const contracts = await api.get<Page<Contract>>("/contracts?status=signed&size=100");
  let target: Contract | undefined;
  let before: Statement | undefined;
  for (const contract of contracts.items) {
    const statement = await api.get<Statement>(`/contracts/${contract.id}/statement`);
    if (Number(statement.totals.outstanding) >= 1000) {
      target = contract;
      before = statement;
      break;
    }
  }
  expect(target, "a signed contract with money still owed").toBeDefined();

  await signIn(page, users.finance);
  await page.goto(`/en/contracts/${target!.id}`);
  await expect(page.getByRole("heading", { name: new RegExp(target!.contract_number) })).toBeVisible();

  await page.getByRole("button", { name: "Record payment" }).click();
  const dialog = page.getByRole("dialog", { name: "Record payment" });
  await expect(dialog).toBeVisible();
  await dialog.getByLabel("Amount (EGP)").fill("1000");
  await dialog.getByLabel("Payment method").selectOption("cash");
  await dialog.getByRole("button", { name: "Record payment" }).click();

  const toast = page.getByText(/Receipt .+ recorded: EGP\s?1,000/);
  await expect(toast).toBeVisible();
  await expect(dialog).toBeHidden();
  const receipt = /Receipt (\S+) recorded/.exec((await toast.textContent()) ?? "")?.[1];
  expect(receipt).toBeTruthy();

  // The money is on the statement and the receipt is listed with the contract's payments.
  const after = await api.get<Statement>(`/contracts/${target!.id}/statement`);
  expect(Number(after.totals.paid) - Number(before!.totals.paid)).toBe(1000);
  expect(Number(before!.totals.outstanding) - Number(after.totals.outstanding)).toBe(1000);
  await expect(page.getByText(receipt!).first()).toBeVisible();
});
