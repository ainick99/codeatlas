"use client";

import { FileText, Sparkles } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useState } from "react";

import { FormError } from "@/components/auth/auth-layout";
import { type DocumentContent, DocumentView } from "@/components/documents/document-view";
import { JobStatus } from "@/components/documents/job-status";
import { useExplorer } from "@/components/explorer/snapshot-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cn } from "@/components/ui/cn";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import {
  type DocumentSummary,
  exportUrl,
  useDocument,
  useDocuments,
  useRequestDocument,
} from "@/lib/api/queries";
import { formatDate, revealHidden } from "@/lib/format";
import { describeError } from "@/lib/messages";
import { canWrite, useCurrentWorkspace } from "@/lib/workspace";

function Generate({ onReady }: { onReady: () => void }) {
  const { path, workspaceId } = useExplorer();
  const { workspace } = useCurrentWorkspace();
  const request = useRequestDocument(path);
  const [jobId, setJobId] = useState<string | null>(null);

  if (!canWrite(workspace?.role)) {
    return (
      <EmptyState title="No documentation yet" icon={<FileText className="size-8" />}>
        A member of the workspace can generate it from this analysis.
      </EmptyState>
    );
  }
  return (
    <EmptyState
      title="Generate the documentation"
      icon={<FileText className="size-8" />}
      action={
        jobId ? (
          <JobStatus workspaceId={workspaceId} jobId={jobId} onDone={onReady} />
        ) : (
          <div className="flex flex-col items-center gap-2">
            <Button
              disabled={request.isPending}
              onClick={() =>
                request.mutate(undefined, {
                  onSuccess: (result) => (result.job ? setJobId(result.job.id) : onReady()),
                })
              }
            >
              Generate documentation
            </Button>
            {request.isError && <FormError message={describeError(request.error)} />}
          </div>
        )
      }
    >
      A technical overview built only from this analysis: project summary, module inventory,
      dependencies, symbols, diagnostics and known limitations. No AI is involved.
    </EmptyState>
  );
}

function DocumentList({
  items,
  selected,
  href,
}: {
  items: DocumentSummary[];
  selected: string | null;
  href: (id: string) => string;
}) {
  return (
    <nav aria-label="Documents">
      <ul className="flex flex-col gap-1">
        {items.map((item) => {
          const ai = item.kind === "ai_explanation";
          return (
            <li key={item.id}>
              <Link
                href={href(item.id)}
                aria-current={item.id === selected ? "page" : undefined}
                className={cn(
                  "flex flex-col gap-1 rounded-md px-3 py-2 text-sm hover:bg-slate-100 dark:hover:bg-slate-800",
                  item.id === selected && "bg-indigo-50 dark:bg-indigo-950",
                )}
              >
                <span className="flex items-center gap-2 font-medium break-words">
                  {ai ? (
                    <Sparkles aria-hidden className="size-4 shrink-0 text-violet-600" />
                  ) : (
                    <FileText aria-hidden className="size-4 shrink-0 text-slate-500" />
                  )}
                  {revealHidden(item.title)}
                </span>
                <span className="flex items-center gap-2 text-xs text-slate-600 dark:text-slate-400">
                  {ai ? <Badge tone="warning">AI-generated</Badge> : <Badge>From the index</Badge>}
                  {formatDate(item.created_at)}
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

function Viewer({ documentId }: { documentId: string }) {
  const { workspaceId, base } = useExplorer();
  const document = useDocument(workspaceId, documentId);
  const fileLink = useCallback(
    (filePath: string, line: number | null) => {
      const query = new URLSearchParams({ path: filePath });
      if (line) query.set("lines", String(line));
      return `${base}/files?${query.toString()}`;
    },
    [base],
  );
  if (document.isPending) return <LoadingState label="Loading the document…" />;
  if (document.isError)
    return <ErrorState error={document.error} onRetry={() => document.refetch()} />;
  return (
    <DocumentView
      content={document.data.content as unknown as DocumentContent}
      fileLink={fileLink}
      actions={
        <div className="flex gap-2">
          <a
            className="text-sm font-medium text-indigo-700 underline dark:text-indigo-300"
            href={exportUrl(workspaceId, documentId, "md")}
            download
          >
            Markdown
          </a>
          <a
            className="text-sm font-medium text-indigo-700 underline dark:text-indigo-300"
            href={exportUrl(workspaceId, documentId, "json")}
            download
          >
            JSON
          </a>
        </div>
      }
    />
  );
}

function DocsView() {
  const params = useSearchParams();
  const { path, base } = useExplorer();
  const documents = useDocuments(path);

  if (documents.isPending) return <LoadingState label="Loading the documentation…" />;
  if (documents.isError)
    return <ErrorState error={documents.error} onRetry={() => documents.refetch()} />;
  const items = documents.data.items;
  const deterministic = items.find((item) => item.kind === "deterministic");
  const requested = params.get("doc");
  const selected = items.some((item) => item.id === requested)
    ? requested
    : (deterministic?.id ?? items[0]?.id ?? null);

  return (
    <div className="grid gap-5 lg:grid-cols-[16rem_1fr]">
      <Card className="h-fit p-2 lg:sticky lg:top-20">
        {items.length === 0 ? (
          <p className="p-2 text-sm text-slate-600 dark:text-slate-400">No documents yet.</p>
        ) : (
          <DocumentList items={items} selected={selected} href={(id) => `${base}/docs?doc=${id}`} />
        )}
      </Card>
      <Card className="min-w-0">
        {!deterministic && (
          <div className={cn(selected && "mb-6")}>
            <Generate onReady={() => void documents.refetch()} />
          </div>
        )}
        {selected && <Viewer key={selected} documentId={selected} />}
      </Card>
    </div>
  );
}

export default function DocsPage() {
  return (
    <Suspense>
      <DocsView />
    </Suspense>
  );
}
