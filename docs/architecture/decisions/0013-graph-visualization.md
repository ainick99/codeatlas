# ADR-0013: Graph visualization

- **Status:** Accepted — approved by the owner on 2026-12-11. The layered layout is amended by
  [ADR-0019](0019-graph-layered-layout.md) (accepted 2026-12-12).
- **Date:** 2026-12-11

## Context

The MVP needs an interactive dependency graph with filtering, zoom, pan, selection and a details
panel, which must also be accessible. File-level graphs of medium repositories reach thousands of
nodes; directory-level graphs are usually tens to hundreds.

## Options considered

| Library | Strengths | Weaknesses |
|---|---|---|
| **Cytoscape.js** (chosen) | Canvas rendering that handles thousands of elements; compound (nested) nodes for directories; graph algorithms built in (neighborhoods, paths); layout extensions (fcose, ELK) | Canvas is invisible to screen readers; not React-native |
| React Flow (`@xyflow/react`) | Nodes are React components and focusable DOM elements; excellent for editors | DOM rendering slows down with thousands of nodes |
| Sigma.js with graphology | WebGL, very large graphs | Less suited to nested directories and rich node styling |
| Custom D3 force layout | Full control | Most code to write and maintain |

## Decision

- Cytoscape.js with compound nodes for directories, the fcose layout by default and an ELK layered
  layout as an alternative view.
- The server aggregates (directory level by default), focuses on neighborhoods and caps responses
  (1,500 nodes) with an explicit `truncated` flag ([SYSTEM_DESIGN §10](../SYSTEM_DESIGN.md#10-graph-and-impact)).
- A synchronized **list view** (nodes and edges as a navigable table with the same filters and
  selection) is a required part of the feature, not an extra, because the canvas isn't accessible.
- Keyboard shortcuts for search, focus and expand; animations disabled when the user prefers
  reduced motion.
- The graph page loads the library lazily so other pages don't pay for it.

## Consequences

- Good performance headroom for file-level graphs.
- Accessibility depends on the list view; Milestone 7 tests cover it with axe and keyboard-only
  E2E tests.
- A thin React wrapper of our own around Cytoscape.js (no third-party wrapper dependency).

## Verification

- npm registry, 2026-12-10: cytoscape 3.35.1, cytoscape-fcose 2.2.0, cytoscape-elk 2.4.0,
  elkjs 0.12.2; alternatives @xyflow/react 13.1.0, sigma 4.0.6, graphology 0.26.0.
- Rendering performance targets are checked in Milestones 7 and 12 (PRD NFR-PERF-3); not yet
  measured.
