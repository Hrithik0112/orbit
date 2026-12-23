import { expect, test } from "@playwright/test";

const api = process.env.ORBIT_TEST_API_URL ?? "http://127.0.0.1:8000";

test("publishes a workflow revision and retrieves approved evidence", async ({ page, context, request, baseURL }) => {
  if (!baseURL) throw new Error("Set the local Orbit web URL.");
  const response = await request.post(`${api}/api/v1/workspaces`, {
    data: { name: "Journey demo", owner_name: "Browser demo", demo: true },
  });
  expect(response.status()).toBe(201);
  const { access_key: key } = await response.json();
  await context.addCookies([{ name: "orbit_workspace", value: key, url: baseURL, httpOnly: true, sameSite: "Strict" }]);
  await page.goto("/");
  await page.getByRole("link", { name: "Campaigns", exact: true }).click();
  await page.getByRole("link", { name: "Archflow trial campaign" }).click();
  await page.getByRole("link", { name: "Journey", exact: true }).click();
  await expect(page.getByRole("application")).toBeVisible();
  await page.getByRole("combobox", { name: "Step", exact: true }).selectOption("wait");
  await page.getByLabel("Wait seconds").fill("19");
  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await expect(page.getByLabel("Wait seconds")).not.toHaveValue("19");
  await page.getByLabel("Wait seconds").fill("12");
  page.once("dialog", dialog => dialog.accept());
  await page.getByRole("button", { name: "Publish workflow" }).click();
  await expect(page.getByText("Published version 1")).toBeVisible();
  await page.getByRole("combobox", { name: "Step", exact: true }).selectOption("wait");
  await expect(page.getByLabel("Wait seconds")).toHaveValue("12");
  await page.getByRole("link", { name: "Evidence", exact: true }).click();
  await page.getByLabel("Search evidence").fill("sketch");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByText("Approved claim", { exact: true })).toBeVisible();
  await expect(page.getByText("Orbit PRD: Golden-path demo", { exact: false })).toBeVisible();
});
