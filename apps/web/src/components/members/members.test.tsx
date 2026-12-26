import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import InvitePage from "@/app/invite/page";
import type { Role } from "@/lib/workspace";
import { renderWithQueries, stubApi } from "@/test-utils";

import { MemberSettings } from "./member-settings";

const router = { push: vi.fn(), replace: vi.fn() };
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const WS = "11111111-1111-1111-1111-111111111111";
const SESSION = {
  csrf_token: "csrf",
  expires_at: "2027-01-01T00:00:00Z",
  user: { id: "u-dave", email: "dave@example.test", display_name: "Dave", email_verified: true },
};
const member = (id: string, name: string, role: Role) => ({
  user_id: id,
  email: `${name.toLowerCase()}@example.test`,
  display_name: name,
  role,
  joined_at: "2026-12-01T00:00:00Z",
});
const MEMBERS = [
  member("u-alice", "Alice", "owner"),
  member("u-dave", "Dave", "admin"),
  member("u-bob", "Bob", "member"),
];
const INVITATION = {
  id: "i-1",
  email: "guest@example.test",
  role: "viewer",
  invited_by: "Alice",
  created_at: "2026-12-01T00:00:00Z",
  expires_at: "2099-01-01T00:00:00Z",
};
const PREVIEW = {
  workspace_name: "Acme",
  role: "viewer",
  invited_by: "Alice",
  expires_at: "2099-01-01T00:00:00Z",
};

beforeEach(() => {
  router.push.mockClear();
  router.replace.mockClear();
  window.location.hash = "";
});

describe("MemberSettings", () => {
  function stubWorkspace(sent: unknown[] = []) {
    stubApi((url, request) => {
      if (url.pathname.endsWith("/auth/session")) return { body: SESSION };
      if (url.pathname.endsWith("/members")) return { body: MEMBERS };
      if (url.pathname.endsWith("/invitations")) {
        if (request.method === "GET") return { body: [INVITATION] };
        sent.push(request.clone().json());
        return { status: 201, body: { ...INVITATION, email: "new@example.test" } };
      }
    });
  }

  it("lets admins manage everyone but owners, and never offers the owner role", async () => {
    stubWorkspace();
    renderWithQueries(<MemberSettings workspaceId={WS} role="admin" />);

    const role = await screen.findByLabelText("Role of Bob");
    expect(within(role).queryByRole("option", { name: "owner" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Role of Alice")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove Alice" })).not.toBeInTheDocument();
    expect(await screen.findByText("guest@example.test")).toBeInTheDocument();
  });

  it("shows members without controls to people who can't manage them", async () => {
    stubWorkspace();
    renderWithQueries(<MemberSettings workspaceId={WS} role="viewer" />);

    expect(await screen.findByText("Bob")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Leave this workspace" })).toBeVisible();
    expect(screen.queryByRole("form", { name: "Invite someone" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Role of Bob")).not.toBeInTheDocument();
  });

  it("sends an invitation with the chosen role and confirms it", async () => {
    const sent: unknown[] = [];
    stubWorkspace(sent);
    renderWithQueries(<MemberSettings workspaceId={WS} role="owner" />);

    await userEvent.type(await screen.findByLabelText("Email"), "new@example.test");
    await userEvent.selectOptions(screen.getByLabelText("Role"), "viewer");
    await userEvent.click(screen.getByRole("button", { name: "Send invitation" }));

    expect(await screen.findByText(/on its way to new@example.test/)).toBeInTheDocument();
    expect(await sent[0]).toEqual({ email: "new@example.test", role: "viewer" });
  });
});

describe("InvitePage", () => {
  it("keeps the token in the fragment on the way to sign-in", async () => {
    window.location.hash = "#token=abc";
    stubApi(() => ({ status: 401, body: { code: "unauthenticated", status: 401 } }));
    renderWithQueries(<InvitePage />);

    await userEvent.click(await screen.findByRole("button", { name: "Sign in" }));
    expect(router.push).toHaveBeenCalledWith("/sign-in?next=%2Finvite#token=abc");
  });

  it("joins the invitation it showed, only after a click", async () => {
    window.location.hash = "#token=abc";
    const accepted: unknown[] = [];
    stubApi((url, request) => {
      if (url.pathname.endsWith("/auth/session")) return { body: SESSION };
      if (url.pathname.endsWith("/preview")) return { body: PREVIEW };
      if (url.pathname.endsWith("/accept")) {
        accepted.push(request.clone().json());
        return { body: { id: WS, name: "Acme", role: "viewer" } };
      }
    });
    renderWithQueries(<InvitePage />);

    const join = await screen.findByRole("button", { name: "Join the workspace" });
    expect(screen.getByText("Acme")).toBeInTheDocument();
    expect(accepted).toHaveLength(0);
    window.location.hash = "#token=other";
    await userEvent.click(join);

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith(`/w/${WS}`));
    expect(await accepted[0]).toEqual({ token: "abc" });
  });

  it("offers another account when the invitation is for a different address", async () => {
    stubApi((url) =>
      url.pathname.endsWith("/auth/session")
        ? { body: SESSION }
        : { status: 409, body: { code: "invitation_email_mismatch", status: 409 } },
    );
    renderWithQueries(<InvitePage />);

    expect(await screen.findByRole("alert")).toHaveTextContent(/different email address/);
    expect(screen.getByText("dave@example.test")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Use another account" })).toBeInTheDocument();
  });
});
