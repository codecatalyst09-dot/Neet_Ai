"use client";

import { useState, type ComponentProps } from "react";
import { z } from "zod";
import { Button, Field, Input } from "@/components/ui";
import { messageOf } from "@/lib/api";
import { google } from "@/lib/identity";
import { useNext, useSignInOptions } from "./use-auth";

export const newPassword = z.string().min(8, "Use at least 8 characters").max(72, "Use at most 72 characters")
  .refine((v) => new Set(v).size > 2 && !/^(password|qwerty|iloveyou|student|admin|abcd?|neet)?\d*$/i.test(v), "This password is too easy to guess");

/** Continue with Google, which Neon Auth handles. */
export function GoogleButton() {
  const options = useSignInOptions();
  const { next } = useNext();
  const [state, setState] = useState<{ busy?: boolean; problem?: string }>({});
  if (!options?.neon) return null;
  const go = async () => {
    setState({ busy: true });
    try {
      await google(next); // the page is about to leave, so the button stays busy
    } catch (e) {
      setState({ problem: messageOf(e) });
    }
  };
  return (
    <div className="enter">
      <p className="my-5 flex items-center gap-3 text-sm text-muted before:h-px before:flex-1 before:bg-line after:h-px after:flex-1 after:bg-line">or</p>
      <Button type="button" className="w-full" loading={state.busy} onClick={() => void go()}>
          <svg viewBox="0 0 48 48" className="size-[18px]" aria-hidden>
            <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
            <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
            <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
            <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
          </svg>
          Continue with Google
      </Button>
      {state.problem && <p role="alert" className="mt-2 text-sm text-bad">{state.problem}</p>}
    </div>
  );
}

/** A new password, with a way to check what was typed. */
export function NewPassword({ label, error, ...p }: { label: string; error?: string } & ComponentProps<typeof Input>) {
  const [shown, setShown] = useState(false);
  return (
    <div>
      <Field label={label} error={error} hint="At least 8 characters"><Input {...p} type={shown ? "text" : "password"} autoComplete="new-password" aria-invalid={!!error} /></Field>
      <label className="mt-2 inline-flex min-h-8 items-center gap-2 text-sm text-muted">
        <input type="checkbox" checked={shown} onChange={(e) => setShown(e.target.checked)} className="size-4 accent-accent" /> Show it
      </label>
    </div>
  );
}
