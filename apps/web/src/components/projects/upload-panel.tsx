"use client";

import { FileArchive, Upload } from "lucide-react";
import Link from "next/link";
import { type ChangeEvent, type DragEvent, useId, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/components/ui/cn";
import { ProgressBar } from "@/components/ui/progress";
import { checkArchive, uploadArchive, type UploadAccepted } from "@/lib/api/upload";
import { formatBytes } from "@/lib/format";
import { describeError } from "@/lib/messages";

import { JobProgress } from "./job-progress";

type State =
  | { phase: "idle"; problem: string | null }
  | { phase: "uploading"; file: File; fraction: number; abort: () => void }
  | { phase: "accepted"; result: UploadAccepted };

export function UploadPanel({
  workspaceId,
  projectId,
}: {
  workspaceId: string;
  projectId: string;
}) {
  const inputId = useId();
  const hintId = useId();
  const input = useRef<HTMLInputElement>(null);
  const [state, setState] = useState<State>({ phase: "idle", problem: null });
  const [dragging, setDragging] = useState(false);

  async function start(file: File) {
    const problem = await checkArchive(file);
    if (problem) {
      setState({ phase: "idle", problem });
      return;
    }
    const upload = uploadArchive(workspaceId, projectId, file, (fraction) =>
      setState((current) => (current.phase === "uploading" ? { ...current, fraction } : current)),
    );
    setState({ phase: "uploading", file, fraction: 0, abort: upload.abort });
    try {
      setState({ phase: "accepted", result: await upload.promise });
    } catch (error) {
      setState({ phase: "idle", problem: describeError(error) });
    }
  }

  function chosen(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (file) void start(file);
  }

  function dropped(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    const file = event.dataTransfer.files[0];
    if (file && state.phase !== "uploading") void start(file);
  }

  if (state.phase === "accepted") {
    const { result } = state;
    return (
      <div className="flex flex-col gap-4">
        <p className="text-sm">
          <span className="font-medium">{result.upload.original_filename}</span> was accepted (
          {formatBytes(result.upload.size_bytes)}).
          {result.identical_snapshot_id && (
            <>
              {" "}
              An earlier analysis of the same content exists:{" "}
              <Link
                className="text-indigo-700 underline dark:text-indigo-300"
                href={`/w/${workspaceId}/p/${projectId}/s/${result.identical_snapshot_id}`}
              >
                view it
              </Link>
              .
            </>
          )}
        </p>
        <JobProgress
          workspaceId={workspaceId}
          projectId={projectId}
          jobId={result.job.id}
          canWrite
        />
        <div>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setState({ phase: "idle", problem: null })}
          >
            Upload another archive
          </Button>
        </div>
      </div>
    );
  }

  if (state.phase === "uploading") {
    return (
      <div className="flex flex-col gap-3">
        <p className="text-sm">
          Uploading <span className="font-medium">{state.file.name}</span> (
          {formatBytes(state.file.size)})
        </p>
        <ProgressBar value={state.fraction * 100} label="Upload progress" />
        <div>
          <Button variant="ghost" size="sm" onClick={state.abort}>
            Cancel upload
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={dropped}
        className={cn(
          "flex flex-col items-center gap-3 rounded-lg border-2 border-dashed px-6 py-8 text-center",
          dragging
            ? "border-indigo-500 bg-indigo-50 dark:bg-indigo-950"
            : "border-slate-300 dark:border-slate-700",
        )}
      >
        <FileArchive aria-hidden className="size-8 text-slate-400" />
        <p className="text-sm">Drop a ZIP archive of your repository here, or</p>
        <input
          ref={input}
          id={inputId}
          type="file"
          accept=".zip,application/zip"
          className="sr-only"
          aria-describedby={hintId}
          onChange={chosen}
        />
        <Button onClick={() => input.current?.click()}>
          <Upload aria-hidden className="size-4" />
          Choose a ZIP archive
        </Button>
        <label htmlFor={inputId} className="sr-only">
          ZIP archive
        </label>
        <p id={hintId} className="text-xs text-slate-600 dark:text-slate-400">
          Up to 50 MiB. Python, JavaScript and TypeScript are analyzed; the code is never run.
        </p>
      </div>
      {state.problem && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-400">
          {state.problem}
        </p>
      )}
    </div>
  );
}
