"use client";

import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { ApiError, apiClient, call, type Schemas, setCsrfToken } from "./client";

// One hook per API call the screens make. Keys start with the resource name and include every
// parameter, so caches never mix workspaces, snapshots or filters.

export type Session = Schemas["SessionOut"];
export type Workspace = Schemas["WorkspaceOut"];
export type Project = Schemas["ProjectOut"];
export type Member = Schemas["MemberOut"];
export type Snapshot = Schemas["SnapshotOut"];
export type Job = Schemas["JobOut"];

const TERMINAL_JOBS = new Set(["succeeded", "failed", "cancelled"]);

function noRetryOn4xx(failures: number, error: unknown): boolean {
  if (error instanceof ApiError && error.status >= 400 && error.status < 500) return false;
  return failures < 2;
}

export const queryDefaults = { retry: noRetryOn4xx, staleTime: 15_000 };

// ---------------------------------------------------------------- session and account

export function useSession() {
  return useQuery({
    queryKey: ["session"],
    queryFn: async () => {
      const session = await call(apiClient.GET("/api/v1/auth/session"));
      setCsrfToken(session.csrf_token);
      return session;
    },
    retry: false,
    staleTime: 60_000,
  });
}

function rememberSession(session: Session, client: ReturnType<typeof useQueryClient>) {
  setCsrfToken(session.csrf_token);
  client.setQueryData(["session"], session);
}

export function useSignIn() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["SignInIn"]) => call(apiClient.POST("/api/v1/auth/login", { body })),
    onSuccess: (session) => rememberSession(session, client),
  });
}

export function useSignUp() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["SignUpIn"]) =>
      call(apiClient.POST("/api/v1/auth/signup", { body })),
    onSuccess: (session) => rememberSession(session, client),
  });
}

export function useSignOut() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => call(apiClient.POST("/api/v1/auth/logout")),
    onSettled: () => {
      setCsrfToken(null);
      client.clear();
    },
  });
}

// ---------------------------------------------------------------- workspaces and projects

export function useWorkspaces() {
  return useQuery({
    queryKey: ["workspaces"],
    queryFn: () => call(apiClient.GET("/api/v1/orgs")),
  });
}

const inWorkspace = (workspaceId: string) => ({ params: { path: { workspace_id: workspaceId } } });

export function useMembers(workspaceId: string) {
  return useQuery({
    queryKey: ["members", workspaceId],
    queryFn: () =>
      call(apiClient.GET("/api/v1/orgs/{workspace_id}/members", inWorkspace(workspaceId))),
  });
}

/** Refetches members and workspaces: changing or removing yourself changes your own role. */
function useMembersChanged(workspaceId: string) {
  const client = useQueryClient();
  return () => {
    void client.invalidateQueries({ queryKey: ["members", workspaceId] });
    void client.invalidateQueries({ queryKey: ["workspaces"] });
  };
}

export function useChangeMemberRole(workspaceId: string) {
  const changed = useMembersChanged(workspaceId);
  return useMutation({
    mutationFn: ({ userId, role }: { userId: string; role: Member["role"] }) =>
      call(
        apiClient.PATCH("/api/v1/orgs/{workspace_id}/members/{user_id}", {
          params: { path: { workspace_id: workspaceId, user_id: userId } },
          body: { role },
        }),
      ),
    onSuccess: changed,
  });
}

export function useRemoveMember(workspaceId: string) {
  const changed = useMembersChanged(workspaceId);
  return useMutation({
    mutationFn: (userId: string) =>
      call(
        apiClient.DELETE("/api/v1/orgs/{workspace_id}/members/{user_id}", {
          params: { path: { workspace_id: workspaceId, user_id: userId } },
        }),
      ),
    onSuccess: changed,
  });
}

export function useInvitations(workspaceId: string) {
  return useQuery({
    queryKey: ["invitations", workspaceId],
    queryFn: () =>
      call(apiClient.GET("/api/v1/orgs/{workspace_id}/invitations", inWorkspace(workspaceId))),
  });
}

/** Invites an address, or sends its open invitation again with a new link. */
export function useInvite(workspaceId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["InvitationIn"]) =>
      call(
        apiClient.POST("/api/v1/orgs/{workspace_id}/invitations", {
          ...inWorkspace(workspaceId),
          body,
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: ["invitations", workspaceId] }),
  });
}

