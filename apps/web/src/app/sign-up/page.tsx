"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { type FormEvent, Suspense, useState } from "react";

import { AuthLayout, FormError } from "@/components/auth/auth-layout";
import { Button } from "@/components/ui/button";
import { TextField } from "@/components/ui/field";
import { Spinner } from "@/components/ui/states";
import { isApiError } from "@/lib/api/client";
import { useSignUp } from "@/lib/api/queries";
import { safeNext, withFragment } from "@/lib/format";
import { describeError } from "@/lib/messages";

const MIN_PASSWORD = 15;

export default function SignUpPage() {
  return (
    <Suspense>
      <SignUp />
    </Suspense>
  );
}

function SignUp() {
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const signUp = useSignUp();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [tooShort, setTooShort] = useState(false);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (password.length < MIN_PASSWORD) {
      setTooShort(true);
      return;
    }
    setTooShort(false);
    signUp.mutate(
      { display_name: name, email, password },
      { onSuccess: () => router.replace(withFragment(next)) },
    );
  }

  const passwordProblem = tooShort
    ? `Use at least ${MIN_PASSWORD} characters.`
    : isApiError(signUp.error) && signUp.error.code === "weak_password"
      ? describeError(signUp.error)
      : null;
  const formProblem = signUp.isError && !passwordProblem ? describeError(signUp.error) : null;

  return (
    <AuthLayout
      title="Create an account"
      description="You'll get a personal workspace for your projects."
      footer={
        <>
          Already have an account?{" "}
          <Link
            href="/sign-in"
            className="font-medium text-indigo-700 underline-offset-2 hover:underline dark:text-indigo-300"
          >
            Sign in
          </Link>
        </>
      }
    >
      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        <FormError message={formProblem} />
        <TextField
          label="Name"
          autoComplete="name"
          required
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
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
          autoComplete="new-password"
          required
          hint={`At least ${MIN_PASSWORD} characters. A few unrelated words work well.`}
          error={passwordProblem}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <Button type="submit" disabled={signUp.isPending}>
          {signUp.isPending && <Spinner />}
          Create account
        </Button>
      </form>
    </AuthLayout>
  );
}
