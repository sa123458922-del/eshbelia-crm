import { expect, test } from "@playwright/test";

import { apiAs, freshPhone, signIn, users } from "./helpers";

interface Page<T> {
  items: T[];
}
interface Project {
  id: string;
}
interface Lead {
  id: string;
  stage: string;
  held_unit_id?: string | null;
}
interface Unit {
  id: string;
  code: string;
  status: string;
}

test("an agent reserves a unit for a new lead; the unit and the lead follow", async ({ page, request }) => {
  // Setup through the API: a fresh lead of the agent's, interested in a project with stock.
  const api = await apiAs(request, users.agent);
  const projects = await api.get<Page<Project>>("/projects?size=20");
  let projectId = "";
  for (const project of projects.items) {
    const units = await api.get<Page<Unit>>(`/units?project_id=${project.id}&status=available&size=1`);
    if (units.items.length) {
      projectId = project.id;
      break;
    }
  }
  expect(projectId, "a project with an available unit").not.toBe("");
  const lead = await api.post<Lead>("/leads", {
    source: "walk_in",
    interest_project_id: projectId,
    contact: { full_name_ar: "عميل اختبار الحجز", full_name_en: "E2E Reservation", phones: [{ phone: freshPhone() }] },
  });
  expect(lead.stage).toBe("new");

  await signIn(page, users.agent);
  await page.goto(`/en/leads/${lead.id}`);
  await expect(page.getByText("No unit held or reserved yet.")).toBeVisible();

  // Reserve: pick the first priced unit, take a cash deposit.
  await page.getByRole("button", { name: "Reserve", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Reserve unit" });
  await expect(dialog).toBeVisible();
  const unitSelect = dialog.getByLabel("Unit");
  const choice = unitSelect.locator('option:not([disabled]):not([value=""])').first();
  await expect(choice).toBeAttached();
  const unitId = await choice.getAttribute("value");
  const unitLabel = (await choice.textContent()) ?? "";
  await unitSelect.selectOption(unitId!);
  await dialog.getByLabel("Deposit").fill("50000");
  await dialog.getByLabel("Payment method").selectOption("cash");
  await dialog.getByRole("button", { name: "Reserve unit" }).click();

  await expect(page.getByText(/Reservation .+ created/)).toBeVisible();
  await expect(dialog).toBeHidden();
  await expect(page.getByText(/Deposit EGP\s?50,000/)).toBeVisible();
  await expect(page.getByText(unitLabel.split(" — ")[0]!.trim()).first()).toBeVisible();

  // The sales event moved the lead (never a manual drag), and the unit is now reserved.
  const after = await api.get<Lead>(`/leads/${lead.id}`);
  expect(after.stage).toBe("reservation");
  const unit = await api.get<Unit>(`/units/${unitId}`);
  expect(unit.status).toBe("reserved");

  // Nobody else can take it: the unit is gone from the reservable list.
  const available = await api.get<Page<Unit>>(`/units?project_id=${projectId}&status=available&size=100`);
  expect(available.items.map((u) => u.id)).not.toContain(unitId);
});
