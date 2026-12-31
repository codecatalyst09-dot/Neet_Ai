"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { PasswordByCode } from "@/components/auth/code";
import { NewPassword, newPassword } from "@/components/auth/parts";
import { useSession } from "@/components/session";
import { setTheme, useDark } from "@/components/theme-toggle";
import { Button, Field, Input, PageHeader, Panel, PanelTitle, Segmented } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf } from "@/lib/api";
import { sendPasswordCode } from "@/lib/identity";

const optional = (min: number, max: number, message: string) => z.string().refine((v) => v === "" || (/^\d+$/.test(v) && +v >= min && +v <= max), message);
const schema = z.object({ full_name: z.string().trim().min(1, "Enter your name").max(120), target_year: optional(2026, 2040, "Enter a year from 2026"), target_score: optional(0, 720, "Enter a score from 0 to 720") });

const passwords = z.object({ current: z.string(), password: newPassword });

/** An account in Neon Auth: a mailed code allows the new password, whether there was one before or only Google. */
function PasswordFromEmail() {
  const { user, reload } = useSession();
  const [asked, setAsked] = useState(false);
  const [busy, setBusy] = useState(false);
  const ask = async () => {
    setBusy(true);
    try {
      await sendPasswordCode(user.email);
      setAsked(true);
    } catch (e) { toast.fail(messageOf(e)); }
    setBusy(false);
  };
  const done = () => { setAsked(false); reload(); toast.ok("Password saved. Your other devices are signed out"); };
  if (asked) return <><p className="text-sm text-muted">We sent a code to {user.email}.</p><PasswordByCode email={user.email} done={done} /></>;
  return <><p className="mb-4 text-sm text-muted text-pretty">To set or change your password, we send a code to your email. Google keeps working too, if you use it.</p><Button onClick={() => void ask()} loading={busy}>Email me a code</Button></>;
}

function SignInPanel() {
  const { user, reload } = useSession();
  const { register, handleSubmit, setError, reset, formState: { errors, isSubmitting } } = useForm<z.infer<typeof passwords>>({ resolver: zodResolver(passwords), defaultValues: { current: "", password: "" } });
  const submit = handleSubmit(async (v) => {
    try {
      await api("/auth/password", { json: v });
      reset();
      reload();
      toast.ok("Password saved. Your other devices are signed out");
    } catch (e) {
      const message = messageOf(e);
      setError(message.startsWith("password: ") ? "password" : "current", { message: message.replace(/^password: /, "") });
    }
  });
  return (
    <Panel>
      <PanelTitle note={user.verified ? "Email confirmed" : "Email and password"}>Sign-in</PanelTitle>
      {user.role === "admin" ? <p className="text-sm text-muted">The administrator&apos;s password is set in the server&apos;s settings.</p> : user.verified ? <PasswordFromEmail /> : (
        <form onSubmit={submit} noValidate className="space-y-4">
          <Field label="Current password" error={errors.current?.message}><Input type="password" autoComplete="current-password" aria-invalid={!!errors.current} {...register("current")} /></Field>
          <NewPassword label="New password" error={errors.password?.message} {...register("password")} />
          <Button type="submit" loading={isSubmitting}>Change password</Button>
        </form>
      )}
    </Panel>
  );
}

export default function SettingsPage() {
  const { user, reload } = useSession();
  const dark = useDark();
  const { register, handleSubmit, formState: { errors, isSubmitting, isDirty }, reset } = useForm<z.infer<typeof schema>>({
    resolver: zodResolver(schema), defaultValues: { full_name: user.full_name, target_year: String(user.target_year ?? ""), target_score: String(user.target_score ?? "") },
  });
  const submit = handleSubmit(async (v) => {
    try {
      await api("/auth/me", { method: "PATCH", json: { full_name: v.full_name, target_year: v.target_year ? +v.target_year : null, target_score: v.target_score ? +v.target_score : null } });
      reset(v);
      reload();
      toast.ok("Saved");
    } catch (e) { toast.fail(messageOf(e)); }
  });
  return (
    <>
      <PageHeader title="Settings" />
      <div className="max-w-xl space-y-6">
        <Panel>
          <PanelTitle note={user.email}>Profile</PanelTitle>
          <form onSubmit={submit} className="space-y-4">
            <Field label="Name" error={errors.full_name?.message}><Input autoComplete="name" {...register("full_name")} /></Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Exam year" error={errors.target_year?.message}><Input inputMode="numeric" {...register("target_year")} /></Field>
              <Field label="Target score" hint="Out of 720. Drawn as a line on your marks chart" error={errors.target_score?.message}><Input inputMode="numeric" {...register("target_score")} /></Field>
            </div>
            <Button type="submit" variant="primary" disabled={!isDirty} loading={isSubmitting}>Save profile</Button>
          </form>
        </Panel>
        <SignInPanel />
        <Panel><PanelTitle>Theme</PanelTitle><Segmented label="Theme" value={dark ? "dark" : "light"} onChange={(v) => setTheme(v === "dark")} options={[{ value: "light", label: "Light" }, { value: "dark", label: "Dark" }]} /></Panel>
      </div>
    </>
  );
}
