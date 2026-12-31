"use client";

import { useState } from "react";
import type { AdminFeatures, Pattern, SubjectCode, Syllabus, SyllabusRules, SyllabusVersion } from "@neet/shared-types";
import { Checklist, Effect, LoadDialog } from "@/components/admin/new-syllabus";
import { Badge, Button, Dialog, Failed, Field, Input, Loading, PageHeader, Panel, PanelTitle, Segmented } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf, useApi } from "@/lib/api";
import { cn, num, SUBJECT_ORDER, SUBJECTS } from "@/lib/utils";

export default function SyllabusAdmin() {
  const { data, error, mutate } = useApi<Syllabus>("/syllabus");
  const [picked, setPicked] = useState<string>();
  const [dialog, setDialog] = useState<"load" | "clone" | "activate" | "delete" | null>(null);
  const { data: features } = useApi<AdminFeatures>("/admin/features");
  if (error) return <Failed error={error} retry={() => void mutate()} />;
  if (!data) return <Loading rows={6} />;
  const v = data.versions.find((x) => x.id === picked) ?? data.version;
  return (
    <>
      <PageHeader title="Syllabus versions" note="The active version decides which questions go into new tests. Tests already created don't change." action={<div className="flex flex-wrap gap-2">{features?.long_jobs && <Button variant="primary" onClick={() => setDialog("load")}>Load a new PDF</Button>}<Button onClick={() => setDialog("clone")}>Copy for another year</Button></div>} />
      <ul className="mb-6 divide-y overflow-hidden rounded-lg bg-surface shadow-lift">
        {data.versions.map((x) => (
          <li key={x.id} className={cn("flex flex-wrap items-center gap-3 px-4 py-3", x.id === v.id && "bg-accent-soft")}>
            <button type="button" className="min-w-0 flex-1 basis-64 text-left" aria-pressed={x.id === v.id} onClick={() => setPicked(x.id)}><span className="font-medium">{x.title}</span><span className="block text-sm text-muted">{x.code}. {x.reference}</span></button>
            {x.is_active ? <Badge tone="good">Active</Badge> : x.id === v.id && <Activate v={x} onActivate={() => setDialog("activate")} onDelete={() => setDialog("delete")} />}
          </li>
        ))}
      </ul>
      {!v.is_active && <Changes key={`c${v.id}`} v={v} />}
      <PatternForm key={v.id} v={v} onSaved={() => void mutate()} />
      <Rules key={`r${v.id}`} v={v} />
      {dialog === "load" && <LoadDialog open year={data.version.exam_year} onClose={() => setDialog(null)} onDone={(id) => { setDialog(null); setPicked(id); void mutate(); }} />}
      <Dialog open={dialog === "delete"} onClose={() => setDialog(null)} title={`Delete ${v.code}?`} description="The draft and the choices made in it are lost. Students are not affected.">
        <div className="flex justify-end gap-2"><Button onClick={() => setDialog(null)}>Keep it</Button><Button variant="danger" onClick={async () => {
          try { await api(`/admin/syllabus/${v.id}`, { method: "DELETE" }); setDialog(null); setPicked(undefined); toast.ok(`${v.code} deleted`); void mutate(); } catch (e) { toast.fail(messageOf(e)); }
        }}>Delete</Button></div>
      </Dialog>
      <CloneDialog open={dialog === "clone"} from={v} onClose={() => setDialog(null)} onDone={(id) => { setDialog(null); setPicked(id); void mutate(); }} />
      <Dialog open={dialog === "activate"} onClose={() => setDialog(null)} title={`Use ${v.title}?`} description="All new tests will follow this version from now on. You can switch back at any time.">
        <div className="flex justify-end gap-2"><Button onClick={() => setDialog(null)}>Cancel</Button><Button variant="primary" onClick={async () => {
          try { await api(`/admin/syllabus/${v.id}`, { method: "PATCH", json: { is_active: true } }); setDialog(null); toast.ok(`${v.code} is active`); void mutate(); } catch (e) { toast.fail(messageOf(e)); }
        }}>Make active</Button></div>
      </Dialog>
    </>
  );
}

