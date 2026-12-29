"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useRouter, useSearchParams } from "next/navigation";
import { useForm } from "react-hook-form";
import { useSWRConfig } from "swr";
import { z } from "zod";
import type { User } from "@neet/shared-types";
import { Button, Field, Input } from "@/components/ui";
import { api, messageOf } from "@/lib/api";

const schema = z.object({ email: z.email("Enter your email address"), password: z.string().min(1, "Enter your password") });

/** Only paths inside this site, so a crafted link cannot send someone elsewhere after signing in. */
export const safeNext = (next: string | null) => (next && /^\/(?![/\\])/.test(next) ? next : null);

export function LoginForm() {
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const { mutate } = useSWRConfig();
  const { register, handleSubmit, setError, formState: { errors, isSubmitting } } = useForm<z.infer<typeof schema>>({ resolver: zodResolver(schema) });

  const submit = handleSubmit(async (values) => {
    try {
      const user = await api<User>("/auth/login", { json: values });
      await mutate("/auth/me", user, { revalidate: false });
      router.replace(next ?? (user.role === "admin" ? "/admin" : "/dashboard"));
    } catch (e) {
      setError("root", { message: messageOf(e) });
    }
  });

  return (
    <form onSubmit={submit} noValidate className="mt-6 space-y-4">
      <Field label="Email" error={errors.email?.message}>
        <Input type="email" autoComplete="username" autoFocus aria-invalid={!!errors.email} {...register("email")} />
      </Field>
      <Field label="Password" error={errors.password?.message}>
        <Input type="password" autoComplete="current-password" aria-invalid={!!errors.password} {...register("password")} />
      </Field>
      {errors.root && <p role="alert" className="text-sm text-bad">{errors.root.message}</p>}
      <Button type="submit" variant="primary" className="w-full" loading={isSubmitting}>Sign in</Button>
    </form>
  );
}
