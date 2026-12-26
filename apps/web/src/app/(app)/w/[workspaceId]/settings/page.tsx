"use client";

import { Sparkles } from "lucide-react";
import Link from "next/link";
import { Suspense, useId, useState } from "react";

import { DisclosureDetails, unavailableText } from "@/components/ai/disclosure";
import { FormError } from "@/components/auth/auth-layout";
import { GitHubSettings } from "@/components/github/github-settings";
import { MemberSettings } from "@/components/members/member-settings";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader } from "@/components/ui/card";
import { ProgressBar } from "@/components/ui/progress";
import { ErrorState, LoadingState, PermissionNotice } from "@/components/ui/states";
import { type AiStatus, useAiStatus, useUpdateAi } from "@/lib/api/queries";
import { formatNumber } from "@/lib/format";
import { describeError } from "@/lib/messages";
import { useCurrentWorkspace } from "@/lib/workspace";

function AiSwitch({ workspaceId, status }: { workspaceId: string; status: AiStatus }) {
  const update = useUpdateAi(workspaceId);
  const [accepted, setAccepted] = useState(false);
  const checkboxId = useId();
  const configured =
    status.unavailable_reason !== "ai_not_configured" &&
    status.unavailable_reason !== "ai_key_missing";

  if (!configured) {
    return (
      <p className="text-sm text-slate-600 dark:text-slate-400">
        {unavailableText(status)} The server operator chooses a provider and sets its key (see the
        AI privacy notes in the project documentation). Everything else works without it.
      </p>
    );
  }
  if (!status.can_manage) {
    return (
      <PermissionNotice>
        Only owners can turn AI explanations on or off.
        {status.available ? " They are on in this workspace." : ` ${unavailableText(status)}`}
      </PermissionNotice>
    );
  }
  if (status.available) {
    return (
      <div className="flex flex-col gap-3">
        <p className="text-sm">
          AI explanations are on. Members can ask for one from a module&apos;s page; each request
          shows this disclosure first.
        </p>
        <div>
          <Button
            variant="secondary"
            disabled={update.isPending}
            onClick={() => update.mutate({ enabled: false })}
          >
            Turn off AI explanations
          </Button>
        </div>
        {update.isError && <FormError message={describeError(update.error)} />}
      </div>
    );
  }
  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        update.mutate({ enabled: true, disclosure_version: status.disclosure.version });
      }}
    >
      {status.unavailable_reason === "disclosure_outdated" && (
        <p className="text-sm text-amber-900 dark:text-amber-200">
          What is sent or how it is kept has changed since AI was enabled here. Review it to turn AI
          explanations back on.
        </p>
      )}
      <label htmlFor={checkboxId} className="flex items-start gap-2 text-sm">
        <input
          id={checkboxId}
          type="checkbox"
          checked={accepted}
          onChange={(event) => setAccepted(event.target.checked)}
          className="mt-1 size-4"
        />
        <span>
          I have read what is sent to {status.disclosure.provider} and how it is kept, and I want
          members of this workspace to be able to send it.
        </span>
      </label>
      <div>
        <Button type="submit" disabled={!accepted || update.isPending}>
          <Sparkles aria-hidden className="size-4" />
          Turn on AI explanations
        </Button>
      </div>
      {update.isError && <FormError message={describeError(update.error)} />}
    </form>
  );
}

export default function WorkspaceSettingsPage() {
  const { workspaceId, workspace } = useCurrentWorkspace();
  const status = useAiStatus(workspaceId);

  return (
    <div className="flex flex-col gap-6">
      <div>
        <p className="text-sm text-slate-600 dark:text-slate-400">
          <Link href={`/w/${workspaceId}`} className="underline-offset-2 hover:underline">
            {workspace?.name ?? "Workspace"}
          </Link>
        </p>
        <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
      </div>
      <MemberSettings workspaceId={workspaceId} role={workspace?.role} />
      <Card aria-labelledby="ai-settings-title">
        <CardHeader
          id="ai-settings-title"
          title="AI explanations"
          description="Optional. Everything in CodeAtlas works without them; documentation is generated from the analysis alone."
          action={
            status.data && (
              <Badge tone={status.data.available ? "success" : "neutral"}>
                {status.data.available ? "on" : "off"}
              </Badge>
            )
          }
        />
        {status.isPending && <LoadingState label="Loading AI settings…" />}
        {status.isError && <ErrorState error={status.error} onRetry={() => status.refetch()} />}
        {status.data && (
          <div className="flex flex-col gap-6">
            <AiSwitch workspaceId={workspaceId} status={status.data} />
            {status.data.provider !== "disabled" && (
              <>
                <div className="flex flex-col gap-1.5">
                  <p className="text-sm">
                    {formatNumber(status.data.tokens_used)} of{" "}
                    {formatNumber(status.data.monthly_token_budget)} tokens used this month
                  </p>
                  <ProgressBar
                    label={`${formatNumber(status.data.tokens_used)} of ${formatNumber(status.data.monthly_token_budget)} tokens used this month`}
                    value={
                      status.data.monthly_token_budget
                        ? Math.min(
                            100,
                            (status.data.tokens_used / status.data.monthly_token_budget) * 100,
                          )
                        : 100
                    }
                  />
                </div>
                <section aria-label="Disclosure">
                  <DisclosureDetails status={status.data} showBudget={false} />
                </section>
              </>
            )}
          </div>
        )}
      </Card>
      <Suspense>
        <GitHubSettings workspaceId={workspaceId} />
      </Suspense>
    </div>
  );
}
