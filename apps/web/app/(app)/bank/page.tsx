"use client";

import { BookOpen, FileText, Sigma } from "lucide-react";
import { useState } from "react";
import type { BankChapter, SubjectCode } from "@neet/shared-types";
import { Spin } from "@/components/art";
import { CreateTestButton } from "@/components/create-test";
import { Failed, Loading, PageHeader, Panel, Segmented } from "@/components/ui";
import { useApi } from "@/lib/api";
import { num, SUBJECT_ORDER, SUBJECTS } from "@/lib/utils";

const leftOut = (c: BankChapter) =>
  [
    c.repeats && `${c.repeats} already in the past papers`,
    c.outside && `${c.outside} outside the syllabus`,
    c.unverified && `${c.unverified} with a doubtful answer`,
  ].filter(Boolean).join(", ");

export default function BankPage() {
  const { data, error, mutate } = useApi<BankChapter[]>("/question-bank");
  const [subject, setSubject] = useState<SubjectCode>("physics");
  if (error) return <Failed error={error} retry={() => void mutate()} />;
  if (!data) return <Loading rows={6} />;
  const mine = data.filter((c) => c.subject === subject);
  const usable = mine.reduce((a, c) => a + c.usable, 0);
  return (
    <>
      <PageHeader title="Question bank" note="Questions from the Allen and RankUp question banks, filed under their NCERT chapter and checked against the syllabus."
        action={<Segmented label="Subject" value={subject} onChange={setSubject} options={SUBJECT_ORDER.map((s) => ({ value: s, label: SUBJECTS[s].name }))} />} art={<Spin key={subject} subject={subject} />} />
      {!mine.length ? <Panel><p className="text-muted">No question bank is stored for {SUBJECTS[subject].name} yet.</p></Panel> : (
        <>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <p className="text-muted"><b className="font-medium text-ink tabular-nums">{num(usable)}</b> questions to practise in {mine.filter((c) => c.usable).length} chapters</p>
            <CreateTestButton variant="primary" disabled={!usable} config={{ kind: "subject", collection: "bank", subjects: [subject], count: Math.min(45, usable), title: `${SUBJECTS[subject].name}: question bank` }}>Mixed {SUBJECTS[subject].name} test</CreateTestButton>
          </div>
          <ul className="divide-y overflow-hidden rounded-lg bg-surface shadow-lift">
            {mine.map((c) => (
              <li key={c.id} className="flex flex-wrap items-center gap-x-6 gap-y-3 px-5 py-4 sm:px-6">
                <div className="min-w-0 flex-1 basis-80">
                  <h2 className="font-display text-lg font-medium text-pretty">{c.name}</h2>
                  <ul className="mt-1 space-y-0.5 text-sm text-pretty text-muted">
                    {c.unit && <li className="flex gap-1.5"><FileText className="mt-[3px] size-3.5 shrink-0" aria-hidden /><span><span className="sr-only">Syllabus: </span>Syllabus unit {c.unit.number}, {c.unit.title}</span></li>}
                    {c.books.map((b) => <li key={b} className="flex gap-1.5"><BookOpen className="mt-[3px] size-3.5 shrink-0" aria-hidden /><span><span className="sr-only">Book: </span>{b}</span></li>)}
                    {c.sheets.length > 0 && <li className="flex gap-1.5"><Sigma className="mt-[3px] size-3.5 shrink-0" aria-hidden /><span>{c.sheets.length > 1 ? "Formula sheets: " : "Formula sheet: "}{c.sheets.map((s) => s.replace("Formula sheet: ", "")).join(", ")}</span></li>}
                  </ul>
                </div>
                <div className="text-sm text-muted sm:w-48 sm:text-right">
                  <p><b className="text-base font-medium text-ink tabular-nums">{c.usable}</b> question{c.usable === 1 ? "" : "s"}</p>
                  {leftOut(c) && <p>{leftOut(c)}</p>}
                </div>
                <CreateTestButton size="sm" disabled={!c.usable} aria-label={`Practise ${c.name}`}
                  config={{ kind: "chapter", collection: "bank", chapter_ids: [c.id], count: c.usable, title: `${c.name}: question bank` }}>Practise</CreateTestButton>
              </li>
            ))}
          </ul>
        </>
      )}
      <p className="mt-4 max-w-[70ch] text-sm text-muted">Answers come from the key printed with the questions. A question that is also stored from a past paper is used once, as the past paper&apos;s, so you never meet it twice. AI explanations use the chapter&apos;s formula sheet and the NCERT book.</p>
    </>
  );
}
