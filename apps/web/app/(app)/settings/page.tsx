"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { useSession } from "@/components/session";
import { setTheme, useDark } from "@/components/theme-toggle";
import { Button, Field, Input, PageHeader, Panel, PanelTitle, Segmented } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf } from "@/lib/api";

const optional = (min: number, max: number, message: string) => z.string().refine((v) => v === "" || (/^\d+$/.test(v) && +v >= min && +v <= max), message);
const schema = z.object({ full_name: z.string().trim().min(1, "Enter your name").max(120), target_year: optional(2026, 2040, "Enter a year from 2026"), target_score: optional(0, 720, "Enter a score from 0 to 720") });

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
        <Panel><PanelTitle>Theme</PanelTitle><Segmented label="Theme" value={dark ? "dark" : "light"} onChange={(v) => setTheme(v === "dark")} options={[{ value: "light", label: "Light" }, { value: "dark", label: "Dark" }]} /></Panel>
      </div>
    </>
  );
}
