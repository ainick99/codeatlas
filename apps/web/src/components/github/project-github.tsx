"use client";

import { GitBranch, GitPullRequest, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useId, useState } from "react";

import { FormError } from "@/components/auth/auth-layout";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { SelectField, TextField } from "@/components/ui/field";
import { ErrorState, LoadingState, Spinner } from "@/components/ui/states";
import {
  type GitHubConnection,
  useAnalyzePullRequest,
  useConnectRepository,
  useDisconnectRepository,
  useGitHub,
  useProjectGitHub,
  usePullRequests,
  useRepositories,
  useSyncRepository,
  useUpdateConnection,
} from "@/lib/api/queries";
import { formatDate, revealHidden } from "@/lib/format";
import { describeError } from "@/lib/messages";

type Path = { workspace_id: string; project_id: string };

const SYNC: Record<string, string> = {
  never: "Not imported yet",
  queued: "Import queued",
  syncing: "Importing…",
  succeeded: "Imported",
  failed: "Import failed",
};

const ERRORS: Record<string, string> = {
  github_installation_inactive: "The GitHub App was suspended or uninstalled for this account.",
  github_repository_removed: "The app no longer has access to this repository.",
  github_archive_too_large: "The repository's archive is larger than the upload limit.",
  github_archive_redirect_refused:
    "GitHub sent the archive from an unexpected host; it was refused.",
  github_rate_limited: "GitHub's rate limit was reached; it will be retried.",
  github_empty_repository: "The repository is empty.",
};

function Connect({ path, writable }: { path: Path; writable: boolean }) {
  const github = useGitHub(path.workspace_id);
  const active = github.data?.installations.filter((item) => item.status === "active") ?? [];
  const [installation, setInstallation] = useState<string | null>(null);
  const chosen = installation ?? active[0]?.id ?? null;
  const repositories = useRepositories(path.workspace_id, chosen);
  const [repository, setRepository] = useState("");
  const connect = useConnectRepository(path);

  if (!github.data) return null;
  if (!github.data.configured) {
    return (
      <p className="text-sm text-slate-600 dark:text-slate-400">
        GitHub integration isn&apos;t set up on this server. Upload a ZIP archive instead.
      </p>
    );
  }
  if (active.length === 0) {
    return (
      <p className="text-sm text-slate-600 dark:text-slate-400">
        No GitHub account is linked to this workspace yet.{" "}
        <Link
          href={`/w/${path.workspace_id}/settings`}
          className="text-indigo-700 underline dark:text-indigo-300"
        >
          Link GitHub in workspace settings
        </Link>
        .
      </p>
    );
  }
  if (!writable) {
    return (
      <p className="text-sm text-slate-600 dark:text-slate-400">
        Members can import a repository here.
      </p>
    );
  }
  return (
    <form
      className="flex flex-wrap items-end gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (chosen && repository) {
          connect.mutate({ installation_id: chosen, repository_id: Number(repository) });
        }
      }}
    >
      {active.length > 1 && (
        <SelectField
          label="Account"
          value={chosen ?? ""}
          onChange={(event) => {
            setInstallation(event.target.value);
            setRepository("");
          }}
        >
          {active.map((item) => (
            <option key={item.id} value={item.id}>
              {item.account_login}
            </option>
          ))}
        </SelectField>
      )}
      {repositories.isPending ? (
        <LoadingState label="Loading repositories…" />
      ) : repositories.isError ? (
        <ErrorState error={repositories.error} onRetry={() => repositories.refetch()} />
      ) : repositories.data.length === 0 ? (
        <p className="text-sm text-slate-600 dark:text-slate-400">
          No repositories are available. Only repositories that the person who linked GitHub can
          access are offered; an owner or admin can link it again in workspace settings.
        </p>
      ) : (
        <SelectField
          label="Repository"
          value={repository}
          onChange={(event) => setRepository(event.target.value)}
          className="min-w-64"
        >
          <option value="">Choose a repository</option>
          {repositories.data.map((item) => (
            <option key={item.id} value={item.id}>
              {item.full_name}
              {item.private ? " (private)" : ""}
            </option>
          ))}
        </SelectField>
      )}
      <Button type="submit" disabled={!repository || connect.isPending}>
        {connect.isPending && <Spinner />}
        Import from GitHub
      </Button>
      {connect.isError && <FormError message={describeError(connect.error)} />}
    </form>
  );
}

