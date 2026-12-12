"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback } from "react";

import { FileDetail } from "@/components/explorer/file-detail";
import { FileTree } from "@/components/explorer/file-tree";
import { ResolvePath } from "@/components/explorer/resolve-path";
import { useExplorer } from "@/components/explorer/snapshot-context";
import { parseLines } from "@/components/explorer/source-view";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/states";

function FilesView() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { path, base } = useExplorer();
  const fileId = params.get("file");
  const filePath = params.get("path");
  const lines = parseLines(params.get("lines"));
  const lineParam = params.get("lines");

  const show = useCallback(
    (file: string, range?: string | null) => {
      const query = new URLSearchParams({ file });
      if (range) query.set("lines", range);
      router.replace(`${pathname}?${query.toString()}`, { scroll: false });
    },
    [pathname, router],
  );
  const resolved = useCallback((id: string) => show(id, lineParam), [show, lineParam]);

  return (
    <div className="grid gap-5 lg:grid-cols-[18rem_1fr]">
      <Card className="h-fit p-2 lg:sticky lg:top-20 lg:max-h-[calc(100dvh-7rem)] lg:overflow-auto">
        <FileTree path={path} selectedFile={fileId} onSelectFile={(entry) => show(entry.id)} />
      </Card>
      <div className="min-w-0">
        {!fileId && filePath ? (
          <ResolvePath path={path} filePath={filePath} onResolved={resolved} />
        ) : fileId ? (
          <FileDetail
            key={fileId}
            path={path}
            base={base}
            fileId={fileId}
            lines={lines}
            onSelectLines={(range) => show(fileId, range)}
          />
        ) : (
          <EmptyState title="Choose a file">
            Pick a file in the tree to see its symbols, imports, importers and source.
          </EmptyState>
        )}
      </div>
    </div>
  );
}

export default function FilesPage() {
  return (
    <Suspense>
      <FilesView />
    </Suspense>
  );
}
