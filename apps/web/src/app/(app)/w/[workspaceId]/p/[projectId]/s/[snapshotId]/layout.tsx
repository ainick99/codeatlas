"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { useExplorer } from "@/components/explorer/snapshot-context";
import { StatusBadge } from "@/components/ui/badge";
import { cn } from "@/components/ui/cn";
import { ErrorState, LoadingState, Notice } from "@/components/ui/states";
import { useProject } from "@/lib/api/queries";
import { formatDate } from "@/lib/format";
import { EXPLORABLE } from "@/lib/stats";

const TABS = [
  ["", "Overview"],
  ["/files", "Files"],
  ["/symbols", "Symbols"],
  ["/graph", "Graph"],
  ["/impact", "Impact"],
  ["/diagnostics", "Diagnostics"],
  ["/docs", "Docs"],
] as const;

export default function ExplorerLayout({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const { workspaceId, projectId, base, snapshot } = useExplorer();
  const project = useProject(workspaceId, projectId);

  if (snapshot.isPending) return <LoadingState label="Loading the analysis…" />;
  if (snapshot.isError)
    return <ErrorState error={snapshot.error} onRetry={() => snapshot.refetch()} />;
  const data = snapshot.data.snapshot;

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-1">
        <nav aria-label="Breadcrumb" className="text-sm text-slate-600 dark:text-slate-400">
          <Link href={`/w/${workspaceId}`} className="underline-offset-2 hover:underline">
            Projects
          </Link>{" "}
          /{" "}
          <Link
            href={`/w/${workspaceId}/p/${projectId}`}
            className="underline-offset-2 hover:underline"
          >
            {project.data?.name ?? "Project"}
          </Link>{" "}
          / <span aria-current="page">Analysis of {formatDate(data.created_at)}</span>
        </nav>
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-semibold tracking-tight">
            {project.data?.name ?? "Analysis"}
          </h1>
          <StatusBadge status={data.status} />
        </div>
      </div>

      {!EXPLORABLE.has(data.status) ? (
        <Notice tone="warning">
          This analysis {data.status === "pending" ? "hasn't finished yet" : "didn't succeed"}, so
          there&apos;s nothing to explore. Check the project page for its progress.
        </Notice>
      ) : (
        <>
          <nav
            aria-label="Analysis views"
            className="overflow-x-auto border-b border-slate-200 dark:border-slate-800"
          >
            <ul className="flex gap-1">
              {TABS.map(([suffix, label]) => {
                const href = `${base}${suffix}`;
                const active = suffix === "" ? pathname === base : pathname.startsWith(href);
                return (
                  <li key={label}>
                    <Link
                      href={href}
                      aria-current={active ? "page" : undefined}
                      className={cn(
                        "inline-block border-b-2 px-3 py-2 text-sm font-medium",
                        active
                          ? "border-indigo-600 text-indigo-700 dark:border-indigo-400 dark:text-indigo-300"
                          : "border-transparent text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-100",
                      )}
                    >
                      {label}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </nav>
          {data.status === "partial" && (
            <Notice tone="warning">
              This analysis reached its result limits, so some symbols, imports or references were
              left out. Counts and graphs reflect what was kept.
            </Notice>
          )}
          {children}
        </>
      )}
    </div>
  );
}
