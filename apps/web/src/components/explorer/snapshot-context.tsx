"use client";

import { useSnapshot } from "@/lib/api/queries";
import { useRouteIds } from "@/lib/workspace";

/** The snapshot under exploration: its IDs, API path parameters and URL prefix. */
export function useExplorer() {
  const { workspaceId, projectId, snapshotId } = useRouteIds();
  const snapshot = useSnapshot(workspaceId, snapshotId);
  return {
    workspaceId,
    projectId,
    snapshotId,
    path: { workspace_id: workspaceId, snapshot_id: snapshotId },
    base: `/w/${workspaceId}/p/${projectId}/s/${snapshotId}`,
    snapshot,
  };
}

export function fileHref(base: string, fileId: string, lines?: string): string {
  const query = new URLSearchParams({ file: fileId });
  if (lines) query.set("lines", lines);
  return `${base}/files?${query.toString()}`;
}

export function symbolHref(base: string, symbolId: string): string {
  return `${base}/symbols?symbol=${encodeURIComponent(symbolId)}`;
}