export function useRevokeInvitation(workspaceId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (invitationId: string) =>
      call(
        apiClient.DELETE("/api/v1/orgs/{workspace_id}/invitations/{invitation_id}", {
          params: { path: { workspace_id: workspaceId, invitation_id: invitationId } },
        }),
      ),
    onSettled: () => client.invalidateQueries({ queryKey: ["invitations", workspaceId] }),
  });
}

/**
 * What the emailed link invites the signed-in user to. The token is returned with it, so joining
 * always uses the invitation that was shown, even if the URL fragment changed since.
 */
export function useInvitationPreview(readToken: () => string, enabled: boolean) {
  return useQuery({
    queryKey: ["invitation"],
    queryFn: async () => {
      const token = readToken();
      const preview = await call(
        apiClient.POST("/api/v1/invitations/preview", { body: { token } }),
      );
      return { ...preview, token };
    },
    enabled,
    retry: false,
    staleTime: 0,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
}

export function useAcceptInvitation() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (token: string) =>
      call(apiClient.POST("/api/v1/invitations/accept", { body: { token } })),
    onSuccess: () => client.invalidateQueries({ queryKey: ["workspaces"] }),
  });
}

export function useCreateWorkspace() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => call(apiClient.POST("/api/v1/orgs", { body: { name } })),
    onSuccess: () => client.invalidateQueries({ queryKey: ["workspaces"] }),
  });
}

export function useProjects(workspaceId: string) {
  return useQuery({
    queryKey: ["projects", workspaceId],
    queryFn: () =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/projects", {
          params: { path: { workspace_id: workspaceId } },
        }),
      ),
  });
}

export function useCreateProject(workspaceId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["ProjectIn"]) =>
      call(
        apiClient.POST("/api/v1/orgs/{workspace_id}/projects", {
          params: { path: { workspace_id: workspaceId } },
          body,
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: ["projects", workspaceId] }),
  });
}

export function useProject(workspaceId: string, projectId: string) {
  return useQuery({
    queryKey: ["project", workspaceId, projectId],
    // While its latest analysis is pending, check back so the page settles by itself.
    refetchInterval: (query) =>
      query.state.data?.latest_snapshot?.status === "pending" ? 3000 : false,
    queryFn: () =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/projects/{project_id}", {
          params: { path: { workspace_id: workspaceId, project_id: projectId } },
        }),
      ),
  });
}

export function useSnapshots(workspaceId: string, projectId: string) {
  return useInfiniteQuery({
    queryKey: ["snapshots", workspaceId, projectId],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/projects/{project_id}/snapshots", {
          params: {
            path: { workspace_id: workspaceId, project_id: projectId },
            query: { limit: 20, cursor: pageParam },
          },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor,
  });
}

export function useActivity(workspaceId: string, projectId: string) {
  return useInfiniteQuery({
    queryKey: ["activity", workspaceId, projectId],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/projects/{project_id}/activity", {
          params: {
            path: { workspace_id: workspaceId, project_id: projectId },
            query: { limit: 20, cursor: pageParam },
          },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor,
  });
}

// ---------------------------------------------------------------- jobs

export function useJob(workspaceId: string, jobId: string | null) {
  return useQuery({
    queryKey: ["job", workspaceId, jobId],
    enabled: jobId !== null,
    queryFn: () =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/jobs/{job_id}", {
          params: { path: { workspace_id: workspaceId, job_id: jobId ?? "" } },
        }),
      ),
    // Poll while the job runs, slower as it goes on; stop once it has finished.
    refetchInterval: (query) => {
      const job = query.state.data;
      if (job && TERMINAL_JOBS.has(job.status)) return false;
      return Math.min(1000 + query.state.dataUpdateCount * 250, 5000);
    },
  });
}

export function isTerminal(job: Job): boolean {
  return TERMINAL_JOBS.has(job.status);
}

export function useJobAction(workspaceId: string, action: "retry" | "cancel") {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (jobId: string) =>
      call(
        action === "retry"
          ? apiClient.POST("/api/v1/orgs/{workspace_id}/jobs/{job_id}/retry", {
              params: { path: { workspace_id: workspaceId, job_id: jobId } },
            })
          : apiClient.POST("/api/v1/orgs/{workspace_id}/jobs/{job_id}/cancel", {
              params: { path: { workspace_id: workspaceId, job_id: jobId } },
            }),
      ),
    onSuccess: (job) => client.setQueryData(["job", workspaceId, job.id], job),
  });
}

