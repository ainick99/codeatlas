"use client";

import { ExplainPanel } from "@/components/ai/explain-panel";
import { Crosshair, Network } from "lucide-react";
import Link from "next/link";

import { Badge, StatusBadge } from "@/components/ui/badge";
import { ButtonLink } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ErrorState, LoadingState } from "@/components/ui/states";
import { type Schemas } from "@/lib/api/client";
import { useFile } from "@/lib/api/queries";
import { formatBytes, formatNumber, plural, revealHidden } from "@/lib/format";

import { fileHref, symbolHref } from "./snapshot-context";
import { SourceView } from "./source-view";

type Edge = Schemas["EdgeOut"];

const RESOLUTION_TONES = {
  resolved: "success",
  stdlib: "neutral",
  external: "info",
  unresolved: "warning",
  dynamic: "warning",
} as const;

export function ResolutionBadge({ resolution }: { resolution: string }) {
  return (
    <Badge tone={RESOLUTION_TONES[resolution as keyof typeof RESOLUTION_TONES] ?? "neutral"}>
      {resolution}
    </Badge>
  );
}

export function FileDetail({
  path,
  base,
  fileId,
  lines,
  onSelectLines,
}: {
  path: { workspace_id: string; snapshot_id: string };
  base: string;
  fileId: string;
  lines: [number, number] | null;
  onSelectLines: (lines: string) => void;
}) {
  const detail = useFile(path, fileId);
  if (detail.isPending) return <LoadingState label="Loading the file…" />;
  if (detail.isError) return <ErrorState error={detail.error} onRetry={() => detail.refetch()} />;
  const { file } = detail.data;

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-2">
        <h2 className="font-mono text-lg font-semibold break-all">{revealHidden(file.path)}</h2>
        <div className="flex flex-wrap items-center gap-2 text-sm text-slate-600 dark:text-slate-400">
          <StatusBadge status={file.status} />
          {file.language && <Badge>{file.language}</Badge>}
          <span>{formatBytes(file.size_bytes)}</span>
          {file.module_name && (
            <span className="font-mono text-xs">{revealHidden(file.module_name)}</span>
          )}
        </div>
        {file.doc_excerpt && (
          <p className="text-sm text-slate-700 dark:text-slate-300">{file.doc_excerpt}</p>
        )}
        <div className="flex flex-wrap gap-2">
          <ButtonLink size="sm" variant="secondary" href={`${base}/impact?file=${file.id}`}>
            <Crosshair aria-hidden className="size-4" />
            Impact of a change
          </ButtonLink>
          <ButtonLink
            size="sm"
            variant="secondary"
            href={`${base}/graph?level=file&focus=${encodeURIComponent(`file:${file.path}`)}`}
          >
            <Network aria-hidden className="size-4" />
            Show in the graph
          </ButtonLink>
        </div>
      </div>

      <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
        <Metric
          label="Lines of code"
          value={file.lines ? formatNumber(file.lines.code) : "—"}
          note={file.lines?.approximate ? "approximate" : undefined}
        />
        <Metric label="Symbols" value={formatNumber(file.symbol_count)} />
        <Metric label="Imported by" value={plural(file.fan_in, "file")} />
        <Metric label="Imports" value={plural(file.fan_out, "file")} />
        {file.complexity && (
          <Metric
            label="Highest complexity"
            value={formatNumber(file.complexity.max)}
            note={`total ${formatNumber(file.complexity.total)}, approximate`}
          />
        )}
      </dl>

      <ExplainPanel
        path={path}
        base={base}
        fileId={file.id}
        parsed={file.status === "analyzed" || file.status === "parse_error"}
      />

      <div className="grid gap-5 xl:grid-cols-2">
        <Card aria-label="Symbols in this file">
          <CardHeader
            title="Symbols"
            description={
              detail.data.symbols_truncated ? "Only the first symbols are shown." : undefined
            }
          />
          {detail.data.symbols.length === 0 ? (
            <p className="text-sm text-slate-600 dark:text-slate-400">No symbols.</p>
          ) : (
            <ul className="flex max-h-80 flex-col gap-1 overflow-auto text-sm">
              {detail.data.symbols.map((symbol) => (
                <li key={symbol.id} className="flex items-center justify-between gap-2">
                  <Link
                    href={symbolHref(base, symbol.id)}
                    className="truncate font-mono text-[13px] underline-offset-2 hover:underline"
                  >
                    {symbol.qualified_name}
                  </Link>
                  <span className="flex shrink-0 items-center gap-2">
                    <Badge>{symbol.kind.replaceAll("_", " ")}</Badge>
                    <button
                      type="button"
                      className="text-xs text-indigo-700 underline-offset-2 hover:underline dark:text-indigo-300"
                      onClick={() => onSelectLines(`${symbol.start_line}-${symbol.end_line}`)}
                      aria-label={`Show lines ${symbol.start_line} to ${symbol.end_line}`}
                    >
                      L{symbol.start_line}
                    </button>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card aria-label="Imports of this file">
          <CardHeader title="Imports" />
          <EdgeList
            edges={detail.data.imports}
            base={base}
            direction="out"
            empty="This file imports nothing."
          />
        </Card>
      </div>

      <Card aria-label="Files importing this one">
        <CardHeader
          title="Imported by"
          description={
            detail.data.importers_total > detail.data.importers.length
              ? `Showing ${detail.data.importers.length} of ${formatNumber(detail.data.importers_total)}.`
              : undefined
          }
        />
        <EdgeList
          edges={detail.data.importers}
          base={base}
          direction="in"
          empty="No file in the archive imports this one."
        />
      </Card>

      {detail.data.diagnostics.length > 0 && (
        <Card aria-label="Diagnostics for this file">
          <CardHeader title="Diagnostics" />
          <ul className="flex flex-col gap-1.5 text-sm">
            {detail.data.diagnostics.map((item) => (
              <li key={item.id} className="flex flex-wrap items-center gap-2">
                <Badge
                  tone={
                    item.severity === "error"
                      ? "danger"
                      : item.severity === "warning"
                        ? "warning"
                        : "neutral"
                  }
                >
                  {item.severity}
                </Badge>
                <span>{item.message}</span>
                {item.line && (
                  <button
                    type="button"
                    className="text-xs text-indigo-700 underline dark:text-indigo-300"
                    onClick={() => onSelectLines(String(item.line))}
                  >
                    line {item.line}
                  </button>
                )}
              </li>
            ))}
          </ul>
        </Card>
      )}

      <section aria-labelledby="source-heading" className="flex flex-col gap-2">
        <h3 id="source-heading" className="text-base font-semibold">
          Source
        </h3>
        <SourceView
          path={path}
          fileId={file.id}
          lines={lines}
          onSelectLine={(line) => onSelectLines(String(line))}
        />
      </section>
    </div>
  );
}

function Metric({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-md border border-slate-200 px-3 py-2 dark:border-slate-800">
      <dt className="text-xs text-slate-600 dark:text-slate-400">{label}</dt>
      <dd className="font-semibold tabular-nums">{value}</dd>
      {note && <dd className="text-xs text-slate-600 dark:text-slate-400">{note}</dd>}
    </div>
  );
}

function EdgeList({
  edges,
  base,
  direction,
  empty,
}: {
  edges: Edge[];
  base: string;
  direction: "in" | "out";
  empty: string;
}) {
  if (edges.length === 0)
    return <p className="text-sm text-slate-600 dark:text-slate-400">{empty}</p>;
  return (
    <ul className="flex max-h-80 flex-col gap-1.5 overflow-auto text-sm">
      {edges.map((edge) => {
        const other = direction === "out" ? edge.target : edge.source;
        return (
          <li key={edge.id} className="flex flex-wrap items-center gap-2">
            {other ? (
              <Link
                href={fileHref(base, other.id, String(direction === "in" ? edge.line : 1))}
                className="font-mono text-[13px] underline-offset-2 hover:underline"
              >
                {revealHidden(other.path)}
              </Link>
            ) : (
              <span className="font-mono text-[13px]">
                {revealHidden(edge.target_external ?? (edge.specifier || "(not a literal)"))}
              </span>
            )}
            {direction === "out" && <ResolutionBadge resolution={edge.resolution} />}
            {edge.kind !== "import" && <Badge>{edge.kind.replaceAll("_", " ")}</Badge>}
            {edge.resolution_note && (
              <span className="text-xs text-slate-600 dark:text-slate-400">
                {edge.resolution_note}
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}
