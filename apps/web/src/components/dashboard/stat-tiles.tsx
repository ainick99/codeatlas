import { formatNumber } from "@/lib/format";

export interface Stat {
  label: string;
  value: number;
  note?: string;
}

/** Headline counts as a KPI row: numbers, not charts. */
export function StatTiles({ stats }: { stats: Stat[] }) {
  return (
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
      {stats.map((stat) => (
        <div
          key={stat.label}
          className="rounded-lg border border-slate-200 bg-white px-4 py-3 dark:border-slate-800 dark:bg-slate-900"
        >
          <dt className="text-xs font-medium text-slate-600 dark:text-slate-400">{stat.label}</dt>
          <dd className="mt-1 text-2xl font-semibold tabular-nums">{formatNumber(stat.value)}</dd>
          {stat.note && <dd className="text-xs text-slate-600 dark:text-slate-400">{stat.note}</dd>}
        </div>
      ))}
    </dl>
  );
}
