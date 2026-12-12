import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

import { PASSWORD, uniqueEmail } from "./support/api";
import { storedZip } from "./support/zip";

// The primary user journey through the real interface (Milestone 7): sign up, create a project,
// upload a ZIP, follow the analysis, then explore what it found. Everything runs against the
// whole stack; the archive is built in memory and only ever parsed, never run.

const ARCHIVE = storedZip({
  "demo/README.md": "# Demo\n",
  "demo/src/math.ts": [
    "export function add(a: number, b: number): number {",
    "  return a + b;",
    "}",
    "",
    "export class Calculator {",
    "  total(values: number[]): number {",
    "    return values.reduce(add, 0);",
    "  }",
    "}",
    "",
  ].join("\n"),
  "demo/src/index.ts":
    'import { Calculator } from "./math";\n\nexport const calc = new Calculator();\n',
  "demo/src/report.ts": [
    'import { add } from "./math";',
    'import { calc } from "./index";',
    "",
    "export function report(): number {",
    "  return add(1, calc.total([2]));",
    "}",
    "",
  ].join("\n"),
});

/** Fails on serious or critical WCAG A/AA violations, listing what and where. */
async function expectAccessible(page: Page, name: string) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
  const blocking = results.violations
    .filter((violation) => violation.impact === "serious" || violation.impact === "critical")
    .map((violation) => ({
      rule: violation.id,
      nodes: violation.nodes.map((node) => node.target.join(" ")),
    }));
  expect(blocking, `accessibility violations on ${name}`).toEqual([]);
}

/** Fails if anything sticks out past the screen edge, outside boxes that scroll on their own. */
async function expectFitsWidth(page: Page, name: string) {
  await page.waitForLoadState("networkidle");
  const tooWide = await page.evaluate(() =>
    [...document.querySelectorAll("body *")]
      .filter((element) => element.getBoundingClientRect().right > window.innerWidth + 1)
      .filter((element) => !element.parentElement?.closest("[class*=overflow-]"))
      .slice(0, 5)
      .map((element) => `${element.tagName} ${element.getAttribute("class") ?? ""}`.trim()),
  );
  expect(tooWide, `${name} is wider than the screen`).toEqual([]);
}

async function signUpThroughTheForm(page: Page, label: string) {
  await page.goto("/sign-up");
  await page.getByLabel("Name").fill(`E2E ${label}`);
  await page.getByLabel("Email").fill(uniqueEmail(label));
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page).toHaveURL(/\/w\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { level: 1, name: "Projects" })).toBeVisible();
}

