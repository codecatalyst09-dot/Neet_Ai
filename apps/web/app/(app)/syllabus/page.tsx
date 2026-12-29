"use client";

import { useState } from "react";
import type { SubjectCode, Syllabus } from "@neet/shared-types";
import { Spin } from "@/components/art";
import { ButtonLink, Failed, Loading, PageHeader, Panel, Segmented } from "@/components/ui";
import { useApi } from "@/lib/api";
import { day, SUBJECT_ORDER, SUBJECTS } from "@/lib/utils";

export default function SyllabusPage() {
  const { data, error, mutate } = useApi<Syllabus>("/syllabus");
  const [subject, setSubject] = useState<SubjectCode>("physics");
  if (error) return <Failed error={error} retry={() => void mutate()} />;
  if (!data) return <Loading rows={6} />;
  const { version: v, left_out } = data;
  const dropped = left_out.chapters.filter((c) => c.subject === subject);
  return (
    <>
      <PageHeader title="Syllabus" note={`${v.title}${v.issued_on ? `, issued ${day(v.issued_on)}` : ""}. Mocks only use questions that fall inside it.`} action={<Segmented label="Subject" value={subject} onChange={setSubject} options={SUBJECT_ORDER.map((s) => ({ value: s, label: SUBJECTS[s].name }))} />} art={<Spin key={subject} subject={subject} />} />
      <ol className="divide-y overflow-hidden rounded-lg bg-surface shadow-lift">
        {data.units.filter((u) => u.subject === subject).map((u) => (
          <li key={u.id}>
            <details className="group">
              <summary className="flex list-none items-baseline gap-4 px-4 py-3 hover:bg-sunken">
                <span className="w-6 shrink-0 text-right text-muted tabular-nums">{u.number}</span>
                <span className="min-w-0 flex-1 font-medium">{u.title}</span>
                <span className="hidden text-sm text-muted sm:block">{u.chapters.filter((c) => c.included).length} chapter{u.chapters.length === 1 ? "" : "s"}</span>
              </summary>
              <div className="border-t bg-bg px-4 py-4 sm:pl-14">
                <p className="max-w-[75ch] whitespace-pre-line">{u.official_text}</p>
                <p className="mt-2 text-sm text-muted">Official wording{u.page ? `, page ${u.page} of the notice` : ""}</p>
                <div className="mt-4 flex flex-wrap gap-2">
                  {u.chapters.filter((c) => c.included).map((c) => <ButtonLink key={c.id} size="sm" href={`/tests/new?kind=chapter&chapter=${c.id}`}>Practise {c.name}</ButtonLink>)}
                </div>
              </div>
            </details>
          </li>
        ))}
      </ol>
      <Panel className="mt-6">
        <h2 className="font-semibold">Not in this syllabus</h2>
        <p className="mt-1 max-w-[70ch] text-muted">Past questions on these are kept out of your tests.</p>
        {dropped.length > 0 && <ul className="mt-3 space-y-1">{dropped.map((c) => <li key={c.name}><b className="font-medium">{c.name}</b> <span className="text-muted">{c.reason}</span></li>)}</ul>}
        <details className="mt-4"><summary className="font-medium text-accent">{left_out.subtopics.length} smaller topics, all subjects</summary><ul className="mt-2 columns-1 gap-8 text-muted sm:columns-2">{left_out.subtopics.map((t) => <li key={t} className="py-0.5">{t}</li>)}</ul></details>
      </Panel>
    </>
  );
}
