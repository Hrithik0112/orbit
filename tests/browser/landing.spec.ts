import { expect, test } from "@playwright/test";

test("opens workspace setup from the public landing on desktop and mobile", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Good ideas.");
  await page.getByRole("link", { name: "Start your workspace" }).click();
  await expect(page).toHaveURL(/#get-started$/);
  await expect(page.getByRole("heading", { name: "Create a workspace", exact: true })).toBeVisible();
  await expect(page.getByLabel("Workspace access key")).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Start your workspace" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.getByRole("link", { name: "Open a workspace", exact: true }).click();
  await expect(page.getByLabel("Your name")).toBeVisible();
});
