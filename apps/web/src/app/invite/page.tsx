"use client";

import { useRouter } from "next/navigation";

import { AuthLayout, FormError, tokenFromFragment } from "@/components/auth/auth-layout";
import { Button } from "@/components/ui/button";
import { ErrorState, LoadingState, Spinner } from "@/components/ui/states";
import { isApiError } from "@/lib/api/client";
import {
  useAcceptInvitation,
  useInvitationPreview,
  useSession,
  useSignOut,
} from "@/lib/api/queries";
import { describeError } from "@/lib/messages";

// The token stays in the URL fragment through sign-in and sign-up, so it never reaches a server
// log or web storage. Joining waits for a click, after showing what is being joined.
export default function InvitePage() {
  const router = useRouter();
  const session = useSession();
  const signOut = useSignOut();
  const preview = useInvitationPreview(tokenFromFragment, session.isSuccess);
  const accept = useAcceptInvitation();
  const signedOut = isApiError(session.error, 401);

  const goTo = (page: "sign-in" | "sign-up") =>
    router.push(`/${page}?next=%2Finvite${window.location.hash}`);

  let content;
  if (signedOut) {
    content = (
      <div className="flex flex-col gap-4">
        <p className="text-sm">
          Sign in or create an account with the email address the invitation was sent to.
        </p>
        <Button onClick={() => goTo("sign-in")}>Sign in</Button>
        <Button variant="secondary" onClick={() => goTo("sign-up")}>
          Create an account
        </Button>
      </div>
    );
  } else if (session.isError) {
    content = <ErrorState error={session.error} onRetry={() => session.refetch()} />;
  } else if (session.isPending || preview.isPending) {
    content = <LoadingState label="Opening the invitation…" />;
  } else if (preview.isError) {
    content = (
      <div className="flex flex-col gap-4">
        <FormError message={describeError(preview.error)} />
        <p className="text-sm">
          You&apos;re signed in as <span className="break-all">{session.data.user.email}</span>.
        </p>
        {isApiError(preview.error) && preview.error.code === "invitation_email_mismatch" ? (
          <Button
            disabled={signOut.isPending}
            onClick={() => signOut.mutate(undefined, { onSettled: () => goTo("sign-in") })}
          >
            Use another account
          </Button>
        ) : (
          <Button variant="secondary" onClick={() => router.push("/app")}>
            Go to your workspace
          </Button>
        )}
      </div>
    );
  } else {
    content = (
      <div className="flex flex-col gap-4">
        <p className="text-sm">
          {preview.data.invited_by} invited you to join{" "}
          <strong className="break-words">{preview.data.workspace_name}</strong> with the role{" "}
          <strong>{preview.data.role}</strong>.
        </p>
        <FormError message={accept.isError ? describeError(accept.error) : null} />
        <Button
          disabled={accept.isPending}
          onClick={() =>
            accept.mutate(preview.data.token, {
              onSuccess: (workspace) => router.replace(`/w/${workspace.id}`),
            })
          }
        >
          {accept.isPending && <Spinner />}
          Join the workspace
        </Button>
      </div>
    );
  }
  return <AuthLayout title="Workspace invitation">{content}</AuthLayout>;
}
