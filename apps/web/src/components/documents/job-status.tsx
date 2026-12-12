"use client";

import { CircleAlert } from "lucide-react";
import { useEffect, useRef } from "react";

import { Spinner } from "@/components/ui/states";
import { isTerminal, useJob } from "@/lib/api/queries";

const STAGES: Record<string, string> = {
  queued: "Waiting for a worker",
  generating: "Generating",
  "gathering evidence": "Gathering the evidence",
  "asking the model": "Asking the model",
  "checking the answer": "Checking every statement against its evidence",
};

/** A running job's stage, and what happened when it ends. Calls ``onDone`` once on success. */
export function JobStatus({
  workspaceId,
  jobId,
  onDone,
}: {
  workspaceId: string;
  jobId: string;
  onDone: () => void;
}) {
  const job = useJob(workspaceId, jobId);
  const done = useRef(false);
  const data = job.data;

  useEffect(() => {
    if (data?.status === "succeeded" && !done.current) {
      done.current = true;
      onDone();
    }
  }, [data?.status, onDone]);

  if (!data || !isTerminal(data)) {
    return (
      <p role="status" className="flex items-center gap-2 text-sm">
        <Spinner />
        {STAGES[data?.progress_stage ?? "queued"] ?? "Working"}…
      </p>
    );
  }
  if (data.status === "succeeded") {
    return (
      <p role="status" className="text-sm">
        Done.
      </p>
    );
  }
  return (
    <p role="alert" className="flex items-start gap-2 text-sm text-red-700 dark:text-red-400">
      <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
      <span>
        {data.status === "cancelled" ? "It was cancelled." : (data.error_message ?? "It failed.")}
      </span>
    </p>
  );
}
