"use client";

import { ArrowRight } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useSWRConfig } from "swr";
import type { AiStatus, Letter, Mistake, NotebookCard, NotebookResult, NotebookSummary, Page, SubjectCode } from "@neet/shared-types";
import { Stat, Stats } from "@/components/charts";
import { MathText } from "@/components/math-text";
import { Options, Place, Stem } from "@/components/question";
import { Report } from "@/components/report";
import { ReviewQuestion } from "@/components/review-question";
import { Badge, Button, ButtonLink, Empty, Failed, Loading, PageHeader, Pager, Panel, Segmented } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf, query, useApi } from "@/lib/api";
import { cn, day, SUBJECT_ORDER, SUBJECTS } from "@/lib/utils";

export const GAPS = [1, 3, 7, 21];
const gap = (step: number) => (GAPS[step] === 1 ? "tomorrow" : `in ${GAPS[step]} days`);

/** What an answer did to the question's place in the notebook. */
export function verdict(right: boolean, guessed: boolean, m: Mistake): string {
  if (m.learned_at) return "Right all four times. This one is learned.";
  if (right && guessed) return "Right, but a guess doesn't count. It comes back tomorrow.";
  return right ? `Right. It comes back ${gap(m.step)}, on ${day(m.due_at)}.` : "It comes back tomorrow.";
}

/** How many of the four returns are done. */
function Steps({ m }: { m: Mistake }) {
  const done = m.learned_at ? GAPS.length : m.step;
  return (
    <span className="inline-flex items-center gap-1" role="img" aria-label={`${done} of ${GAPS.length} returns done`}>
      {GAPS.map((g, i) => <span key={g} className={cn("size-2.5 rounded-full border-[1.5px]", i < done ? "border-good bg-good" : "border-line-strong")} />)}
    </span>
  );
}

export function Notebook() {
  const { data: s, error, mutate } = useApi<NotebookSummary>("/notebook/summary");
  const [session, setSession] = useState<NotebookCard[]>();
  const [starting, setStarting] = useState(false);
  async function start() {
    setStarting(true);
    try {
      const list = await api<NotebookCard[]>("/notebook/due");
      if (list.length) setSession(list);
      else void mutate();
    } catch (e) { toast.fail(messageOf(e)); }
    setStarting(false);
  }
  if (error) return <Failed error={error} retry={() => void mutate()} />;
  if (!s) return <Loading />;
  if (session) return <Session list={session} onDone={() => { setSession(undefined); void mutate(); window.scrollTo(0, 0); }} />;
  const total = s.due + s.waiting + s.learned;
  return (
    <>
      <PageHeader title="Mistake notebook" note="Questions you got wrong or guessed. Each one comes back after 1, 3, 7 and 21 days, until you have got it right every time." />
      {!total ? <Empty title="Your notebook is empty" action={<ButtonLink href="/tests/new" variant="primary">Create a test</ButtonLink>}>Finish a test. Every question you get wrong, or mark as a guess, is saved here.</Empty> : (
        <div className="space-y-6">
          <Panel className={cn("flex flex-wrap items-center gap-4", s.due > 0 && "bg-accent-soft!")}>
            <p className="min-w-0 flex-1 basis-64 text-lg">{s.due ? <><b>{s.due === 1 ? "1 question is" : `${s.due} questions are`} ready</b> to try again.</> : <>Nothing to do today.{s.next_due_at && ` The next questions come back on ${day(s.next_due_at)}.`}</>}</p>
            {s.due > 0 && <Button variant="primary" loading={starting} onClick={() => void start()}>Start{s.due > 20 && " with 20"}<ArrowRight /></Button>}
          </Panel>
          <Stats>
            <Stat label="Ready now" value={s.due} /><Stat label="Coming back later" value={s.waiting} /><Stat label="Learned" value={s.learned} note="right all four times" />
          </Stats>
          <List />
        </div>
      )}
    </>
  );
}

