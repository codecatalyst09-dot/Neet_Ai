"use client";

import { useState } from "react";
import type { EffectSide, SyllabusChange, SyllabusEffect, SyllabusRules, SyllabusVersion } from "@neet/shared-types";
import { MathText } from "@/components/math-text";
import { Badge, Button, Dialog, Failed, Field, Input, Panel, PanelTitle, Skeleton } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf, useApi } from "@/lib/api";
import { num, SUBJECTS } from "@/lib/utils";

/** Upload next year's official PDF. The server compares it with the active syllabus. */
export function LoadDialog({ open, year: active, onClose, onDone }: { open: boolean; year: number; onClose: () => void; onDone: (id: string) => void }) {
  const [year, setYear] = useState(String(active + 1));
  const [file, setFile] = useState<File>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  async function load() {
    const form = new FormData();
    form.set("file", file!);
    form.set("year", year);
    setBusy(true);
    setError(undefined);
    try {
      const r = await api<{ id: string; changed_units: number; warning: string }>("/admin/syllabus/load", { form });
      if (r.warning) toast.fail(r.warning);
      toast.ok(r.changed_units ? `Loaded. ${r.changed_units} ${r.changed_units === 1 ? "unit" : "units"} to check.` : "Loaded. Its text is the same as the active syllabus.");
      setFile(undefined);
      onDone(r.id);
    } catch (e) { setError(messageOf(e)); }
    setBusy(false);
  }
  return (
    <Dialog open={open} onClose={() => !busy && onClose()} title="Load a new syllabus" description="Use the official PDF from nta.ac.in or nmc.org.in. Students keep the active syllabus until you have checked every change.">
      <div className="space-y-4">
        <Field label="Exam year"><Input type="number" min={2026} max={2040} value={year} onChange={(e) => setYear(e.target.value)} /></Field>
        <Field label="Official PDF"><Input type="file" accept="application/pdf" className="py-2" onChange={(e) => setFile(e.target.files?.[0])} /></Field>
        {error && <p role="alert" className="text-bad">{error}</p>}
        <Button variant="primary" className="w-full" loading={busy} disabled={!file || !/^20\d\d$/.test(year)} onClick={() => void load()}>{busy ? "Comparing with every question…" : "Load and compare"}</Button>
      </div>
    </Dialog>
  );
}

const STATUS = { changed: "Changed", new: "New unit", gone: "Removed" } as const;

