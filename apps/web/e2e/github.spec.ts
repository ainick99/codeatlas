import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

import { callApi, signUp, uniqueEmail } from "./support/api";

// GitHub integration (Prompt 9) as the product ships without a registered GitHub App: the
// screens say it's off, nothing tries to reach GitHub, ZIP uploads stay the way in, and unsigned
// webhooks find nothing to talk to.

async function expectAccessible(page: Page, name: string) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
  const blocking = results.violations
    .filter((violation) => violation.impact === "serious" || violation.impact === "critical")
    .map((violation) => ({ rule: violation.id, nodes: violation.nodes.map((n) => n.target) }));
  expect(blocking, `accessibility violations on ${name}`).toEqual([]);
}

test("without a GitHub App the integration explains it is off", async ({ page }) => {
  const github: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).hostname.endsWith("github.com")) github.push(request.url());
  });
  await page.goto("/");
  const csrfToken = await signUp(page, uniqueEmail("github"), "E2E GitHub");
  const workspaces = await callApi<{ id: string }[]>(page, "GET", "/api/v1/orgs");
  const workspace = workspaces.body[0]?.id ?? "";
  const created = await callApi(page, "POST", `/api/v1/orgs/${workspace}/projects`, {
    body: { name: "Not on GitHub" },
    csrfToken,
  });

  await page.goto(`/w/${workspace}/settings`);
  const settings = page.getByRole("region", { name: "GitHub" });
  await expect(settings.getByText(/isn't set up on this server/)).toBeVisible();
  await expect(settings.getByRole("button", { name: /link github/i })).toHaveCount(0);
  await expectAccessible(page, "workspace settings");

  await page.goto(`/w/${workspace}/p/${String(created.body?.id)}`);
  const card = page.getByRole("region", { name: "GitHub" });
  await expect(card.getByText(/Upload a ZIP archive instead/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "Upload the repository" })).toBeVisible();
  await expectAccessible(page, "the project page");

  const linking = await callApi(page, "POST", `/api/v1/orgs/${workspace}/github/link`, {
    csrfToken,
  });
  expect(linking.status).toBe(409);
  const hook = await page.request.post("/api/v1/github/webhooks", {
    headers: { "X-GitHub-Event": "ping", "X-GitHub-Delivery": "e2e-1" },
    data: {},
  });
  expect(hook.status()).toBe(404);
  expect(github).toEqual([]);
});