function List() {
  const [show, setShow] = useState<"open" | "learned">("open");
  const [subject, setSubject] = useState<SubjectCode | "all">("all");
  const [page, setPage] = useState(1);
  const { data, error, mutate } = useApi<Page<NotebookCard>>(`/notebook${query({ show, subject: subject === "all" ? "" : subject, page })}`, { keepPreviousData: true });
  return (
    <section aria-label="Saved questions">
      <div className="mb-4 flex flex-wrap gap-3">
        <Segmented label="Show" value={show} onChange={(v) => { setShow(v); setPage(1); }} options={[{ value: "open", label: "Still learning" }, { value: "learned", label: "Learned" }]} />
        <Segmented label="Subject" value={subject} onChange={(v) => { setSubject(v); setPage(1); }} options={[{ value: "all", label: "All" }, ...SUBJECT_ORDER.map((x) => ({ value: x, label: SUBJECTS[x].name }))]} />
      </div>
      {error ? <Failed error={error} retry={() => void mutate()} /> : !data ? <Loading /> : !data.items.length ? <Panel className="text-muted">{show === "learned" ? "Nothing here yet. A question is learned after four right answers, spread over a month." : "No saved questions in this list."}</Panel> : (
        <ul className="divide-y overflow-hidden rounded-lg bg-surface shadow-lift">
          {data.items.map((q) => (
            <li key={q.id} className="p-4 sm:px-5">
              <div className="line-clamp-3"><MathText text={q.stem.split("\n").slice(0, 4).join("\n")} figures={[]} /></div>
              <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1.5 text-sm text-muted">
                <Badge tone={q.mistake.reason === "wrong" ? "bad" : "warn"}>{q.mistake.reason === "wrong" ? "Got it wrong" : "Guessed"}</Badge>
                <Steps m={q.mistake} />
                <span>{q.mistake.learned_at ? `Learned on ${day(q.mistake.learned_at)}` : q.mistake.ready ? "Ready now" : `Comes back on ${day(q.mistake.due_at)}`}</span>
                {q.mistake.missed > 1 && <span>Missed {q.mistake.missed} times</span>}
                <span><span className="mr-1.5 inline-block size-2 rounded-full" style={{ background: SUBJECTS[q.subject].color }} aria-hidden />{q.chapter}</span>
              </div>
            </li>
          ))}
        </ul>
      )}
      {data && <Pager {...data} onPage={(p) => { setPage(p); window.scrollTo(0, 0); }} />}
    </section>
  );
}

/** One due question at a time: choose, check, read, go on. */
function Session({ list, onDone }: { list: NotebookCard[]; onDone: () => void }) {
  const { mutate } = useSWRConfig();
  const { data: ai } = useApi<AiStatus>("/ai/status");
  const [at, setAt] = useState(0);
  const [selected, setSelected] = useState<Letter | null>(null);
  const [guessed, setGuessed] = useState(false);
  const [busy, setBusy] = useState<"check" | "blank">();
  const [result, setResult] = useState<NotebookResult>();
  const [right, setRight] = useState(0);
  const opened = useRef(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const q = list[at];
  useEffect(() => { opened.current = performance.now(); heading.current?.focus({ preventScroll: true }); }, [at]);

  async function check(answer: Letter | null) {
    setBusy(answer ? "check" : "blank");
    try {
      const r = await api<NotebookResult>(`/notebook/${q.id}/answer`, { json: { selected: answer, guessed: !!answer && guessed, time_spent_seconds: Math.min(36000, Math.round((performance.now() - opened.current) / 1000)) } });
      setResult(r);
      setRight((n) => n + Number(r.is_correct));
      void mutate((k) => typeof k === "string" && k.startsWith("/notebook"));
      window.scrollTo(0, 0);
    } catch (e) { toast.fail(messageOf(e)); }
    setBusy(undefined);
  }
  function next() {
    if (at === list.length - 1) return onDone();
    setAt(at + 1);
    setSelected(null);
    setGuessed(false);
    setResult(undefined);
    window.scrollTo(0, 0);
  }
  return (
    <div className="mx-auto max-w-4xl">
      <header className="mb-5 flex flex-wrap items-center gap-3">
        <h1 ref={heading} tabIndex={-1} className="font-display text-2xl font-semibold tracking-tight outline-none">Question {at + 1}<span className="font-normal text-muted"> of {list.length}</span></h1>
        <span className="text-muted">{right} right so far</span>
        <Button variant="ghost" className="ml-auto" onClick={onDone}>Stop here</Button>
      </header>
      {result ? (
        <div className="space-y-4">
          <p role="status" className={cn("rounded-lg p-4 font-medium", result.is_correct ? "bg-good-soft text-good" : "bg-bad-soft text-bad")}>{!result.is_correct && (result.selected ? "Not right. " : "Read the answer below. ")}{verdict(result.is_correct, result.low_confidence, result.mistake)}</p>
          <ReviewQuestion q={{ ...result, position: at + 1, section: q.subject, is_correct: result.selected ? result.is_correct : null, marks: 0, answer_changes: 0, marked_for_review: false }} canExplain={!!ai?.model_available} trusted={!!ai?.trusted} />
          <Button variant="primary" size="lg" className="max-sm:w-full" onClick={next}>{at === list.length - 1 ? "Finish" : "Next question"}<ArrowRight /></Button>
        </div>
      ) : (
        <div key={q.id} className="question-in rounded-xl bg-surface p-5 shadow-lift sm:p-9">
          <Place q={q} className="mb-5" />
          <Stem q={q} />
          <div className="mt-6"><Options q={q} selected={selected} onSelect={setSelected} /></div>
          <div className="mt-5 flex flex-wrap items-center gap-x-4 gap-y-3">
            <label className="flex min-h-11 items-center gap-2 text-sm text-muted"><input type="checkbox" className="size-4 accent-(--accent)" checked={guessed} onChange={(e) => setGuessed(e.target.checked)} />I&apos;m guessing</label>
            <Report questionId={q.id} />
            <div className="ml-auto flex gap-2 max-sm:w-full max-sm:[&>button]:flex-1">
              <Button loading={busy === "blank"} disabled={!!busy} onClick={() => void check(null)}>I don&apos;t know</Button>
              <Button variant="primary" loading={busy === "check"} disabled={!selected || !!busy} onClick={() => void check(selected)}>Check answer</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
