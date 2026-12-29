"use client";

import Link from "next/link";
import { useState } from "react";
import type { Difficulty, PaperPattern, QuestionType, SubjectCode } from "@neet/shared-types";
import { Spin } from "@/components/art";
import { Bars } from "@/components/charts";
import { CreateTestButton } from "@/components/create-test";
import { Failed, Loading, PageHeader, Panel, PanelTitle, Segmented } from "@/components/ui";
import { useApi } from "@/lib/api";
import { DIFFICULTY, SUBJECT_ORDER, SUBJECTS, TYPES } from "@/lib/utils";

const whole = (v: number | null | undefined) => `${Math.round(100 * (v ?? 0))}%`;

export default function PatternPage() {
  const { data, error, mutate } = useApi<PaperPattern>("/pattern");
  const [subject, setSubject] = useState<SubjectCode>("physics");
  if (error) return <Failed error={error} retry={() => void mutate()} />;
  if (!data) return <Loading rows={6} />;
  const s = data.sections.find((x) => x.subject === subject)!;
  const years = `${data.years[0]} to ${data.years.at(-1)}`;
  const kinds = (Object.keys(TYPES) as QuestionType[]).map((k) => ({ key: k, label: TYPES[k], value: s.types[k] ?? 0, note: `${whole(s.types_before_2019[k])} before 2019`, subject })).sort((a, b) => b.value - a.value);
  const levels = (Object.keys(DIFFICULTY) as Difficulty[]).map((k) => ({ key: k, label: DIFFICULTY[k], value: s.levels[k] ?? 0, subject }));
  const top = Math.max(...s.chapters.map((c) => c.expected));
  return (
    <>
      <PageHeader title="Paper pattern" note={`Counted from the ${data.papers} NEET papers of ${years} in your question bank, without topics the current syllabus dropped. Full mocks follow it.`}
        action={<CreateTestButton variant="primary" config={{ kind: "full" }}>Take a full mock</CreateTestButton>} art={<Spin key={subject} subject={subject} />} />
      <Segmented label="Subject" value={subject} onChange={setSubject} options={SUBJECT_ORDER.map((x) => ({ value: x, label: SUBJECTS[x].name }))} />
      <div key={subject} className="mt-6 grid items-start gap-6 lg:grid-cols-2">
        <Panel>
          <PanelTitle>Kinds of question</PanelTitle>
          <Bars rows={kinds} max={Math.max(...kinds.map((k) => k.value))} format={whole} />
        </Panel>
        <Panel>
          <PanelTitle note="Our estimate from each question's type, length and calculations. NTA publishes no official difficulty.">Difficulty</PanelTitle>
          <Bars rows={levels} max={Math.max(...levels.map((k) => k.value))} format={whole} />
        </Panel>
      </div>
      <Panel className="mt-6">
        <PanelTitle note="Average questions in a paper each year. “In a mock” is what a full mock aims for; newer papers count for more.">Chapters</PanelTitle>
        <div className="-mx-1 overflow-x-auto px-1">
          <table className="w-full min-w-[34rem] text-left tabular-nums">
            <thead className="border-b text-sm text-muted">
              <tr><th scope="col" className="py-2 pr-4 font-medium">Chapter</th><th scope="col" className="py-2 pr-4 text-right font-medium sm:w-52 sm:text-left">In a mock</th>{data.span.map((y) => <th key={y} scope="col" className="px-2 py-2 text-right font-medium">{y}</th>)}</tr>
            </thead>
            <tbody className="divide-y">
              {s.chapters.map((c) => (
                <tr key={c.id}>
                  <th scope="row" className="py-2.5 pr-4 font-normal"><Link className="hover:text-accent" href={`/tests/new?kind=chapter&chapter=${c.id}`}>{c.name}</Link></th>
                  <td className="py-2.5 pr-4">
                    <span className="flex items-center gap-2">
                      <span className="h-2 flex-1 max-sm:hidden" aria-hidden><span className="grow-x block h-full rounded-full" style={{ width: `${(100 * c.expected) / top}%`, background: SUBJECTS[subject].color }} /></span>
                      <b className="w-8 text-right font-semibold max-sm:ml-auto">{c.expected.toFixed(1)}</b>
                    </span>
                  </td>
                  {c.per_paper.map((v, i) => <td key={data.span[i]} className="px-2 py-2.5 text-right text-muted">{v?.toFixed(1) ?? "–"}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </>
  );
}
