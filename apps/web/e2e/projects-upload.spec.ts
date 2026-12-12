import { expect, test } from "@playwright/test";

import { callApi, signUp, uniqueEmail, uploadArchive } from "./support/api";
import { storedZip } from "./support/zip";

// Projects and ZIP ingestion through the edge proxy, analyzed by the real worker and its sandbox
// (PRD FR-PROJ-1, FR-ING-1, FR-ING-2, FR-JOB-1).

interface Workspace {
  id: string;
}

async function newProject(page: Parameters<typeof signUp>[0], label: string) {
  await page.goto("/");
  const csrfToken = await signUp(page, uniqueEmail(label), `E2E ${label}`);
  const workspaces = await callApi<Workspace[]>(page, "GET", "/api/v1/orgs");
  const workspace = workspaces.body[0]?.id ?? "";
  const project = await callApi(page, "POST", `/api/v1/orgs/${workspace}/projects`, {
    body: { name: `E2E ${label}` },
    csrfToken,
  });
  expect(project.status).toBe(201);
  return { csrfToken, workspace, project: String(project.body?.id) };
}

test("an uploaded repository is analyzed by the worker", async ({ page }) => {
  // The worker runs one job at a time and other specs upload too: allow for its queue.
  test.setTimeout(90_000);
  const { csrfToken, workspace, project } = await newProject(page, "ingest");
  const archive = storedZip({
    "repo/README.md": "# Demo\n",
    "repo/src/app.py": "def main():\n    print('hello')\n",
    "repo/web/index.ts": "export const answer = 42;\n",
  });

  const accepted = await uploadArchive(
    page,
    `/api/v1/orgs/${workspace}/projects/${project}/uploads?filename=repo.zip`,
    archive,
    csrfToken,
  );
  expect(accepted.status).toBe(202);
  const job = accepted.body?.job as { id: string };

  await expect
    .poll(
      async () => {
        const status = await callApi(page, "GET", `/api/v1/orgs/${workspace}/jobs/${job.id}`);
        return status.body?.status;
      },
      { message: "the analysis job never succeeded", timeout: 60_000 },
    )
    .toBe("succeeded");
  const detail = await callApi(page, "GET", `/api/v1/orgs/${workspace}/projects/${project}`);
  expect(detail.body).toMatchObject({
    latest_snapshot: {
      status: "ready",
      adapter_versions: { python: { adapter: "1" }, ecmascript: { adapter: "1" } },
      stats: {
        files: 3,
        directories: 3,
        bytes: 64,
        statuses: { analyzed: 2, skipped_unsupported: 1 },
        languages: { markdown: 1, python: 1, typescript: 1 },
        symbols: 2,
      },
    },
  });

  // The stored results can be explored: search, graph and source view.
  const snapshot = `/api/v1/orgs/${workspace}/snapshots/${accepted.body?.snapshot_id as string}`;
  const search = await callApi(page, "GET", `${snapshot}/symbols?q=main`);
  const hits = search.body?.items as {
    qualified_name: string;
    file: { id: string; path: string };
  }[];
  expect(hits.map((hit) => hit.qualified_name)).toEqual(["main"]);
  const graph = await callApi(page, "GET", `${snapshot}/graph?level=file`);
  expect(graph.body).toMatchObject({ schema_version: "graph.v1", truncated: false });
  const fileId = hits[0]?.file.id ?? "missing";
  const source = await callApi(page, "GET", `${snapshot}/files/${fileId}/content`);
  expect(source.body).toMatchObject({
    available: true,
    text: "def main():\n    print('hello')\n",
  });
});

test("an archive whose path escapes its root is refused with a code", async ({ page }) => {
  const { csrfToken, workspace, project } = await newProject(page, "hostile");

  const refused = await uploadArchive(
    page,
    `/api/v1/orgs/${workspace}/projects/${project}/uploads`,
    storedZip({ "../outside.py": "print('no')\n" }),
    csrfToken,
  );

  expect(refused).toMatchObject({ status: 422, body: { code: "archive_unsafe_path" } });
});
