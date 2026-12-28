import { expect, test } from "@playwright/test";

import { apiAs, freshPhone, signIn, users } from "./helpers";
import { signedContract, type Contract, type Statement } from "./sales";

interface Contact {
  id: string;
}

test("a contract moves to a new buyer (tanazul) with its remaining installments", async ({
  page,
  request,
  browser,
  baseURL,
}) => {
  // Setup: a signed contract, and the new buyer as a contact of the agent's.
  const api = await apiAs(request, users.agent);
  const contract = await signedContract(api, "Transfer seller");
  const before = await api.get<Statement>(`/contracts/${contract.id}/statement`);
  const stamp = Date.now().toString(36);
  const buyerName = `E2E Buyer ${stamp}`;
  const buyer = await api.post<Contact>("/contacts", {
    full_name_ar: `مشتري ${stamp}`,
    full_name_en: buyerName,
    phones: [{ phone: freshPhone() }],
  });

  // The agent asks for the transfer: the new buyer takes 100%, today, the default fee.
  await signIn(page, users.agent);
  await page.goto(`/en/contracts/${contract.id}`);
  await page.getByRole("button", { name: "Transfer to a new buyer" }).click();
  const ask = page.getByRole("dialog", { name: `Transfer ${contract.contract_number} to a new buyer` });
  await expect(ask).toBeVisible();
  await ask.getByLabel("Search contacts by name or phone").fill(buyerName);
  await ask.getByRole("button", { name: new RegExp(buyerName) }).click();
  await ask.getByRole("button", { name: "Send for approval" }).click();
  await expect(page.getByText(`Transfer of ${contract.contract_number} sent for approval.`)).toBeVisible();

  // Nothing moves before the director's approval.
  let now = await api.get<Contract>(`/contracts/${contract.id}`);
  expect(now.parties.filter((p) => !p.valid_to).map((p) => p.contact_id)).toEqual([contract.contact_id]);

  const directorContext = await browser.newContext({ baseURL, timezoneId: "Africa/Cairo" });
  const director = await directorContext.newPage();
  await signIn(director, users.director);
  await director.goto(`/en/contracts/${contract.id}`);
  await director.getByRole("button", { name: "Approve transfer" }).click();
  const confirm = director.getByRole("dialog", { name: /^Approve transfer .+\?$/ });
  await expect(confirm).toBeVisible();
  await confirm.getByRole("button", { name: "Approve transfer" }).click();
  await expect(director.getByText(/^Transfer .+ completed\.$/)).toBeVisible();
  await directorContext.close();

  // The new buyer owns it now; the old one is kept as a former party; the schedule is intact.
  now = await api.get<Contract>(`/contracts/${contract.id}`);
  expect(now.status).toBe("signed");
  expect(now.parties.filter((p) => !p.valid_to).map((p) => p.contact_id)).toEqual([buyer.id]);
  expect(now.parties.some((p) => p.contact_id === contract.contact_id && p.valid_to)).toBeTruthy();
  const after = await api.get<Statement>(`/contracts/${contract.id}/statement`);
  expect(after.installments.length).toBe(before.installments.length);
  expect(Number(after.totals.paid)).toBe(Number(before.totals.paid));
});
