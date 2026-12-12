import { AlertTriangle, Inbox, Lock, Loader2 } from "lucide-react";
import type { ReactNode } from "react";

import { isApiError } from "@/lib/api/client";
import { describeError } from "@/lib/messages";

import { Button } from "./button";
import { cn } from "./cn";

export function Spinner({ className }: { className?: string }) {
  return (
    <Loader2
      aria-hidden
      className={cn("size-4 animate-spin motion-reduce:animate-none", className)}
    />
  );
}

export function LoadingState({
  label = "Loading…",
  className,
}: {
  label?: string;
  className?: string;
}) {
  return (
    <div
      role="status"
      aria-live="polite"
      className={cn(
        "flex items-center gap-2 py-8 text-sm text-slate-600 dark:text-slate-400",
        className,
      )}
    >
      <Spinner />
      {label}
    </div>
  );
}

export function EmptyState({
  title,
  children,
  action,
  icon,
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  icon?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed border-slate-300 px-6 py-10 text-center dark:border-slate-700">
      <span aria-hidden className="text-slate-400">
        {icon ?? <Inbox className="size-8" />}
      </span>
      <h3 className="text-base font-semibold">{title}</h3>
      {children && (
        <div className="max-w-md text-sm text-slate-600 dark:text-slate-400">{children}</div>
      )}
      {action}
    </div>
  );
}

/** An error from the API or the network, with a retry when one can help. */
export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  if (isApiError(error, 403)) {
    return <PermissionNotice>{describeError(error)}</PermissionNotice>;
  }
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-900 dark:border-red-900 dark:bg-red-950 dark:text-red-100"
    >
      <AlertTriangle aria-hidden className="size-4 shrink-0" />
      <span className="flex-1">{describeError(error)}</span>
      {onRetry && (
        <Button size="sm" variant="secondary" onClick={onRetry}>
          Retry
        </Button>
      )}
    </div>
  );
}

export function PermissionNotice({ children }: { children: ReactNode }) {
  return (
    <div
      role="note"
      className="flex items-center gap-3 rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-700 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300"
    >
      <Lock aria-hidden className="size-4 shrink-0" />
      <span>{children}</span>
    </div>
  );
}

export function Notice({
  tone = "info",
  children,
}: {
  tone?: "info" | "warning";
  children: ReactNode;
}) {
  return (
    <div
      role="note"
      className={cn(
        "rounded-lg border px-4 py-3 text-sm",
        tone === "warning"
          ? "border-amber-200 bg-amber-50 text-amber-950 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-100"
          : "border-indigo-200 bg-indigo-50 text-indigo-950 dark:border-indigo-900 dark:bg-indigo-950 dark:text-indigo-100",
      )}
    >
      {children}
    </div>
  );
}
