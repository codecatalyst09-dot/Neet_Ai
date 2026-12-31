"use client";

import Link from "next/link";
import type { Overview, Usage } from "@neet/shared-types";
import { Bars, Stat, Stats } from "@/components/charts";
import { Failed, Loading, PageHeader, Panel, PanelTitle } from "@/components/ui";
import { useApi } from "@/lib/api";
import { day, marks, num, SUBJECT_ORDER, SUBJECTS } from "@/lib/utils";

export default function AdminOverview() {
  const { data: o, error, mutate } = useApi<Overview>("/admin/overview");
  const { data: usage } = useApi<Usage>("/admin/analytics");
  if (error) return <Failed error={error} retry={() => void mutate()} />;
  if (!o) return <Loading rows={5} />;
  const q = o.questions;
  const todo = [
    { n: o.reported ?? 0, text: "questions reported by students", href: "/admin/reports" },
    { n: q.pending, text: "questions waiting for review", href: "/admin/questions?status=pending" },
    { n: q.unverified, text: "approved questions without a confirmed answer", href: "/admin/questions?issue=unverified" },
    { n: o.jobs.failed ?? 0, text: "imports that failed", href: "/admin/documents?tab=jobs" },
  ].filter((t) => t.n > 0);
  const per = SUBJECT_ORDER.map((s) => ({ s, n: o.by_subject.filter((b) => b.subject === s).reduce((a, b) => a + b.count, 0) }));
  return (
    <>
      <PageHeader title="Administration" note={o.syllabus ? `Active syllabus: ${o.syllabus}` : "No syllabus is active, so no test can be built."} />
      <div className="space-y-6">
        <Stats>
          <Stat label="Questions in the bank" value={num(q.total)} note={`${num(q.duplicates)} are repeats`} />
          <Stat label="Usable in mocks" value={num(q.eligible)} note="inside the active syllabus" />
          <Stat label="Accounts" value={num(o.users)} />
          <Stat label="Tests finished" value={num(o.tests_finished)} />
        </Stats>
        <div className="grid gap-6 lg:grid-cols-2">
          <Panel>
            <PanelTitle>Needs attention</PanelTitle>
            {!todo.length && o.model_available && <p className="text-muted">Nothing right now.</p>}
            <ul className="-my-2 divide-y">
              {todo.map((t) => <li key={t.href}><Link href={t.href} className="flex items-baseline gap-2 py-2.5 hover:text-accent"><b className="tabular-nums">{num(t.n)}</b>{t.text}</Link></li>)}
              {!o.model_available && <li><Link href="/admin/ai" className="block py-2.5 hover:text-accent">No language model is connected. Written explanations are off.</Link></li>}
            </ul>
          </Panel>
          <Panel>
            <PanelTitle>Approved questions by subject</PanelTitle>
            <Bars max={Math.max(1, ...per.map((p) => p.n))} format={(v) => num(v ?? 0)} rows={per.map((p) => ({ key: p.s, label: SUBJECTS[p.s].name, value: p.n, subject: p.s }))} />
          </Panel>
          <Panel>
            <PanelTitle>Documents</PanelTitle>
            <dl className="space-y-2">
              {[["Question papers", o.documents.question_paper], ["Answer keys", o.documents.answer_key], ["Syllabus notices", o.documents.syllabus], ["NCERT books", o.documents.ncert], ["Question bank books", o.documents.question_bank], ["Formula sheets", o.documents.formula_sheet]].map(([k, v]) => <div key={k} className="flex justify-between"><dt className="text-muted">{k}</dt><dd className="font-medium tabular-nums">{num(Number(v ?? 0))}</dd></div>)}
            </dl>
            {!o.ncert_passages && <p className="mt-4 text-sm text-muted">Without NCERT books, explanations draw on past questions and the syllabus only.</p>}
          </Panel>
          <Panel>
            <PanelTitle note="Last 30 days with activity">Tests finished per day</PanelTitle>
            {!usage?.attempts_per_day.length ? <p className="text-muted">No finished tests yet.</p> : (
              <div className="scroll-x max-h-64 overflow-y-auto">
                <table className="w-full text-left tabular-nums"><thead className="text-sm text-muted"><tr><th className="pb-1 font-normal">Date</th><th className="text-right font-normal">Tests</th><th className="text-right font-normal">Average marks of 720</th></tr></thead>
                  <tbody>{[...usage.attempts_per_day].reverse().map((d) => <tr key={d.date} className="border-t"><td className="py-1.5">{day(d.date)}</td><td className="text-right">{d.attempts}</td><td className="text-right">{marks(d.average_percent)}</td></tr>)}</tbody></table>
              </div>
            )}
          </Panel>
        </div>
      </div>
    </>
  );
}