// ---------------------------------------------------------------- snapshots

type SnapshotPath = { workspace_id: string; snapshot_id: string };

export function useSnapshot(workspaceId: string, snapshotId: string) {
  return useQuery({
    queryKey: ["snapshot", workspaceId, snapshotId],
    queryFn: () =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/snapshots/{snapshot_id}", {
          params: { path: { workspace_id: workspaceId, snapshot_id: snapshotId } },
        }),
      ),
  });
}

export function useTree(path: SnapshotPath, folder: string, enabled = true) {
  return useInfiniteQuery({
    queryKey: ["tree", path.workspace_id, path.snapshot_id, folder],
    enabled,
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/snapshots/{snapshot_id}/tree", {
          params: { path, query: { path: folder, limit: 100, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor,
    staleTime: Infinity, // snapshots never change
  });
}

export function useFile(path: SnapshotPath, fileId: string | null) {
  return useQuery({
    queryKey: ["file", path.workspace_id, path.snapshot_id, fileId],
    enabled: fileId !== null,
    queryFn: () =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/snapshots/{snapshot_id}/files/{file_id}", {
          params: { path: { ...path, file_id: fileId ?? "" } },
        }),
      ),
    staleTime: Infinity,
  });
}

export function useFileContent(path: SnapshotPath, fileId: string | null) {
  return useQuery({
    queryKey: ["content", path.workspace_id, path.snapshot_id, fileId],
    enabled: fileId !== null,
    queryFn: () =>
      call(
        apiClient.GET(
          "/api/v1/orgs/{workspace_id}/snapshots/{snapshot_id}/files/{file_id}/content",
          { params: { path: { ...path, file_id: fileId ?? "" } } },
        ),
      ),
    staleTime: Infinity,
  });
}

export interface SymbolQuery {
  q: string;
  kind: string;
  language: string;
  exported: "" | "true" | "false";
}

type SymbolKind = NonNullable<
  NonNullable<
    NonNullable<
      import("./schema").paths["/api/v1/orgs/{workspace_id}/snapshots/{snapshot_id}/symbols"]["get"]["parameters"]["query"]
    >["kind"]
  >
>[number];

export function useSymbolSearch(path: SnapshotPath, filters: SymbolQuery) {
  return useInfiniteQuery({
    queryKey: ["symbols", path.workspace_id, path.snapshot_id, filters],
    initialPageParam: null as string | null,
    placeholderData: keepPreviousData,
    queryFn: ({ pageParam }) =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/snapshots/{snapshot_id}/symbols", {
          params: {
            path,
            query: {
              q: filters.q || undefined,
              kind: filters.kind ? [filters.kind as SymbolKind] : undefined,
              language: filters.language || undefined,
              exported: filters.exported === "" ? undefined : filters.exported === "true",
              limit: 50,
              cursor: pageParam,
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor,
    staleTime: Infinity,
  });
}

export function useSymbol(path: SnapshotPath, symbolId: string | null) {
  return useQuery({
    queryKey: ["symbol", path.workspace_id, path.snapshot_id, symbolId],
    enabled: symbolId !== null,
    queryFn: () =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/snapshots/{snapshot_id}/symbols/{symbol_id}", {
          params: { path: { ...path, symbol_id: symbolId ?? "" } },
        }),
      ),
    staleTime: Infinity,
  });
}

export function useDiagnostics(path: SnapshotPath, severity: "" | "error" | "warning" | "info") {
  return useInfiniteQuery({
    queryKey: ["diagnostics", path.workspace_id, path.snapshot_id, severity],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/snapshots/{snapshot_id}/diagnostics", {
          params: {
            path,
            query: { severity: severity || undefined, limit: 100, cursor: pageParam },
          },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor,
    staleTime: Infinity,
  });
}

export interface GraphQuery {
  level: "directory" | "file";
  focus: string | null;
  depth: number;
  includeExternal: boolean;
}

export function useGraph(path: SnapshotPath, query: GraphQuery) {
  return useQuery({
    queryKey: ["graph", path.workspace_id, path.snapshot_id, query],
    placeholderData: keepPreviousData,
    queryFn: () =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/snapshots/{snapshot_id}/graph", {
          params: {
            path,
            query: {
              level: query.level,
              focus: query.focus ?? undefined,
              depth: query.focus ? query.depth : undefined,
              include_external: query.includeExternal,
            },
          },
        }),
      ),
    staleTime: Infinity,
  });
}

