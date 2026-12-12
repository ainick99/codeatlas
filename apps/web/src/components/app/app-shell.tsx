"use client";

import { useMutation } from "@tanstack/react-query";
import { LogOut } from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import { type ReactNode, useEffect } from "react";

import { Brand } from "@/components/app/brand";
import { WorkspaceSwitcher } from "@/components/app/workspace-switcher";
import { Button } from "@/components/ui/button";
import { ErrorState, LoadingState, Notice } from "@/components/ui/states";
import { apiClient, call, isApiError } from "@/lib/api/client";
import { useSession, useSignOut } from "@/lib/api/queries";

export function AppShell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const session = useSession();
  const signOut = useSignOut();
  const signedOut = isApiError(session.error, 401);

  useEffect(() => {
    if (signedOut) router.replace(`/sign-in?next=${encodeURIComponent(pathname)}`);
  }, [signedOut, pathname, router]);

  if (session.isPending || signedOut) {
    return <LoadingState label="Checking your session…" className="justify-center py-24" />;
  }
  if (session.isError) {
    return (
      <div className="mx-auto max-w-xl p-8">
        <ErrorState error={session.error} onRetry={() => session.refetch()} />
      </div>
    );
  }
  const user = session.data.user;

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/95 backdrop-blur dark:border-slate-800 dark:bg-slate-900/95">
        <div className="mx-auto flex max-w-7xl items-center gap-3 px-4 py-2.5 sm:gap-4 sm:px-6">
          <Brand href="/app" />
          <WorkspaceSwitcher />
          <div className="ml-auto flex shrink-0 items-center gap-3">
            <span className="hidden text-sm text-slate-600 sm:inline dark:text-slate-400">
              {user.display_name}
            </span>
            <Button
              variant="ghost"
              size="sm"
              onClick={() =>
                signOut.mutate(undefined, { onSettled: () => router.replace("/sign-in") })
              }
            >
              <LogOut aria-hidden className="size-4" />
              <span className="sr-only sm:not-sr-only">Sign out</span>
            </Button>
          </div>
        </div>
      </header>
      {!user.email_verified && <VerificationBanner />}
      <main id="main" className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">
        {children}
      </main>
    </div>
  );
}

function VerificationBanner() {
  const resend = useMutation({
    mutationFn: () => call(apiClient.POST("/api/v1/me/email/verification")),
  });
  return (
    <div className="mx-auto w-full max-w-7xl px-4 pt-4 sm:px-6">
      <Notice>
        <span className="flex flex-wrap items-center gap-3">
          <span>Confirm your email address with the link we sent you.</span>
          {resend.isSuccess ? (
            <span className="font-medium">A new link is on its way.</span>
          ) : (
            <Button
              size="sm"
              variant="secondary"
              onClick={() => resend.mutate()}
              disabled={resend.isPending}
            >
              Send the link again
            </Button>
          )}
        </span>
      </Notice>
    </div>
  );
}
