/** A snapshot's summary (results schema 2); snapshots from schema 1 have only some fields. */
export interface SnapshotStats {
  files: number;
  directories: number;
  bytes: number;
  symbols: number;
  edges: number;
  references: number;
  diagnostics: number;
  lines: { code: number; comment: number; blank: number };
  languages: Record<string, number>;
  statuses: Record<string, number>;
  resolutions: Record<string, number>;
  truncated: Record<string, number>;
}

function count(value: unknown): number {
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

function counts(value: unknown): Record<string, number> {
  if (!value || typeof value !== "object") return {};
  return Object.fromEntries(
    Object.entries(value as Record<string, unknown>).map(([key, item]) => [key, count(item)]),
  );
}

export function readStats(raw: Record<string, unknown> | undefined | null): SnapshotStats {
  const stats = raw ?? {};
  const lines = counts(stats.lines);
  return {
    files: count(stats.files),
    directories: count(stats.directories),
    bytes: count(stats.bytes),
    symbols: count(stats.symbols),
    edges: count(stats.edges),
    references: count(stats.references),
    diagnostics: count(stats.diagnostics),
    lines: { code: lines.code ?? 0, comment: lines.comment ?? 0, blank: lines.blank ?? 0 },
    languages: counts(stats.languages),
    statuses: counts(stats.statuses),
    resolutions: counts(stats.resolutions),
    truncated: counts(stats.truncated),
  };
}

export function ranked(record: Record<string, number>): [string, number][] {
  return Object.entries(record)
    .filter(([, value]) => value > 0)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
}

export const EXPLORABLE = new Set(["ready", "partial"]);
