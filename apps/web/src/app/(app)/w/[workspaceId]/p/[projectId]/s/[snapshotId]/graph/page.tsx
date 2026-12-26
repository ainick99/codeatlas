"use client";

import { Crosshair, FileText, X } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";

import { Caveats } from "@/components/explorer/graph-caveats";
import { GraphCanvas, type LayoutName } from "@/components/explorer/graph-canvas";
import { GraphList } from "@/components/explorer/graph-list";
import { fileHref, useExplorer } from "@/components/explorer/snapshot-context";
import { Badge } from "@/components/ui/badge";
import { Button, ButtonLink } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cn } from "@/components/ui/cn";
import { SelectField, TextField } from "@/components/ui/field";
import { EmptyState, ErrorState, LoadingState, Notice } from "@/components/ui/states";
import { type GraphQuery, useGraph } from "@/lib/api/queries";
import { formatNumber, revealHidden } from "@/lib/format";

function GraphView() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { path, base } = useExplorer();
  const level = params.get("level") === "file" ? "file" : "directory";
  const focus = params.get("focus");
  const depth = Number(params.get("depth") ?? 1) || 1;
  const includeExternal = params.get("external") === "true";
  const query: GraphQuery = { level, focus, depth, includeExternal };
  const graph = useGraph(path, query);
  const [view, setView] = useState<"diagram" | "list">("diagram");
  const [layout, setLayout] = useState<LayoutName>("fcose");
  const [selected, setSelected] = useState<string | null>(focus);
  const [find, setFind] = useState("");
  const findInput = useRef<HTMLInputElement>(null);

  function update(changes: Record<string, string | null>) {
    const next = new URLSearchParams(params.toString());
    for (const [key, value] of Object.entries(changes)) {
      if (value === null) next.delete(key);
      else next.set(key, value);
    }
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  }

  const node = useMemo(
    () => graph.data?.nodes.find((item) => item.id === selected) ?? null,
    [graph.data, selected],
  );

  // Keyboard shortcuts (ADR-0013): "/" finds a node, "f" focuses on the selection, Escape clears.
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement;
      if (target.closest("input, select, textarea")) return;
      if (event.key === "/") {
        event.preventDefault();
        findInput.current?.focus();
      } else if (event.key === "f" && selected) {
        update({ focus: selected });
      } else if (event.key === "Escape") {
        setSelected(null);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  function locate(event: React.FormEvent) {
    event.preventDefault();
    const needle = find.trim().toLowerCase();
    const match = graph.data?.nodes.find((item) =>
      (item.path ?? item.label).toLowerCase().includes(needle),
    );
    if (match) setSelected(match.id);
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end gap-3">
        <SelectField
          label="Level"
          value={level}
          onChange={(event) => update({ level: event.target.value, focus: null })}
        >
          <option value="directory">Folders</option>
          <option value="file">Files</option>
        </SelectField>
        <SelectField
          label="Layout"
          value={layout}
          onChange={(event) => setLayout(event.target.value as LayoutName)}
        >
          <option value="fcose">Clustered</option>
          <option value="breadthfirst">Layered</option>
        </SelectField>
        {focus && (
          <SelectField
            label="Depth"
            value={String(depth)}
            onChange={(event) => update({ depth: event.target.value })}
          >
            {[1, 2, 3, 4, 5].map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </SelectField>
        )}
        <label className="flex h-10 items-center gap-2 text-sm">
          <input
            type="checkbox"
            className="size-4 accent-indigo-600"
            checked={includeExternal}
            onChange={(event) => update({ external: event.target.checked ? "true" : null })}
          />
          External packages
        </label>
        <form onSubmit={locate} className="flex items-end gap-2">
          <TextField
            ref={findInput}
            label="Find a node (/)"
            value={find}
            onChange={(event) => setFind(event.target.value)}
            className="w-52"
          />
          <Button type="submit" variant="secondary">
            Find
          </Button>
        </form>
        <div
          role="group"
          aria-label="View"
          className="ml-auto flex rounded-md border border-slate-300 p-0.5 dark:border-slate-700"
        >
          {(["diagram", "list"] as const).map((item) => (
            <button
              key={item}
              type="button"
              aria-pressed={view === item}
              onClick={() => setView(item)}
              className={cn(
                "rounded px-3 py-1.5 text-sm font-medium capitalize",
                view === item
                  ? "bg-indigo-600 text-white dark:bg-indigo-400 dark:text-slate-950"
                  : "text-slate-700 dark:text-slate-300",
              )}
            >
              {item}
            </button>
          ))}
        </div>
      </div>

      {focus && (
        <Notice>
          <span className="flex flex-wrap items-center gap-3">
            <span>
              Showing the neighborhood of{" "}
              <span className="font-mono">
                {revealHidden(focus.replace(/^(dir|file|ext):/, ""))}
              </span>
              , {depth} step{depth === 1 ? "" : "s"} away.
            </span>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => update({ focus: null, depth: null })}
            >
              Show the whole graph
            </Button>
          </span>
        </Notice>
      )}

      {graph.isPending && <LoadingState label="Building the graph…" />}
      {graph.isError && <ErrorState error={graph.error} onRetry={() => graph.refetch()} />}
      {graph.data && (
        <>
          <Caveats items={graph.data.warnings} />
          {graph.data.truncated && (
            <Notice tone="warning">
              The graph is too large to show whole: {formatNumber(graph.data.counts.omitted_nodes)}{" "}
              nodes and {formatNumber(graph.data.counts.omitted_edges)} edges were left out. Focus
              on a node to see its neighborhood.
            </Notice>
          )}
          {graph.data.nodes.length === 0 ? (
            <EmptyState title="Nothing to draw">
              No parsed files have imports between them in this analysis.
            </EmptyState>
          ) : (
            <div className="grid gap-4 xl:grid-cols-[1fr_18rem]">
              <div className="min-w-0">
                {view === "diagram" ? (
                  <>
                    <GraphCanvas
                      graph={graph.data}
                      layout={layout}
                      selected={selected}
                      onSelect={setSelected}
                    />
                    <Legend />
                  </>
                ) : (
                  <GraphList graph={graph.data} selected={selected} onSelect={setSelected} />
                )}
                <p className="mt-2 text-xs text-slate-600 dark:text-slate-400">
                  {formatNumber(graph.data.counts.nodes)} nodes ·{" "}
                  {formatNumber(graph.data.counts.edges)} edges · only imports the analyzer resolved
                  are drawn.
                </p>
              </div>
              <Card className="h-fit" aria-label="Selected node">
                {node ? (
                  <div className="flex flex-col gap-3">
                    <div className="flex items-start justify-between gap-2">
                      <h2 className="font-mono text-sm font-semibold break-all">
                        {revealHidden(node.path || node.label)}
                      </h2>
                      <Button
                        variant="ghost"
                        size="sm"
                        aria-label="Clear the selection"
                        onClick={() => setSelected(null)}
                      >
                        <X aria-hidden className="size-4" />
                      </Button>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      <Badge>{node.kind}</Badge>
                      {node.status && <Badge>{node.status.replaceAll("_", " ")}</Badge>}
                      {node.language && <Badge>{node.language}</Badge>}
                    </div>
                    <dl className="grid grid-cols-2 gap-2 text-sm">
                      {Object.entries(node.metrics).map(([key, value]) => (
                        <div key={key}>
                          <dt className="text-xs text-slate-600 dark:text-slate-400">
                            {key.replaceAll("_", " ")}
                          </dt>
                          <dd className="tabular-nums">{formatNumber(value)}</dd>
                        </div>
                      ))}
                    </dl>
                    <div className="flex flex-col gap-2">
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={() => update({ focus: node.id })}
                      >
                        Focus here (f)
                      </Button>
                      {node.file_id && (
                        <>
                          <ButtonLink
                            size="sm"
                            variant="secondary"
                            href={fileHref(base, node.file_id)}
                          >
                            <FileText aria-hidden className="size-4" />
                            Open the file
                          </ButtonLink>
                          <ButtonLink
                            size="sm"
                            variant="secondary"
                            href={`${base}/impact?file=${node.file_id}`}
                          >
                            <Crosshair aria-hidden className="size-4" />
                            Impact of a change
                          </ButtonLink>
                        </>
                      )}
                    </div>
                  </div>
                ) : (
                  <p className="text-sm text-slate-600 dark:text-slate-400">
                    Select a node to see its details. Press / to find one by name.
                  </p>
                )}
              </Card>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function Legend() {
  const item = "flex items-center gap-1.5";
  return (
    <ul
      aria-label="Legend"
      className="mt-2 flex flex-wrap gap-4 text-xs text-slate-700 dark:text-slate-300"
    >
      <li className={item}>
        <span
          aria-hidden
          className="inline-block h-3 w-4 rounded-sm bg-indigo-600 dark:bg-indigo-400"
        />
        Folder (rounded square)
      </li>
      <li className={item}>
        <span
          aria-hidden
          className="inline-block size-3 rounded-full bg-indigo-600 dark:bg-indigo-400"
        />
        File (circle)
      </li>
      <li className={item}>
        <span aria-hidden className="inline-block size-3 rotate-45 bg-slate-400" />
        External package (diamond)
      </li>
      <li className={item}>
        <span
          aria-hidden
          className="inline-block size-3 rounded-full border-2 border-dashed border-slate-900 dark:border-slate-100"
        />
        Partly parsed (dashed outline)
      </li>
      <li className={item}>
        <span aria-hidden className="inline-block w-5 border-t-2 border-dashed border-slate-400" />
        Import of an external package
      </li>
    </ul>
  );
}

export default function GraphPage() {
  return (
    <Suspense>
      <GraphView />
    </Suspense>
  );
}
