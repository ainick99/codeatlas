"use client";

import { Sparkles } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { cn } from "@/components/ui/cn";
import { formatNumber, revealHidden } from "@/lib/format";

// The structure of a generated document (codeatlas.document.v1). It is rendered as React
// elements, never parsed from Markdown, so repository text can't become HTML or links.

type Location = { path: string; line: number | null };
type Cell = string | number | Location | null;
type Column = { key: string; label: string; align?: "left" | "right" };
type Citation = { id: string; kind: string; label: string; location: Location };
type Block =
  | { type: "paragraph"; text: string }
  | { type: "facts"; items: { label: string; value: Cell }[] }
  | {
      type: "table";
      caption: string;
      columns: Column[];
      rows: Record<string, Cell>[];
      truncated: { shown: number; total: number } | null;
      empty: string;
    }
  | { type: "list"; items: string[] }
  | { type: "claims"; items: { text: string; evidence: Citation[] }[] };
type Section = { id: string; title: string; blocks: Block[] };
export type DocumentContent = {
  title: string;
  label: string | null;
  intro?: string[];
  sections: Section[];
};

export type FileLink = (path: string, line: number | null) => string;

function isLocation(value: unknown): value is Location {
  return typeof value === "object" && value !== null && "path" in value;
}

function LocationLink({ value, fileLink }: { value: Location; fileLink: FileLink }) {
  return (
    <Link
      href={fileLink(value.path, value.line)}
      className="font-mono text-[13px] break-all text-indigo-700 underline-offset-2 hover:underline dark:text-indigo-300"
    >
      {revealHidden(value.path)}
      {value.line ? `:${value.line}` : ""}
    </Link>
  );
}

function CellView({ value, fileLink }: { value: Cell | undefined; fileLink: FileLink }) {
  if (value === null || value === undefined || value === "") {
    return <span className="text-slate-400">—</span>;
  }
  if (isLocation(value)) return <LocationLink value={value} fileLink={fileLink} />;
  if (typeof value === "number") {
    return <>{Number.isInteger(value) ? formatNumber(value) : value.toFixed(1)}</>;
  }
  return <>{revealHidden(value)}</>;
}

