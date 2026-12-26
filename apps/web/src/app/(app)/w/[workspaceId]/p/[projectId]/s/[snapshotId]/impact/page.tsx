"use client";

import { CheckCircle2, CircleAlert } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, Suspense, useId, useState } from "react";

import { Caveats } from "@/components/explorer/graph-caveats";
import { fileHref, useExplorer } from "@/components/explorer/snapshot-context";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { SelectField } from "@/components/ui/field";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { useGraph, useImpact } from "@/lib/api/queries";
import { plural, revealHidden } from "@/lib/format";

function ImpactView() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { path, base } = useExplorer();
  const fileId = params.get("file");
  const depth = Math.min(10, Math.max(1, Number(params.get("depth") ?? 3) || 3));
  const files = useGraph(path, { level: "file", focus: null, depth: 1, includeExternal: false });
  const impact = useImpact(path, fileId, depth);
  const listId = useId();
  const inputId = useId();
  const [choice, setChoice] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const candidates = (files.data?.nodes ?? []).filter((node) => node.file_id && node.path);

  function update(changes: Record<string, string>) {
    const next = new URLSearchParams(params.toString());
    for (const [key, value] of Object.entries(changes)) next.set(key, value);
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  }

  function choose(event: FormEvent) {
    event.preventDefault();
    const match = candidates.find((node) => node.path === choice.trim());
    if (!match?.file_id) {
      setProblem(
        "Choose a file from the list: only files with imports between them can be analyzed for impact.",
      );
      return;
    }
    setProblem(null);
    update({ file: match.file_id });
  }

  return (
    <div className="flex flex-col gap-5">
      <Card aria-label="Choose a file">
        <CardHeader
          title="What depends on this file?"
          description="Files that import it, directly or through other files, found by following resolved imports backwards."
        />
        <form onSubmit={choose} className="flex flex-wrap items-end gap-3">
          <div className="flex min-w-72 flex-1 flex-col gap-1.5">
            <label htmlFor={inputId} className="text-sm font-medium">
              File
            </label>
            <input
              id={inputId}
              list={listId}
              value={choice}
              onChange={(event) => setChoice(event.target.value)}
              placeholder="src/utils/math.ts"
              aria-invalid={problem ? true : undefined}
              className="h-10 rounded-md border border-slate-300 bg-white px-3 font-mono text-sm dark:border-slate-700 dark:bg-slate-900"
            />
            <datalist id={listId}>
              {candidates.map((node) => (
                <option key={node.id} value={node.path ?? ""} />
              ))}
            </datalist>
          </div>
          <SelectField
            label="Depth"
            value={String(depth)}
            onChange={(event) => update({ depth: event.target.value })}
          >
            {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </SelectField>
          <Button type="submit">Analyze impact</Button>
        </form>
        {problem && (
          <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-400">
            {problem}
          </p>
        )}
      </Card>

      {!fileId && (
        <EmptyState title="Choose a file">
          Or open a file, symbol or graph node and pick &quot;Impact of a change&quot;.
        </EmptyState>
      )}
      {fileId && impact.isPending && <LoadingState label="Following imports…" />}
      {impact.isError && <ErrorState error={impact.error} onRetry={() => impact.refetch()} />}
      {impact.data && (
        <Card aria-label="Impact">
          <div className="flex flex-col gap-4">
            <div className="flex flex-wrap items-center gap-3">
              <h2 className="text-base font-semibold">
                Changing{" "}
                {impact.data.targets.map((target) => (
                  <Link
                    key={target.id}
                    href={fileHref(base, target.id)}
                    className="font-mono underline-offset-2 hover:underline"
                  >
                    {revealHidden(target.path)}
                  </Link>
                ))}{" "}
                affects {plural(impact.data.dependents.length, "file")}
              </h2>
              {impact.data.completeness === "complete_for_static_imports" ? (
                <Badge tone="success">
                  <CheckCircle2 aria-hidden className="size-3.5" /> complete for static imports
                </Badge>
              ) : (
                <Badge tone="warning">
                  <CircleAlert aria-hidden className="size-3.5" /> may be incomplete
                </Badge>
              )}
            </div>
            <Caveats items={impact.data.reasons} />
            {impact.data.dependents.length === 0 ? (
              <p className="text-sm text-slate-600 dark:text-slate-400">
                No file in the archive imports it.
              </p>
            ) : (
              <div className="overflow-auto">
                <table className="w-full text-sm">
                  <caption className="sr-only">
                    Dependent files, nearest first, with the import chain that links each one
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
                    {impact.data.dependents.map((dependent) => (
                      <tr
                        key={dependent.file.id}
                        className="border-t border-slate-200 align-top dark:border-slate-800"
                      >
                        <th scope="row" className="py-1.5 pr-4 text-left font-normal">
                          <Link
                            href={fileHref(base, dependent.file.id)}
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
            {impact.data.truncated && (
              <p className="text-sm text-amber-800 dark:text-amber-200">
                Only the first dependents are shown.
              </p>
            )}
          </div>
        </Card>
      )}
    </div>
  );
}

export default function ImpactPage() {
  return (
    <Suspense>
      <ImpactView />
    </Suspense>
  );
}
