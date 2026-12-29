"use client";

import { useState } from "react";
import type { AdminQuestion, Chapter, Difficulty, Letter, Topic } from "@neet/shared-types";
import { MathText } from "@/components/math-text";
import { Options, Original, Stem } from "@/components/question";
import { Button, Field, Select, Textarea } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf, useApi } from "@/lib/api";
import { DIFFICULTY, SUBJECT_ORDER, SUBJECTS } from "@/lib/utils";

const LETTERS: Letter[] = ["A", "B", "C", "D"];

export function QuestionEditor({ q, chapters, onDone }: { q: AdminQuestion; chapters: Chapter[]; onDone: () => void }) {
  const start = {
    stem: q.stem, options: Object.fromEntries(q.options.map((o) => [o.label, o.text])) as Record<Letter, string>, answers: q.correct_answers, dropped: q.scoring === "dropped",
    chapter_id: q.chapter_id, topic_id: q.topic_id, difficulty: q.difficulty, solution: q.solution ?? "", show_original: q.show_original,
  };
  const [v, setV] = useState(start);
  const [busy, setBusy] = useState<string>();
  const [error, setError] = useState<string>();
  const [sure, setSure] = useState(false);
  const { data: topics } = useApi<Topic[]>(`/topics?chapter_id=${v.chapter_id}`);
  const preview = { ...q, stem: v.stem, show_original: v.show_original, options: q.options.map((o) => ({ ...o, text: v.options[o.label] })) };

  /** only what changed is sent, so an untouched answer keeps its source */
  function changes() {
    const p: Record<string, unknown> = {};
    if (v.stem !== start.stem) p.stem = v.stem;
    if (LETTERS.some((l) => v.options[l] !== start.options[l])) p.options = v.options;
    if (v.answers.join() !== start.answers.join() || v.dropped !== start.dropped) {
      p.correct_answers = v.answers;
      p.scoring = v.dropped ? "dropped" : v.answers.length > 1 ? "multiple" : "normal";
    }
    for (const k of ["chapter_id", "topic_id", "difficulty", "show_original"] as const) if (v[k] !== start[k]) p[k] = v[k];
    if (v.solution !== start.solution) p.solution = v.solution || null;
    return p;
  }
  async function save(kind: string, extra: Record<string, unknown> = {}) {
    setBusy(kind);
    setError(undefined);
    try {
      const r = await api<AdminQuestion>(`/admin/questions/${q.id}`, { method: "PATCH", json: { ...changes(), ...extra } });
      toast.ok(r.regraded_attempts ? `Saved. ${r.regraded_attempts} finished test${r.regraded_attempts > 1 ? "s were" : " was"} marked again.` : "Saved");
      onDone();
    } catch (e) { setError(messageOf(e)); setBusy(undefined); }
  }
  async function remove() {
    setBusy("delete");
    try { await api(`/admin/questions/${q.id}`, { method: "DELETE" }); toast.ok("Removed from the bank"); onDone(); } catch (e) { setError(messageOf(e)); setBusy(undefined); }
  }

  return (
    <div className="space-y-6">
      <div className="rounded-md bg-sunken p-4"><Stem q={preview} /><div className="mt-4"><Options q={preview} selected={null} correct={v.answers} /></div>{v.solution && <div className="mt-4 border-t pt-3"><MathText text={v.solution} /></div>}</div>
      {q.original_url && !v.show_original && <details><summary className="font-medium text-accent">As printed</summary><Original url={q.original_url} className="mt-3" /></details>}
      {q.parse_issues.length > 0 && <p className="text-warn">Found while importing: {q.parse_issues.join(", ").replaceAll("_", " ")}.</p>}
      {q.quality?.checks && (
        <details><summary className="font-medium text-accent">Checks on this AI question</summary><dl className="mt-2 space-y-1 text-sm">{Object.entries(q.quality.checks).map(([k, x]) => <div key={k} className="flex gap-3"><dt className="w-48 shrink-0 text-muted">{k.replaceAll("_", " ")}</dt><dd className="min-w-0">{String(x)}</dd></div>)}</dl></details>
      )}
      <Field label="Question" hint="Put maths between $ signs. [[figure]] marks where a picture goes."><Textarea className="min-h-32 font-mono text-sm" value={v.stem} onChange={(e) => setV({ ...v, stem: e.target.value })} /></Field>
      <fieldset>
        <legend className="mb-2 text-sm font-medium">Options. Tick the correct one.</legend>
        <div className="space-y-2">
          {LETTERS.map((l) => (
            <div key={l} className="flex items-center gap-3">
              <label className="flex w-12 shrink-0 items-center gap-2"><input type="checkbox" className="size-4 accent-(--accent)" aria-label={`${l} is correct`} checked={v.answers.includes(l)} onChange={() => setV({ ...v, answers: v.answers.includes(l) ? v.answers.filter((x) => x !== l) : [...v.answers, l].sort() })} />{l}</label>
              <Textarea rows={1} aria-label={`Option ${l}`} className="min-h-10 font-mono text-sm" value={v.options[l]} onChange={(e) => setV({ ...v, options: { ...v.options, [l]: e.target.value } })} />
            </div>
          ))}
        </div>
        <label className="mt-3 flex items-center gap-2.5"><input type="checkbox" className="size-4 accent-(--accent)" checked={v.dropped} onChange={(e) => setV({ ...v, dropped: e.target.checked })} />Dropped by the exam board: everyone gets full marks</label>
      </fieldset>
      <div className="grid gap-4 sm:grid-cols-3">
        <Field label="Chapter"><Select value={v.chapter_id} onChange={(e) => setV({ ...v, chapter_id: Number(e.target.value), topic_id: null })}>{SUBJECT_ORDER.map((s) => <optgroup key={s} label={SUBJECTS[s].name}>{chapters.filter((c) => c.subject === s).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</optgroup>)}{!chapters.some((c) => c.id === v.chapter_id) && <option value={v.chapter_id}>{q.chapter} (outside the syllabus)</option>}</Select></Field>
        <Field label="Topic"><Select value={v.topic_id ?? ""} onChange={(e) => setV({ ...v, topic_id: Number(e.target.value) || null })}><option value="">Not set</option>{topics?.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</Select></Field>
        <Field label="Difficulty"><Select value={v.difficulty} onChange={(e) => setV({ ...v, difficulty: e.target.value as Difficulty })}>{Object.entries(DIFFICULTY).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
      </div>
      <Field label="Solution"><Textarea value={v.solution} onChange={(e) => setV({ ...v, solution: e.target.value })} /></Field>
      {q.original_url && <label className="flex items-center gap-2.5"><input type="checkbox" className="size-4 accent-(--accent)" checked={v.show_original} onChange={(e) => setV({ ...v, show_original: e.target.checked })} />Show students the printed picture instead of the text</label>}
      {error && <p role="alert" className="text-bad">{error}</p>}
      <div className="flex flex-wrap gap-2 border-t pt-5">
        {sure ? (
          <><span className="self-center">Remove it from the bank? Finished tests keep it.</span><Button variant="danger" loading={busy === "delete"} onClick={() => void remove()}>Remove</Button><Button onClick={() => setSure(false)}>Keep</Button></>
        ) : (
          <>
            <Button variant="primary" loading={busy === "save"} disabled={!!busy || !Object.keys(changes()).length} onClick={() => void save("save")}>Save changes</Button>
            {(q.status !== "approved" || !q.verified) && <Button loading={busy === "approve"} disabled={!!busy} onClick={() => void save("approve", { status: "approved" })}>{q.status === "approved" ? "Confirm the answer" : "Approve"}</Button>}
            {q.status !== "rejected" && <Button loading={busy === "reject"} disabled={!!busy} onClick={() => void save("reject", { status: "rejected" })}>Reject</Button>}
            <Button variant="danger" className="ml-auto" disabled={!!busy} onClick={() => setSure(true)}>Remove</Button>
          </>
        )}
      </div>
    </div>
  );
}