/** Statement text with `backticked` names shown as code; the text itself stays text. */
function InlineCode({ text }: { text: string }) {
  const parts = revealHidden(text).split(/(`[^`\n]+`)/g);
  return (
    <>
      {parts.map((part, index) =>
        part.startsWith("`") && part.endsWith("`") && part.length > 2 ? (
          <code
            key={index}
            className="rounded bg-slate-100 px-1 font-mono text-[13px] dark:bg-slate-800"
          >
            {part.slice(1, -1)}
          </code>
        ) : (
          <span key={index}>{part}</span>
        ),
      )}
    </>
  );
}

function BlockView({ block, fileLink }: { block: Block; fileLink: FileLink }): ReactNode {
  switch (block.type) {
    case "paragraph":
      return <p className="max-w-3xl text-sm leading-6">{revealHidden(block.text)}</p>;
    case "list":
      return block.items.length ? (
        <ul className="ml-5 flex max-w-3xl list-disc flex-col gap-1.5 text-sm leading-6">
          {block.items.map((item, index) => (
            <li key={index}>{revealHidden(item)}</li>
          ))}
        </ul>
      ) : null;
    case "facts":
      return (
        <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-sm sm:grid-cols-[auto_1fr_auto_1fr]">
          {block.items.map((item) => (
            <div key={item.label} className="contents">
              <dt className="text-slate-600 dark:text-slate-400">{item.label}</dt>
              <dd className="min-w-0 font-medium break-words tabular-nums">
                <CellView value={item.value} fileLink={fileLink} />
              </dd>
            </div>
          ))}
        </dl>
      );
    case "claims":
      return (
        <ol className="flex max-w-3xl flex-col gap-3">
          {block.items.map((claim, index) => (
            <li
              key={index}
              className="rounded-md border border-slate-200 p-3 text-sm leading-6 dark:border-slate-800"
            >
              <p>
                <InlineCode text={claim.text} />
              </p>
              <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-600 dark:text-slate-400">
                <span>Evidence:</span>
                {claim.evidence.map((citation) => (
                  <span key={citation.id} className="inline-flex items-center gap-1">
                    <span className="font-mono">{citation.id}</span>
                    <LocationLink value={citation.location} fileLink={fileLink} />
                  </span>
                ))}
              </p>
            </li>
          ))}
        </ol>
      );
    case "table":
      return (
        <figure className="flex flex-col gap-2">
          {block.rows.length === 0 ? (
            <>
              <figcaption className="text-sm font-medium">{block.caption}</figcaption>
              <p className="text-sm text-slate-600 dark:text-slate-400">{block.empty}</p>
            </>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-slate-200 dark:border-slate-800">
              <table className="w-full text-sm">
                <caption className="px-3 pt-2.5 pb-1 text-left font-medium">
                  {block.caption}
                </caption>
                <thead className="bg-slate-50 text-xs text-slate-600 dark:bg-slate-900 dark:text-slate-400">
                  <tr>
                    {block.columns.map((col) => (
                      <th
                        key={col.key}
                        scope="col"
                        className={cn(
                          "px-3 py-2 font-medium",
                          col.align === "right" ? "text-right" : "text-left",
                        )}
                      >
                        {col.label}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {block.rows.map((row, index) => (
                    <tr key={index} className="border-t border-slate-200 dark:border-slate-800">
                      {block.columns.map((col) => (
                        <td
                          key={col.key}
                          className={cn(
                            "px-3 py-1.5 align-top",
                            col.align === "right" ? "text-right tabular-nums" : "text-left",
                          )}
                        >
                          <CellView value={row[col.key]} fileLink={fileLink} />
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {block.truncated && (
            <p className="text-xs text-slate-600 dark:text-slate-400">
              Showing {formatNumber(block.truncated.shown)} of {formatNumber(block.truncated.total)}
              .
            </p>
          )}
        </figure>
      );
    default:
      return null; // a block type this version doesn't know: skip it, don't guess
  }
}

/** A generated document: title, the AI label when there is one, a table of contents, sections. */
export function DocumentView({
  content,
  fileLink,
  actions,
}: {
  content: DocumentContent;
  fileLink: FileLink;
  actions?: ReactNode;
}) {
  return (
    <article className="flex flex-col gap-6" aria-labelledby="document-title">
      <header className="flex flex-col gap-3">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <h2 id="document-title" className="text-xl font-semibold tracking-tight">
            {revealHidden(content.title)}
          </h2>
          {actions}
        </div>
        {content.label && (
          <p
            role="note"
            className="flex items-start gap-2 rounded-md border border-violet-300 bg-violet-50 px-3 py-2 text-sm text-violet-950 dark:border-violet-800 dark:bg-violet-950 dark:text-violet-100"
          >
            <Sparkles aria-hidden className="mt-0.5 size-4 shrink-0" />
            <span>{content.label}</span>
          </p>
        )}
        {content.sections.length > 2 && (
          <nav aria-label="Contents">
            <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
              {content.sections.map((section) => (
                <li key={section.id}>
                  <a
                    href={`#doc-${section.id}`}
                    className="text-indigo-700 underline-offset-2 hover:underline dark:text-indigo-300"
                  >
                    {section.title}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
        )}
      </header>
      {content.sections.map((section) => (
        <section
          key={section.id}
          id={`doc-${section.id}`}
          aria-labelledby={`doc-${section.id}-title`}
          className="flex scroll-mt-24 flex-col gap-4"
        >
          <h3 id={`doc-${section.id}-title`} className="text-base font-semibold">
            {section.title}
          </h3>
          {section.blocks.map((block, index) => (
            <BlockView key={index} block={block} fileLink={fileLink} />
          ))}
        </section>
      ))}
    </article>
  );
}
