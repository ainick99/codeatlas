import { Notice } from "@/components/ui/states";
import { plural } from "@/lib/format";

const CAVEATS: Record<string, (count: number) => string> = {
  unresolved_imports_present: (count) =>
    `${plural(count, "import")} couldn't be resolved, so some dependencies may be missing.`,
  dynamic_imports_present: (count) =>
    `${plural(count, "import")} computed at run time can't be followed.`,
  files_not_fully_parsed: (count) =>
    `${plural(count, "file")} didn't parse completely, so imports may be missing.`,
  snapshot_partial: (count) =>
    `${plural(count, "row")} left out when the analysis reached its limits.`,
  external_imports_hidden: (count) =>
    `${plural(count, "import")} of external packages hidden; show them with the option above.`,
  depth_limit_reached: (count) =>
    `The search stopped at depth ${count}; files further away may depend on it too.`,
};

/** What could hide relationships: shown, never swallowed (SYSTEM_DESIGN §10). */
export function Caveats({ items }: { items: { code: string; count: number }[] }) {
  if (items.length === 0) return null;
  return (
    <Notice tone="warning">
      <ul className="list-disc space-y-0.5 pl-4">
        {items.map((item) => (
          <li key={item.code}>
            {CAVEATS[item.code]?.(item.count) ??
              `${item.code.replaceAll("_", " ")} (${item.count})`}
          </li>
        ))}
      </ul>
    </Notice>
  );
}
