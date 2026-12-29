"use client";

import type { ExamQuestion } from "@neet/shared-types";
import { STATUS, STATUS_ORDER, type Status } from "@/lib/exam-status";
import { cn } from "@/lib/utils";

/** Shape carries the state as well as colour: filled, outlined, ringed, dotted. */
const LOOK: Record<Status, string> = {
  answered: "border-good bg-good text-surface",
  not_answered: "border-bad text-bad bg-bad-soft",
  not_visited: "border-line-strong text-muted",
  marked: "border-warn text-warn bg-warn-soft rounded-md",
  answered_marked: "border-warn bg-good text-surface rounded-md border-[3px]",
};

export function Palette({ questions, current, status, onGo }: {
  questions: { q: ExamQuestion; index: number }[]; current: number; status: (id: string) => Status; onGo: (index: number) => void;
}) {
  return (
    <ol className="grid grid-cols-[repeat(auto-fill,minmax(2.5rem,1fr))] gap-1.5">
      {questions.map(({ q, index }) => {
        const s = status(q.id);
        return (
          <li key={q.id}>
            <button
              type="button" onClick={() => onGo(index)} aria-current={index === current ? "true" : undefined}
              aria-label={`Question ${q.position}: ${STATUS[s].toLowerCase()}`}
              className={cn("grid size-10 place-items-center rounded-full border-[1.5px] text-sm font-medium tabular-nums transition-[background-color,border-color,border-radius,transform] duration-200 ease-smooth active:scale-90", LOOK[s],
                index === current && "outline-2 outline-offset-1 outline-accent")}
            >
              {q.position}
            </button>
          </li>
        );
      })}
    </ol>
  );
}

export function Legend({ counts }: { counts: Record<Status, number> }) {
  return (
    <ul className="grid grid-cols-2 gap-x-3 gap-y-2 text-sm lg:grid-cols-1 xl:grid-cols-2">
      {STATUS_ORDER.map((s) => (
        <li key={s} className="flex items-center gap-2">
          <span aria-hidden className={cn("grid size-6 shrink-0 place-items-center rounded-full border-[1.5px] text-xs tabular-nums", LOOK[s])}>{counts[s]}</span>
          <span className="text-muted">{STATUS[s]}</span>
        </li>
      ))}
    </ul>
  );
}
