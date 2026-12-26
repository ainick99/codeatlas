"use client";

import { type Schemas } from "@/lib/api/client";
import { formatNumber, revealHidden } from "@/lib/format";

type Graph = Schemas["GraphOut"];

/** The graph as tables: the accessible view of the same nodes, edges and selection. */
export function GraphList({
  graph,
  selected,
  onSelect,
}: {
  graph: Graph;
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  const labels = new Map(
    graph.nodes.map((node) => [node.id, revealHidden(node.path ?? node.label)]),
  );
  const edges = selected
    ? graph.edges.filter((edge) => edge.source === selected || edge.target === selected)
    : [];
  const nodes = [...graph.nodes].sort(
    (a, b) => (b.metrics.fan_in ?? 0) - (a.metrics.fan_in ?? 0) || a.id.localeCompare(b.id),
  );
  return (
    <div className="flex flex-col gap-5">
      <div className="max-h-[60vh] overflow-auto rounded-lg border border-slate-200 dark:border-slate-800">
        <table className="w-full text-sm">
          <caption className="sr-only">Nodes, most depended on first</caption>
          <thead className="sticky top-0 bg-slate-50 text-left text-xs text-slate-600 dark:bg-slate-900 dark:text-slate-400">
            <tr>
              <th scope="col" className="px-3 py-2 font-medium">
                Node
              </th>
              <th scope="col" className="px-3 py-2 font-medium">
                Kind
              </th>
              <th scope="col" className="px-3 py-2 text-right font-medium">
                Imported by
              </th>
              <th scope="col" className="px-3 py-2 text-right font-medium">
                Imports
              </th>
              <th scope="col" className="px-3 py-2 text-right font-medium">
                Lines of code
              </th>
            </tr>
          </thead>
          <tbody>
            {nodes.map((node) => (
              <tr
                key={node.id}
                aria-selected={node.id === selected}
                className={
                  node.id === selected
                    ? "bg-indigo-50 dark:bg-indigo-950"
                    : "border-t border-slate-200 dark:border-slate-800"
                }
              >
                <th scope="row" className="px-3 py-1.5 text-left font-normal">
                  <button
                    type="button"
                    onClick={() => onSelect(node.id)}
                    className="font-mono text-[13px] text-indigo-700 underline-offset-2 hover:underline dark:text-indigo-300"
                  >
                    {revealHidden(node.path || node.label)}
                  </button>
                  {node.status === "parse_error" && (
                    <span className="ml-2 text-xs text-slate-600 dark:text-slate-400">
                      (partly parsed)
                    </span>
                  )}
                </th>
                <td className="px-3 py-1.5">{node.kind}</td>
                <td className="px-3 py-1.5 text-right tabular-nums">
                  {formatNumber(node.metrics.fan_in ?? 0)}
                </td>
                <td className="px-3 py-1.5 text-right tabular-nums">
                  {formatNumber(node.metrics.fan_out ?? 0)}
                </td>
                <td className="px-3 py-1.5 text-right tabular-nums">
                  {node.metrics.loc_code !== undefined ? formatNumber(node.metrics.loc_code) : "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {selected && (
        <div className="overflow-auto rounded-lg border border-slate-200 dark:border-slate-800">
          <table className="w-full text-sm">
            <caption className="px-3 py-2 text-left text-sm font-semibold">
              Edges of {labels.get(selected)}
            </caption>
            <thead className="text-left text-xs text-slate-600 dark:text-slate-400">
              <tr>
                <th scope="col" className="px-3 py-2 font-medium">
                  From
                </th>
                <th scope="col" className="px-3 py-2 font-medium">
                  To
                </th>
                <th scope="col" className="px-3 py-2 text-right font-medium">
                  Import statements
                </th>
              </tr>
            </thead>
            <tbody>
              {edges.length === 0 && (
                <tr>
                  <td colSpan={3} className="px-3 py-2 text-slate-600 dark:text-slate-400">
                    No edges.
                  </td>
                </tr>
              )}
              {edges.map((edge) => (
                <tr key={edge.id} className="border-t border-slate-200 dark:border-slate-800">
                  <td className="px-3 py-1.5 font-mono text-[13px]">{labels.get(edge.source)}</td>
                  <td className="px-3 py-1.5 font-mono text-[13px]">{labels.get(edge.target)}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">
                    {formatNumber(edge.weight)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
