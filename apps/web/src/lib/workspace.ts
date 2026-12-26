"use client";

import { useParams } from "next/navigation";

import { useWorkspaces, type Workspace } from "./api/queries";

export type Role = Workspace["role"];

/** Display only: the API enforces every permission itself. */
export function canWrite(role: Role | undefined): boolean {
  return role === "owner" || role === "admin" || role === "member";
}

export function canManageMembers(role: Role | undefined): boolean {
  return role === "owner" || role === "admin";
}

export function useRouteIds() {
  const params = useParams<{ workspaceId?: string; projectId?: string; snapshotId?: string }>();
  return {
    workspaceId: params.workspaceId ?? "",
    projectId: params.projectId ?? "",
    snapshotId: params.snapshotId ?? "",
  };
}

export function useCurrentWorkspace() {
  const { workspaceId } = useRouteIds();
  const workspaces = useWorkspaces();
  const workspace = workspaces.data?.find((item) => item.id === workspaceId);
  return { workspaceId, workspace, workspaces };
}
