import Link from "next/link";

import { formatNumber } from "@/lib/format";

export interface MeterRow {
  key: string;
  label: string;
  value: number;
  href?: string;
}

/**
 * Ranked rows, each with its name, a bar and its figure (dataviz: meter list, one hue, largest
 * first). The figure is always printed, so the bar is never the only carrier of the value.
 */
export function MeterList({
  rows,
  unit,
  units = `${unit}s`,
  label,
  format = formatNumber,
}: {
  rows: MeterRow[];
  unit: string; // singular: "file"
  units?: string;
  label: string;
  format?: (value: number) => string;
}) {
  const largest = Math.max(...rows.map((row) => row.value), 0);
  return (
    <ol aria-label={label} className="flex flex-col gap-2.5">
      {rows.map((row) => {
        const share = largest > 0 ? (row.value / largest) * 100 : 0;
        const figure = `${format(row.value)} ${row.value === 1 ? unit : units}`;
        return (
          <li key={row.key} title={`${row.label}: ${figure}`} className="grid grid-cols-1 gap-1">
            <span className="flex items-baseline justify-between gap-3 text-sm">
              {row.href ? (
                <Link
                  href={row.href}
                  className="truncate font-mono text-[13px] text-slate-800 underline-offset-2 hover:underline dark:text-slate-200"
                >
                  {row.label}
                </Link>
              ) : (
                <span className="truncate">{row.label}</span>
              )}
              <span className="shrink-0 tabular-nums text-slate-700 dark:text-slate-300">
                {figure}
              </span>
            </span>
            <span aria-hidden className="block h-2.5 w-full">
              <span
                className="block h-full rounded-r bg-indigo-600 dark:bg-indigo-400"
                style={{ width: `${Math.max(share, 1)}%` }}
              />
            </span>
          </li>
        );
      })}
    </ol>
  );
}
