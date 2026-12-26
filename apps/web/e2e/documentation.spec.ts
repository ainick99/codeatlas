import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

import { callApi, expectFitsWidth, signUp, uniqueEmail, uploadArchive } from "./support/api";
import { storedZip } from "./support/zip";

// Documentation from the index (PRD J6, FR-DOC-1) with no AI provider configured, which is how
// the product must work out of the box (AC-11, AC-15): nothing AI-labeled appears, and the AI
// controls say why they're off.

async function expectAccessible(page: Page, name: string) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
  const blocking = results.violations
    .filter((violation) => violation.impact === "serious" || violation.impact === "critical")
    .map((violation) => ({ rule: violation.id, nodes: violation.nodes.map((n) => n.target) }));
  expect(blocking, `accessibility violations on ${name}`).toEqual([]);
}

const ARCHIVE = storedZip({
  "app/src/math.ts":
    "/** Arithmetic helpers. */\nexport function add(a: number, b: number) {\n  return a + b;\n}\n",
  "app/src/index.ts":
    'import { add } from "./math";\nimport { missing } from "./nowhere";\n\nexport const total = add(1, 2);\n',
  "app/README.md": "# Demo\n",
});

test("members generate documentation from the index and export it", async ({ page }) => {
  test.setTimeout(120_000);
  await page.goto("/");
  const csrfToken = await signUp(page, uniqueEmail("docs"), "E2E docs");
  const workspaces = await callApi<{ id: string }[]>(page, "GET", "/api/v1/orgs");
  const workspace = workspaces.body[0]?.id ?? "";
  const created = await callApi(page, "POST", `/api/v1/orgs/${workspace}/projects`, {
    body: { name: "Documented" },
    csrfToken,
  });
  const project = String(created.body?.id);
  const accepted = await uploadArchive(
    page,
    `/api/v1/orgs/${workspace}/projects/${project}/uploads?filename=demo.zip`,
    ARCHIVE,
    csrfToken,
  );
  const job = (accepted.body?.job as { id: string }).id;
  await expect
    .poll(
      async () =>
        (await callApi(page, "GET", `/api/v1/orgs/${workspace}/jobs/${job}`)).body?.status,
      { timeout: 60_000 },
    )
    .toBe("succeeded");
  const base = `/w/${workspace}/p/${project}/s/${String(accepted.body?.snapshot_id)}`;

  // Generate it from the Docs tab.
  await page.goto(`${base}/docs`);
  await expect(page.getByRole("heading", { name: "Generate the documentation" })).toBeVisible();
  await expectAccessible(page, "the empty documentation page");
  await page.getByRole("button", { name: "Generate documentation" }).click();
  const document = page.getByRole("article");
  await expect(
    document.getByRole("heading", { level: 2, name: "Documented: technical overview" }),
  ).toBeVisible({ timeout: 30_000 });
  for (const section of [
    "Project summary",
    "Module inventory",
    "Dependency overview",
    "Symbol index",
    "Known limitations",
  ]) {
    await expect(document.getByRole("heading", { level: 3, name: section })).toBeVisible();
  }
  await expect(page.getByText("AI-generated")).toHaveCount(0);
  await expect(page.getByText("From the index")).toBeVisible();
  await expect(
    document.getByRole("table", { name: "Imports that could not be resolved" }),
  ).toContainText("./nowhere");
  await expectAccessible(page, "the documentation");
  const desktop = page.viewportSize();
  await page.setViewportSize({ width: 375, height: 812 });
  await expectFitsWidth(page, "the documentation on a phone");
  if (desktop) await page.setViewportSize(desktop);

  // Export: a Markdown download with the same title.
  const href = await page.getByRole("link", { name: "Markdown" }).getAttribute("href");
  const exported = await page.evaluate(async (url) => {
    const response = await fetch(url ?? "");
    return {
      status: response.status,
      disposition: response.headers.get("content-disposition"),
      text: await response.text(),
    };
  }, href);
  expect(exported.status).toBe(200);
  expect(exported.disposition).toMatch(/^attachment; filename="codeatlas-deterministic-.+\.md"$/);
  expect(exported.text.startsWith("# Documented: technical overview\n")).toBe(true);

  // A location in the document opens the file it names.
  await document
    .getByRole("table", { name: "Modules" })
    .getByRole("link", { name: "app/src/math.ts" })
    .click();
  await expect(page.getByRole("heading", { level: 2, name: "app/src/math.ts" })).toBeVisible();
  await expect(page).toHaveURL(/[?&]file=/);

  // With no AI provider, the module page says so, and nothing can be sent.
  const ai = page
    .getByRole("region", { name: "AI explanation" })
    .or(page.getByLabel("AI explanation"));
  await expect(ai).toContainText("aren't set up on this server");
  await expect(page.getByRole("button", { name: /Explain with AI/ })).toHaveCount(0);
  await expectAccessible(page, "a module page with AI off");

  // Workspace settings explain it too.
  await page.goto(`/w/${workspace}/settings`);
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
  await expect(page.getByText(/aren't set up on this server/)).toBeVisible();
  await expect(page.getByRole("button", { name: /Turn on AI/ })).toHaveCount(0);
  await expectAccessible(page, "workspace settings");
});
