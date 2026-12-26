"use client";

import { CheckCircle2, CircleAlert, GitPullRequest } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";

import { Caveats } from "@/components/explorer/graph-caveats";
import { fileHref } from "@/components/explorer/snapshot-context";
import { FormError } from "@/components/auth/auth-layout";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ErrorState, LoadingState, Notice, Spinner } from "@/components/ui/states";
import { useAnalyzePullRequest, usePullRequest } from "@/lib/api/queries";
import { plural, revealHidden } from "@/lib/format";
import { describeError } from "@/lib/messages";
import { canWrite, useCurrentWorkspace, useRouteIds } from "@/lib/workspace";

const STATUS: Record<string, string> = {
  added: "added",
  removed: "removed",
  modified: "modified",
  renamed: "renamed",
  copied: "copied",
  changed: "changed",
  unchanged: "unchanged",
};

/** A pull request's changed files and, from its head commit's analysis, what depends on them. */
export default function PullRequestPage() {
  const { workspaceId, projectId } = useRouteIds();
  const number = Number(useParams<{ number: string }>().number);
  const path = { workspace_id: workspaceId, project_id: projectId };
  const { workspace } = useCurrentWorkspace();
  const detail = usePullRequest(path, number);
  const analyze = useAnalyzePullRequest(path);
  const project = `/w/${workspaceId}/p/${projectId}`;

  if (detail.isPending) return <LoadingState label="Loading the pull request…" />;
  if (detail.isError) return <ErrorState error={detail.error} onRetry={() => detail.refetch()} />;
  const data = detail.data;
  const pull = data.pull_request;
  const snapshotBase = pull.snapshot_id ? `${project}/s/${pull.snapshot_id}` : null;
  const failed = pull.status === "failed" || data.snapshot_status === "failed";

  return (
    <div className="flex flex-col gap-6">
      <nav aria-label="Breadcrumb" className="text-sm text-slate-600 dark:text-slate-400">
        <Link href={project} className="underline-offset-2 hover:underline">
          Project
        </Link>{" "}
        / <span aria-current="page">Pull request #{pull.number}</span>
      </nav>
      <div className="flex flex-col gap-2">
        <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
          <GitPullRequest aria-hidden className="size-6 text-slate-500" />
          {revealHidden(pull.title) || "(untitled)"}
          <span className="font-normal text-slate-500">#{pull.number}</span>
        </h1>
        <p className="flex flex-wrap items-center gap-2 text-sm text-slate-600 dark:text-slate-400">
          <Badge>{pull.state}</Badge>
          {pull.author_login && <span>by {pull.author_login}</span>}
          <span>
            <span className="font-mono">{revealHidden(pull.head_ref)}</span> into{" "}
            <span className="font-mono">{revealHidden(pull.base_ref)}</span>
          </span>
          <span>
            head <span className="font-mono">{pull.head_sha.slice(0, 7)}</span>
          </span>
        </p>
      </div>

      {failed ? (
        <Notice tone="warning">
          Analyzing this pull request&apos;s head commit failed
          {pull.error_code ? ` (${pull.error_code.replaceAll("_", " ")})` : ""}.
          {canWrite(workspace?.role) && (
            <Button
              size="sm"
              className="ml-3"
              disabled={analyze.isPending}
              onClick={() => analyze.mutate(number, { onSuccess: () => detail.refetch() })}
            >
              Analyze again
            </Button>
          )}
        </Notice>
      ) : (
        !data.impact_ready && (
          <Notice>
            <span className="inline-flex items-center gap-2">
              <Spinner /> The head commit is being imported and analyzed. This page updates when
              it&apos;s ready.
            </span>
          </Notice>
        )
      )}
      {analyze.isError && <FormError message={describeError(analyze.error)} />}

      <Card aria-labelledby="changed-heading">
        <CardHeader
          id="changed-heading"
          title={`Changed files (${pull.changed_files_total})`}
          description="As GitHub reports them for this pull request."
        />
        <ul className="flex flex-col gap-1 text-sm">
          {data.changed_files.map((file) => (
            <li key={file.path} className="flex flex-wrap items-center gap-2">
              <Badge>{STATUS[file.status] ?? file.status}</Badge>
              <span className="font-mono text-[13px]">{revealHidden(file.path)}</span>
              {file.previous_path && (
                <span className="text-xs text-slate-500">
                  from {revealHidden(file.previous_path)}
                </span>
              )}
            </li>
          ))}
        </ul>
        {data.changed_files_truncated && (
          <p className="mt-2 text-sm text-amber-800 dark:text-amber-200">
            GitHub lists at most 3,000 files; the rest aren&apos;t shown or analyzed.
          </p>
        )}
      </Card>

      {data.impact_ready && snapshotBase && (
        <Card aria-labelledby="impact-heading">
          <div className="flex flex-col gap-4">
            <div className="flex flex-wrap items-center gap-3">
              <h2 id="impact-heading" className="text-base font-semibold">
                These changes affect {plural(data.dependents.length, "other file")}
              </h2>
              {data.completeness === "complete_for_static_imports" ? (
                <Badge tone="success">
                  <CheckCircle2 aria-hidden className="size-3.5" /> complete for static imports
                </Badge>
              ) : (
                <Badge tone="warning">
                  <CircleAlert aria-hidden className="size-3.5" /> may be incomplete
                </Badge>
              )}
            </div>
            <p className="text-sm text-slate-600 dark:text-slate-400">
              Measured on the head commit&apos;s analysis from{" "}
              {plural(data.analyzed_files.length, "changed source file")}, following imports
              backwards. Files the analyzer doesn&apos;t parse (configuration, images) aren&apos;t
              followed.{" "}
              <Link href={snapshotBase} className="text-indigo-700 underline dark:text-indigo-300">
                Explore the head commit
              </Link>
            </p>
            <Caveats items={data.reasons} />
            {data.dependents.length === 0 ? (
              <p className="text-sm text-slate-600 dark:text-slate-400">
                No other file imports the changed files.
              </p>
            ) : (
              <div className="overflow-auto">
                <table className="w-full text-sm">
                  <caption className="sr-only">
                    Files that depend on the changed files, nearest first, with the import chain
                  </caption>
                  <thead className="text-left text-xs text-slate-600 dark:text-slate-400">
                    <tr>
                      <th scope="col" className="pb-2 font-medium">
                        File
                      </th>
                      <th scope="col" className="pb-2 font-medium">
                        Distance
                      </th>
                      <th scope="col" className="pb-2 font-medium">
                        Through
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.dependents.map((dependent) => (
                      <tr
                        key={dependent.file.id}
                        className="border-t border-slate-200 align-top dark:border-slate-800"
                      >
                        <th scope="row" className="py-1.5 pr-4 text-left font-normal">
                          <Link
                            href={fileHref(snapshotBase, dependent.file.id)}
                            className="font-mono text-[13px] text-indigo-700 underline-offset-2 hover:underline dark:text-indigo-300"
                          >
                            {revealHidden(dependent.file.path)}
                          </Link>
                        </th>
                        <td className="py-1.5 pr-4 tabular-nums">{dependent.distance}</td>
                        <td className="py-1.5 font-mono text-xs text-slate-600 dark:text-slate-400">
                          {revealHidden(dependent.via.join(" → "))}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {(data.impact_truncated || data.targets_truncated) && (
              <p className="text-sm text-amber-800 dark:text-amber-200">
                Only part of the impact is shown: the pull request changes too many files to follow
                all of them.
              </p>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}
