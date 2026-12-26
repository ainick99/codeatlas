"use client";

import { Search } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { useExplorer } from "@/components/explorer/snapshot-context";
import { SymbolDetail } from "@/components/explorer/symbol-detail";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { cn } from "@/components/ui/cn";
import { SelectField, TextField } from "@/components/ui/field";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/states";
import { type SymbolQuery, useSymbolSearch } from "@/lib/api/queries";
import { ranked, readStats } from "@/lib/stats";
import { revealHidden } from "@/lib/format";

const KINDS = [
  "class",
  "function",
  "method",
  "variable",
  "constant",
  "interface",
  "type_alias",
  "enum",
  "namespace",
];
const MATCH_LABELS: Record<string, string> = {
  exact: "exact",
  prefix: "prefix",
  substring: "contains",
  qualified: "in qualified name",
  fuzzy: "similar",
};

function SymbolsView() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { path, base, snapshot } = useExplorer();
  const selected = params.get("symbol");
  const [text, setText] = useState(params.get("q") ?? "");
  const [filters, setFilters] = useState<SymbolQuery>({
    q: params.get("q") ?? "",
    kind: "",
    language: "",
    exported: "",
  });
  const results = useSymbolSearch(path, filters);
  const hits = results.data?.pages.flatMap((page) => page.items) ?? [];
  const languages = ranked(readStats(snapshot.data?.snapshot.stats).languages)
    .map(([language]) => language)
    .filter((language) => ["python", "javascript", "typescript"].includes(language));

  // Search as the user types, a moment after they stop.
  useEffect(() => {
    const timer = setTimeout(() => setFilters((current) => ({ ...current, q: text.trim() })), 250);
    return () => clearTimeout(timer);
  }, [text]);

  function select(symbolId: string) {
    const query = new URLSearchParams(params.toString());
    query.set("symbol", symbolId);
    router.replace(`${pathname}?${query.toString()}`, { scroll: false });
  }

  return (
    <div className="grid gap-5 lg:grid-cols-[22rem_1fr]">
      <Card className="flex h-fit flex-col gap-3 p-4" aria-label="Symbol search">
        <form
          role="search"
          onSubmit={(event) => event.preventDefault()}
          className="flex flex-col gap-3"
        >
          <div className="relative">
            <TextField
              label="Search symbols"
              type="search"
              placeholder="Name or Class.method"
              value={text}
              onChange={(event) => setText(event.target.value)}
              autoComplete="off"
            />
            <Search
              aria-hidden
              className="pointer-events-none absolute top-9 right-3 size-4 text-slate-400"
            />
          </div>
          <div className="grid grid-cols-3 gap-2">
            <SelectField
              label="Kind"
              value={filters.kind}
              onChange={(event) => setFilters({ ...filters, kind: event.target.value })}
            >
              <option value="">Any</option>
              {KINDS.map((kind) => (
                <option key={kind} value={kind}>
                  {kind.replaceAll("_", " ")}
                </option>
              ))}
            </SelectField>
            <SelectField
              label="Language"
              value={filters.language}
              onChange={(event) => setFilters({ ...filters, language: event.target.value })}
            >
              <option value="">Any</option>
              {languages.map((language) => (
                <option key={language} value={language}>
                  {language}
                </option>
              ))}
            </SelectField>
            <SelectField
              label="Exported"
              value={filters.exported}
              onChange={(event) =>
                setFilters({ ...filters, exported: event.target.value as SymbolQuery["exported"] })
              }
            >
              <option value="">Any</option>
              <option value="true">Yes</option>
              <option value="false">No</option>
            </SelectField>
          </div>
        </form>

        {results.isPending && <LoadingState label="Searching…" />}
        {results.isError && <ErrorState error={results.error} onRetry={() => results.refetch()} />}
        {results.data && hits.length === 0 && (
          <p className="py-4 text-sm text-slate-600 dark:text-slate-400">No symbols match.</p>
        )}
        {hits.length > 0 && (
          <ul
            aria-label="Search results"
            className={cn("flex flex-col gap-0.5", results.isPlaceholderData && "opacity-60")}
          >
            {hits.map((hit) => (
              <li key={hit.id}>
                <button
                  type="button"
                  onClick={() => select(hit.id)}
                  aria-current={hit.id === selected ? "true" : undefined}
                  className={cn(
                    "flex w-full flex-col gap-0.5 rounded px-2 py-1.5 text-left focus-visible:outline-2 focus-visible:outline-indigo-600",
                    hit.id === selected
                      ? "bg-indigo-100 dark:bg-indigo-950"
                      : "hover:bg-slate-100 dark:hover:bg-slate-800",
                  )}
                >
                  <span className="flex items-center justify-between gap-2">
                    <span className="truncate font-mono text-[13px] font-medium">
                      {hit.qualified_name}
                    </span>
                    <Badge>{hit.kind.replaceAll("_", " ")}</Badge>
                  </span>
                  <span className="flex items-center justify-between gap-2 text-xs text-slate-600 dark:text-slate-400">
                    <span className="truncate">
                      {revealHidden(hit.file.path)}:{hit.start_line}
                    </span>
                    {MATCH_LABELS[hit.match] && (
                      <span className="shrink-0">{MATCH_LABELS[hit.match]}</span>
                    )}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {results.hasNextPage && (
          <Button
            variant="secondary"
            size="sm"
            onClick={() => results.fetchNextPage()}
            disabled={results.isFetchingNextPage}
          >
            Show more
          </Button>
        )}
      </Card>
      <div className="min-w-0">
        {selected ? (
          <SymbolDetail key={selected} path={path} base={base} symbolId={selected} />
        ) : (
          <EmptyState title="Choose a symbol">
            Search by name, part of a name, or a qualified name such as Class.method. Similar names
            match too.
          </EmptyState>
        )}
      </div>
    </div>
  );
}

export default function SymbolsPage() {
  return (
    <Suspense>
      <SymbolsView />
    </Suspense>
  );
}
