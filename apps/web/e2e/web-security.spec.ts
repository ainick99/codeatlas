import { expect, type Page, test } from "@playwright/test";

import { callApi, signUp, uniqueEmail, uploadArchive } from "./support/api";
import { storedZip } from "./support/zip";

// Browser-side defenses for content that comes from analyzed repositories (THREAT_MODEL T-WEB-1,
// T-WEB-3): a nonce-based Content Security Policy, and repository strings rendered as text.

test("pages carry a strict, per-request Content Security Policy", async ({ request }) => {
  const policies: string[] = [];
  for (const path of ["/", "/sign-in"]) {
    const response = await request.get(path);
    expect(response.ok()).toBe(true);
    const policy = response.headers()["content-security-policy"] ?? "";
    expect(policy).toMatch(/script-src 'self' 'nonce-[A-Za-z0-9+/=]+' 'strict-dynamic'/);
    for (const directive of [
      "object-src 'none'",
      "base-uri 'none'",
      "frame-ancestors 'none'",
      "form-action 'self'",
    ]) {
      expect(policy).toContain(directive);
    }
    // The development server needs eval for fast refresh; the production build must not.
    if (process.env.CI) expect(policy).not.toContain("unsafe-eval");

    // Every script the page ships carries this response's nonce.
    const nonce = /'nonce-([^']+)'/.exec(policy)?.[1] ?? "missing";
    const html = await response.text();
    const scripts = html.match(/<script\b[^>]*>/g) ?? [];
    expect(scripts.length).toBeGreaterThan(0);
    for (const tag of scripts) expect(tag).toContain(`nonce="${nonce}"`);
    policies.push(policy);
  }
  expect(policies[0]).not.toBe(policies[1]); // a fresh nonce for every response
});

// Names and contents an attacker controls, aimed at every place the app shows repository data.
const IMG = "<img src=x onerror=window.__xss=1>";
const SVG = "<svg onload=window.__xss=1>";
const SCRIPT = "<script>window.__xss=1</script>";
// Displayed as "x/invoicest.ts" unless the hidden right-to-left override is shown.
const SPOOFED = "invoice\u202Ets";
const HOSTILE = storedZip({
  "x/README.md": `# Notes ${SCRIPT}\n\n[open](javascript:window.__xss=1)\n`,
  [`x/${IMG}.ts`]: `export const payload = "${SCRIPT}";\n/** ${IMG} */\nexport function render(): string {\n  return payload;\n}\n`,
  [`x/${SPOOFED}.ts`]: "export const total = 1;\n",
  "x/main.ts": `import { render } from "./${IMG}";\nimport { total } from "./${SPOOFED}";\n\nexport const sum = total;\n\nexport function start(): string {\n  return render();\n}\n`,
  [`x/${SVG}/tool.py`]: `def greet():\n    """${IMG}"""\n    return "${SCRIPT}"\n`,
});

/** No script ran, and no name hides characters from people reading it or hearing it read. */
async function shownSafely(page: Page) {
  expect(await page.evaluate(() => (window as { __xss?: unknown }).__xss)).toBeUndefined();
  const hidden = await page.evaluate(() => {
    const labels = [...document.querySelectorAll("[aria-label], [title]")].map(
      (element) => `${element.getAttribute("aria-label")} ${element.getAttribute("title")}`,
    );
    return [document.body.innerText, ...labels].filter((text) => text.includes("\u202E"));
  });
  expect(hidden).toEqual([]);
}

