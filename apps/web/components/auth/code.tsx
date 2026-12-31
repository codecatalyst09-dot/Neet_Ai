"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useState, type ComponentProps } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import type { User } from "@neet/shared-types";
import { Button, Field, Input } from "@/components/ui";
import { messageOf } from "@/lib/api";
import * as identity from "@/lib/identity";
import { NewPassword, newPassword } from "./parts";

const code = z.string().trim().regex(/^\d{4,8}$/, "Enter the numbers from the email");
const WAIT = 30;

const CodeField = ({ error, ...p }: { error?: string } & ComponentProps<typeof Input>) => (
  <Field label="Code" error={error}>
    <Input {...p} inputMode="numeric" autoComplete="one-time-code" maxLength={8} autoFocus aria-invalid={!!error} className="text-lg tracking-[0.3em] tabular-nums" />
  </Field>
);

/** Sends another code, not more often than every half minute. */
function SendAgain({ send }: { send: () => Promise<unknown> }) {
  const [left, setLeft] = useState(WAIT);
  const [said, setSaid] = useState("");
  const waiting = left > 0;
  useEffect(() => {
    if (!waiting) return;
    const t = setInterval(() => setLeft((s) => s - 1), 1000);
    return () => clearInterval(t);
  }, [waiting]);
  const again = async () => {
    setLeft(WAIT);
    setSaid("");
    try {
      await send();
      setSaid("A new code is on its way. Older ones no longer work.");
    } catch (e) {
      setSaid(messageOf(e));
    }
  };
  return (
    <div className="mt-6 text-sm text-muted">
      <p>Nothing there? Look in the spam folder. The code works for 5 minutes.</p>
      <Button type="button" size="sm" className="mt-3 tabular-nums" disabled={waiting} onClick={() => void again()}>{waiting ? `Send a new code in ${left} s` : "Send a new code"}</Button>
      <p role="status" className="mt-2">{said}</p>
    </div>
  );
}

/** The code that proves a new account's address. */
export function ConfirmEmail({ email, done }: { email: string; done: (user: User) => Promise<void> | void }) {
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm({ resolver: zodResolver(z.object({ code })), defaultValues: { code: "" } });
  const submit = handleSubmit(async (v) => {
    try {
      await done(await identity.confirm(email, v.code));
    } catch (e) {
      setError("code", { message: messageOf(e) });
    }
  });
  return (
    <>
      <form onSubmit={submit} noValidate className="mt-6 space-y-4">
        <CodeField error={errors.code?.message} {...register("code")} />
        <Button type="submit" variant="primary" className="w-full" loading={isSubmitting}>Confirm my email</Button>
      </form>
      <SendAgain send={() => identity.sendCode(email)} />
    </>
  );
}

/** A new password, allowed by a code sent to the address. */
export function PasswordByCode({ email, done }: { email: string; done: (user: User) => Promise<void> | void }) {
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm({ resolver: zodResolver(z.object({ code, password: newPassword })), defaultValues: { code: "", password: "" } });
  const submit = handleSubmit(async (v) => {
    try {
      await done(await identity.setPassword(email, v.code, v.password));
    } catch (e) {
      const about = e instanceof identity.IdentityError && e.code.startsWith("PASSWORD_") ? "password" : "code";
      setError(about, { message: messageOf(e) });
    }
  });
  return (
    <>
      <form onSubmit={submit} noValidate className="mt-6 space-y-4">
        <CodeField error={errors.code?.message} {...register("code")} />
        <NewPassword label="New password" error={errors.password?.message} {...register("password")} />
        <Button type="submit" variant="primary" className="w-full" loading={isSubmitting}>Save the password</Button>
      </form>
      <SendAgain send={() => identity.sendPasswordCode(email)} />
    </>
  );
}

export const StartOver = ({ onClick, children }: { onClick: () => void; children: string }) => (
  <button type="button" onClick={onClick} className="mt-6 min-h-8 self-start text-sm font-medium text-accent hover:underline">{children}</button>
);
