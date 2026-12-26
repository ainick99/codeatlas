"use client";

import { useEffect } from "react";

import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { useTree } from "@/lib/api/queries";
import { revealHidden } from "@/lib/format";

/**
 * Finds a file's ID from its path (documents cite paths, which stay the same across analyses),
 * by listing its folder page by page, then hands the ID on.
 */
export function ResolvePath({
  path,
  filePath,
  onResolved,
}: {
  path: { workspace_id: string; snapshot_id: string };
  filePath: string;
  onResolved: (fileId: string) => void;
}) {
  const folder = filePath.includes("/") ? filePath.slice(0, filePath.lastIndexOf("/")) : "";
  const tree = useTree(path, folder);
  const entries = tree.data?.pages.flatMap((page) => page.entries) ?? [];
  const match = entries.find((entry) => entry.kind === "file" && entry.path === filePath);

  useEffect(() => {
    if (match) onResolved(match.id);
    else if (tree.hasNextPage && !tree.isFetchingNextPage) void tree.fetchNextPage();
  }, [match, onResolved, tree]);

  if (tree.isError) {
    return <ErrorState error={tree.error} onRetry={() => tree.refetch()} />;
  }
  if (!match && tree.data && !tree.hasNextPage) {
    return (
      <EmptyState title="File not found">
        <span className="font-mono">{revealHidden(filePath)}</span> isn&apos;t in this analysis.
      </EmptyState>
    );
  }
  return <LoadingState label="Finding the file…" />;
}
