"use client";

import { ChevronRight } from "lucide-react";
import type { AttemptTiming, TimeAnalysis } from "@neet/shared-types";
import { Failed, Panel, PanelTitle, Skeleton } from "@/components/ui";
import { useApi } from "@/lib/api";
import { cn, duration, SUBJECTS } from "@/lib/utils";

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
const lost = (n: number) => (n ? `−${n}` : "0");
const NOT_RECORDED = "The order of your answers was not recorded for some older questions, so changed answers may be missing.";

/** One test: where it was slow, rushed, or an answer was changed. Choosing a line shows its questions. */
export function TimeUse({ t, onShow }: { t: AttemptTiming; onShow: (label: string, ids: string[]) => void }) {
  const rows = [
    { label: "Slow", ids: t.slow, note: `Over ${duration(t.slow_over)} each, ${duration(t.slow_seconds)} in all. ${t.slow_right} of ${t.slow.length} were right.`, marks: "" },
    { label: "Rushed and wrong", ids: t.rushed, note: `Answered in under ${t.rushed_under} s.`, marks: lost(t.rushed_marks), bad: true },
    { label: "Right answer changed", ids: t.changed_to_wrong, note: "You had chosen the right option, then changed or cleared it.", marks: lost(t.changed_to_wrong_marks), bad: true },
    { label: "Wrong answer corrected", ids: t.changed_to_right, note: "Changing your mind helped here.", marks: `+${t.changed_to_right_marks}` },
  ];
  return (
    <Panel>
      <PanelTitle note={`This test allowed about ${t.pace_seconds} s a question`}>Where your time went</PanelTitle>
      <ul className="-mx-2 -my-1">
        {rows.map((r) => (
          <li key={r.label}>
            <button type="button" disabled={!r.ids.length} onClick={() => onShow(r.label, r.ids)} className="flex w-full items-center gap-3 rounded-md px-2 py-2.5 text-left transition-colors duration-200 enabled:hover:bg-sunken disabled:text-muted">
              <span className="w-9 shrink-0 text-right font-display text-xl font-semibold tabular-nums">{r.ids.length}</span>
              <span className="min-w-0 flex-1"><span className="font-medium">{r.label}</span>{r.ids.length > 0 && <span className="block text-sm text-muted">{r.note}</span>}</span>
              {r.ids.length > 0 && r.marks && <b className={cn("tabular-nums", r.bad ? "text-bad" : "text-good")}>{r.marks}<span className="sr-only"> marks</span></b>}
              <ChevronRight className={cn("size-4 shrink-0 text-muted", !r.ids.length && "invisible")} aria-hidden />
            </button>
          </li>
        ))}
      </ul>
      {t.unopened > 0 && <p className="mt-3 text-sm text-muted">{plural(t.unopened, "question")} never opened.</p>}
      {t.changes_not_recorded > 0 && <p className="mt-3 text-sm text-muted">{NOT_RECORDED}</p>}
    </Panel>
  );
}

/** Every finished test together, by subject. */
export function TimeOverall({ className }: { className?: string }) {
  const { data: d, error, mutate } = useApi<TimeAnalysis>("/analytics/time");
  if (error) return error.status === 404 ? null : <Failed error={error} retry={() => void mutate()} />;
  if (!d) return <Skeleton className="h-56" />;
  const cell = (n: number, marks: string) => <td>{n || "–"}{n > 0 && <span className="text-muted"> ({marks})</span>}</td>;
  return (
    <Panel className={className}>
      <PanelTitle note="All your tests together. Marks are in brackets.">Where your time goes</PanelTitle>
      <div className="scroll-x">
        <table className="w-full min-w-[40rem] text-left tabular-nums">
          <thead className="text-sm text-muted"><tr>{["Subject", "Slow questions", "Rushed and wrong", "Right answer changed", "Wrong answer corrected"].map((h, i) => <th key={h} className={cn("pb-2 font-normal", i && "text-right")}>{h}</th>)}</tr></thead>
          <tbody>
            {d.subjects.map((s) => (
              <tr key={s.subject} className="border-t [&>td]:py-2.5 [&>td]:text-right">
                <th scope="row" className="font-medium"><span className="mr-2 inline-block size-2 rounded-full" style={{ background: SUBJECTS[s.subject].color }} aria-hidden />{SUBJECTS[s.subject].name}</th>
                <td>{s.slow || "–"}{s.slow > 0 && <span className="text-muted"> ({s.slow_right} right)</span>}</td>
                {cell(s.rushed, lost(s.rushed_marks))}{cell(s.changed_to_wrong, lost(s.changed_to_wrong_marks))}{cell(s.changed_to_right, `+${s.changed_to_right_marks}`)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {d.slow_chapters.length > 0 && (
        <>
          <h3 className="mt-6 mb-2 text-[15px] font-semibold">Slowest chapters</h3>
          <ul className="space-y-1.5">
            {d.slow_chapters.map((c) => <li key={c.chapter_id} className="flex justify-between gap-4"><span className="min-w-0"><span className="mr-2 inline-block size-2 rounded-full" style={{ background: SUBJECTS[c.subject].color }} aria-hidden />{c.chapter}</span><span className="shrink-0 text-sm text-muted">{plural(c.questions, "slow question")}, {duration(c.seconds)}</span></li>)}
          </ul>
        </>
      )}
      {d.changes_not_recorded > 0 && <p className="mt-4 text-sm text-muted">{NOT_RECORDED}</p>}
    </Panel>
  );
}