/** A version with unchecked changes cannot go live. */
function Activate({ v, onActivate, onDelete }: { v: SyllabusVersion; onActivate: () => void; onDelete: () => void }) {
  const { data } = useApi<SyllabusRules>(`/admin/syllabus/${v.id}/rules`);
  const left = data?.review?.filter((i) => !i.checked).length ?? 0;
  return (
    <span className="flex flex-wrap items-center gap-2">
      {left > 0 && <span className="text-sm text-muted">{left} {left === 1 ? "change" : "changes"} to check first</span>}
      <Button size="sm" variant="ghost" onClick={onDelete}>Delete</Button>
      <Button size="sm" disabled={!data || left > 0} onClick={onActivate}>Make active</Button>
    </span>
  );
}

function Changes({ v }: { v: SyllabusVersion }) {
  const { data, mutate } = useApi<SyllabusRules>(`/admin/syllabus/${v.id}/rules`);
  if (!data) return null;
  return <><Checklist v={v} rules={data} onChange={() => mutate()} /><Effect v={v} state={`${data.eligible}-${data.exclusions.filter((x) => x.is_enabled).length}`} /></>;
}

function PatternForm({ v, onSaved }: { v: SyllabusVersion; onSaved: () => void }) {
  const [p, setP] = useState<Pattern>(v.pattern);
  const [busy, setBusy] = useState(false);
  const total = p.sections.reduce((a, s) => a + s.count, 0);
  const changed = JSON.stringify(p) !== JSON.stringify(v.pattern);
  async function save() {
    setBusy(true);
    try { await api(`/admin/syllabus/${v.id}`, { method: "PATCH", json: { pattern: { ...p, total_questions: total } } }); toast.ok("Exam pattern saved"); onSaved(); } catch (e) { toast.fail(messageOf(e)); }
    setBusy(false);
  }
  const box = (label: string, value: number, set: (n: number) => void, min = 1) => <Field label={label}><Input type="number" min={min} value={Number.isNaN(value) ? "" : value} onChange={(e) => set(e.target.valueAsNumber)} /></Field>;
  return (
    <Panel className="mb-6">
      <PanelTitle note={`Full mocks from this version: ${Number.isNaN(total) ? "–" : total} questions, ${Number.isNaN(total) ? "–" : total * p.marks_correct} marks`}>Exam pattern</PanelTitle>
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-6">
        {p.sections.map((s, i) => <div key={s.subject}>{box(SUBJECTS[s.subject].name, s.count, (n) => setP({ ...p, sections: p.sections.map((x, j) => (j === i ? { ...x, count: n } : x)) }))}</div>)}
        {box("Minutes", p.duration_minutes, (n) => setP({ ...p, duration_minutes: n }))}
        {box("Right answer", p.marks_correct, (n) => setP({ ...p, marks_correct: n }))}
        {box("Wrong answer", p.marks_wrong, (n) => setP({ ...p, marks_wrong: n }), -10)}
      </div>
      {changed && <div className="mt-4 flex gap-2"><Button variant="primary" loading={busy} onClick={() => void save()}>Save pattern</Button><Button onClick={() => setP(v.pattern)}>Undo</Button></div>}
    </Panel>
  );
}

