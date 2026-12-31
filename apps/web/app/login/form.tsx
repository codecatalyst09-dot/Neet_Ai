"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import type { User } from "@neet/shared-types";
import { ConfirmEmail, StartOver } from "@/components/auth/code";
import { AuthTitle } from "@/components/auth/frame";
import { GoogleButton } from "@/components/auth/parts";
import { useEnter, useNext, useSignInOptions, useUsesNeon } from "@/components/auth/use-auth";
import { Button, Field, Input } from "@/components/ui";
import { api, ApiError, messageOf } from "@/lib/api";
import { backFromGoogle, finishGoogle, signIn } from "@/lib/identity";

const schema = z.object({ email: z.email("Enter your email address"), password: z.string().min(1, "Enter your password") });

/** Why Google sent the visitor back without signing them in. */
function refusal(params: URLSearchParams): string | null {
  if (!params.has("google") || backFromGoogle(params)) return null;
  const why = (params.get("error") ?? "").toLowerCase().replaceAll(" ", "_");
  if (why.includes("denied") || why.includes("cancel")) return "Google sign-in was cancelled.";
  if (why.includes("not_linked")) return "This address was used to sign up with a password and never confirmed. Choose “Forgot your password?” to confirm it and set a new one.";
  return "Google sign-in didn't work. Try again, or use your email and password.";
}

export function LoginForm() {
  const enter = useEnter();
  const { keep } = useNext();
  const params = useSearchParams();
  const usesNeon = useUsesNeon();
  const neon = useSignInOptions()?.neon;
  const [unconfirmed, setUnconfirmed] = useState<string>();
  const [returning, setReturning] = useState(() => backFromGoogle(params));
  const { register, handleSubmit, setError, formState: { errors, isSubmitting, isSubmitted } } = useForm<z.infer<typeof schema>>({ resolver: zodResolver(schema) });

  useEffect(() => {
    if (!returning) return;
    let here = true;
    finishGoogle().then((user) => (here ? enter(user) : undefined)).catch((e) => {
      if (!here) return;
      setError("root", { message: messageOf(e) });
      setReturning(false);
    });
    return () => { here = false; };
    // Google's answer is used once, when the page opens
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [returning]);

  const submit = handleSubmit(async (values) => {
    try {
      let r: User | string;
      try {
        r = await api<User>("/auth/login", { json: values }); // the administrator, and accounts from before Neon Auth
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 401) || !(await usesNeon())) throw e;
        r = await signIn(values.email, values.password);
      }
      if (typeof r === "string") setUnconfirmed(values.email);
      else await enter(r);
    } catch (e) {
      setError("root", { message: messageOf(e) });
    }
  });
  const problem = errors.root?.message ?? (isSubmitted ? null : refusal(params));

  if (returning) return <><AuthTitle title="Signing you in" /><p role="status" className="mt-2 text-muted">One moment…</p></>;
  if (unconfirmed)
    return (
      <>
        <AuthTitle title="Confirm your email">We sent a code to {unconfirmed}. Enter it to open your account.</AuthTitle>
        <ConfirmEmail email={unconfirmed} done={enter} />
        <StartOver onClick={() => setUnconfirmed(undefined)}>Back to signing in</StartOver>
      </>
    );
  return (
    <>
      <AuthTitle title="Sign in">Your tests, marks and mistakes are kept in your account.</AuthTitle>
      <form onSubmit={submit} noValidate className="mt-6 space-y-4">
        <Field label="Email" error={errors.email?.message}>
          <Input type="email" autoComplete="username" autoFocus aria-invalid={!!errors.email} {...register("email")} />
        </Field>
        <Field label="Password" error={errors.password?.message}>
          <Input type="password" autoComplete="current-password" aria-invalid={!!errors.password} {...register("password")} />
        </Field>
        {problem && <p role="alert" className="text-sm text-bad">{problem}</p>}
        <Button type="submit" variant="primary" className="w-full" loading={isSubmitting}>Sign in</Button>
      </form>
      {neon && <p className="mt-3 text-sm"><Link href={keep("/reset")} className="font-medium text-accent hover:underline">Forgot your password?</Link></p>}
      <GoogleButton />
      <p className="mt-6 text-sm text-muted">New here? <Link href={keep("/signup")} className="font-medium text-accent hover:underline">Create an account</Link></p>
    </>
  );
}
