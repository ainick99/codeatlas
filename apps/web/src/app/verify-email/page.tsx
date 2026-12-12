"use client";

import { useMutation } from "@tanstack/react-query";

import { AuthLayout, FormError, tokenFromFragment } from "@/components/auth/auth-layout";
import { Button, ButtonLink } from "@/components/ui/button";
import { Notice, Spinner } from "@/components/ui/states";
import { apiClient, call } from "@/lib/api/client";
import { describeError } from "@/lib/messages";

// Verification waits for a click: mail scanners that open links can't use the token up.
export default function VerifyEmailPage() {
  const verify = useMutation({
    mutationFn: () =>
      call(apiClient.POST("/api/v1/auth/email/verify", { body: { token: tokenFromFragment() } })),
  });

  return (
    <AuthLayout title="Confirm your email address">
      {verify.isSuccess ? (
        <div className="flex flex-col gap-4">
          <Notice>Your email address is confirmed.</Notice>
          <ButtonLink href="/app">Go to your workspace</ButtonLink>
        </div>
      ) : (
        <div className="flex flex-col gap-4">
          <FormError message={verify.isError ? describeError(verify.error) : null} />
          <Button onClick={() => verify.mutate()} disabled={verify.isPending}>
            {verify.isPending && <Spinner />}
            Confirm my email address
          </Button>
        </div>
      )}
    </AuthLayout>
  );
}