export function useImpact(path: SnapshotPath, fileId: string | null, depth: number) {
  return useQuery({
    queryKey: ["impact", path.workspace_id, path.snapshot_id, fileId, depth],
    enabled: fileId !== null,
    queryFn: () =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/snapshots/{snapshot_id}/impact", {
          params: { path, query: { file: fileId ? [fileId] : undefined, depth } },
        }),
      ),
    staleTime: Infinity,
  });
}

// ---------------------------------------------------------------- documents

export type DocumentSummary = Schemas["DocumentSummaryOut"];
export type DocumentDetail = Schemas["DocumentOut"];
export type DocumentRequest = Schemas["DocumentRequestOut"];

export function useDocuments(path: SnapshotPath) {
  return useQuery({
    queryKey: ["documents", path.workspace_id, path.snapshot_id],
    queryFn: () =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/snapshots/{snapshot_id}/documents", {
          params: { path },
        }),
      ),
  });
}

export function useDocument(workspaceId: string, documentId: string | null) {
  return useQuery({
    queryKey: ["document", workspaceId, documentId],
    enabled: documentId !== null,
    queryFn: () =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/documents/{document_id}", {
          params: { path: { workspace_id: workspaceId, document_id: documentId ?? "" } },
        }),
      ),
    staleTime: Infinity, // documents are written once
  });
}

export function useRequestDocument(path: SnapshotPath) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () =>
      call(
        apiClient.POST("/api/v1/orgs/{workspace_id}/snapshots/{snapshot_id}/documents", {
          params: { path },
        }),
      ),
    onSuccess: () =>
      client.invalidateQueries({
        queryKey: ["documents", path.workspace_id, path.snapshot_id],
      }),
  });
}

export function exportUrl(workspaceId: string, documentId: string, format: "md" | "json"): string {
  return `/api/v1/orgs/${workspaceId}/documents/${documentId}/export?format=${format}`;
}

// ---------------------------------------------------------------- AI explanations (optional)

export type AiStatus = Schemas["AiStatusOut"];

export function useAiStatus(workspaceId: string) {
  return useQuery({
    queryKey: ["ai", workspaceId],
    queryFn: () =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/ai", {
          params: { path: { workspace_id: workspaceId } },
        }),
      ),
  });
}

export function useUpdateAi(workspaceId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["AiSettingsIn"]) =>
      call(
        apiClient.PUT("/api/v1/orgs/{workspace_id}/ai", {
          params: { path: { workspace_id: workspaceId } },
          body,
        }),
      ),
    onSuccess: (status) => client.setQueryData(["ai", workspaceId], status),
  });
}

export function useRequestExplanation(path: SnapshotPath, fileId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () =>
      call(
        apiClient.POST(
          "/api/v1/orgs/{workspace_id}/snapshots/{snapshot_id}/files/{file_id}/explanations",
          { params: { path: { ...path, file_id: fileId } } },
        ),
      ),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["ai", path.workspace_id] });
      void client.invalidateQueries({
        queryKey: ["documents", path.workspace_id, path.snapshot_id],
      });
    },
  });
}

// ---------------------------------------------------------------- GitHub (optional integration)

export type GitHubStatus = Schemas["GitHubStatusOut"];
export type GitHubConnection = Schemas["ConnectionOut"];
export type PullRequest = Schemas["PullRequestOut"];

type ProjectPath = { workspace_id: string; project_id: string };

export function useGitHub(workspaceId: string) {
  return useQuery({
    queryKey: ["github", workspaceId],
    queryFn: () =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/github", {
          params: { path: { workspace_id: workspaceId } },
        }),
      ),
  });
}

export function useLinkGitHub(workspaceId: string) {
  return useMutation({
    mutationFn: () =>
      call(
        apiClient.POST("/api/v1/orgs/{workspace_id}/github/link", {
          params: { path: { workspace_id: workspaceId } },
        }),
      ),
  });
}

export function useUnlinkInstallation(workspaceId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (installationId: string) =>
      call(
        apiClient.DELETE("/api/v1/orgs/{workspace_id}/github/installations/{installation_id}", {
          params: { path: { workspace_id: workspaceId, installation_id: installationId } },
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: ["github", workspaceId] }),
  });
}

