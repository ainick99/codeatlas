"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";

import { ProjectGitHub } from "@/components/github/project-github";
import { MeterList } from "@/components/dashboard/meter-list";
import { StatTiles } from "@/components/dashboard/stat-tiles";
import { UploadPanel } from "@/components/projects/upload-panel";
import { StatusBadge } from "@/components/ui/badge";
import { Button, ButtonLink } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  Notice,
  PermissionNotice,
} from "@/components/ui/states";
import { type Snapshot, useActivity, useProject, useSnapshots } from "@/lib/api/queries";
import { formatDate, plural } from "@/lib/format";
import { EXPLORABLE, ranked, readStats } from "@/lib/stats";
import { canWrite, useCurrentWorkspace, useRouteIds } from "@/lib/workspace";

export default function ProjectPage() {
  const { workspaceId, projectId } = useRouteIds();
  const { workspace } = useCurrentWorkspace();
  const project = useProject(workspaceId, projectId);
  const writable = canWrite(workspace?.role);

  if (project.isPending) return <LoadingState label="Loading the project…" />;
  if (project.isError)
    return <ErrorState error={project.error} onRetry={() => project.refetch()} />;
  const latest = project.data.latest_snapshot;
  const explorable = latest && EXPLORABLE.has(latest.status);
  const base = `/w/${workspaceId}/p/${projectId}`;

  return (
    <div className="flex flex-col gap-6">
      <nav aria-label="Breadcrumb" className="text-sm text-slate-600 dark:text-slate-400">
        <Link href={`/w/${workspaceId}`} className="underline-offset-2 hover:underline">
          Projects
        </Link>{" "}
        / <span aria-current="page">{project.data.name}</span>
      </nav>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{project.data.name}</h1>
          {project.data.description && (
            <p className="mt-1 text-slate-600 dark:text-slate-400">{project.data.description}</p>
          )}
        </div>
        {latest && explorable && (
          <ButtonLink href={`${base}/s/${latest.id}`}>
            Explore the latest analysis
            <ArrowRight aria-hidden className="size-4" />
          </ButtonLink>
        )}
      </div>

      {latest && <LatestAnalysis snapshot={latest} base={base} />}

      <Card aria-labelledby="upload-heading">
        <CardHeader
          id="upload-heading"
          title={latest ? "Analyze a new version" : "Upload the repository"}
          description="Each upload creates a new analysis; earlier ones stay in the history."
        />
        {writable ? (
          <UploadPanel workspaceId={workspaceId} projectId={projectId} />
        ) : (
          <PermissionNotice>
            Viewers can&apos;t upload archives. Ask a member of the workspace.
          </PermissionNotice>
        )}
      </Card>

      <ProjectGitHub
        path={{ workspace_id: workspaceId, project_id: projectId }}
        base={base}
        writable={writable}
      />

      <div className="grid gap-6 lg:grid-cols-2">
        <History workspaceId={workspaceId} projectId={projectId} base={base} />
        <Activity workspaceId={workspaceId} projectId={projectId} />
      </div>
    </div>
  );
}

function LatestAnalysis({ snapshot, base }: { snapshot: Snapshot; base: string }) {
  if (snapshot.status === "pending") {
    return <Notice>An analysis is in progress. This page updates when it finishes.</Notice>;
  }
  if (snapshot.status === "failed") {
    return (
      <Notice tone="warning">
        The latest analysis failed
        {snapshot.error_code ? ` (${snapshot.error_code.replaceAll("_", " ")})` : ""}. Upload the
        archive again, or retry it from the history.
      </Notice>
    );
  }
  const stats = readStats(snapshot.stats);
  const languages = ranked(stats.languages);
  return (
    <Card aria-labelledby="latest-heading">
      <CardHeader
        id="latest-heading"
        title="Latest analysis"
        description={`Finished ${formatDate(snapshot.finished_at)}`}
        action={<StatusBadge status={snapshot.status} />}
      />
      {snapshot.status === "partial" && (
        <div className="mb-4">
          <Notice tone="warning">
            This analysis reached its result limits, so some rows were left out.
          </Notice>
        </div>
      )}
      <StatTiles
        stats={[
          { label: "Files", value: stats.files },
          { label: "Folders", value: stats.directories },
          { label: "Lines of code", value: stats.lines.code },
          { label: "Symbols", value: stats.symbols },
          { label: "Imports", value: stats.edges },
          { label: "Diagnostics", value: stats.diagnostics },
        ]}
      />
      {languages.length > 0 && (
        <div className="mt-6">
          <h3 className="mb-3 text-sm font-semibold">Files by language</h3>
          <MeterList
            label="Files by language"
            unit="file"
            rows={languages.map(([language, files]) => ({
              key: language,
              label: language,
              value: files,
            }))}
          />
        </div>
      )}
      <div className="mt-6">
        <ButtonLink href={`${base}/s/${snapshot.id}`} variant="secondary" size="sm">
          Open the explorer
        </ButtonLink>
      </div>
    </Card>
  );
}

