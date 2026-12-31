"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import type { Dashboard, MockTest, NotebookSummary, Page } from "@neet/shared-types";
import { Art, InkPanel } from "@/components/art";
import { Bars, ScoreTrend } from "@/components/charts";
import { Count } from "@/components/count";
import { CreateTestButton } from "@/components/create-test";
import { useSession } from "@/components/session";
import { StudyNext } from "@/components/study-next";
import { TestRow } from "@/components/test-row";
import { ButtonLink, Failed, Loading, PageHeader, Panel, PanelTitle } from "@/components/ui";
import { useApi } from "@/lib/api";
import { openFullScreen } from "@/lib/full-screen";
import { duration, FULL_MARKS, marks, num, pct, SUBJECTS } from "@/lib/utils";

function TimeLeft({ deadline }: { deadline: string }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 10_000); return () => clearInterval(t); }, []);
  return <>{duration(Math.max(0, (Date.parse(deadline) - now) / 1000))}</>;
}

export default function DashboardPage() {
  const { user } = useSession();
  const { data: d, error, mutate } = useApi<Dashboard>("/analytics/dashboard");
  const { data: tests } = useApi<Page<MockTest>>("/mock-tests?size=5");
  const { data: notebook } = useApi<NotebookSummary>("/notebook/summary");
  const running = tests?.items.find((t) => t.attempts.some((a) => a.status === "in_progress"));
  const attempt = running?.attempts.find((a) => a.status === "in_progress");
  if (error) return <Failed error={error} retry={() => void mutate()} />;
  return (
    <>
      <PageHeader title={user.full_name && user.full_name !== "Student" ? `Hello, ${user.full_name}` : "Dashboard"} action={<ButtonLink href="/tests/new" variant="primary">New test</ButtonLink>} />
      {running && attempt && (
        <Panel className="mb-6 flex flex-wrap items-center gap-4 bg-accent-soft!">
          <p className="min-w-0 flex-1"><b>{running.title}</b> is still running. Time left: <TimeLeft deadline={attempt.deadline_at} />.</p>
          <ButtonLink href={`/exam/${attempt.id}`} variant="primary" onClick={() => void openFullScreen()}>Continue the test</ButtonLink>
        </Panel>
      )}
      {!!notebook?.due && (
        <Panel className="mb-6 flex flex-wrap items-center gap-4">
          <p className="min-w-0 flex-1 basis-64"><b>{notebook.due === 1 ? "1 question" : `${notebook.due} questions`}</b> from your mistake notebook {notebook.due === 1 ? "is" : "are"} ready to try again.</p>
          <ButtonLink href="/notebook">Open the notebook</ButtonLink>
        </Panel>
      )}
      {!d ? <Loading /> : d.tests_attempted === 0 ? (
        <Panel className="grid items-center gap-6 overflow-hidden rounded-xl p-8! sm:grid-cols-[1fr_auto] sm:p-12!">
          <div>
          <h2 className="text-3xl font-semibold">Start with one full mock</h2>
          <p className="mt-1 max-w-[60ch] text-muted">It takes three hours and shows where you stand in every chapter. Short on time? A 20-question chapter test works too.</p>
          <div className="mt-5 flex flex-wrap gap-3">
            <CreateTestButton variant="primary" config={{ kind: "full", source: "pyq" }}>Take a full mock</CreateTestButton>
            <ButtonLink href="/tests/new?kind=chapter">Pick a chapter</ButtonLink>
          </div>
          </div>
          <Art name="papers" className="-my-6 mx-auto w-64 sm:w-80" />
        </Panel>
      ) : (
        <div className="space-y-6">
          <InkPanel className="p-7 sm:p-10">
            <p className="text-white/80">Average marks</p>
            <p className="mt-1 font-display text-7xl leading-none font-semibold tracking-[-0.045em] sm:text-9xl"><Count text={marks(d.average_percent)} /><span className="ml-3 text-3xl font-medium tracking-tight text-white/80 sm:text-5xl">/ {FULL_MARKS}</span></p>
            <p className="mt-4 text-white/80">What your {d.tests_attempted === 1 ? "test comes" : "tests come"} to on a full NEET paper</p>
            <dl className="mt-8 flex flex-wrap gap-x-10 gap-y-5 sm:max-w-[60%]">
              {[["Tests finished", num(d.tests_attempted), ""],
                ["Accuracy", pct(d.accuracy), `${num(d.questions_answered)} answers`],
                ["Best full mock", d.best_full_mock_score ?? "–", d.best_full_mock_score != null ? "out of 720" : "none taken yet"],
                ["Time per answer", d.average_seconds_per_question != null ? `${Math.round(d.average_seconds_per_question)} s` : "–", "60 s in the real exam"]].map(([k, v, note]) => (
                <div key={k}><dt className="text-sm text-white/80">{k}</dt><dd className="font-display text-2xl font-semibold">{v}</dd>{note && <dd className="text-sm text-white/80">{note}</dd>}</div>
              ))}
            </dl>
          </InkPanel>
          <StudyNext />
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1.5fr_1fr]">
            <Panel><PanelTitle note="Shorter tests are scaled to 720 marks">Marks by test</PanelTitle><ScoreTrend data={d.trend} target={user.target_score ?? undefined} /></Panel>
            <Panel>
              <PanelTitle>Accuracy by subject</PanelTitle>
              <Bars rows={d.subjects.map((s) => ({ key: s.subject, label: SUBJECTS[s.subject].name, value: s.accuracy, note: `${num(s.answered)} answers`, subject: s.subject }))} />
            </Panel>
          </div>
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <Panel>
              <PanelTitle>Tests to take next</PanelTitle>
              <ul className="-my-3 divide-y">
                {d.recommendations.map((r) => (
                  <li key={r.title} className="flex items-center gap-4 py-3">
                    <div className="min-w-0 flex-1"><p className="font-medium">{r.title}</p><p className="text-sm text-muted">{r.reason}</p></div>
                    <CreateTestButton size="sm" config={r.config} aria-label={`Start: ${r.title}`}>Start</CreateTestButton>
                  </li>
                ))}
              </ul>
            </Panel>
            <Panel>
              <PanelTitle action={<Link href="/progress" className="inline-flex items-center gap-1 text-sm font-medium text-accent">All chapters<ArrowRight className="size-4" aria-hidden /></Link>}>Weakest chapters</PanelTitle>
              {d.weak_chapters.length ? (
                <Bars rows={d.weak_chapters.map((c) => ({ key: String(c.chapter_id), label: c.chapter, value: c.accuracy, note: `${c.correct} of ${c.attempted}`, subject: c.subject }))} />
              ) : <p className="text-muted">Nothing stands out yet. A chapter appears here after three answers with accuracy below 70%.</p>}
            </Panel>
          </div>
        </div>
      )}
      {!!tests?.items.length && (
        <section className="mt-8">
          <div className="mb-3 flex items-center justify-between"><h2 className="text-xl font-semibold">Recent tests</h2><Link href="/tests" className="text-sm font-medium text-accent">All tests</Link></div>
          <ul className="divide-y overflow-hidden rounded-lg bg-surface shadow-lift">{tests.items.map((t) => <TestRow key={t.id} t={t} />)}</ul>
        </section>
      )}
    </>
  );
}
