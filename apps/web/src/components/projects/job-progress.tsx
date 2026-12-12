"use client";

import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, XCircle } from "lucide-react";
import { useEffect } from "react";

import { StatusBadge } from "@/components/ui/badge";
import { Button, ButtonLink } from "@/components/ui/button";
import { ProgressBar } from "@/components/ui/progress";
import { ErrorState } from "@/components/ui/states";
import { isTerminal, useJob, useJobAction } from "@/lib/api/queries";

const STAGES: Record<string, string> = {
  queued: "Waiting for a worker",
  starting: "Starting",
  downloading: "Fetching the archive",
  analyzing: "Reading and parsing files",
  saving_results: "Saving results",
  retrying: "Waiting to retry",
  waiting: "Waiting",
};

/** A job's live state: polled while it runs, settled into links or a retry when it ends. */
export function JobProgress({
  workspaceId,
  projectId,
  jobId,
  canWrite,
}: {
  workspaceId: string;
  projectId: string;
  jobId: string;
  canWrite: boolean;
}) {
  const client = useQueryClient();
  const job = useJob(workspaceId, jobId);
  const retry = useJobAction(workspaceId, "retry");
  const cancel = useJobAction(workspaceId, "cancel");
  const finished = job.data ? isTerminal(job.data) : false;

  useEffect(() => {
    if (finished) {
      for (const key of ["project", "snapshots", "activity", "projects"]) {
        void client.invalidateQueries({ queryKey: [key, workspaceId] });
      }
    }
  }, [finished, client, workspaceId]);

  if (job.isError) return <ErrorState error={job.error} onRetry={() => job.refetch()} />;
  if (!job.data) return null;
  const data = job.data;
  const stage = STAGES[data.progress_stage] ?? data.progress_stage.replaceAll("_", " ");

  return (
    <div className="flex flex-col gap-3" aria-live="polite">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <StatusBadge status={data.status} />
        {!finished && <span>{stage}</span>}
        {data.attempts > 1 && (
          <span className="text-slate-600 dark:text-slate-400">
            attempt {data.attempts} of {data.max_attempts}
          </span>
        )}
      </div>
      {!finished && <ProgressBar value={data.progress_percent} label="Analysis progress" />}
      {data.status === "succeeded" && data.snapshot_id && (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <CheckCircle2 aria-hidden className="size-4 text-emerald-600" />
          <span>The analysis finished.</span>
          <ButtonLink href={`/w/${workspaceId}/p/${projectId}/s/${data.snapshot_id}`} size="sm">
            Explore the results
          </ButtonLink>
        </div>
      )}
      {(data.status === "failed" || data.status === "cancelled") && (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <XCircle aria-hidden className="size-4 text-red-600" />
          <span>{data.error_message ?? "The analysis didn't finish."}</span>
          {canWrite && data.status === "failed" && (
            <Button
              size="sm"
              variant="secondary"
              onClick={() => retry.mutate(data.id)}
              disabled={retry.isPending}
            >
              Retry
            </Button>
          )}
        </div>
      )}
      {!finished && canWrite && (
        <div>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => cancel.mutate(data.id)}
            disabled={cancel.isPending || data.cancel_requested}
          >
            {data.cancel_requested ? "Cancelling…" : "Cancel analysis"}
          </Button>
        </div>
      )}
    </div>
  );
}
