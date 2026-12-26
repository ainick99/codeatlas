"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, Suspense, useState } from "react";

import { AuthLayout, FormError } from "@/components/auth/auth-layout";
import { Button } from "@/components/ui/button";
import { TextField } from "@/components/ui/field";
import { Spinner } from "@/components/ui/states";
import { useSignIn } from "@/lib/api/queries";
import { safeNext, withFragment } from "@/lib/format";
import { describeError } from "@/lib/messages";

function SignInForm() {
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const signIn = useSignIn();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    signIn.mutate({ email, password }, { onSuccess: () => router.replace(withFragment(next)) });
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
      <FormError message={signIn.isError ? describeError(signIn.error) : null} />
      <TextField
        label="Email"
        type="email"
        autoComplete="email"
        required
        value={email}
        onChange={(event) => setEmail(event.target.value)}
      />
      <TextField
        label="Password"
        type="password"
        autoComplete="current-password"
        required
        value={password}
        onChange={(event) => setPassword(event.target.value)}
      />
      <Button type="submit" disabled={signIn.isPending}>
        {signIn.isPending && <Spinner />}
        Sign in
      </Button>
      <Link
        href="/forgot-password"
        className="text-sm text-indigo-700 underline-offset-2 hover:underline dark:text-indigo-300"
      >
        Forgot your password?
      </Link>
    </form>
  );
}

export default function SignInPage() {
  return (
    <AuthLayout
      title="Sign in"
      footer={
        <>
          New to CodeAtlas?{" "}
          <Link
            href="/sign-up"
            className="font-medium text-indigo-700 underline-offset-2 hover:underline dark:text-indigo-300"
          >
            Create an account
          </Link>
        </>
      }
    >
      <Suspense>
        <SignInForm />
      </Suspense>
    </AuthLayout>
  );
}
