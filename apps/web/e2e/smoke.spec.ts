import { expect, test } from "@playwright/test";

test("the home page loads through the edge proxy and reaches the API", async ({ page }) => {
  await page.goto("/");

  await expect(
    page.getByRole("heading", { level: 1, name: "CodeAtlas Cloud Studio" }),
  ).toBeVisible();
  await expect(page.getByRole("status")).toContainText("API reachable");
});

test("the API is served on the same origin with a request ID", async ({ request }) => {
  const response = await request.get("/api/healthz");

  expect(response.ok()).toBe(true);
  expect(response.headers()["x-request-id"]).toMatch(/^[A-Za-z0-9-]{8,64}$/);
  expect(await response.json()).toMatchObject({ status: "ok" });
});
