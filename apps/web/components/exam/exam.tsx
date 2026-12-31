"use client";

import { ArrowLeft, ArrowRight, Check, CircleAlert, CloudOff, Flag, Keyboard, LayoutGrid, Loader2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSWRConfig } from "swr";
import type { Attempt, Letter, SavedResponse, SubjectCode } from "@neet/shared-types";
import { GuardCover, useGuard, useNoCopy } from "@/components/exam/guard";
import { Legend, Palette } from "@/components/exam/palette";
import { Options, Place, Stem } from "@/components/question";
import { ReportDialog } from "@/components/report";
import { Badge, Button, Dialog } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { AnswerQueue, type SaveState } from "@/lib/answer-queue";
import { api, ApiError, messageOf } from "@/lib/api";
import { closeFullScreen } from "@/lib/full-screen";
import { remaining, STATUS_ORDER, STATUS, statusOf, type Status } from "@/lib/exam-status";
import { clock, cn, SUBJECT_ORDER, SUBJECTS } from "@/lib/utils";

const EMPTY: SavedResponse = { selected: null, marked_for_review: false, low_confidence: false, time_spent_seconds: 0 };
const LETTERS: Letter[] = ["A", "B", "C", "D"];

function readSet(key: string): Set<string> {
  try { return new Set(JSON.parse(localStorage.getItem(key) ?? "[]")); } catch { return new Set(); }
}

