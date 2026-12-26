"use client";

import Link from "next/link";
import { useState } from "react";

import { fileHref, useExplorer } from "@/components/explorer/snapshot-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { SelectField } from "@/components/ui/field";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { useDiagnostics } from "@/lib/api/queries";
import { revealHidden } from "@/lib/format";

type Severity = "" | "error" | "warning" | "info";

export default function DiagnosticsPage() {
  const { path, base } = useExplorer();
  const [severity, setSeverity] = useState<Severity>("");
  const diagnostics = useDiagnostics(path, severity);
  const items = diagnostics.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <Card aria-label="Diagnostics">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <p className="max-w-2xl text-sm text-slate-600 dark:text-slate-400">
          Problems the analyzer met: files it couldn&apos;t parse, decode or read, and files it
          skipped on purpose. A problem in one file never stops the rest of the analysis.
        </p>
        <SelectField
          label="Severity"
          value={severity}
          onChange={(event) => setSeverity(event.target.value as Severity)}
        >
          <option value="">All</option>
          <option value="error">Errors</option>
          <option value="warning">Warnings</option>
          <option value="info">Information</option>
        </SelectField>
      </div>
      {diagnostics.isPending && <LoadingState />}
      {diagnostics.isError && (
        <ErrorState error={diagnostics.error} onRetry={() => diagnostics.refetch()} />
      )}
      {diagnostics.data && items.length === 0 && (
        <EmptyState title="No diagnostics">Nothing to report at this severity.</EmptyState>
      )}
      {items.length > 0 && (
        <div className="overflow-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">Diagnostics in analysis order</caption>
            <thead className="text-left text-xs text-slate-600 dark:text-slate-400">
              <tr>
                <th scope="col" className="pb-2 font-medium">
                  Severity
                </th>
                <th scope="col" className="pb-2 font-medium">
                  File
                </th>
                <th scope="col" className="pb-2 font-medium">
                  Message
                </th>
                <th scope="col" className="pb-2 font-medium">
                  Code
                </th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr
                  key={item.id}
                  className="border-t border-slate-200 align-top dark:border-slate-800"
                >
                  <td className="py-1.5 pr-3">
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
                  </td>
                  <td className="py-1.5 pr-3">
                    {item.file ? (
                      <Link
                        href={fileHref(
                          base,
                          item.file.id,
                          item.line ? String(item.line) : undefined,
                        )}
                        className="font-mono text-[13px] text-indigo-700 underline-offset-2 hover:underline dark:text-indigo-300"
                      >
                        {revealHidden(item.file.path)}
                        {item.line ? `:${item.line}` : ""}
                      </Link>
                    ) : (
                      <span className="text-slate-600 dark:text-slate-400">whole analysis</span>
                    )}
                  </td>
                  <td className="py-1.5 pr-3">{item.message}</td>
                  <td className="py-1.5 font-mono text-xs">{item.code}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {diagnostics.hasNextPage && (
        <Button
          className="mt-3"
          variant="secondary"
          size="sm"
          onClick={() => diagnostics.fetchNextPage()}
        >
          Show more
        </Button>
      )}
    </Card>
  );
}
