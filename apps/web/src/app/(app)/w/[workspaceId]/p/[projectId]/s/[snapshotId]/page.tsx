"use client";

import { MeterList } from "@/components/dashboard/meter-list";
import { StatTiles } from "@/components/dashboard/stat-tiles";
import { fileHref, useExplorer } from "@/components/explorer/snapshot-context";
import { Badge } from "@/components/ui/badge";
import { Card, CardHeader } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/states";
import { formatNumber, revealHidden } from "@/lib/format";
import { ranked, readStats } from "@/lib/stats";

type Rank = { id: string; path: string; value: number };

export default function OverviewPage() {
  const { snapshot, base } = useExplorer();
  if (!snapshot.data) return null;
  const { snapshot: data, summary } = snapshot.data;
  const stats = readStats(data.stats);
  const rows = (items: Rank[] | undefined) =>
    (items ?? []).map((item) => ({
      key: item.id,
      label: revealHidden(item.path),
      value: item.value,
      href: fileHref(base, item.id),
    }));

  return (
    <div className="flex flex-col gap-6">
      <StatTiles
        stats={[
          { label: "Files", value: stats.files },
          {
            label: "Lines of code",
            value: stats.lines.code,
            note: `${formatNumber(stats.lines.comment)} comment lines`,
          },
          { label: "Symbols", value: stats.symbols },
          { label: "Imports", value: stats.edges },
          { label: "References", value: stats.references, note: "approximate" },
          { label: "Diagnostics", value: stats.diagnostics },
        ]}
      />

      <div className="grid gap-6 lg:grid-cols-2">
        <Card aria-labelledby="resolution-heading">
          <CardHeader
            id="resolution-heading"
            title="How imports resolved"
            description="Unresolved and dynamic imports can hide dependencies from the graph and impact views."
          />
          <MeterList
            label="Imports by resolution"
            unit="import"
            rows={ranked(stats.resolutions).map(([name, value]) => ({
              key: name,
              label: name,
              value,
            }))}
          />
        </Card>
        <Card aria-labelledby="status-heading">
          <CardHeader
            id="status-heading"
            title="Files by status"
            description="Every file in the archive is listed, with why it was skipped."
          />
          <MeterList
            label="Files by status"
            unit="file"
            rows={ranked(stats.statuses).map(([name, value]) => ({
              key: name,
              label: name.replaceAll("_", " "),
              value,
            }))}
          />
        </Card>
      </div>

      {summary && (
        <div className="grid gap-6 lg:grid-cols-2">
          <RankCard
            title="Most depended on"
            description="Files imported by the most other files."
            unit="importer"
            rows={rows(summary.most_depended_on)}
          />
          <RankCard
            title="Hotspots"
            description="Total complexity × log2(2 + lines of code). Approximate."
            unit="point"
            rows={rows(summary.hotspots)}
            format={(value) => formatNumber(Math.round(value))}
          />
          <RankCard
            title="Largest files"
            description="By lines of code."
            unit="line"
            rows={rows(summary.largest)}
          />
          <RankCard
            title="Most complex"
            description="By the most complex function in the file. Approximate."
            unit="complexity"
            units="complexity"
            rows={rows(summary.most_complex)}
          />
        </div>
      )}

      {summary && (
        <div className="grid gap-6 lg:grid-cols-2">
          <Card aria-labelledby="diagnostics-heading">
            <CardHeader id="diagnostics-heading" title="Diagnostics" />
            {summary.diagnostics.length === 0 ? (
              <p className="text-sm text-slate-600 dark:text-slate-400">
                No diagnostics: every analyzed file parsed cleanly.
              </p>
            ) : (
              <table className="w-full text-sm">
                <caption className="sr-only">Diagnostics by code</caption>
                <thead className="text-left text-xs text-slate-600 dark:text-slate-400">
                  <tr>
                    <th scope="col" className="pb-2 font-medium">
                      Code
                    </th>
                    <th scope="col" className="pb-2 font-medium">
                      Severity
                    </th>
                    <th scope="col" className="pb-2 text-right font-medium">
                      Count
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {summary.diagnostics.map((item) => (
                    <tr
                      key={`${item.severity}-${item.code}`}
                      className="border-t border-slate-200 dark:border-slate-800"
                    >
                      <td className="py-1.5 font-mono text-[13px]">{item.code}</td>
                      <td className="py-1.5">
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
                      <td className="py-1.5 text-right tabular-nums">{formatNumber(item.count)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Card>
          <Card aria-labelledby="packages-heading">
            <CardHeader
              id="packages-heading"
              title="External packages"
              description="Imports of code outside the archive."
            />
            {summary.external_packages.length === 0 ? (
              <p className="text-sm text-slate-600 dark:text-slate-400">
                No imports of external packages.
              </p>
            ) : (
              <MeterList
                label="External packages by imports"
                unit="import"
                rows={summary.external_packages.map((item) => ({
                  key: `${item.resolution}-${item.name}`,
                  label: `${item.name}${item.resolution === "stdlib" ? " (standard library)" : ""}`,
                  value: item.edges,
                }))}
              />
            )}
          </Card>
        </div>
      )}

      <p className="text-xs text-slate-600 dark:text-slate-400">
        Analyzer {data.analyzer_version ?? "unknown"}
        {data.adapter_versions &&
          Object.entries(data.adapter_versions).map(
            ([name, versions]) =>
              ` · ${name} ${Object.values(versions as Record<string, string>).join(" / ")}`,
          )}
      </p>
    </div>
  );
}

function RankCard({
  title,
  description,
  unit,
  units,
  rows,
  format,
}: {
  title: string;
  description: string;
  unit: string;
  units?: string;
  rows: { key: string; label: string; value: number; href: string }[];
  format?: (value: number) => string;
}) {
  return (
    <Card aria-label={title}>
      <CardHeader title={title} description={description} />
      {rows.length === 0 ? (
        <EmptyState title="Nothing to rank">No files have this measure.</EmptyState>
      ) : (
        <MeterList label={title} unit={unit} units={units} rows={rows} format={format} />
      )}
    </Card>
  );
}
