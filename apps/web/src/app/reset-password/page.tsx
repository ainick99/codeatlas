"use client";

import { useMutation } from "@tanstack/react-query";
import Link from "next/link";
import { type FormEvent, useState } from "react";

import { AuthLayout, FormError, tokenFromFragment } from "@/components/auth/auth-layout";
import { Button, ButtonLink } from "@/components/ui/button";
import { TextField } from "@/components/ui/field";
import { Notice, Spinner } from "@/components/ui/states";
import { apiClient, call } from "@/lib/api/client";
import { describeError } from "@/lib/messages";

export default function ResetPasswordPage() {
  const [password, setPassword] = useState("");
  const reset = useMutation({
    mutationFn: () =>
      call(
        apiClient.POST("/api/v1/auth/password/reset", {
          body: { token: tokenFromFragment(), new_password: password },
        }),
      ),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    reset.mutate();
  }

  return (
    <AuthLayout
      title="Choose a new password"
      footer={
        <Link
          href="/sign-in"
          className="font-medium text-indigo-700 underline-offset-2 hover:underline dark:text-indigo-300"
        >
          Back to sign in
        </Link>
      }
    >
      {reset.isSuccess ? (
        <div className="flex flex-col gap-4">
          <Notice>Your password was changed, and every session was signed out.</Notice>
          <ButtonLink href="/sign-in">Sign in</ButtonLink>
        </div>
      ) : (
        <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
          <FormError message={reset.isError ? describeError(reset.error) : null} />
          <TextField
            label="New password"
            type="password"
            autoComplete="new-password"
            required
            hint="At least 15 characters."
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
          <Button type="submit" disabled={reset.isPending}>
            {reset.isPending && <Spinner />}
            Change password
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