export function Exam({ attempt }: { attempt: Attempt }) {
  const router = useRouter();
  const { mutate } = useSWRConfig();
  const qs = attempt.questions;
  const visitedKey = `exam:${attempt.id}:visited`;
  const placeKey = `exam:${attempt.id}:at`;
  const warningsKey = `exam:${attempt.id}:warnings`;
  const [offset] = useState(() => Date.parse(attempt.server_time) - Date.now());
  const [at, setAt] = useState(() => {
    const saved = Number(localStorage.getItem(placeKey));
    return saved > 0 && saved < qs.length ? saved : 0;
  });
  const [visited, setVisited] = useState(() => readSet(visitedKey).add(qs[at].id));
  const [save, setSave] = useState<{ state: SaveState; waiting: number }>({ state: "saved", waiting: 0 });
  const [left, setLeft] = useState(() => remaining(attempt.deadline_at, offset));
  const [dialog, setDialog] = useState<"submit" | "keys" | "report" | null>(null);
  const [showPalette, setShowPalette] = useState(false);
  const [reported, setReported] = useState<ReadonlySet<string>>(new Set());
  const [submitting, setSubmitting] = useState(false);
  const finishing = useRef(false);
  const stopped = useRef(false); // the last warning was given: only submitting is left
  const covered = useRef(false);
  const enteredAt = useRef(0);
  const heading = useRef<HTMLHeadingElement>(null);

  const finish = useCallback(() => {
    finishing.current = true;
    for (const k of [visitedKey, placeKey, warningsKey]) localStorage.removeItem(k);
    closeFullScreen();
    void mutate((k) => typeof k === "string" && k !== "/auth/me", undefined, { revalidate: false });
    router.replace(`/results/${attempt.id}`);
  }, [attempt.id, mutate, placeKey, router, visitedKey, warningsKey]);

  const [closed, setClosed] = useState(false);
  useEffect(() => { if (closed) finish(); }, [closed, finish]);
  const [queue] = useState(() => new AnswerQueue({
    storage: localStorage,
    key: `exam:${attempt.id}:queue`,
    send: async (question_id, { path, ...change }) => {
      const json = { question_id, ...change, time_spent_seconds: Math.round(change.time_spent_seconds) };
      try { await api(`/attempts/${attempt.id}/answer`, { json: path ? { ...json, path } : json }); } catch (e) {
        if (!path || !(e instanceof ApiError) || e.status !== 422) throw e;
        await api(`/attempts/${attempt.id}/answer`, { json }); // an answer must never be lost for the sake of its history
      }
    },
    onState: (state, waiting) => setSave({ state, waiting }),
    onClosed: () => setClosed(true),
    onRejected: (m) => toast.fail(m),
  }));
  const [answers, setAnswers] = useState<Record<string, SavedResponse>>(() => ({ ...attempt.responses, ...Object.fromEntries(queue.unsent()) }));
  const answersRef = useRef(answers);

  const q = qs[at];
  const r = answers[q.id] ?? EMPTY;

  const spent = useCallback(() => {
    const now = performance.now();
    const s = (now - enteredAt.current) / 1000;
    enteredAt.current = now;
    return covered.current ? 0 : s; // nobody can read a covered question
  }, []);

  const change = useCallback((id: string, patch: Partial<SavedResponse>) => {
    const next = { ...(answersRef.current[id] ?? EMPTY), ...patch };
    answersRef.current = { ...answersRef.current, [id]: next };
    setAnswers(answersRef.current);
    queue.put(id, { ...next, time_spent_seconds: spent() });
  }, [queue, spent]);

  /** Record the time spent on a question that was looked at but not changed. */
  const leave = useCallback((id: string) => {
    const s = spent();
    if (s >= 1) queue.put(id, { ...(answersRef.current[id] ?? EMPTY), time_spent_seconds: s });
  }, [queue, spent]);

  const go = useCallback((index: number) => {
    if (index < 0 || index >= qs.length) return;
    leave(qs[at].id);
    setAt(index);
    setShowPalette(false);
    localStorage.setItem(placeKey, String(index));
    setVisited((v) => {
      const n = new Set(v).add(qs[index].id);
      localStorage.setItem(visitedKey, JSON.stringify([...n]));
      return n;
    });
    requestAnimationFrame(() => { heading.current?.focus({ preventScroll: true }); window.scrollTo(0, 0); });
  }, [at, leave, placeKey, qs, visitedKey]);

  const submit = useCallback(async () => {
    if (finishing.current) return;
    finishing.current = true;
    setSubmitting(true);
    leave(qs[at].id);
    for (let tries = 0; ; tries++) {
      try {
        await queue.flush();
        if (queue.unsent().length) throw new ApiError("Some answers are not saved yet because the connection is down. They are kept on this device; try again when you are back online.", 0);
        if (stopped.current) await api(`/attempts/${attempt.id}/warnings`, { json: { count: attempt.max_warnings } });
        else await api(`/mock-tests/${attempt.test_id}/submit`, { method: "POST" });
        queue.forget();
        finish();
        return;
      } catch (e) {
        // when time is up the server submits by itself, so keep trying quietly to reach it; the same after the last warning
        if ((stopped.current || remaining(attempt.deadline_at, offset) === 0) && tries < 40 && e instanceof ApiError && (e.status === 0 || e.status >= 500)) {
          await new Promise((ok) => setTimeout(ok, 3000));
          continue;
        }
        toast.fail(messageOf(e));
        finishing.current = false;
        setSubmitting(false);
        return;
      }
    }
  }, [at, attempt.deadline_at, attempt.id, attempt.max_warnings, attempt.test_id, finish, leave, offset, qs, queue]);

  useEffect(() => {
    enteredAt.current = performance.now();
    queue.takeOver();
    void queue.flush();
    const online = () => void queue.flush();
    window.addEventListener("online", online);
    return () => window.removeEventListener("online", online);
  }, [queue]);

  const submitRef = useRef(submit);
  useEffect(() => { submitRef.current = submit; }, [submit]);

  const guard = useGuard({
    storageKey: warningsKey, initial: attempt.warnings, max: attempt.max_warnings, finishedRef: finishing,
    onCover: (on) => { if (on) leave(q.id); covered.current = on; enteredAt.current = performance.now(); },
    onLimit: () => { stopped.current = true; void submitRef.current(); },
    send: async (count) => {
      const a = await api<{ status: Attempt["status"] }>(`/attempts/${attempt.id}/warnings`, { json: { count } });
      if (a.status !== "in_progress") setClosed(true);
    },
  });
  useNoCopy();
  useEffect(() => {
    const tick = () => {
      const ms = remaining(attempt.deadline_at, offset);
      setLeft(ms);
      if (ms === 0) { clearInterval(id); void submitRef.current(); }
    };
    const id = setInterval(tick, 500);
    return () => clearInterval(id);
  }, [attempt.deadline_at, offset]);

  // a hidden tab does not count as time spent on the question
  useEffect(() => {
    const onHide = () => { if (document.hidden) leave(qs[at].id); else enteredAt.current = performance.now(); };
    document.addEventListener("visibilitychange", onHide);
    return () => document.removeEventListener("visibilitychange", onHide);
  }, [at, leave, qs]);

  useEffect(() => {
    if (save.state === "saved") return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [save.state]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (dialog || submitting || guard.cover || e.ctrlKey || e.metaKey || e.altKey) return;
      const radio = (e.target as HTMLElement).getAttribute?.("role") === "radio";
      const letter = LETTERS["1234".indexOf(e.key)] ?? LETTERS.find((l) => l === e.key.toUpperCase());
      if (letter) change(q.id, { selected: letter });
      else if (e.key === "ArrowRight" || e.key.toLowerCase() === "n") go(at + 1);
      else if (e.key === "ArrowLeft" || e.key.toLowerCase() === "p") go(at - 1);
      else if (radio && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
        const i = LETTERS.indexOf(r.selected ?? (e.key === "ArrowDown" ? "D" : "A"));
        const to = (i + (e.key === "ArrowDown" ? 1 : 3)) % 4;
        change(q.id, { selected: LETTERS[to] });
        (e.target as HTMLElement).parentElement?.querySelectorAll<HTMLElement>('[role="radio"]')[to]?.focus();
      } else if (e.key.toLowerCase() === "m") change(q.id, { marked_for_review: !r.marked_for_review });
      else if (e.key === "Backspace" || e.key === "Delete") change(q.id, { selected: null });
      else if (e.key === "?") setDialog("keys");
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [at, change, dialog, go, guard.cover, q.id, r.marked_for_review, r.selected, submitting]);

  const status = useCallback((id: string) => statusOf(answers[id], visited.has(id)), [answers, visited]);
  const sections = useMemo(() => {
    const m = new Map<SubjectCode, { q: (typeof qs)[number]; index: number }[]>();
    qs.forEach((x, index) => m.set(x.section, [...(m.get(x.section) ?? []), { q: x, index }]));
    return SUBJECT_ORDER.filter((s) => m.has(s)).map((s) => ({ subject: s, items: m.get(s)! }));
  }, [qs]);
  const tally = (ids: { q: { id: string } }[]) => {
    const c = Object.fromEntries(STATUS_ORDER.map((s) => [s, 0])) as Record<Status, number>;
    for (const x of ids) c[status(x.q.id)]++;
    return c;
  };
  const section = sections.find((s) => s.subject === q.section)!;
  const total = tally(qs.map((x) => ({ q: x })));
  const answered = total.answered + total.answered_marked;
  const seconds = Math.ceil(left / 1000);
  const announce = [1800, 600, 300, 60].includes(seconds) ? `${Math.round(seconds / 60)} minutes left` : "";

  return (
    <div data-exam className="flex min-h-dvh flex-col">
      <header className="sticky top-0 z-20 bg-surface shadow-lift">
        <div className="mx-auto flex h-16 max-w-[90rem] items-center gap-3 px-4">
          <h1 className="min-w-0 flex-1 truncate font-display text-[17px] font-semibold tracking-tight">{attempt.title}</h1>
          <SaveNote {...save} />
          <p role="timer" aria-label="Time left" className={cn("rounded-full px-4 py-1.5 text-lg leading-6 font-semibold tabular-nums transition-colors duration-500", seconds <= 300 ? "bg-bad-soft text-bad" : "bg-sunken")}>{clock(seconds)}</p>
          <span className="sr-only" aria-live="assertive">{announce}</span>
          <Button variant="primary" size="sm" onClick={() => setDialog("submit")}>Submit</Button>
        </div>
        {sections.length > 1 && (
          <nav aria-label="Sections" className="mx-auto flex max-w-[90rem] gap-1 overflow-x-auto px-3 pb-2.5">
            {sections.map((s) => {
              const c = tally(s.items);
              return (
                <button key={s.subject} type="button" aria-current={s.subject === q.section ? "true" : undefined} onClick={() => go(s.items[0].index)}
                  className={cn("flex h-10 shrink-0 items-center gap-2 rounded-full px-4 text-sm font-medium text-muted transition-colors duration-200 hover:bg-sunken hover:text-ink", s.subject === q.section && "bg-sunken text-ink")}>
                  <span className="size-2 rounded-full" style={{ background: SUBJECTS[s.subject].color }} aria-hidden />
                  {SUBJECTS[s.subject].name}
                  <span className="font-normal tabular-nums">{c.answered + c.answered_marked}/{s.items.length}</span>
                </button>
              );
            })}
          </nav>
        )}
        <div aria-hidden className="absolute inset-x-0 bottom-0 h-[3px] origin-left bg-accent transition-transform duration-700 ease-smooth" style={{ transform: `scaleX(${answered / qs.length})` }} />
      </header>

      <div className="mx-auto grid w-full max-w-[90rem] flex-1 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <main className="px-3 pt-4 pb-32 sm:px-6 sm:pt-6">
          <div key={q.id} className="question-in mx-auto max-w-4xl rounded-xl bg-surface p-5 shadow-lift sm:p-9">
            <div className="mb-4 flex flex-wrap items-center gap-2">
              <h2 ref={heading} tabIndex={-1} className="font-display text-xl font-semibold tracking-tight outline-none">Question {q.position}<span className="font-normal text-muted"> of {qs.length}</span></h2>
              {r.marked_for_review && <Badge tone="warn"><Flag className="size-3" aria-hidden /> Marked</Badge>}
              <span className="ml-auto text-sm text-muted">+{attempt.marks_correct} / {String(attempt.marks_wrong).replace("-", "−")}</span>
            </div>
            <Place q={q} className="mb-5" />
            <Stem q={q} />
            <div className="mt-6"><Options key={q.id} q={q} selected={r.selected} onSelect={(l) => change(q.id, { selected: l })} /></div>
            <div className="mt-5 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
              <label className="flex min-h-8 items-center gap-2 text-muted">
                <input type="checkbox" className="size-4 accent-(--accent)" checked={r.low_confidence} onChange={(e) => change(q.id, { low_confidence: e.target.checked })} />
                I&apos;m guessing
              </label>
              <button type="button" className="inline-flex min-h-8 items-center gap-1.5 text-muted hover:text-ink sm:ml-auto" onClick={() => setDialog("report")}>
                <CircleAlert className="size-4" aria-hidden /> {reported.has(q.id) ? "Reported" : "Report a mistake"}
              </button>
              <button type="button" className="hidden items-center gap-1.5 text-muted hover:text-ink sm:inline-flex" onClick={() => setDialog("keys")}>
                <Keyboard className="size-4" aria-hidden /> Shortcuts
              </button>
            </div>
          </div>
        </main>

        <aside aria-label="Question palette" className={cn("bg-surface p-5 lg:sticky lg:my-6 lg:mr-6 lg:block lg:overflow-y-auto lg:rounded-xl lg:shadow-lift",
          sections.length > 1 ? "top-[8.625rem] lg:h-[calc(100dvh-14.75rem)]" : "top-[5.5rem] lg:h-[calc(100dvh-11.6rem)]",
          showPalette ? "max-lg:fixed max-lg:inset-x-3 max-lg:bottom-[5.75rem] max-lg:z-10 max-lg:animate-[pop_0.3s_var(--ease-smooth)] max-lg:overflow-y-auto max-lg:rounded-xl max-lg:shadow-lift-2" : "max-lg:hidden")}>
          <Legend counts={tally(section.items)} />
          <h2 className="mt-6 mb-3 text-[15px] font-semibold">{SUBJECTS[section.subject].name}</h2>
          <Palette questions={section.items} current={at} status={status} onGo={go} />
        </aside>
      </div>

      <footer className="pointer-events-none fixed inset-x-0 bottom-0 z-20 px-3 pb-3 sm:px-6 sm:pb-4">
        <div className="pointer-events-auto mx-auto flex h-[4.25rem] max-w-[87rem] items-center gap-2 rounded-full bg-surface px-3 shadow-lift-2 max-sm:gap-1.5 max-sm:px-2.5">
          <Button onClick={() => go(at - 1)} disabled={at === 0} className="max-sm:size-11 max-sm:px-0" aria-label="Previous question"><ArrowLeft /><span className="hidden sm:inline">Previous</span></Button>
          <Button onClick={() => { change(q.id, { marked_for_review: !r.marked_for_review }); }} aria-pressed={r.marked_for_review} className="max-sm:size-11 max-sm:px-0">
            <Flag /><span className="hidden md:inline">{r.marked_for_review ? "Unmark" : "Mark for review"}</span><span className="max-sm:sr-only md:hidden">{r.marked_for_review ? "Unmark" : "Mark"}</span>
          </Button>
          <Button variant="ghost" className="max-sm:px-2" disabled={!r.selected} onClick={() => change(q.id, { selected: null })}>Clear</Button>
          <Button className="ml-auto lg:hidden" size="icon" aria-expanded={showPalette} aria-label="Question palette" onClick={() => setShowPalette(!showPalette)}><LayoutGrid /></Button>
          {at === qs.length - 1
            ? <Button variant="primary" className="lg:ml-auto" onClick={() => setDialog("submit")}><span className="sm:hidden">Finish</span><span className="max-sm:hidden">Review and submit</span></Button>
            : <Button variant="primary" className="lg:ml-auto" aria-label="Save and next" onClick={() => go(at + 1)}><span className="sm:hidden">Next</span><span className="max-sm:hidden">Save and next</span><ArrowRight /></Button>}
        </div>
      </footer>

      <GuardCover guard={guard} submitting={submitting} timeLeft={clock(seconds)} onRetry={() => void submit()} />
      <Dialog open={!guard.cover && (dialog === "submit" || submitting)} onClose={() => !submitting && setDialog(null)} title={left === 0 ? "Time is up" : "Submit this test?"}
        description={left === 0 ? "Your saved answers are being submitted." : `${clock(seconds)} left. You can't change answers after submitting.`}>
        <dl className="divide-y rounded-lg bg-sunken px-1">
          {[["Answered", answered], ["Unanswered", qs.length - answered], [STATUS.marked, total.marked + total.answered_marked]].map(([k, v]) => (
            <div key={k} className="flex justify-between px-3 py-2"><dt className="text-muted">{k}</dt><dd className="font-semibold tabular-nums">{v}</dd></div>
          ))}
        </dl>
        {total.answered_marked > 0 && <p className="mt-3 text-sm text-muted">Answers you marked for review are still scored.</p>}
        <div className="mt-5 flex justify-end gap-2">
          <Button onClick={() => setDialog(null)} disabled={submitting}>Keep working</Button>
          <Button variant="primary" loading={submitting} onClick={() => void submit()}>Submit test</Button>
        </div>
      </Dialog>
      <Dialog open={dialog === "keys"} onClose={() => setDialog(null)} title="Keyboard shortcuts">
        <dl className="space-y-2.5">
          {[["1 2 3 4 or A B C D", "Choose an option"], ["→ or N", "Next question"], ["← or P", "Previous question"], ["M", "Mark for review"], ["Backspace", "Clear the answer"]].map(([k, v]) => (
            <div key={k} className="flex justify-between gap-4"><dt className="text-muted">{v}</dt><dd><kbd className="rounded border bg-sunken px-1.5 py-0.5 font-sans text-sm">{k}</kbd></dd></div>
          ))}
        </dl>
      </Dialog>
      <ReportDialog key={q.id} questionId={q.id} during open={dialog === "report"} onClose={() => setDialog(null)} onSent={() => setReported((s) => new Set(s).add(q.id))} />
    </div>
  );
}

function SaveNote({ state, waiting }: { state: SaveState; waiting: number }) {
  const [Icon, text] = state === "saved" ? [Check, "Saved"] : state === "saving" ? [Loader2, "Saving"] : [CloudOff, `Offline, ${waiting} kept on this device`];
  return (
    <p role="status" className={cn("flex items-center gap-1.5 text-sm text-muted", state === "offline" && "font-medium text-warn")}>
      <Icon className={cn("size-4", state === "saving" && "animate-spin")} aria-hidden /><span className={cn(state !== "offline" && "max-sm:sr-only")}>{text}</span>
    </p>
  );
}

