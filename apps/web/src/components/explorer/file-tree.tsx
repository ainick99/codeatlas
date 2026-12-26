"use client";

import { ChevronRight, File, Folder, FolderOpen } from "lucide-react";
import { type KeyboardEvent, useEffect, useState } from "react";

import { cn } from "@/components/ui/cn";
import { ErrorState, Spinner } from "@/components/ui/states";
import { type Schemas } from "@/lib/api/client";
import { useTree } from "@/lib/api/queries";
import { revealHidden } from "@/lib/format";

type Entry = Schemas["TreeEntryOut"];
type SnapshotPath = { workspace_id: string; snapshot_id: string };

interface TreeProps {
  path: SnapshotPath;
  selectedFile: string | null;
  onSelectFile: (entry: Entry) => void;
}

/**
 * The repository tree as a WAI-ARIA tree: folders load when opened, one item is in the tab
 * order, and arrow keys move, open and close (Up/Down, Right/Left, Home/End, Enter/Space).
 */
export function FileTree({ path, selectedFile, onSelectFile }: TreeProps) {
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const [focused, setFocused] = useState<string | null>(null);

  function toggle(folder: string, open?: boolean) {
    setExpanded((current) => {
      const next = new Set(current);
      const willOpen = open ?? !next.has(folder);
      if (willOpen) next.add(folder);
      else next.delete(folder);
      return next;
    });
  }

  function onKeyDown(event: KeyboardEvent<HTMLUListElement>) {
    const tree = event.currentTarget;
    const items = Array.from(tree.querySelectorAll<HTMLElement>('[role="treeitem"]'));
    const current = (event.target as HTMLElement).closest<HTMLElement>('[role="treeitem"]');
    if (!current) return;
    const index = items.indexOf(current);
    const kind = current.dataset.kind;
    const itemPath = current.dataset.path ?? "";
    const isOpen = current.getAttribute("aria-expanded") === "true";
    const focusAt = (position: number) =>
      items[Math.max(0, Math.min(items.length - 1, position))]?.focus();

    switch (event.key) {
      case "ArrowDown":
        focusAt(index + 1);
        break;
      case "ArrowUp":
        focusAt(index - 1);
        break;
      case "Home":
        focusAt(0);
        break;
      case "End":
        focusAt(items.length - 1);
        break;
      case "ArrowRight":
        if (kind === "directory" && !isOpen) toggle(itemPath, true);
        else if (kind === "directory") focusAt(index + 1);
        break;
      case "ArrowLeft":
        if (kind === "directory" && isOpen) toggle(itemPath, false);
        else current.parentElement?.closest<HTMLElement>('[role="treeitem"]')?.focus();
        break;
      case "Enter":
      case " ":
        current.querySelector<HTMLElement>("[data-activate]")?.click();
        break;
      default:
        return;
    }
    event.preventDefault();
  }

  return (
    <ul role="tree" aria-label="Repository files" onKeyDown={onKeyDown} className="text-sm">
      <TreeLevel
        path={path}
        folder=""
        level={1}
        expanded={expanded}
        toggle={toggle}
        selectedFile={selectedFile}
        onSelectFile={onSelectFile}
        focused={focused}
        setFocused={setFocused}
        isRoot
      />
    </ul>
  );
}

interface LevelProps extends TreeProps {
  folder: string;
  level: number;
  expanded: Set<string>;
  toggle: (folder: string, open?: boolean) => void;
  focused: string | null;
  setFocused: (key: string) => void;
  isRoot?: boolean;
}

function TreeLevel(props: LevelProps) {
  const {
    path,
    folder,
    level,
    expanded,
    toggle,
    selectedFile,
    onSelectFile,
    focused,
    setFocused,
    isRoot,
  } = props;
  const tree = useTree(path, folder);
  const entries = tree.data?.pages.flatMap((page) => page.entries) ?? [];

  // Large folders arrive page by page; keep loading so every entry is a real tree item.
  useEffect(() => {
    if (tree.hasNextPage && !tree.isFetchingNextPage) void tree.fetchNextPage();
  }, [tree]);

  if (tree.isPending) {
    return (
      <li
        role="none"
        className="flex items-center gap-2 py-1 text-slate-600 dark:text-slate-400"
        style={{ paddingLeft: level * 12 }}
      >
        <Spinner /> Loading…
      </li>
    );
  }
  if (tree.isError) {
    return (
      <li role="none">
        <ErrorState error={tree.error} onRetry={() => tree.refetch()} />
      </li>
    );
  }

  return (
    <>
      {entries.map((entry, position) => {
        const key = `${entry.kind}:${entry.path}`;
        const isFolder = entry.kind === "directory";
        const isOpen = isFolder && expanded.has(entry.path);
        const isSelected = !isFolder && entry.id === selectedFile;
        const tabbable = focused === null ? isRoot && position === 0 : focused === key;
        const status = entry.file?.status;
        const name = revealHidden(entry.name);
        return (
          <li
            key={key}
            role="treeitem"
            aria-label={
              status && status !== "analyzed" ? `${name}, ${status.replaceAll("_", " ")}` : name
            }
            aria-level={level}
            aria-expanded={isFolder ? isOpen : undefined}
            aria-selected={isFolder ? undefined : isSelected}
            tabIndex={tabbable ? 0 : -1}
            data-kind={entry.kind}
            data-path={entry.path}
            onFocus={(event) => {
              if (event.target === event.currentTarget) setFocused(key);
            }}
            className="outline-none focus-visible:[&>div]:outline-2 focus-visible:[&>div]:outline-indigo-600"
          >
            <div
              data-activate
              onClick={() => (isFolder ? toggle(entry.path) : onSelectFile(entry))}
              className={cn(
                "flex cursor-pointer items-center gap-1.5 rounded px-1.5 py-1",
                isSelected
                  ? "bg-indigo-100 text-indigo-950 dark:bg-indigo-950 dark:text-indigo-100"
                  : "hover:bg-slate-100 dark:hover:bg-slate-800",
              )}
              style={{ paddingLeft: (level - 1) * 12 + 6 }}
            >
              {isFolder ? (
                <ChevronRight
                  aria-hidden
                  className={cn(
                    "size-3.5 shrink-0 transition-transform motion-reduce:transition-none",
                    isOpen && "rotate-90",
                  )}
                />
              ) : (
                <span aria-hidden className="w-3.5 shrink-0" />
              )}
              {isFolder ? (
                isOpen ? (
                  <FolderOpen
                    aria-hidden
                    className="size-4 shrink-0 text-indigo-600 dark:text-indigo-400"
                  />
                ) : (
                  <Folder
                    aria-hidden
                    className="size-4 shrink-0 text-indigo-600 dark:text-indigo-400"
                  />
                )
              ) : (
                <File aria-hidden className="size-4 shrink-0 text-slate-500" />
              )}
              <span className="truncate font-mono text-[13px]">{name}</span>
              {status && status !== "analyzed" && (
                <span className="ml-auto shrink-0 text-xs text-slate-600 dark:text-slate-400">
                  {status.replaceAll("_", " ")}
                </span>
              )}
            </div>
            {isOpen && (
              <ul role="group">
                <TreeLevel {...props} folder={entry.path} level={level + 1} isRoot={false} />
              </ul>
            )}
          </li>
        );
      })}
    </>
  );
}
