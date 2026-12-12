# ADR-0019: Layered graph layout from Cytoscape.js's built-in breadthfirst

- **Status:** Accepted — approved by the owner on 2026-12-12 (proposed in Milestone 7). Amends the
  layout choice in [ADR-0013](0013-graph-visualization.md).
- **Date:** 2026-12-12

## Context

ADR-0013 chose fcose as the default graph layout and an ELK layered layout (via `cytoscape-elk`)
as the alternative view. When it came to adding ELK in Milestone 7:

- `cytoscape-elk` 2.4.0, its latest release, depends on `elkjs ^0.9.3`, three minor versions
  behind the current elkjs 0.12.2; we would ship an outdated layout engine or override the range.
- elkjs 0.12.2 unpacks to 8.2 MB (several builds of a Java-to-JavaScript port), against 432 KB
  for Cytoscape.js's minified module.
- Cytoscape.js already includes `breadthfirst`, which places nodes in levels along the direction
  of the edges: the "who depends on whom" reading the layered view exists for.

## Options considered

1. **breadthfirst, built in** (proposed): no new dependency; levels follow import direction.
   Crossing reduction is weaker than ELK's on dense graphs.
2. **cytoscape-elk with its elkjs 0.9 range**: best layered layouts; an outdated engine and a large
   dependency.
3. **elkjs 0.12.2 called directly**, writing the positions into Cytoscape.js ourselves: current
   engine, more code of our own, still the large dependency.

## Decision

Offer two layouts: "Clustered" (fcose, the default) and "Layered" (breadthfirst, directed). Both
run without animation, so a layout finishes in one step and selections stay stable. Revisit ELK if
users find layered views of real repositories hard to read, measured in Milestone 12 with the
reference dataset.

## Consequences

- One fewer large dependency in the lazily loaded graph chunk.
- Dense graphs may show more edge crossings in the layered view than ELK would draw; the list view
  and focus (neighborhood and depth) remain the ways to read large graphs.

## Verification

- npm registry, 2026-12-12: `cytoscape-elk@2.4.0` dependencies `{"elkjs": "^0.9.3"}`;
  `elkjs@0.12.2` `dist.unpackedSize` 8,246,066 bytes; Cytoscape.js 3.35.1
  `dist/cytoscape.esm.min.mjs` 432 KB on disk.
- Browser check in Milestone 7: both layouts draw the analyzed demo repository; selecting a node
  in the diagram or the list keeps both in step.
