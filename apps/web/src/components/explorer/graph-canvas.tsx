"use client";

import type { Core, ElementDefinition, StylesheetJson } from "cytoscape";
import { useEffect, useRef, useState } from "react";

import { ErrorState, LoadingState } from "@/components/ui/states";
import { type Schemas } from "@/lib/api/client";
import { revealHidden } from "@/lib/format";

type Graph = Schemas["GraphOut"];
export type LayoutName = "fcose" | "breadthfirst";

/** Load Cytoscape and its layout only on the graph page (ADR-0013). */
async function loadCytoscape() {
  const [{ default: cytoscape }, { default: fcose }] = await Promise.all([
    import("cytoscape"),
    import("cytoscape-fcose"),
  ]);
  cytoscape.use(fcose);
  return cytoscape;
}

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

function prefersDark(): boolean {
  return typeof window !== "undefined" && window.matchMedia("(prefers-color-scheme: dark)").matches;
}

function folderOf(path: string | null): string {
  if (!path) return "";
  const slash = path.lastIndexOf("/");
  return slash < 0 ? "" : path.slice(0, slash);
}

export function toElements(graph: Graph): ElementDefinition[] {
  const elements: ElementDefinition[] = [];
  const groups = new Set<string>();
  if (graph.level === "file") {
    for (const node of graph.nodes) {
      if (node.kind === "file") groups.add(folderOf(node.path));
    }
    for (const folder of groups) {
      elements.push({
        data: { id: `group:${folder}`, label: revealHidden(folder) || "/" },
        classes: "group",
      });
    }
  }
  for (const node of graph.nodes) {
    elements.push({
      data: {
        id: node.id,
        label: revealHidden(node.label),
        parent:
          graph.level === "file" && node.kind === "file"
            ? `group:${folderOf(node.path)}`
            : undefined,
      },
      classes: [node.kind, node.status === "parse_error" ? "partial" : ""].join(" ").trim(),
    });
  }
  for (const edge of graph.edges) {
    elements.push({
      data: { id: edge.id, source: edge.source, target: edge.target, weight: edge.weight },
      classes: edge.resolution === "resolved" ? "" : "external",
    });
  }
  return elements;
}

function styles(dark: boolean): StylesheetJson {
  const ink = dark ? "#e2e8f0" : "#0f172a";
  const accent = dark ? "#818cf8" : "#4f46e5";
  const muted = dark ? "#64748b" : "#94a3b8";
  const surface = dark ? "#0f172a" : "#ffffff";
  return [
    {
      selector: "node",
      style: {
        label: "data(label)",
        color: ink,
        "font-size": 11,
        "text-valign": "bottom",
        "text-margin-y": 4,
        "background-color": accent,
        width: 14,
        height: 14,
        "border-width": 2,
        "border-color": surface,
      },
    },
    { selector: "node.directory", style: { shape: "round-rectangle", width: 22, height: 16 } },
    { selector: "node.external", style: { shape: "diamond", "background-color": muted } },
    { selector: "node.partial", style: { "border-style": "dashed", "border-color": ink } },
    {
      selector: "node.group",
      style: {
        shape: "round-rectangle",
        "background-color": dark ? "#1e293b" : "#f1f5f9",
        "background-opacity": 1,
        "border-width": 1,
        "border-color": dark ? "#334155" : "#cbd5e1",
        "text-valign": "top",
        "text-halign": "center",
        "font-size": 10,
        color: dark ? "#94a3b8" : "#475569",
        padding: "10px",
      },
    },
    {
      selector: "edge",
      style: {
        width: "mapData(weight, 1, 20, 1, 4)",
        "line-color": muted,
        "target-arrow-color": muted,
        "target-arrow-shape": "triangle",
        "curve-style": "bezier",
        "arrow-scale": 0.8,
      },
    },
    { selector: "edge.external", style: { "line-style": "dashed" } },
    {
      selector: "node:selected",
      style: { "border-width": 3, "border-color": dark ? "#fbbf24" : "#b45309" },
    },
    {
      selector: "edge.adjacent",
      style: { "line-color": accent, "target-arrow-color": accent, width: 3 },
    },
  ];
}

/**
 * The diagram. The canvas isn't accessible on its own, so the graph page always offers the
 * synchronized list view next to it (ADR-0013).
 */
export function GraphCanvas({
  graph,
  layout,
  selected,
  onSelect,
}: {
  graph: Graph;
  layout: LayoutName;
  selected: string | null;
  onSelect: (id: string | null) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const instance = useRef<Core | null>(null);
  const select = useRef(onSelect);
  const [failed, setFailed] = useState<unknown>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    select.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    let cancelled = false;
    loadCytoscape()
      .then((cytoscape) => {
        if (cancelled || !container.current) return;
        const cy = cytoscape({
          container: container.current,
          elements: toElements(graph),
          style: styles(prefersDark()),
          minZoom: 0.1,
          maxZoom: 3,
          wheelSensitivity: 0.3,
          layout:
            layout === "fcose"
              ? ({
                  name: "fcose",
                  animate: false, // instant: an animated layout can be cut short by a selection
                  randomize: true,
                  fit: true,
                  padding: 30,
                  quality: "default",
                  nodeRepulsion: 6000,
                } as never)
              : {
                  name: "breadthfirst",
                  directed: true,
                  animate: false,
                  spacingFactor: 1.1,
                  fit: true,
                  padding: 30,
                },
        });
        cy.on("tap", "node", (event) => {
          const id = event.target.id() as string;
          if (!id.startsWith("group:")) select.current(id);
        });
        cy.on("tap", (event) => {
          if (event.target === cy) select.current(null);
        });
        instance.current = cy;
        setReady(true);
      })
      .catch((error: unknown) => {
        if (!cancelled) setFailed(error);
      });
    return () => {
      cancelled = true;
      instance.current?.destroy();
      instance.current = null;
      setReady(false);
    };
  }, [graph, layout]);

  useEffect(() => {
    const cy = instance.current;
    if (!cy || !ready) return;
    cy.elements().unselect();
    cy.edges().removeClass("adjacent");
    if (!selected) return;
    const node = cy.getElementById(selected);
    if (node.empty()) return;
    node.select();
    node.connectedEdges().addClass("adjacent");
    cy.animate({ center: { eles: node } }, { duration: prefersReducedMotion() ? 0 : 250 });
  }, [selected, ready]);

  if (failed) return <ErrorState error={failed} />;
  return (
    <div className="relative">
      {!ready && (
        <LoadingState label="Drawing the graph…" className="absolute inset-0 justify-center" />
      )}
      <div
        ref={container}
        role="img"
        aria-label={`Dependency diagram with ${graph.nodes.length} nodes and ${graph.edges.length} edges. The list view presents the same graph as tables.`}
        className="h-[60vh] min-h-96 w-full rounded-lg border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900"
      />
    </div>
  );
}
