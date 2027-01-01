"use client";

import { useParams } from "next/navigation";
import { useState } from "react";
import type { AiStatus, Analysis, SubjectCode } from "@neet/shared-types";
import { AnswerMap } from "@/components/answer-map";
import { Bars, PaceChart, Split, Stat, Stats } from "@/components/charts";
import { Count } from "@/components/count";
import { CreateTestButton } from "@/components/create-test";
import { Feedback } from "@/components/feedback";
import { ReviewQuestion } from "@/components/review-question";
import { StudyNext } from "@/components/study-next";
import { TimeUse } from "@/components/time-use";
import { Button, ButtonLink, Failed, Loading, PageHeader, Panel, PanelTitle, Pager, Segmented, Select } from "@/components/ui";
import { useApi } from "@/lib/api";
import { DIFFICULTY, duration, pct, SUBJECT_ORDER, SUBJECTS, when } from "@/lib/utils";

type Show = "all" | "wrong" | "skipped" | "correct" | "guessed";
const SIZE = 10;

export default function ResultPage() {
  const { attemptId } = useParams<{ attemptId: string }>();
  const { data, error, mutate } = useApi<Analysis>(`/attempts/${attemptId}/analysis`);
  const { data: ai } = useApi<AiStatus>("/ai/status");
  const [tab, setTab] = useState<"overview" | "questions">("overview");
  const [show, setShow] = useState<Show>("wrong");
  const [subject, setSubject] = useState<SubjectCode | "">("");
  const [chapter, setChapter] = useState("");
  const [page, setPage] = useState(1);
  const [pick, setPick] = useState<{ label: string; ids: string[] } | null>(null); // questions chosen from the time panel
  if (error) return <Failed error={error} retry={() => void mutate()} />;
  if (!data) return <Loading rows={6} />;
  const { result: r, questions } = data;
  const subjects = SUBJECT_ORDER.filter((s) => r.breakdown.subject[s]);
  const chapters = Object.entries(r.breakdown.chapter).sort(([, a], [, b]) => a.score - b.score || b.incorrect - a.incorrect);
  const lost = chapters.filter(([, c]) => c.incorrect > 0).slice(0, 8);
  const topics = Object.entries(r.breakdown.topic).filter(([, t]) => t.incorrect > 0).sort(([, a], [, b]) => b.incorrect - a.incorrect || a.score - b.score).slice(0, 6);
  const match: Record<Show, (q: (typeof questions)[number]) => boolean> = {
    all: () => true, wrong: (q) => q.is_correct === false, skipped: (q) => q.is_correct === null, correct: (q) => q.is_correct === true, guessed: (q) => q.low_confidence,
  };
  const base = questions.filter((q) => (!subject || q.section === subject) && (!chapter || q.chapter_id === Number(chapter)));
  const listed = pick ? questions.filter((q) => pick.ids.includes(q.id)) : base.filter(match[show]);
  const openPick = (label: string, ids: string[]) => { setTab("questions"); setPick({ label, ids }); setPage(1); window.scrollTo(0, 0); };
  const openChapter = (id: string) => { setTab("questions"); setPick(null); setChapter(id); setSubject(""); setShow("all"); setPage(1); window.scrollTo(0, 0); };
  const openQuestion = (q: (typeof questions)[number]) => {
    setTab("questions"); setPick(null); setChapter(""); setSubject(""); setShow("all"); setPage(Math.floor(questions.indexOf(q) / SIZE) + 1);
    setTimeout(() => document.getElementById(`q-${q.id}`)?.scrollIntoView({ block: "start", behavior: "smooth" }), 60);
  };
  const reset = <T,>(set: (v: T) => void) => (v: T) => { set(v); setPage(1); };

  return (
    <>
      <PageHeader title={r.title} note={`${r.stopped_by_warnings ? "Submitted automatically after 3 warnings for leaving the test window" : r.status === "auto_submitted" ? "Submitted automatically when time ran out" : "Submitted"}, ${when(r.submitted_at)}`} action={<ButtonLink href={`/tests/${r.test_id}`}>Test details</ButtonLink>} />
      <Panel className="mb-6 rounded-xl p-6! sm:p-10!">
        <div className="mb-8 grid items-end gap-6 sm:grid-cols-[auto_1fr] sm:gap-14">
          <p className="font-display"><span className="text-7xl font-semibold tracking-[-0.04em] sm:text-8xl"><Count text={String(r.score).replace("-", "−")} /></span><span className="text-xl text-muted"> / {r.max_score}</span></p>
          <Split correct={r.correct} incorrect={r.incorrect} unanswered={r.unanswered} />
        </div>
        <AnswerMap questions={questions} onOpen={openQuestion} />
      </Panel>
      {data.feedback !== undefined && <Feedback key={attemptId} attemptId={attemptId} given={data.feedback} className="mb-6" />}
      <Segmented label="View" value={tab} onChange={setTab} className="mb-6" options={[{ value: "overview", label: "Overview" }, { value: "questions", label: `Questions (${questions.length})` }]} />

      {tab === "overview" ? (
        <div className="space-y-6">
          <Stats>
            <Stat label="Accuracy" value={pct(r.accuracy)} note={`${r.correct} of ${r.correct + r.incorrect} answered`} />
            <Stat label="Attempted" value={r.correct + r.incorrect} note={`of ${questions.length}`} />
            <Stat label="Marks lost to wrong answers" value={r.incorrect ? `−${Math.abs(r.incorrect * r.marks_wrong)}` : "0"} note="skipping them costs nothing" />
            <Stat label="Time used" value={duration(r.time_taken_seconds)} note={`of ${duration(r.duration_minutes * 60)}`} />
          </Stats>
          <Panel>
            <PanelTitle>By subject</PanelTitle>
            <div className="scroll-x">
              <table className="w-full min-w-[36rem] text-left tabular-nums">
                <thead className="text-sm text-muted"><tr>{["Subject", "Marks", "Correct", "Wrong", "Skipped", "Accuracy", "Time per answer"].map((h, i) => <th key={h} className={`pb-2 font-normal ${i ? "text-right" : ""}`}>{h}</th>)}</tr></thead>
                <tbody>
                  {subjects.map((s) => {
                    const b = r.breakdown.subject[s];
                    return (
                      <tr key={s} className="border-t [&>td]:py-2.5 [&>td]:text-right">
                        <th scope="row" className="font-medium"><span className="mr-2 inline-block size-2 rounded-full" style={{ background: SUBJECTS[s].color }} aria-hidden />{SUBJECTS[s].name}</th>
                        <td><b>{String(b.score).replace("-", "−")}</b><span className="text-muted"> / {b.total * r.marks_correct}</span></td><td>{b.correct}</td><td>{b.incorrect}</td><td>{b.unanswered}</td><td>{pct(b.accuracy)}</td><td>{b.avg_seconds != null ? `${Math.round(b.avg_seconds)} s` : "–"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </Panel>
          {data.timing && <TimeUse t={data.timing} onShow={openPick} />}
          <div className="grid gap-6 lg:grid-cols-2">
            <Panel>
              <PanelTitle note="Choose a chapter to see its questions">Chapters that cost you marks</PanelTitle>
              {!lost.length ? <p className="text-muted">No wrong answers in this test.</p> : (
                <ul className="-mx-2 -my-1">
                  {lost.map(([id, c]) => (
                    <li key={id}><button type="button" onClick={() => openChapter(id)} className="flex w-full items-center gap-3 rounded-md px-2 py-2 text-left hover:bg-sunken">
                      <span className="size-2 shrink-0 rounded-full" style={{ background: SUBJECTS[c.subject!].color }} aria-hidden /><span className="min-w-0 flex-1 truncate">{c.name}</span>
                      <span className="text-sm text-muted">{c.incorrect} wrong of {c.total}</span><b className="w-9 text-right tabular-nums">{String(c.score).replace("-", "−")}</b>
                    </button></li>
                  ))}
                </ul>
              )}
            </Panel>
            <Panel>
              <PanelTitle>Topics to revise</PanelTitle>
              {!topics.length ? <p className="text-muted">Nothing to revise from this test.</p> : <ul className="space-y-2.5">{topics.map(([id, t]) => <li key={id} className="flex justify-between gap-4"><span className="min-w-0">{t.name}<span className="block text-sm text-muted">{t.chapter}</span></span><span className="shrink-0 text-sm text-muted">{t.incorrect} wrong</span></li>)}</ul>}
            </Panel>
            <Panel><PanelTitle note="Share of answers that were right, by time spent">Does rushing cost you?</PanelTitle><PaceChart data={(Object.entries(r.breakdown.pace) as [keyof typeof r.breakdown.pace, { count: number; correct: number }][]).map(([bucket, p]) => ({ bucket, answered: p.count, accuracy: p.count ? (100 * p.correct) / p.count : null }))} /></Panel>
            <Panel><PanelTitle>By difficulty</PanelTitle><Bars rows={(["easy", "medium", "hard"] as const).filter((d) => r.breakdown.difficulty[d]).map((d) => { const b = r.breakdown.difficulty[d]; return { key: d, label: DIFFICULTY[d], value: b.accuracy, note: `${b.correct} of ${b.correct + b.incorrect} answered` }; })} /></Panel>
          </div>
          <StudyNext />
          <Panel>
            <PanelTitle>Practise next</PanelTitle>
            <ul className="-my-3 divide-y">{data.recommendations.map((x) => <li key={x.title} className="flex items-center gap-4 py-3"><div className="min-w-0 flex-1"><p className="font-medium">{x.title}</p><p className="text-sm text-muted">{x.reason}</p></div><CreateTestButton size="sm" config={x.config} aria-label={`Start: ${x.title}`}>Start</CreateTestButton></li>)}</ul>
          </Panel>
        </div>
      ) : (
        <>
          {pick ? <div className="mb-5 flex flex-wrap items-center gap-3"><h2 className="text-lg font-semibold">{pick.label}: {pick.ids.length} {pick.ids.length === 1 ? "question" : "questions"}</h2><Button size="sm" onClick={() => { setPick(null); setPage(1); }}>Show the other questions</Button></div> : <div className="mb-5 flex flex-wrap items-center gap-3">
            <Segmented label="Show" value={show} onChange={reset(setShow)} options={(["wrong", "skipped", "correct", "guessed", "all"] as const).map((v) => ({ value: v, label: `${v[0].toUpperCase()}${v.slice(1)} ${base.filter(match[v]).length}` }))} />
            <Select className="w-40" aria-label="Subject" value={subject} onChange={(e) => { setSubject(e.target.value as SubjectCode | ""); setChapter(""); setPage(1); }}><option value="">All subjects</option>{subjects.map((s) => <option key={s} value={s}>{SUBJECTS[s].name}</option>)}</Select>
            <Select className="w-60" aria-label="Chapter" value={chapter} onChange={(e) => reset(setChapter)(e.target.value)}><option value="">All chapters</option>{chapters.filter(([, c]) => !subject || c.subject === subject).sort(([, a], [, b]) => a.name!.localeCompare(b.name!)).map(([id, c]) => <option key={id} value={id}>{c.name}</option>)}</Select>
          </div>}
          {!listed.length ? <Panel className="text-muted">No questions match this filter.</Panel> : (
            <>
              <div className="space-y-4">{listed.slice((page - 1) * SIZE, page * SIZE).map((q) => <ReviewQuestion key={q.id} q={q} canExplain={!!ai?.model_available} trusted={!!ai?.trusted} />)}</div>
              <Pager page={page} size={SIZE} total={listed.length} onPage={(p) => { setPage(p); window.scrollTo(0, 0); }} />
            </>
          )}
        </>
      )}
    </>
  );
}
