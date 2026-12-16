import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { renderWithQueries, stubApi } from "@/test-utils";

import { GitHubSettings } from "./github-settings";
import { ProjectGitHub } from "./project-github";

const search = { value: "" };
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(search.value),
}));

const WS = "11111111-1111-1111-1111-111111111111";
const PATH = { workspace_id: WS, project_id: "22222222-2222-2222-2222-222222222222" };
const INSTALLATION = {
  id: "33333333-3333-3333-3333-333333333333",
  installation_id: 77,
  account_login: "octo",
  account_type: "Organization",
  status: "active",
  linked_at: "2026-12-15T10:00:00Z",
};
const CONFIGURED = {
  configured: true,
  install_url: "https://github.com/apps/codeatlas/installations/new",
  installations: [INSTALLATION],
  can_manage: true,
};
const CONNECTION = {
  id: "44444444-4444-4444-4444-444444444444",
  installation_id: INSTALLATION.id,
  repository_id: 501,
  full_name: "octo/demo",
  default_branch: "main",
  private: true,
  sync_default_branch: true,
  analyze_pull_requests: true,
  last_sync_status: "failed",
  last_sync_error: "github_archive_too_large",
  last_synced_sha: "1111111111111111111111111111111111111111",
  last_synced_at: "2026-12-15T10:00:00Z",
  created_at: "2026-12-15T10:00:00Z",
};

beforeEach(() => {
  search.value = "";
});

describe("GitHubSettings", () => {
  it("explains that the integration is off when the server has no GitHub App", async () => {
    stubApi(() => ({
      body: { configured: false, install_url: null, installations: [], can_manage: true },
    }));
    renderWithQueries(<GitHubSettings workspaceId={WS} />);

    expect(await screen.findByText(/isn't set up on this server/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /link github/i })).not.toBeInTheDocument();
  });

  it("lists linked installations and links out to install the app", async () => {
    stubApi(() => ({ body: CONFIGURED }));
    renderWithQueries(<GitHubSettings workspaceId={WS} />);

    expect(await screen.findByText("octo")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /install on github/i })).toHaveAttribute(
      "href",
      CONFIGURED.install_url,
    );
    expect(screen.getByRole("link", { name: /install on github/i })).toHaveAttribute(
      "rel",
      "noreferrer noopener",
    );
    expect(screen.getByRole("button", { name: "Unlink octo" })).toBeInTheDocument();
  });

  it("hides management from members who can't link", async () => {
    stubApi(() => ({ body: { ...CONFIGURED, can_manage: false } }));
    renderWithQueries(<GitHubSettings workspaceId={WS} />);

    expect(await screen.findByText(/only owners and admins/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /unlink/i })).not.toBeInTheDocument();
  });

  it("reports the outcome GitHub's callback sent back", async () => {
    search.value = "github=invalid_token";
    stubApi(() => ({ body: CONFIGURED }));
    renderWithQueries(<GitHubSettings workspaceId={WS} />);

    expect(await screen.findByText(/invalid, already used or expired/)).toBeInTheDocument();
  });
});

describe("ProjectGitHub", () => {
  it("offers the linked installation's repositories and connects one", async () => {
    const sent: Promise<unknown>[] = [];
    stubApi((url, request) => {
      if (url.pathname.endsWith("/projects/" + PATH.project_id + "/github")) {
        if (request.method === "PUT") {
          sent.push(request.json());
          return { status: 201, body: { connection: CONNECTION } };
        }
        return { body: { connection: null } };
      }
      if (url.pathname.endsWith("/repositories")) {
        return {
          body: [{ id: 501, full_name: "octo/demo", default_branch: "main", private: true }],
        };
      }
      if (url.pathname.endsWith("/github")) return { body: CONFIGURED };
      return undefined;
    });
    renderWithQueries(<ProjectGitHub path={PATH} base="/p" writable />);

    await userEvent.selectOptions(await screen.findByLabelText("Repository"), "501");
    await userEvent.click(screen.getByRole("button", { name: /import from github/i }));

    await vi.waitFor(() => expect(sent).toHaveLength(1));
    expect(await sent[0]).toEqual({ installation_id: INSTALLATION.id, repository_id: 501 });
  });

  it("points to workspace settings when no account is linked", async () => {
    stubApi((url) =>
      url.pathname.includes("/projects/")
        ? { body: { connection: null } }
        : { body: { ...CONFIGURED, installations: [] } },
    );
    renderWithQueries(<ProjectGitHub path={PATH} base="/p" writable />);

    expect(
      await screen.findByRole("link", { name: /link github in workspace settings/i }),
    ).toHaveAttribute("href", `/w/${WS}/settings`);
  });

  it("shows the sync status, its error in words, and pull requests", async () => {
    stubApi((url) => {
      if (url.pathname.endsWith("/pull-requests")) {
        return {
          body: {
            items: [
              {
                number: 7,
                title: "Use add in the report",
                author_login: "octocat",
                state: "open",
                base_ref: "main",
                head_ref: "feature",
                head_sha: "2".repeat(40),
                changed_files_total: 1,
                status: "imported",
                error_code: null,
                snapshot_id: null,
                updated_at: "2026-12-15T10:00:00Z",
              },
            ],
          },
        };
      }
      return { body: { connection: CONNECTION } };
    });
    renderWithQueries(<ProjectGitHub path={PATH} base="/p" writable={false} />);

    expect(await screen.findByText("Import failed")).toBeInTheDocument();
    expect(screen.getByText(/larger than the upload limit/)).toBeInTheDocument();
    expect(screen.getByText("1111111")).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: /#7 Use add in the report/ })).toHaveAttribute(
      "href",
      "/p/pulls/7",
    );
    // Viewers see the status but can't change or sync it.
    expect(
      screen.queryByRole("button", { name: /import the latest commit/i }),
    ).not.toBeInTheDocument();
  });
});