/** What differs from the old text, unit by unit, to be ticked off by a person. */
export function Checklist({ v, rules, onChange }: { v: SyllabusVersion; rules: SyllabusRules; onChange: () => Promise<unknown> }) {
  const [busy, setBusy] = useState<string>();
  const items = rules.review ?? [];
  const left = items.filter((i) => !i.checked).length;
  async function send(key: string, path: string, json: unknown) {
    setBusy(key);
    try { await api(path, { method: "PATCH", json }); await onChange(); } catch (e) { toast.fail(messageOf(e)); }
    setBusy(undefined);
  }
  if (!items.length) return null;
  const box = (key: string, checked: boolean, label: string, path: string, json: unknown) => (
    <label key={key} className="flex items-start gap-2.5 py-1"><input type="checkbox" className="mt-1 size-4 shrink-0 accent-(--accent)" checked={checked} disabled={!!busy} onChange={() => void send(key, path, json)} /><span className="min-w-0">{label}</span></label>
  );
  const back = (i: SyllabusChange, b: SyllabusChange["back"][number]) => {
    if (b.type === "named") return box(`n${i.id}${b.label}`, b.allowed, `${b.label} (${b.questions.length} ${b.questions.length === 1 ? "question" : "questions"})`, `/admin/syllabus/${v.id}/review/${i.id}`, { allow: b.label, allowed: !b.allowed });
    if (b.type === "rule") { const on = !rules.exclusions.find((x) => x.id === b.id)?.is_enabled; return box(`x${b.id}`, on, b.label, `/admin/syllabus/exclusions/${b.id}`, { is_enabled: on }); }
    const on = !!rules.entries.find((e) => e.id === b.id)?.included;
    return box(`e${b.id}`, on, b.label, `/admin/syllabus/entries/${b.id}`, { included: !on });
  };
  return (
    <Panel className="mb-6">
      <PanelTitle note={busy ? "Checking every question again…" : left ? `${left} of ${items.length} still to check. Compare each one with the official PDF.` : "Every changed unit has been checked."}>Changes from the last syllabus</PanelTitle>
      <ul className="divide-y">
        {items.map((i) => (
          <li key={i.id} className="py-4">
            <div className="flex flex-wrap items-center gap-2">
              <span className="size-2 rounded-full" style={{ background: SUBJECTS[i.subject].color }} aria-hidden />
              <h3 className="font-medium">{SUBJECTS[i.subject].name} unit {i.number}: {i.title}</h3>
              <Badge tone={i.status === "gone" ? "bad" : i.status === "new" ? "accent" : "warn"}>{STATUS[i.status]}</Badge>
            </div>
            <div className="mt-2 grid gap-x-6 gap-y-3 sm:grid-cols-2">
              {i.removed.length > 0 && <div><h4 className="text-sm font-medium text-bad">Taken out</h4><ul className="list-disc pl-5">{i.removed.map((p) => <li key={p}>{p}</li>)}</ul></div>}
              {i.added.length > 0 && <div><h4 className="text-sm font-medium text-good">Added</h4><ul className="list-disc pl-5">{i.added.map((p) => <li key={p}>{p}</li>)}</ul></div>}
            </div>
            {(i.topics.length > 0 || i.rules.length > 0) && (
              <fieldset className="mt-3"><legend className="text-sm text-muted">Keep these in the syllabus</legend>
                {i.topics.map((t) => { const on = !!rules.entries.find((e) => e.id === t.entry_id)?.included; return box(`e${t.entry_id}`, on, `Topic: ${t.name}`, `/admin/syllabus/entries/${t.entry_id}`, { included: !on }); })}
                {i.rules.map((x) => { const on = !rules.exclusions.find((e) => e.id === x.id)?.is_enabled; return box(`x${x.id}`, on, `Questions about: ${x.label}`, `/admin/syllabus/exclusions/${x.id}`, { is_enabled: on }); })}
              </fieldset>
            )}
            {i.back.length > 0 && <fieldset className="mt-3"><legend className="text-sm text-muted">Left out last year, and named in the new text. Tick to allow.</legend>{i.back.map((b) => back(i, b))}</fieldset>}
            <label className="mt-3 inline-flex min-h-10 items-center gap-2.5 rounded-full bg-sunken px-4 font-medium"><input type="checkbox" className="size-4 accent-(--accent)" checked={i.checked} disabled={!!busy} onChange={() => void send(`c${i.id}`, `/admin/syllabus/${v.id}/review/${i.id}`, { checked: !i.checked })} />Checked against the PDF<span className="sr-only">: {i.title}</span></label>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function Side({ title, side, none }: { title: string; side: EffectSide; none: string }) {
  return (
    <div>
      <h3 className="mb-1 font-medium">{title}: {num(side.total)}</h3>
      {!side.total ? <p className="text-sm text-muted">{none}</p> : (
        <ul className="divide-y">
          {side.groups.map((g) => (
            <li key={g.reason} className="py-1.5"><details><summary><b className="tabular-nums">{g.count}</b> {g.reason}</summary>
              <ul className="mt-1 space-y-2 pl-4 text-sm">{g.examples.map((e) => <li key={e.public_id}><span className="text-muted">{e.public_id}, {e.chapter}</span><div className="line-clamp-3"><MathText text={e.stem} figures={[]} /></div></li>)}</ul></details></li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Which past questions would leave or join the tests if this version became active. `state` changes when a rule does. */
export function Effect({ v, state }: { v: SyllabusVersion; state: string }) {
  const { data, error, mutate } = useApi<SyllabusEffect>(`/admin/syllabus/${v.id}/effect?at=${state}`, { keepPreviousData: true });
  if (error) return error.status === 404 ? null : <Failed error={error} retry={() => void mutate()} />;
  if (!data) return <Skeleton className="mb-6 h-32" />;
  if (!data.compared_with) return null;
  return (
    <Panel className="mb-6">
      <PanelTitle note={`Compared with ${data.compared_with}. Open a line for examples.`}>What this does to past questions</PanelTitle>
      <div className="grid gap-6 lg:grid-cols-2">
        <Side title="No longer used" side={data.leaving} none="No question leaves." />
        <Side title="Used again" side={data.coming} none="No question comes back." />
      </div>
    </Panel>
  );
}
