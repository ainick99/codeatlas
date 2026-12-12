"use client";

import { FolderGit2, Plus, Settings } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { CreateProjectDialog } from "@/components/projects/create-project-dialog";
import { StatusBadge } from "@/components/ui/badge";
import { Button, ButtonLink } from "@/components/ui/button";
import { EmptyState, ErrorState, LoadingState, PermissionNotice } from "@/components/ui/states";
import { useProjects } from "@/lib/api/queries";
import { formatDate, plural } from "@/lib/format";
import { canWrite, useCurrentWorkspace } from "@/lib/workspace";

export default function ProjectsPage() {
  const { workspaceId, workspace, workspaces } = useCurrentWorkspace();
  const projects = useProjects(workspaceId);
  const [creating, setCreating] = useState(false);
  const writable = canWrite(workspace?.role);

  if (workspaces.data && !workspace) {
    return (
      <EmptyState title="Workspace not found">
        It doesn&apos;t exist, or you&apos;re not a member. Choose another workspace above.
      </EmptyState>
    );
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm text-slate-600 dark:text-slate-400">
            {workspace?.name ?? "Workspace"}
          </p>
          <h1 className="text-2xl font-semibold tracking-tight">Projects</h1>
        </div>
        <div className="flex flex-wrap gap-2">
          <ButtonLink variant="secondary" href={`/w/${workspaceId}/settings`}>
            <Settings aria-hidden className="size-4" />
            Settings
          </ButtonLink>
          {writable && (
            <Button onClick={() => setCreating(true)}>
              <Plus aria-hidden className="size-4" />
              New project
            </Button>
          )}
        </div>
      </div>

      {workspace && !writable && (
        <PermissionNotice>
          As a viewer you can explore this workspace&apos;s projects, but not create or change them.
        </PermissionNotice>
      )}

      {projects.isPending && <LoadingState label="Loading projects…" />}
      {projects.isError && <ErrorState error={projects.error} onRetry={() => projects.refetch()} />}
      {projects.data && projects.data.length === 0 && (
        <EmptyState
          title="No projects yet"
          icon={<FolderGit2 className="size-8" />}
          action={
            writable && (
              <Button onClick={() => setCreating(true)}>
                <Plus aria-hidden className="size-4" />
                Create your first project
              </Button>
            )
          }
        >
          A project holds a repository you upload as a ZIP archive, and every analysis of it.
        </EmptyState>
      )}
      {projects.data && projects.data.length > 0 && (
        <ul className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {projects.data.map((project) => {
            const snapshot = project.latest_snapshot;
            const stats = snapshot?.stats as { files?: number; symbols?: number } | undefined;
            return (
              <li key={project.id}>
                <Link
                  href={`/w/${workspaceId}/p/${project.id}`}
                  className="flex h-full flex-col gap-2 rounded-lg border border-slate-200 bg-white p-4 transition-colors hover:border-indigo-400 focus-visible:outline-2 focus-visible:outline-indigo-600 dark:border-slate-800 dark:bg-slate-900 dark:hover:border-indigo-500"
                >
                  <span className="flex items-start justify-between gap-2">
                    <span className="font-semibold">{project.name}</span>
                    {snapshot ? (
                      <StatusBadge status={snapshot.status} />
                    ) : (
                      <StatusBadge status="no analysis" />
                    )}
                  </span>
                  {project.description && (
                    <span className="line-clamp-2 text-sm text-slate-600 dark:text-slate-400">
                      {project.description}
                    </span>
                  )}
                  <span className="mt-auto text-xs text-slate-600 dark:text-slate-400">
                    {stats?.files !== undefined
                      ? `${plural(stats.files, "file")} · ${plural(stats.symbols ?? 0, "symbol")} · `
                      : ""}
                    Updated {formatDate(project.updated_at)}
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
      <CreateProjectDialog
        workspaceId={workspaceId}
        open={creating}
        onClose={() => setCreating(false)}
      />
    </div>
  );
}
