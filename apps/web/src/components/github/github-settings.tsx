"use client";

import { ExternalLink, GitBranch } from "lucide-react";
import { useSearchParams } from "next/navigation";

import { FormError } from "@/components/auth/auth-layout";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ErrorState, LoadingState, Notice, PermissionNotice } from "@/components/ui/states";
import { useGitHub, useLinkGitHub, useUnlinkInstallation } from "@/lib/api/queries";
import { formatDate } from "@/lib/format";
import { describeError } from "@/lib/messages";

const OUTCOMES: Record<string, string> = {
  invalid_token:
    "That GitHub authorization link was invalid, already used or expired. Start again.",
  github_unavailable: "GitHub refused the authorization or couldn't be reached. Try again.",
  link_failed: "GitHub didn't send the authorization back. Try again.",
  not_found: "You aren't a member of that workspace.",
  forbidden: "Only owners and admins can link GitHub.",
  github_not_configured: "GitHub integration isn't set up on this server.",
};

/** Link the CodeAtlas GitHub App's installations to this workspace (owners and admins). */
export function GitHubSettings({ workspaceId }: { workspaceId: string }) {
  const status = useGitHub(workspaceId);
  const link = useLinkGitHub(workspaceId);
  const unlink = useUnlinkInstallation(workspaceId);
  const outcome = useSearchParams().get("github");

  return (
    <Card aria-labelledby="github-settings-title">
      <CardHeader
        id="github-settings-title"
        title="GitHub"
        description="Optional. Import repositories from GitHub and see what pull requests affect. Uploading ZIP archives works without it."
      />
      {outcome === "linked" && (
        <Notice>GitHub is linked. Members can now import repositories in a project.</Notice>
      )}
      {outcome && outcome !== "linked" && (
        <FormError message={OUTCOMES[outcome] ?? "Linking GitHub didn't work. Try again."} />
      )}
      {status.isPending && <LoadingState label="Loading GitHub settings…" />}
      {status.isError && <ErrorState error={status.error} onRetry={() => status.refetch()} />}
      {status.data && !status.data.configured && (
        <p className="text-sm text-slate-600 dark:text-slate-400">
          GitHub integration isn&apos;t set up on this server. The operator registers a GitHub App
          and sets its keys (see the GitHub integration notes in the project documentation).
        </p>
      )}
      {status.data?.configured && (
        <div className="flex flex-col gap-5">
          {status.data.can_manage ? (
            <ol className="flex flex-col gap-3 text-sm">
              <li className="flex flex-wrap items-center gap-3">
                <span>1. Install the CodeAtlas app on your GitHub account or organization.</span>
                <a
                  href={status.data.install_url ?? "#"}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="inline-flex items-center gap-1 font-medium text-indigo-700 underline dark:text-indigo-300"
                >
                  Install on GitHub <ExternalLink aria-hidden className="size-3.5" />
                </a>
              </li>
              <li className="flex flex-wrap items-center gap-3">
                <span>
                  2. Confirm on GitHub which installations you can access, to link them here.
                </span>
                <Button
                  size="sm"
                  disabled={link.isPending}
                  onClick={() =>
                    link.mutate(undefined, {
                      onSuccess: (result) => window.location.assign(result.authorize_url),
                    })
                  }
                >
                  <GitBranch aria-hidden className="size-4" />
                  Link GitHub
                </Button>
              </li>
            </ol>
          ) : (
            <PermissionNotice>Only owners and admins can link GitHub.</PermissionNotice>
          )}
          {link.isError && <FormError message={describeError(link.error)} />}
          <div>
            <h3 className="text-sm font-medium">Linked installations</h3>
            {status.data.installations.length === 0 ? (
              <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">None yet.</p>
            ) : (
              <ul className="mt-2 flex flex-col gap-2">
                {status.data.installations.map((item) => (
                  <li
                    key={item.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200 px-3 py-2 text-sm dark:border-slate-800"
                  >
                    <span className="flex items-center gap-2">
                      <span className="font-medium">{item.account_login}</span>
                      <Badge>
                        {item.account_type === "Organization" ? "organization" : "user"}
                      </Badge>
                      <Badge tone={item.status === "active" ? "success" : "warning"}>
                        {item.status === "deleted" ? "uninstalled" : item.status}
                      </Badge>
                      <span className="text-xs text-slate-600 dark:text-slate-400">
                        linked {formatDate(item.linked_at)}
                      </span>
                    </span>
                    {status.data.can_manage && (
                      <Button
                        size="sm"
                        variant="ghost"
                        disabled={unlink.isPending}
                        onClick={() => unlink.mutate(item.id)}
                        aria-label={`Unlink ${item.account_login}`}
                      >
                        Unlink
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-2 text-xs text-slate-600 dark:text-slate-400">
              Unlinking only removes it here. To revoke the app&apos;s access, uninstall it in your
              GitHub settings.
            </p>
          </div>
        </div>
      )}
    </Card>
  );
}