function Connected({
  path,
  connection,
  writable,
}: {
  path: Path;
  connection: GitHubConnection;
  writable: boolean;
}) {
  const sync = useSyncRepository(path);
  const update = useUpdateConnection(path);
  const disconnect = useDisconnectRepository(path);
  const branchId = useId();
  const pullsId = useId();
  const busy =
    connection.last_sync_status === "queued" || connection.last_sync_status === "syncing";
  const error = connection.last_sync_error;

  return (
    <div className="flex flex-col gap-4 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <GitBranch aria-hidden className="size-4 text-slate-500" />
        <span className="font-mono">{connection.full_name}</span>
        {connection.private && <Badge>private</Badge>}
        <span className="text-slate-600 dark:text-slate-400">on {connection.default_branch}</span>
      </div>
      <p role="status" className="flex flex-wrap items-center gap-2">
        {busy && <Spinner />}
        <Badge tone={connection.last_sync_status === "failed" ? "danger" : "neutral"}>
          {SYNC[connection.last_sync_status] ?? connection.last_sync_status}
        </Badge>
        {connection.last_synced_sha && (
          <span className="text-slate-600 dark:text-slate-400">
            commit <span className="font-mono">{connection.last_synced_sha.slice(0, 7)}</span>
            {connection.last_synced_at ? `, ${formatDate(connection.last_synced_at)}` : ""}
          </span>
        )}
        {error && <span className="text-red-700 dark:text-red-400">{ERRORS[error] ?? error}</span>}
      </p>
      {writable && (
        <div className="flex flex-col gap-3">
          <label htmlFor={branchId} className="flex items-center gap-2">
            <input
              id={branchId}
              type="checkbox"
              className="size-4"
              checked={connection.sync_default_branch}
              onChange={(event) => update.mutate({ sync_default_branch: event.target.checked })}
            />
            Import new commits on {connection.default_branch} when GitHub reports a push
          </label>
          <label htmlFor={pullsId} className="flex items-center gap-2">
            <input
              id={pullsId}
              type="checkbox"
              className="size-4"
              checked={connection.analyze_pull_requests}
              onChange={(event) => update.mutate({ analyze_pull_requests: event.target.checked })}
            />
            Analyze pull requests when they are opened or updated
          </label>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" disabled={busy || sync.isPending} onClick={() => sync.mutate()}>
              <RefreshCw aria-hidden className="size-4" />
              Import the latest commit
            </Button>
            <Button
              size="sm"
              variant="ghost"
              disabled={disconnect.isPending}
              onClick={() => disconnect.mutate()}
            >
              Disconnect
            </Button>
          </div>
          {(sync.isError || update.isError || disconnect.isError) && (
            <FormError message={describeError(sync.error ?? update.error ?? disconnect.error)} />
          )}
        </div>
      )}
    </div>
  );
}

/** Without webhooks (a local server GitHub can't reach), members can ask for one by number. */
function AnalyzeByNumber({ path }: { path: Path }) {
  const analyze = useAnalyzePullRequest(path);
  const [number, setNumber] = useState("");
  return (
    <form
      className="mt-3 flex flex-wrap items-end gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        analyze.mutate(Number(number), { onSuccess: () => setNumber("") });
      }}
    >
      <TextField
        label="Pull request number"
        inputMode="numeric"
        pattern="[0-9]{1,9}"
        required
        value={number}
        onChange={(event) => setNumber(event.target.value)}
        className="w-48"
      />
      <Button type="submit" size="sm" disabled={!number || analyze.isPending}>
        Analyze
      </Button>
      {analyze.isSuccess && (
        <span role="status" className="text-sm">
          Queued.
        </span>
      )}
      {analyze.isError && <FormError message={describeError(analyze.error)} />}
    </form>
  );
}

function PullRequests({ path, base }: { path: Path; base: string }) {
  const pulls = usePullRequests(path);
  if (pulls.isPending) return <LoadingState label="Loading pull requests…" />;
  if (pulls.isError) return <ErrorState error={pulls.error} onRetry={() => pulls.refetch()} />;
  if (pulls.data.items.length === 0) {
    return (
      <p className="text-sm text-slate-600 dark:text-slate-400">
        No pull requests analyzed yet. They appear here when GitHub reports them.
      </p>
    );
  }
  return (
    <ul className="flex flex-col gap-1.5" aria-label="Pull requests">
      {pulls.data.items.map((item) => (
        <li key={item.number}>
          <Link
            href={`${base}/pulls/${item.number}`}
            className="flex flex-wrap items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-slate-100 dark:hover:bg-slate-800"
          >
            <GitPullRequest aria-hidden className="size-4 text-slate-500" />
            <span className="font-mono text-slate-600 dark:text-slate-400">#{item.number}</span>
            <span className="font-medium">{revealHidden(item.title) || "(untitled)"}</span>
            <Badge>{item.state}</Badge>
            {item.status === "failed" && <Badge tone="danger">failed</Badge>}
          </Link>
        </li>
      ))}
    </ul>
  );
}

/** The project's GitHub repository: import it, keep it in sync, see its pull requests. */
export function ProjectGitHub({
  path,
  base,
  writable,
}: {
  path: Path;
  base: string;
  writable: boolean;
}) {
  const github = useProjectGitHub(path);
  const connection = github.data?.connection ?? null;
  return (
    <Card aria-labelledby="project-github-title">
      <CardHeader
        id="project-github-title"
        title="GitHub"
        description="Import the repository directly, keep it up to date, and see what pull requests affect."
      />
      {github.isPending && <LoadingState label="Loading GitHub…" />}
      {github.isError && <ErrorState error={github.error} onRetry={() => github.refetch()} />}
      {github.data &&
        (connection ? (
          <div className="flex flex-col gap-6">
            <Connected path={path} connection={connection} writable={writable} />
            <div>
              <h3 className="mb-2 text-sm font-medium">Pull requests</h3>
              <PullRequests path={path} base={base} />
              {writable && <AnalyzeByNumber path={path} />}
            </div>
          </div>
        ) : (
          <Connect path={path} writable={writable} />
        ))}
    </Card>
  );
}