function Rules({ v }: { v: SyllabusVersion }) {
  const { data, error, mutate } = useApi<SyllabusRules>(`/admin/syllabus/${v.id}/rules`);
  const [subject, setSubject] = useState<SubjectCode>("physics");
  const [busy, setBusy] = useState<string>();
  async function flip(key: string, path: string, json: unknown) {
    setBusy(key);
    try { await api(path, { method: "PATCH", json }); await mutate(); } catch (e) { toast.fail(messageOf(e)); }
    setBusy(undefined);
  }
  if (error) return <Failed error={error} retry={() => void mutate()} />;
  if (!data) return <Loading />;
  const chapters = [...new Set(data.entries.filter((e) => e.subject === subject).map((e) => e.chapter_id))].map((id) => data.entries.filter((e) => e.chapter_id === id));
  const tick = (e: SyllabusRules["entries"][number], label: string) => (
    <label className="flex items-start gap-2.5 py-1">
      <input type="checkbox" className="mt-1 size-4 shrink-0 accent-(--accent)" checked={e.included} disabled={!!busy} onChange={() => void flip(`e${e.id}`, `/admin/syllabus/entries/${e.id}`, { included: !e.included, note: e.note })} />
      <span className={cn("min-w-0", !e.included && "text-muted")}>{label}{e.note && <span className="block text-sm text-muted">{e.note}</span>}</span>
    </label>
  );
  return (
    <Panel>
      <PanelTitle note={busy ? "Checking every question again…" : `${num(data.eligible)} questions are inside, ${num(data.ineligible)} outside`} action={<Segmented label="Subject" value={subject} onChange={setSubject} options={SUBJECT_ORDER.map((s) => ({ value: s, label: SUBJECTS[s].name }))} />}>What is in the syllabus</PanelTitle>
      <ul className="divide-y">
        {chapters.map((rows) => {
          const chapter = rows.find((r) => !r.topic_id);
          const topics = rows.filter((r) => r.topic_id);
          return (
            <li key={rows[0].chapter_id} className="py-1.5">
              {chapter ? tick(chapter, chapter.chapter) : <p className="py-1 font-medium">{rows[0].chapter}</p>}
              {topics.length > 0 && <details className="ml-6.5"><summary className="text-sm text-muted">{topics.filter((t) => t.included).length} of {topics.length} topics in</summary><div className="grid gap-x-6 py-1 sm:grid-cols-2">{topics.map((t) => <div key={t.id}>{tick(t, t.topic!)}</div>)}</div></details>}
            </li>
          );
        })}
      </ul>
      <h3 className="mt-6 font-semibold">Removed smaller topics</h3>
      <p className="mb-2 text-sm text-muted">A ticked rule keeps matching questions out of new tests.</p>
      <div className="grid gap-x-6 sm:grid-cols-2">
        {data.exclusions.map((x) => <label key={x.id} className="flex items-start gap-2.5 py-1"><input type="checkbox" className="mt-1 size-4 shrink-0 accent-(--accent)" checked={x.is_enabled} disabled={!!busy} onChange={() => void flip(`x${x.id}`, `/admin/syllabus/exclusions/${x.id}`, { is_enabled: !x.is_enabled })} /><span>{x.label}</span></label>)}
      </div>
    </Panel>
  );
}

function CloneDialog({ open, from, onClose, onDone }: { open: boolean; from: SyllabusVersion; onClose: () => void; onDone: (id: string) => void }) {
  const next = Math.min(2040, from.exam_year + 1);
  const [year, setYear] = useState(String(next));
  const [title, setTitle] = useState(`NEET UG ${next}`);
  const [busy, setBusy] = useState(false);
  async function create() {
    setBusy(true);
    try { const r = await api<{ id: string }>(`/admin/syllabus/${from.id}/clone`, { json: { code: `NEET_${year}`, title, exam_year: Number(year) } }); toast.ok("Copied. Edit what changed, then make it active."); onDone(r.id); } catch (e) { toast.fail(messageOf(e)); }
    setBusy(false);
  }
  return (
    <Dialog open={open} onClose={onClose} title={`Copy ${from.code}`} description="The copy stays inactive until you check it against the new official notice and make it active.">
      <div className="space-y-4">
        <Field label="Exam year"><Input type="number" min={2026} max={2040} value={year} onChange={(e) => { setYear(e.target.value); setTitle(`NEET UG ${e.target.value}`); }} /></Field>
        <Field label="Title"><Input value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} /></Field>
        <Button variant="primary" className="w-full" loading={busy} disabled={!/^20\d\d$/.test(year) || title.trim().length < 3} onClick={() => void create()}>Create copy</Button>
      </div>
    </Dialog>
  );
}
