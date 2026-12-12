"use client";

import Link from "next/link";
import { type FormEvent, useState } from "react";

import { AuthLayout, FormError } from "@/components/auth/auth-layout";
import { Button } from "@/components/ui/button";
import { TextField } from "@/components/ui/field";
import { Notice, Spinner } from "@/components/ui/states";
import { apiClient, call } from "@/lib/api/client";
import { describeError } from "@/lib/messages";
import { useMutation } from "@tanstack/react-query";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const request = useMutation({
    mutationFn: () => call(apiClient.POST("/api/v1/auth/password/forgot", { body: { email } })),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    request.mutate();
  }

  return (
    <AuthLayout
      title="Reset your password"
      description="We'll email you a link to choose a new one."
      footer={
        <Link
          href="/sign-in"
          className="font-medium text-indigo-700 underline-offset-2 hover:underline dark:text-indigo-300"
        >
          Back to sign in
        </Link>
      }
    >
      {request.isSuccess ? (
        <Notice>
          If an account uses that address, an email with a reset link is on its way. The link works
          for a limited time.
        </Notice>
      ) : (
        <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
          <FormError message={request.isError ? describeError(request.error) : null} />
          <TextField
            label="Email"
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
          <Button type="submit" disabled={request.isPending}>
            {request.isPending && <Spinner />}
            Send reset link
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