test("a new user uploads a repository and explores the analysis", async ({ page }) => {
  test.setTimeout(120_000);

  await page.goto("/");
  await expectAccessible(page, "the landing page");
  await signUpThroughTheForm(page, "journey");
  await expect(page.getByText("No projects yet")).toBeVisible();
  await expectAccessible(page, "the empty workspace");

  // Create a project in the dialog.
  await page.getByRole("button", { name: "New project" }).first().click();
  const dialog = page.getByRole("dialog", { name: "New project" });
  await expect(dialog.getByLabel("Name")).toBeFocused();
  await dialog.getByLabel("Name").fill("Journey demo");
  await dialog.getByRole("button", { name: "Create project" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Journey demo" })).toBeVisible();
  await expectAccessible(page, "the new project");

  // Upload: a file that isn't a ZIP is refused before anything is sent, then the real one.
  const chooser = page.getByLabel("ZIP archive");
  await chooser.setInputFiles({
    name: "notes.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("hi"),
  });
  await expect(page.getByText("Choose a ZIP archive (.zip).")).toBeVisible();
  await chooser.setInputFiles({
    name: "demo.zip",
    mimeType: "application/zip",
    buffer: Buffer.from(ARCHIVE),
  });
  await expect(page.getByText("The analysis finished.")).toBeVisible({ timeout: 60_000 });
  await page.getByRole("link", { name: "Explore the results" }).click();

  // Overview: real counts from this archive.
  const views = page.getByRole("navigation", { name: "Analysis views" });
  await expect(views.getByRole("link", { name: "Overview" })).toHaveAttribute(
    "aria-current",
    "page",
  );
  await expect(page.getByRole("region", { name: "How imports resolved" })).toBeVisible();
  await expectAccessible(page, "the analysis overview");

  // Files: open a folder and a file with the keyboard, then read its source.
  await views.getByRole("link", { name: "Files" }).click();
  const tree = page.getByRole("tree", { name: "Repository files" });
  const root = tree.getByRole("treeitem", { name: "demo" });
  await root.focus();
  await page.keyboard.press("ArrowRight");
  await expect(root).toHaveAttribute("aria-expanded", "true");
  const src = tree.getByRole("treeitem", { name: "src" });
  await expect(src).toBeVisible();
  await src.focus();
  await page.keyboard.press("ArrowRight");
  await expect(src).toHaveAttribute("aria-expanded", "true");
  await expect(tree.getByRole("treeitem", { name: "index.ts" })).toBeVisible(); // loaded
  await page.keyboard.press("ArrowDown"); // index.ts
  await page.keyboard.press("ArrowDown");
  await expect(tree.getByRole("treeitem", { name: "math.ts" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/[?&]file=/);
  await expect(page.getByText("export class Calculator {")).toBeVisible();
  await expectAccessible(page, "the file view");

  // Symbols: search, then open a symbol and see what refers to it.
  await views.getByRole("link", { name: "Symbols" }).click();
  await page.getByLabel("Search symbols").fill("add");
  const results = page.getByRole("list", { name: "Search results" });
  await results.getByRole("button", { name: /^add function/ }).click();
  const referrers = page.getByLabel("What refers to this symbol");
  await expect(referrers).toContainText("Referenced by");
  await expect(referrers).toContainText("demo/src/report.ts");
  await expectAccessible(page, "the symbol view");

  // Graph: the diagram draws, and the list view shows the same graph as tables.
  await views.getByRole("link", { name: "Graph" }).click();
  await expect(page.getByRole("img", { name: /Dependency diagram with \d+ nodes/ })).toBeVisible();
  await page.getByLabel("Level").selectOption("file");
  await expect(page).toHaveURL(/level=file/);
  await page.getByRole("group", { name: "View" }).getByRole("button", { name: "list" }).click();
  await page.getByRole("button", { name: "demo/src/math.ts" }).click();
  await expect(page.getByRole("table", { name: "Edges of demo/src/math.ts" })).toBeVisible();
  await expectAccessible(page, "the graph list");

  // Impact: index.ts and report.ts both import math.ts.
  await views.getByRole("link", { name: "Impact" }).click();
  await page.getByLabel("File", { exact: true }).fill("demo/src/math.ts");
  await page.getByRole("button", { name: "Analyze impact" }).click();
  const impact = page.getByLabel("Impact", { exact: true });
  await expect(impact).toContainText("affects 2 files");
  await expect(impact).toContainText("demo/src/index.ts");
  await expect(impact).toContainText("demo/src/report.ts");
  await expectAccessible(page, "the impact view");

  // On a phone-sized screen, in dark mode: every view fits the width (wide tables and code
  // scroll inside their own boxes, never the page) and still passes the accessibility checks.
  await page.setViewportSize({ width: 375, height: 812 });
  await page.emulateMedia({ colorScheme: "dark" });
  for (const name of ["Overview", "Files", "Symbols", "Graph", "Impact", "Diagnostics"]) {
    await views.getByRole("link", { name }).click();
    await expect(views.getByRole("link", { name })).toHaveAttribute("aria-current", "page");
    await expectFitsWidth(page, name);
    await expectAccessible(page, `${name} on a phone in dark mode`);
  }
  const breadcrumb = page.getByRole("navigation", { name: "Breadcrumb" });
  await breadcrumb.getByRole("link", { name: "Journey demo" }).click();
  await expect(page.getByRole("heading", { level: 2, name: "Analysis history" })).toBeVisible();
  await expectFitsWidth(page, "the project page");
  await expectAccessible(page, "the project page on a phone in dark mode");
  await breadcrumb.getByRole("link", { name: "Projects" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Projects" })).toBeVisible();
  await expectFitsWidth(page, "the workspace page");
  await expectAccessible(page, "the workspace page on a phone in dark mode");
});

test("signed-out visitors are sent to sign in and brought back", async ({ page }) => {
  await page.goto("/app");
  await expect(page).toHaveURL(/\/sign-in\?next=%2Fapp$/);
  await expectAccessible(page, "the sign-in page");
});