function History({
  workspaceId,
  projectId,
  base,
}: {
  workspaceId: string;
  projectId: string;
  base: string;
}) {
  const snapshots = useSnapshots(workspaceId, projectId);
  const items = snapshots.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <Card aria-labelledby="history-heading">
      <CardHeader id="history-heading" title="Analysis history" />
      {snapshots.isPending && <LoadingState />}
      {snapshots.isError && (
        <ErrorState error={snapshots.error} onRetry={() => snapshots.refetch()} />
      )}
      {snapshots.data && items.length === 0 && (
        <EmptyState title="No analyses yet">Upload a ZIP archive to run the first one.</EmptyState>
      )}
      {items.length > 0 && (
        <ul className="divide-y divide-slate-200 dark:divide-slate-800">
          {items.map((snapshot) => {
            const stats = readStats(snapshot.stats);
            return (
              <li
                key={snapshot.id}
                className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm"
              >
                <span className="flex items-center gap-2">
                  <StatusBadge status={snapshot.status} />
                  <span>{formatDate(snapshot.created_at)}</span>
                </span>
                <span className="flex items-center gap-3 text-slate-600 dark:text-slate-400">
                  {EXPLORABLE.has(snapshot.status) && (
                    <>
                      <span>
                        {plural(stats.files, "file")} · {plural(stats.symbols, "symbol")}
                      </span>
                      <Link
                        href={`${base}/s/${snapshot.id}`}
                        className="font-medium text-indigo-700 underline-offset-2 hover:underline dark:text-indigo-300"
                        aria-label={`Explore the analysis of ${formatDate(snapshot.created_at)}`}
                      >
                        Explore
                      </Link>
                    </>
                  )}
                </span>
              </li>
            );
          })}
        </ul>
      )}
      {snapshots.hasNextPage && (
        <Button
          className="mt-3"
          variant="secondary"
          size="sm"
          onClick={() => snapshots.fetchNextPage()}
        >
          Show older analyses
        </Button>
      )}
    </Card>
  );
}

const ACTIONS: Record<string, string> = {
  "project.created": "Project created",
  "upload.accepted": "Archive uploaded",
  "analysis.succeeded": "Analysis finished",
  "analysis.failed": "Analysis failed",
  "analysis.cancelled": "Analysis cancelled",
  "upload.expired": "Archive deleted after its retention period",
  "project.updated": "Project updated",
};

function Activity({ workspaceId, projectId }: { workspaceId: string; projectId: string }) {
  const activity = useActivity(workspaceId, projectId);
  const events = activity.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <Card aria-labelledby="activity-heading">
      <CardHeader id="activity-heading" title="Activity" />
      {activity.isPending && <LoadingState />}
      {activity.isError && <ErrorState error={activity.error} onRetry={() => activity.refetch()} />}
      {events.length > 0 && (
        <ul className="flex flex-col gap-2.5 text-sm">
          {events.map((event) => (
            <li key={event.id} className="flex flex-wrap justify-between gap-2">
              <span>
                {ACTIONS[event.action] ?? event.action}
                {event.actor_name && (
                  <span className="text-slate-600 dark:text-slate-400"> · {event.actor_name}</span>
                )}
              </span>
              <time dateTime={event.created_at} className="text-slate-600 dark:text-slate-400">
                {formatDate(event.created_at)}
              </time>
            </li>
          ))}
        </ul>
      )}
      {activity.hasNextPage && (
        <Button
          className="mt-3"
          variant="secondary"
          size="sm"
          onClick={() => activity.fetchNextPage()}
        >
          Show more
        </Button>
      )}
    </Card>
  );
}
