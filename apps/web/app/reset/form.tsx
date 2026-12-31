"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { PasswordByCode, StartOver } from "@/components/auth/code";
import { AuthTitle } from "@/components/auth/frame";
import { useEnter, useNext } from "@/components/auth/use-auth";
import { Button, Field, Input } from "@/components/ui";
import { messageOf } from "@/lib/api";
import { sendPasswordCode } from "@/lib/identity";

export function ResetForm() {
  const enter = useEnter();
  const { keep } = useNext();
  const [email, setEmail] = useState<string>();
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm({ resolver: zodResolver(z.object({ email: z.email("Enter your email address") })), defaultValues: { email: "" } });
  const submit = handleSubmit(async (v) => {
    try {
      await sendPasswordCode(v.email);
      setEmail(v.email);
    } catch (e) {
      setError("email", { message: messageOf(e) });
    }
  });
  if (email)
    return (
      <>
        <AuthTitle title="Set a new password">If {email} has an account, a code is on its way there.</AuthTitle>
        <PasswordByCode email={email} done={enter} />
        <StartOver onClick={() => setEmail(undefined)}>Use another address</StartOver>
      </>
    );
  return (
    <>
      <AuthTitle title="Forgot your password?">We send a code to your email. With it you choose a new password.</AuthTitle>
      <form onSubmit={submit} noValidate className="mt-6 space-y-4">
        <Field label="Email" error={errors.email?.message}><Input type="email" autoComplete="username" autoFocus aria-invalid={!!errors.email} {...register("email")} /></Field>
        <Button type="submit" variant="primary" className="w-full" loading={isSubmitting}>Send me a code</Button>
      </form>
      <p className="mt-6 text-sm text-muted">Remembered it? <Link href={keep("/login")} className="font-medium text-accent hover:underline">Sign in</Link></p>
    </>
  );
}
