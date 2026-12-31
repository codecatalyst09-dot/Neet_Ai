"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import Link from "next/link";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import type { User } from "@neet/shared-types";
import { ConfirmEmail, PasswordByCode, StartOver } from "@/components/auth/code";
import { AuthTitle } from "@/components/auth/frame";
import { GoogleButton, NewPassword, newPassword } from "@/components/auth/parts";
import { useEnter, useNext, useUsesNeon } from "@/components/auth/use-auth";
import { Button, Field, Input } from "@/components/ui";
import { api, messageOf } from "@/lib/api";
import { signUp, type Next } from "@/lib/identity";

const schema = z.object({ full_name: z.string().trim().min(1, "Enter your name").max(120), email: z.email("Enter your email address"), password: newPassword });

export function SignupForm() {
  const enter = useEnter();
  const { keep } = useNext();
  const usesNeon = useUsesNeon();
  const [step, setStep] = useState<{ next: Next; email: string }>();
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm<z.infer<typeof schema>>({ resolver: zodResolver(schema) });
  const submit = handleSubmit(async (values) => {
    try {
      const r = (await usesNeon()) ? await signUp(values.full_name, values.email, values.password) : await api<User>("/auth/signup", { json: values });
      if (typeof r === "string") setStep({ next: r, email: values.email });
      else await enter(r);
    } catch (e) {
      setError("root", { message: messageOf(e).replace(/^(password|email|full_name): /, "") });
    }
  });
  if (step)
    return (
      <>
        {step.next === "code" ? (
          <>
            <AuthTitle title="Check your email">We sent a code to {step.email}. Enter it to open your account.</AuthTitle>
            <ConfirmEmail email={step.email} done={enter} />
          </>
        ) : (
          <>
            <AuthTitle title="This address is already in use">If {step.email} is yours, use the code we sent there to set a new password. The old one stops working.</AuthTitle>
            <PasswordByCode email={step.email} done={enter} />
          </>
        )}
        <StartOver onClick={() => setStep(undefined)}>Use another address</StartOver>
      </>
    );
  return (
    <>
      <AuthTitle title="Create an account">Your tests, marks and mistakes are kept in your account, where only you see them.</AuthTitle>
      <form onSubmit={submit} noValidate className="mt-6 space-y-4">
        <Field label="Name" error={errors.full_name?.message}><Input autoComplete="name" autoFocus aria-invalid={!!errors.full_name} {...register("full_name")} /></Field>
        <Field label="Email" error={errors.email?.message}><Input type="email" autoComplete="username" aria-invalid={!!errors.email} {...register("email")} /></Field>
        <NewPassword label="Password" error={errors.password?.message} {...register("password")} />
        {errors.root && <p role="alert" className="text-sm text-bad">{errors.root.message}</p>}
        <Button type="submit" variant="primary" className="w-full" loading={isSubmitting}>Create my account</Button>
      </form>
      <GoogleButton />
      <p className="mt-6 text-sm text-muted">Have an account? <Link href={keep("/login")} className="font-medium text-accent hover:underline">Sign in</Link></p>
    </>
  );
}
