"use client";

import { Crosshair } from "lucide-react";
import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { ButtonLink } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ErrorState, LoadingState, Notice } from "@/components/ui/states";
import { type Schemas } from "@/lib/api/client";
import { useSymbol } from "@/lib/api/queries";
import { formatNumber, revealHidden } from "@/lib/format";

import { fileHref, symbolHref } from "./snapshot-context";

type Reference = Schemas["ReferenceOut"];

const CONFIDENCE: Record<string, { tone: "success" | "info" | "neutral"; text: string }> = {
  name_match: { tone: "success", text: "same file" },
  import_match: { tone: "info", text: "through an import" },
  unresolved: { tone: "neutral", text: "not found" },
};

export function SymbolDetail({
  path,
  base,
  symbolId,
}: {
  path: { workspace_id: string; snapshot_id: string };
  base: string;
  symbolId: string;
}) {
  const detail = useSymbol(path, symbolId);
  if (detail.isPending) return <LoadingState label="Loading the symbol…" />;
  if (detail.isError) return <ErrorState error={detail.error} onRetry={() => detail.refetch()} />;
  const { symbol, file, parent, children } = detail.data;
  const location = `${symbol.start_line}-${symbol.end_line}`;

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="font-mono text-lg font-semibold break-all">{symbol.qualified_name}</h2>
          <Badge>{symbol.kind.replaceAll("_", " ")}</Badge>
          {symbol.is_exported && <Badge tone="info">exported</Badge>}
        </div>
        <p className="text-sm">
          <Link
            href={fileHref(base, file.id, location)}
            className="font-mono text-[13px] text-indigo-700 underline-offset-2 hover:underline dark:text-indigo-300"
          >
            {revealHidden(file.path)}:{symbol.start_line}
          </Link>
          {parent && (
            <>
              {" "}
              in{" "}
              <Link
                href={symbolHref(base, parent.id)}
                className="font-mono text-[13px] underline-offset-2 hover:underline"
              >
                {parent.qualified_name}
              </Link>
            </>
          )}
        </p>
        {symbol.signature && (
          <pre className="overflow-x-auto rounded-md bg-slate-100 px-3 py-2 font-mono text-[13px] dark:bg-slate-800">
            <code>{symbol.signature}</code>
          </pre>
        )}
        {symbol.doc_excerpt && (
          <p className="text-sm text-slate-700 dark:text-slate-300">{symbol.doc_excerpt}</p>
        )}
        <div className="flex flex-wrap gap-4 text-sm text-slate-600 dark:text-slate-400">
          {symbol.complexity !== null && (
            <span>Complexity {formatNumber(symbol.complexity)} (approximate)</span>
          )}
          {symbol.max_nesting !== null && <span>Nesting depth {symbol.max_nesting}</span>}
          <span>
            Lines {symbol.start_line}–{symbol.end_line}
          </span>
        </div>
        <div>
          <ButtonLink size="sm" variant="secondary" href={`${base}/impact?file=${file.id}`}>
            <Crosshair aria-hidden className="size-4" />
            Impact of changing {revealHidden(file.path.split("/").pop() ?? "")}
          </ButtonLink>
        </div>
      </div>

      <Notice>
        References are found by matching names, so they&apos;re approximate: calls through
        variables, parameters or inheritance aren&apos;t followed.
      </Notice>

      <div className="grid gap-5 xl:grid-cols-2">
        <Card aria-label="What this symbol refers to">
          <CardHeader
            title="Refers to"
            description={
              detail.data.references_out_truncated
                ? "Only the first references are shown."
                : undefined
            }
          />
          <References items={detail.data.references_out} base={base} empty="No references found." />
        </Card>
        <Card aria-label="What refers to this symbol">
          <CardHeader
            title="Referenced by"
            description={
              detail.data.references_in_total > detail.data.references_in.length
                ? `Showing ${detail.data.references_in.length} of ${formatNumber(detail.data.references_in_total)}.`
                : undefined
            }
          />
          <References
            items={detail.data.references_in}
            base={base}
            empty="Nothing in the archive was matched to this symbol."
          />
        </Card>
      </div>

      {children.length > 0 && (
        <Card aria-label="Members">
          <CardHeader title="Members" />
          <ul className="flex flex-col gap-1 text-sm">
            {children.map((child) => (
              <li key={child.id} className="flex items-center justify-between gap-2">
                <Link
                  href={symbolHref(base, child.id)}
                  className="font-mono text-[13px] underline-offset-2 hover:underline"
                >
                  {child.name}
                </Link>
                <Badge>{child.kind.replaceAll("_", " ")}</Badge>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

function References({ items, base, empty }: { items: Reference[]; base: string; empty: string }) {
  if (items.length === 0)
    return <p className="text-sm text-slate-600 dark:text-slate-400">{empty}</p>;
  return (
    <ul className="flex max-h-80 flex-col gap-1.5 overflow-auto text-sm">
      {items.map((item) => {
        const confidence = CONFIDENCE[item.confidence] ?? {
          tone: "neutral" as const,
          text: item.confidence,
        };
        return (
          <li key={item.id} className="flex flex-wrap items-center gap-2">
            {item.symbol ? (
              <Link
                href={symbolHref(base, item.symbol.id)}
                className="font-mono text-[13px] underline-offset-2 hover:underline"
              >
                {item.symbol.qualified_name}
              </Link>
            ) : (
              <span className="font-mono text-[13px]">{item.name}</span>
            )}
            <Badge>{item.kind.replaceAll("_", " ")}</Badge>
            <Badge tone={confidence.tone} title={`Confidence: ${item.confidence}`}>
              {confidence.text}
            </Badge>
            {item.symbol && (
              <span className="text-xs text-slate-600 dark:text-slate-400">
                {revealHidden(item.symbol.file.path)}
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}
