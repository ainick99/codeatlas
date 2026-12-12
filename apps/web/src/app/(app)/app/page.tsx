"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";

import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { useWorkspaces } from "@/lib/api/queries";

/** Signed-in home: the first workspace (the personal one comes first). */
export default function AppHome() {
  const router = useRouter();
  const workspaces = useWorkspaces();
  const first = workspaces.data?.[0];

  useEffect(() => {
    if (first) router.replace(`/w/${first.id}`);
  }, [first, router]);

  if (workspaces.isError)
    return <ErrorState error={workspaces.error} onRetry={() => workspaces.refetch()} />;
  if (workspaces.data && !first) {
    return (
      <EmptyState title="No workspaces yet">You aren&apos;t a member of any workspace.</EmptyState>
    );
  }
  return <LoadingState label="Opening your workspace…" />;
}
