"use client";

import { Sparkles } from "lucide-react";
import Link from "next/link";
import { useCallback, useState } from "react";

import { DisclosureDetails, unavailableText } from "@/components/ai/disclosure";
import { JobStatus } from "@/components/documents/job-status";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { Dialog } from "@/components/ui/dialog";
import { FormError } from "@/components/auth/auth-layout";
import { useAiStatus, useRequestExplanation } from "@/lib/api/queries";
import { describeError } from "@/lib/messages";
import { canWrite, useCurrentWorkspace } from "@/lib/workspace";

/**
 * "Explain with AI" for one parsed module. Optional: when AI is unavailable the panel says why
 * and everything else keeps working. Nothing is sent before the person confirms the disclosure.
 */
export function ExplainPanel({
  path,
  base,
  fileId,
  parsed,
}: {
  path: { workspace_id: string; snapshot_id: string };
  base: string;
  fileId: string;
  parsed: boolean;
}) {
  const status = useAiStatus(path.workspace_id);
  const { workspace } = useCurrentWorkspace();
  const request = useRequestExplanation(path, fileId);
  const [confirming, setConfirming] = useState(false);
  const [documentId, setDocumentId] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);

  const send = useCallback(() => {
    request.mutate(undefined, {
      onSuccess: (result) => {
        setConfirming(false);
        if (result.document) setDocumentId(result.document.id);
        else if (result.job) setJobId(result.job.id);
      },
    });
  }, [request]);

  const finished = useCallback(() => {
    // The job stored the explanation; asking again returns it.
    request.mutate(undefined, {
      onSuccess: (result) => result.document && setDocumentId(result.document.id),
    });
  }, [request]);

  if (!status.data) return null;
  const ai = status.data;
  const settingsHref = `/w/${path.workspace_id}/settings`;

  return (
    <Card aria-label="AI explanation">
      <CardHeader
        title="Explain with AI"
        description="Optional. A language model explains this module from its indexed evidence; every statement cites it."
      />
      {!ai.available ? (
        <p className="text-sm text-slate-600 dark:text-slate-400">
          {unavailableText(ai)}{" "}
          {ai.can_manage &&
          (ai.unavailable_reason === "ai_disabled" ||
            ai.unavailable_reason === "disclosure_outdated") ? (
            <Link href={settingsHref} className="text-indigo-700 underline dark:text-indigo-300">
              Review it in workspace settings
            </Link>
          ) : ai.unavailable_reason === "ai_disabled" ? (
            "An owner can turn them on in workspace settings."
          ) : null}
        </p>
      ) : !parsed ? (
        <p className="text-sm text-slate-600 dark:text-slate-400">
          Only files that were parsed can be explained.
        </p>
      ) : !canWrite(workspace?.role) ? (
        <p className="text-sm text-slate-600 dark:text-slate-400">
          Viewers can read explanations; members ask for them.
        </p>
      ) : documentId ? (
        <Link
          href={`${base}/docs?doc=${documentId}`}
          className="inline-flex items-center gap-2 text-sm font-medium text-indigo-700 underline dark:text-indigo-300"
        >
          <Sparkles aria-hidden className="size-4" />
          Read the AI explanation
        </Link>
      ) : jobId ? (
        <JobStatus workspaceId={path.workspace_id} jobId={jobId} onDone={finished} />
      ) : (
        <Button variant="secondary" onClick={() => setConfirming(true)}>
          <Sparkles aria-hidden className="size-4" />
          Explain with AI…
        </Button>
      )}
      {request.isError && !confirming && <FormError message={describeError(request.error)} />}
      <Dialog
        open={confirming}
        onClose={() => setConfirming(false)}
        title="Before anything is sent"
        description={`Explaining this module sends its evidence to ${ai.disclosure.provider}.`}
      >
        <DisclosureDetails status={ai} />
        {request.isError && <FormError message={describeError(request.error)} />}
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="secondary" onClick={() => setConfirming(false)}>
            Cancel
          </Button>
          <Button onClick={send} disabled={request.isPending}>
            Send and explain
          </Button>
        </div>
      </Dialog>
    </Card>
  );
}
