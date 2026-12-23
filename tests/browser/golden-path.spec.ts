import { mkdir } from "node:fs/promises";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

const api = process.env.ORBIT_TEST_API_URL ?? "http://127.0.0.1:8000";
const media = process.env.ORBIT_DEMO_MEDIA_DIR;

async function capture(page: Page, file: string) {
  if (!media) return;
  await mkdir(media, { recursive: true });
  await page.screenshot({ path: path.join(media, file), animations: "disabled" });
}

test("launches an approved campaign and measures an approved optimization", async ({
  page, context, request, baseURL,
}) => {
  if (!baseURL) throw new Error("Set the local Orbit web URL.");
  const created = await request.post(`${api}/api/v1/workspaces`, {
    data: { name: "Archflow demo", owner_name: "Browser demo", demo: true },
  });
  expect(created.status()).toBe(201);
  const { access_key: accessKey } = await created.json();
  await context.addCookies([{
    name: "orbit_workspace", value: accessKey, url: baseURL, httpOnly: true, sameSite: "Strict",
  }]);

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Archflow demo", exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Campaigns", exact: true }).click();
  await page.getByRole("link", { name: "Archflow trial campaign" }).click();
  await expect(page).toHaveURL(/\/campaigns\/[\da-f-]+$/);
  const campaignUrl = page.url();

  await page.getByRole("button", { name: "Generate plan and assets" }).click();
  await expect(page.getByRole("heading", { name: "Campaign plan · Version 1" })).toBeVisible();
  const email = page.locator("details").filter({ has: page.locator("summary").filter({ hasText: /^Email ·/ }) }).first();
  await email.locator("summary").click();
  await email.getByLabel("Subject").fill("Start a trial");
  await email.getByRole("button", { name: "Save new revision" }).click();
  await expect(email.locator("summary")).toContainText("v2");

  await page.getByRole("button", { name: "Evaluate draft", exact: true }).click();
  await expect(page.getByText("All hard gates passed.")).toBeVisible();
  await page.getByText("Approve this snapshot", { exact: true }).click();
  await page.getByRole("button", { name: "Approve plan and assets" }).click();
  await expect(page.getByText("Approved snapshot.", { exact: true })).toBeVisible();
  await page.getByRole("heading", { name: "Evaluation and approval" }).scrollIntoViewIfNeeded();
  await capture(page, "review.png");

  page.once("dialog", dialog => dialog.accept());
  await page.getByRole("button", { name: "Launch simulation", exact: true }).click();
  await expect(page).toHaveURL(/\/runs\/[\da-f-]+$/);
  const runUrl = page.url();
  await expect(page.getByRole("status")).toHaveText("WAITING EVENT", { timeout: 30_000 });
  await capture(page, "run.png");
  await page.getByRole("link", { name: "Open page 1" }).click();
  await expect(page.getByText("Orbit · Local simulation")).toBeVisible();
  await page.getByRole("button", { name: /Start a trial|Explore a use case/ }).click();
  await expect(page.getByText("Test signup recorded.")).toBeVisible();
  await page.goto(runUrl);
  await expect(page.getByRole("status")).toHaveText("SUCCEEDED", { timeout: 25_000 });
  await expect(page.getByRole("application").getByText("SUCCEEDED").first()).toBeVisible();
  await expect(page.getByText("Crm simulation recorded.", { exact: true })).toBeVisible();

  await page.goto(campaignUrl);
  await page.getByRole("link", { name: "Analytics and optimization" }).click();
  await expect(page.getByRole("heading", { name: /Trial signup results.*Observed locally/ })).toBeVisible();
  await page.getByRole("link", { name: "Simulated", exact: true }).click();
  await page.getByLabel("Signup probability A (%)").fill("5");
  await page.getByLabel("Signup probability B (%)").fill("80");
  await page.getByRole("button", { name: "Run synthetic experiment" }).click();
  await expect(page.getByRole("heading", { name: "Variant B leads" })).toBeVisible();
  await page.getByRole("button", { name: "Assess optimization" }).click();
  page.once("dialog", dialog => dialog.accept());
  await page.getByRole("button", { name: "Approve allocation change" }).click();
  page.once("dialog", dialog => dialog.accept());
  await page.getByRole("button", { name: "Apply to new campaign version" }).click();
  await expect(page.getByRole("heading", { name: "Simulate version 2" })).toBeVisible();
  await expect(page.getByLabel("Signup probability B (%)")).toHaveValue("80");
  await page.getByRole("button", { name: "Run synthetic experiment" }).click();
  await expect(page.getByRole("heading", { name: "Recorded follow-up" })).toBeVisible();
  await page.getByRole("heading", { name: /Trial signup results/ }).scrollIntoViewIfNeeded();
  await capture(page, "analytics.png");
  await page.getByRole("heading", { name: "Recorded follow-up" }).scrollIntoViewIfNeeded();
  await capture(page, "optimization.png");

  await page.getByRole("link", { name: "Archflow trial campaign" }).click();
  await expect(page.getByRole("heading", { name: "Campaign plan · Version 2" })).toBeVisible();
});
