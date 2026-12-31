"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import type { AdminQuestion, Chapter, Page } from "@neet/shared-types";
import { QuestionEditor } from "@/components/admin/question-editor";
import { SourceLine } from "@/components/citations";
import { MathText } from "@/components/math-text";
import { Badge, Button, Dialog, Empty, Failed, Input, Loading, PageHeader, Pager, Select, type Tone } from "@/components/ui";
import { query, useApi } from "@/lib/api";
import { DIFFICULTY, num, SUBJECT_ORDER, SUBJECTS } from "@/lib/utils";

const STATUS: Record<AdminQuestion["status"], [string, Tone]> = { approved: ["Approved", "good"], pending: ["Waiting for review", "warn"], rejected: ["Rejected", "bad"] };
const FILTERS = ["q", "subject", "chapter_id", "year", "status", "difficulty", "origin", "issue", "page"] as const;

export function QuestionBank() {
  const params = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const f = Object.fromEntries(FILTERS.map((k) => [k, params.get(k) ?? ""])) as Record<(typeof FILTERS)[number], string>;
  const [text, setText] = useState(f.q);
  const [edit, setEdit] = useState<AdminQuestion | null>(null);
  const { data, error, mutate } = useApi<Page<AdminQuestion>>(`/admin/questions${query(f)}`, { keepPreviousData: true });
  const { data: chapters } = useApi<Chapter[]>("/chapters");
  const set = (patch: Partial<typeof f>) => router.replace(path + query({ ...f, page: "", ...patch }), { scroll: false });
  const select = (key: keyof typeof f, label: string, options: [string, string][]) => (
    <Select aria-label={label} className="w-44" value={f[key]} onChange={(e) => set({ [key]: e.target.value, ...(key === "subject" && { chapter_id: "" }) })}>
      <option value="">{label}</option>{options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
    </Select>
  );
  return (
    <>
      <PageHeader title="Questions" note={data && `${num(data.total)} match`} />
      <form role="search" className="mb-5 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); set({ q: text.trim() }); }}>
        <Input type="search" className="max-w-72" aria-label="Search question text or ID" placeholder="Search text or ID" value={text} onChange={(e) => { setText(e.target.value); if (!e.target.value && f.q) set({ q: "" }); }} />
        {select("status", "Any status", [["approved", "Approved"], ["pending", "Waiting for review"], ["rejected", "Rejected"]])}
        {select("issue", "Any condition", [["unverified", "Answer not confirmed"], ["text_unchecked", "Text not checked"], ["duplicate", "Repeats"], ["out_of_syllabus", "Outside the syllabus"]])}
        {select("subject", "All subjects", SUBJECT_ORDER.map((s) => [s, SUBJECTS[s].name]))}
        {select("chapter_id", "All chapters", (chapters ?? []).filter((c) => !f.subject || c.subject === f.subject).map((c) => [String(c.id), c.name]))}
        {select("origin", "Any source", [["pyq", "Past papers"], ["bank", "Question bank"], ["ai", "AI"]])}
        {select("difficulty", "Any difficulty", Object.entries(DIFFICULTY))}
        {select("year", "Any year", Array.from({ length: 26 }, (_, i) => String(2027 - i)).map((y) => [y, y]))}
      </form>
      {error ? <Failed error={error} retry={() => void mutate()} /> : !data ? <Loading rows={6} /> : !data.items.length ? <Empty title="No questions match these filters" action={<Button onClick={() => { setText(""); router.replace(path); }}>Clear filters</Button>} /> : (
        <ul className="divide-y overflow-hidden rounded-lg bg-surface shadow-lift">
          {data.items.map((q) => (
            <li key={q.id} className="flex flex-wrap items-start gap-4 p-4">
              <div className="min-w-0 flex-1 basis-80">
                <div className="line-clamp-3"><MathText text={q.stem.split("\n").slice(0, 4).join("\n")} figures={[]} /></div>
                <div className="mt-2 flex flex-wrap items-center gap-1.5 text-sm text-muted">
                  <Badge tone={STATUS[q.status][1]}>{STATUS[q.status][0]}</Badge>
                  {!q.verified && <Badge tone="warn">Answer not confirmed</Badge>}
                  {q.eligible === false && <Badge tone="warn" title={q.eligibility_reason}>Outside the syllabus</Badge>}
                  {q.duplicate_of && <Badge title={q.duplicate_of}>Repeat</Badge>}
                  {q.show_original && <Badge tone="warn">Text not checked</Badge>}
                  <span>{q.chapter}, {DIFFICULTY[q.difficulty].toLowerCase()}, answer {q.correct_answers.join(", ") || "missing"}.</span>
                  <span><SourceLine full c={{ ...q.source, url: null }} /></span>
                </div>
              </div>
              <Button size="sm" onClick={() => setEdit(q)} aria-label={`Edit ${q.public_id}`}>Edit</Button>
            </li>
          ))}
        </ul>
      )}
      {data && <Pager {...data} onPage={(p) => { set({ page: String(p) }); window.scrollTo(0, 0); }} />}
      <Dialog wide open={!!edit} onClose={() => setEdit(null)} title={edit?.public_id ?? ""} description={edit && <SourceLine full c={edit.source} />}>
        {edit && <QuestionEditor key={edit.id} q={edit} chapters={chapters ?? []} onDone={() => { setEdit(null); void mutate(); }} />}
      </Dialog>
    </>
  );
}