export function useRepositories(workspaceId: string, installationId: string | null) {
  return useQuery({
    queryKey: ["github-repositories", workspaceId, installationId],
    enabled: installationId !== null,
    queryFn: () =>
      call(
        apiClient.GET(
          "/api/v1/orgs/{workspace_id}/github/installations/{installation_id}/repositories",
          {
            params: { path: { workspace_id: workspaceId, installation_id: installationId ?? "" } },
          },
        ),
      ),
  });
}

export function useProjectGitHub(path: ProjectPath) {
  return useQuery({
    queryKey: ["project-github", path.workspace_id, path.project_id],
    queryFn: () =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/projects/{project_id}/github", {
          params: { path },
        }),
      ),
    // Poll while an import is queued or running.
    refetchInterval: (query) => {
      const status = query.state.data?.connection?.last_sync_status;
      return status === "queued" || status === "syncing" ? 3000 : false;
    },
  });
}

function useInvalidateProject(path: ProjectPath) {
  const client = useQueryClient();
  return () => {
    void client.invalidateQueries({
      queryKey: ["project-github", path.workspace_id, path.project_id],
    });
    void client.invalidateQueries({ queryKey: ["project", path.workspace_id, path.project_id] });
    void client.invalidateQueries({
      queryKey: ["pull-requests", path.workspace_id, path.project_id],
    });
  };
}

export function useConnectRepository(path: ProjectPath) {
  const invalidate = useInvalidateProject(path);
  return useMutation({
    mutationFn: (body: Schemas["ConnectIn"]) =>
      call(
        apiClient.PUT("/api/v1/orgs/{workspace_id}/projects/{project_id}/github", {
          params: { path },
          body,
        }),
      ),
    onSuccess: invalidate,
  });
}

export function useUpdateConnection(path: ProjectPath) {
  const invalidate = useInvalidateProject(path);
  return useMutation({
    mutationFn: (body: Schemas["ConnectionUpdateIn"]) =>
      call(
        apiClient.PATCH("/api/v1/orgs/{workspace_id}/projects/{project_id}/github", {
          params: { path },
          body,
        }),
      ),
    onSuccess: invalidate,
  });
}

export function useDisconnectRepository(path: ProjectPath) {
  const invalidate = useInvalidateProject(path);
  return useMutation({
    mutationFn: () =>
      call(
        apiClient.DELETE("/api/v1/orgs/{workspace_id}/projects/{project_id}/github", {
          params: { path },
        }),
      ),
    onSuccess: invalidate,
  });
}

export function useSyncRepository(path: ProjectPath) {
  const invalidate = useInvalidateProject(path);
  return useMutation({
    mutationFn: () =>
      call(
        apiClient.POST("/api/v1/orgs/{workspace_id}/projects/{project_id}/github/sync", {
          params: { path },
        }),
      ),
    onSuccess: invalidate,
  });
}

export function usePullRequests(path: ProjectPath, enabled = true) {
  return useQuery({
    queryKey: ["pull-requests", path.workspace_id, path.project_id],
    enabled,
    queryFn: () =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/projects/{project_id}/pull-requests", {
          params: { path },
        }),
      ),
  });
}

export function usePullRequest(path: ProjectPath, number: number) {
  return useQuery({
    queryKey: ["pull-request", path.workspace_id, path.project_id, number],
    queryFn: () =>
      call(
        apiClient.GET("/api/v1/orgs/{workspace_id}/projects/{project_id}/pull-requests/{number}", {
          params: { path: { ...path, number } },
        }),
      ),
    // Poll until the head commit's analysis is ready (or failed).
    refetchInterval: (query) => {
      const data = query.state.data;
      if (!data || data.impact_ready || data.pull_request.status === "failed") return false;
      if (data.snapshot_status === "failed") return false;
      return 3000;
    },
  });
}

export function useAnalyzePullRequest(path: ProjectPath) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (number: number) =>
      call(
        apiClient.POST(
          "/api/v1/orgs/{workspace_id}/projects/{project_id}/pull-requests/{number}/analyze",
          { params: { path: { ...path, number } } },
        ),
      ),
    onSuccess: () =>
      client.invalidateQueries({ queryKey: ["pull-requests", path.workspace_id, path.project_id] }),
  });
}
