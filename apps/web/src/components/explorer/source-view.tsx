"use client";

import { useEffect, useRef } from "react";

import { ErrorState, LoadingState, Notice } from "@/components/ui/states";
import { useFileContent } from "@/lib/api/queries";
import { revealHidden } from "@/lib/format";

const REASONS: Record<string, string> = {
  not_stored: "The text of this file isn't stored.",
  skipped_size: "The file is too large to be parsed, so its text isn't stored.",
  skipped_binary: "The file contains binary data.",
  skipped_unsupported:
    "Only parsed files (Python, JavaScript and TypeScript) are stored for viewing.",
  skipped_ignored:
    "The file is in a dependency or build folder, or looks generated, so it wasn't parsed.",
  skipped_not_regular: "This entry is a link or another special entry, so it has no content.",
  decode_error: "The file isn't valid text in its encoding.",
};

export function parseLines(value: string | null): [number, number] | null {
  const match = value?.match(/^(\d+)(?:-(\d+))?$/);
  if (!match) return null;
  const start = Number(match[1]);
  const end = Number(match[2] ?? match[1]);
  return start > 0 && end >= start ? [start, end] : null;
}

/** The file's text with line numbers; a line range from the URL is highlighted and shown. */
export function SourceView({
  path,
  fileId,
  lines,
  onSelectLine,
}: {
  path: { workspace_id: string; snapshot_id: string };
  fileId: string;
  lines: [number, number] | null;
  onSelectLine: (line: number) => void;
}) {
  const content = useFileContent(path, fileId);
  const container = useRef<HTMLOListElement>(null);
  const first = lines?.[0];

  useEffect(() => {
    if (!first || !content.data?.available) return;
    container.current
      ?.querySelector(`[data-line="${first}"]`)
      ?.scrollIntoView({ block: "center", behavior: "auto" });
  }, [first, content.data]);

  if (content.isPending) return <LoadingState label="Loading the source…" />;
  if (content.isError)
    return <ErrorState error={content.error} onRetry={() => content.refetch()} />;
  if (!content.data.available || content.data.text === null) {
    return (
      <Notice>
        {REASONS[content.data.reason ?? ""] ?? "The text of this file isn't available."}
      </Notice>
    );
  }
  const text = content.data.text.endsWith("\n")
    ? content.data.text.slice(0, -1)
    : content.data.text;
  const rows = text.split("\n");

  return (
    <div className="max-h-[70vh] overflow-auto rounded-md border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-950">
      <ol
        ref={container}
        aria-label={`Source of ${revealHidden(content.data.path)}`}
        className="min-w-max py-2 font-mono text-[13px] leading-5"
        onClick={(event) => {
          const line = (event.target as HTMLElement).closest<HTMLElement>("[data-number]")?.dataset
            .number;
          if (line) onSelectLine(Number(line));
        }}
      >
        {rows.map((row, index) => {
          const number = index + 1;
          const highlighted = lines !== null && number >= lines[0] && number <= lines[1];
          return (
            <li
              key={number}
              data-line={number}
              className={highlighted ? "bg-amber-100 dark:bg-amber-900/40" : undefined}
            >
              <span
                data-number={number}
                aria-hidden
                className="inline-block w-14 cursor-pointer pr-4 text-right text-slate-500 select-none hover:text-slate-900 dark:hover:text-slate-200"
              >
                {number}
              </span>
              <code className="whitespace-pre pr-4">{row || " "}</code>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