test("repository names and contents are shown as text, never run", async ({ page }) => {
  test.setTimeout(120_000);
  const dialogs: string[] = [];
  page.on("dialog", (dialog) => {
    dialogs.push(dialog.message());
    void dialog.dismiss();
  });

  await page.goto("/");
  const csrfToken = await signUp(page, uniqueEmail("xss"), "E2E xss");
  const workspaces = await callApi<{ id: string }[]>(page, "GET", "/api/v1/orgs");
  const workspace = workspaces.body[0]?.id ?? "";
  const created = await callApi(page, "POST", `/api/v1/orgs/${workspace}/projects`, {
    body: { name: "Hostile names" },
    csrfToken,
  });
  const project = String(created.body?.id);
  const accepted = await uploadArchive(
    page,
    `/api/v1/orgs/${workspace}/projects/${project}/uploads?filename=${encodeURIComponent(`${IMG}.zip`)}`,
    HOSTILE,
    csrfToken,
  );
  expect(accepted.status, JSON.stringify(accepted.body)).toBe(202);
  const snapshot = String(accepted.body?.snapshot_id);
  const job = (accepted.body?.job as { id: string }).id;
  await expect
    .poll(
      async () =>
        (await callApi(page, "GET", `/api/v1/orgs/${workspace}/jobs/${job}`)).body?.status,
      {
        timeout: 60_000,
      },
    )
    .toBe("succeeded");
  const base = `/w/${workspace}/p/${project}/s/${snapshot}`;

  // The project page, with the hostile upload name in its history and activity.
  await page.goto(`/w/${workspace}/p/${project}`);
  await expect(page.getByRole("heading", { level: 1, name: "Hostile names" })).toBeVisible();
  await shownSafely(page);

  // The file tree and the source view.
  await page.goto(`${base}/files`);
  const tree = page.getByRole("tree", { name: "Repository files" });
  await tree.getByRole("treeitem", { name: "x" }).click();
  await expect(tree.getByRole("treeitem", { name: SVG })).toBeVisible();
  await tree.getByRole("treeitem", { name: "invoice[U+202E]ts.ts" }).click();
  await expect(page.getByRole("heading", { name: "x/invoice[U+202E]ts.ts" })).toBeVisible();
  await shownSafely(page);
  await tree.getByRole("treeitem", { name: `${IMG}.ts` }).click();
  await expect(page.getByText(`export const payload = "${SCRIPT}";`)).toBeVisible();
  await expect(page.getByText(`/** ${IMG} */`)).toBeVisible();
  await shownSafely(page);
  // Markdown isn't parsed, so its contents aren't stored or shown, and never rendered as HTML.
  await tree.getByRole("treeitem", { name: "README.md" }).click();
  await expect(page).toHaveURL(/[?&]file=/);
  await expect(page.getByRole("link", { name: "open" })).toHaveCount(0);
  await shownSafely(page);

  // Symbol search and detail.
  await page.goto(`${base}/symbols`);
  await page.getByLabel("Search symbols").fill("render");
  await page
    .getByRole("list", { name: "Search results" })
    .getByRole("button", { name: /^render function/ })
    .click();
  await expect(page.getByText(`x/${IMG}.ts`).first()).toBeVisible();
  await shownSafely(page);

  // The graph (diagram labels, then the list view) and impact.
  await page.goto(`${base}/graph?level=file`);
  await expect(page.getByRole("img", { name: /Dependency diagram/ })).toBeVisible();
  await page.getByRole("group", { name: "View" }).getByRole("button", { name: "list" }).click();
  await expect(page.getByRole("button", { name: `x/${IMG}.ts` })).toBeVisible();
  await shownSafely(page);
  await page.goto(`${base}/impact`);
  await page.getByLabel("File", { exact: true }).fill(`x/${IMG}.ts`);
  await page.getByRole("button", { name: "Analyze impact" }).click();
  await expect(page.getByLabel("Impact", { exact: true })).toContainText("x/main.ts");
  await shownSafely(page);
  await page.getByLabel("File", { exact: true }).fill(`x/${SPOOFED}.ts`);
  await page.getByRole("button", { name: "Analyze impact" }).click();
  await expect(page.getByLabel("Impact", { exact: true })).toContainText("invoice[U+202E]ts.ts");
  await shownSafely(page);

  // The overview and diagnostics.
  await page.goto(base);
  await expect(page.getByLabel("Most depended on").first()).toContainText("invoice[U+202E]ts.ts");
  await shownSafely(page);
  await page.goto(`${base}/diagnostics`);
  await expect(page.getByRole("heading", { level: 1, name: "Hostile names" })).toBeVisible();
  await shownSafely(page);

  expect(dialogs).toEqual([]);
});
