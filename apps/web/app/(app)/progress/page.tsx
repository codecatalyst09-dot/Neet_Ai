"use client";

import { ArrowDown, ArrowUp } from "lucide-react";
import { useState } from "react";
import type { ChapterStat, Dashboard, SubjectCode } from "@neet/shared-types";
import { Bars, PaceChart, ScoreTrend } from "@/components/charts";
import { useSession } from "@/components/session";
import { StudyNext } from "@/components/study-next";
import { TimeOverall } from "@/components/time-use";
import { ButtonLink, Empty, Failed, Loading, Meter, PageHeader, Panel, PanelTitle, Segmented } from "@/components/ui";
import { useApi } from "@/lib/api";
import { cn, DIFFICULTY, num, pct, SUBJECT_ORDER, SUBJECTS } from "@/lib/utils";

const COLS: { key: keyof ChapterStat; label: string }[] = [
  { key: "chapter", label: "Chapter" }, { key: "attempted", label: "Answered" }, { key: "accuracy", label: "Accuracy" }, { key: "avg_seconds", label: "Seconds each" }, { key: "repeated_mistakes", label: "Topics missed again" }, { key: "weakness", label: "Priority" },
];

export default function ProgressPage() {
  const { user } = useSession();
  const { data: d, error, mutate } = useApi<Dashboard>("/analytics/dashboard");
  const [subject, setSubject] = useState<SubjectCode | "all">("all");
  const [sort, setSort] = useState<{ key: keyof ChapterStat; up: boolean }>({ key: "weakness", up: false });
  if (error) return <Failed error={error} retry={() => void mutate()} />;
  if (!d) return <Loading rows={6} />;
  if (!d.tests_attempted) return <><PageHeader title="Progress" /><Empty title="Nothing to show yet" action={<ButtonLink href="/tests/new" variant="primary">Create a test</ButtonLink>}>Finish a test and your accuracy, pace and weak chapters appear here.</Empty></>;
  const rows = d.chapters.filter((c) => subject === "all" || c.subject === subject).sort((a, b) => {
    const [x, y] = [a[sort.key], b[sort.key]];
    const v = x == null ? 1 : y == null ? -1 : typeof x === "string" ? x.localeCompare(String(y)) : Number(x) - Number(y);
    return x == null || y == null ? v : sort.up ? v : -v;
  });
  return (
    <>
      <PageHeader title="Progress" note="Everything here is worked out from the tests you have submitted." />
      <div className="grid gap-6 lg:grid-cols-2">
        <Panel><PanelTitle note="Shorter tests are scaled to 720 marks">Marks by test</PanelTitle><ScoreTrend data={d.trend} target={user.target_score ?? undefined} /></Panel>
        <Panel><PanelTitle note="Share of answers that were right, by time spent">Does rushing cost you?</PanelTitle><PaceChart data={d.pace} /></Panel>
        <Panel><PanelTitle>Accuracy by difficulty</PanelTitle><Bars rows={d.difficulty.map((x) => ({ key: x.level, label: DIFFICULTY[x.level], value: x.accuracy, note: `${num(x.answered)} answers` }))} /></Panel>
        <Panel>
          <PanelTitle>Syllabus practised</PanelTitle>
          <p className="text-3xl font-semibold">{d.progress.chapters_practised}<span className="text-lg font-normal text-muted"> of {d.progress.chapters_total} chapters</span></p>
          <Meter className="mt-4" label="Chapters practised" value={(100 * d.progress.chapters_practised) / Math.max(1, d.progress.chapters_total)} />
          <p className="mt-3 text-sm text-muted">A chapter counts once you have answered one of its questions.</p>
        </Panel>
      </div>
      <StudyNext className="mt-6" />
      <TimeOverall className="mt-6" />
      <Panel className="mt-6">
        <PanelTitle note="Priority combines accuracy, speed, guessing, skipped questions and repeated mistakes. 100 needs the most work." action={<Segmented label="Subject" value={subject} onChange={setSubject} options={[{ value: "all", label: "All" }, ...SUBJECT_ORDER.map((s) => ({ value: s, label: SUBJECTS[s].name }))]} />}>Chapters</PanelTitle>
        <div className="scroll-x">
          <table className="w-full min-w-[46rem] text-left tabular-nums">
            <thead className="text-sm text-muted">
              <tr>
                {COLS.map((c) => (
                  <th key={c.key} aria-sort={sort.key === c.key ? (sort.up ? "ascending" : "descending") : "none"} className={cn("pb-2 font-normal", c.key !== "chapter" && "text-right")}>
                    <button type="button" className="inline-flex items-center gap-1 hover:text-ink" onClick={() => setSort({ key: c.key, up: sort.key === c.key ? !sort.up : c.key === "chapter" || c.key === "accuracy" })}>
                      {c.label}{sort.key === c.key && (sort.up ? <ArrowUp className="size-3.5" aria-hidden /> : <ArrowDown className="size-3.5" aria-hidden />)}
                    </button>
                  </th>
                ))}
                <th><span className="sr-only">Practise</span></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.chapter_id} className="border-t [&>td]:py-2 [&>td]:text-right">
                  <th scope="row" className="font-medium"><span className="mr-2 inline-block size-2 rounded-full" style={{ background: SUBJECTS[c.subject].color }} title={SUBJECTS[c.subject].name} />{c.chapter}</th>
                  <td>{c.attempted}<span className="text-muted"> of {c.seen}</span></td><td className={cn(!c.enough_data && "text-muted")}>{pct(c.accuracy)}</td><td>{c.avg_seconds != null ? Math.round(c.avg_seconds) : "–"}</td><td>{c.repeated_mistakes || "–"}</td><td>{Math.round(c.weakness * 100)}</td>
                  <td><ButtonLink size="sm" variant="ghost" href={`/tests/new?kind=chapter&chapter=${c.chapter_id}`} aria-label={`Practise ${c.chapter}`}>Practise</ButtonLink></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {rows.some((c) => !c.enough_data) && <p className="mt-3 text-sm text-muted">Grey accuracy means fewer than three answers: too few to judge.</p>}
      </Panel>
    </>
  );
}
