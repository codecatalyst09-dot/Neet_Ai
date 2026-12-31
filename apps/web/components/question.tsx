"use client";

import type { Letter, QuestionView } from "@neet/shared-types";
import { BookOpen } from "lucide-react";
import { Bubble } from "@/components/brand";
import { MathText } from "@/components/math-text";
import { cn } from "@/lib/utils";

/** The page of the source paper. For administrators only. */
export function Original({ url, className }: { url: string; className?: string }) {
  // Shrunk to a phone's width the print is unreadable, so there it keeps a readable width and scrolls sideways.
  return (
    <div className={cn("scroll-x rounded-md border bg-white", className)} tabIndex={0} role="group" aria-label="The question as printed">
      {/* eslint-disable-next-line @next/next/no-img-element -- private, cookie-protected image of unknown size */}
      <img src={url} alt="The question as printed in the source paper" className="max-w-full max-sm:w-[40rem] max-sm:max-w-none" />
    </div>
  );
}

/** The topic a question tests and where the books teach it. */
export function Place({ q, className }: { q: Pick<QuestionView, "chapter" | "topic" | "reference">; className?: string }) {
  return (
    <div className={cn("text-sm text-pretty text-muted", className)}>
      <p><span className="sr-only">Topic: </span><span className="font-medium text-ink">{q.chapter}</span>{q.topic && <><span aria-hidden> › </span><span className="sr-only">, </span>{q.topic}</>}</p>
      {q.reference && (
        <p className="mt-0.5 flex gap-1.5">
          <BookOpen className="mt-[3px] size-3.5 shrink-0" aria-hidden />
          <span className="min-w-0"><span className="sr-only">Read in: </span>{q.reference.label}{q.reference.heading && ` (${q.reference.heading})`}</span>
        </p>
      )}
    </div>
  );
}

export function Stem({ q }: { q: Pick<QuestionView, "stem" | "figures"> }) {
  return <div className="paper"><MathText text={q.stem} figures={q.figures} /></div>;
}

/** Selectable options (exam) or marked options (review). */
export function Options({ q, selected, correct, onSelect }: { q: Pick<QuestionView, "options">; selected: Letter | null; correct?: Letter[]; onSelect?: (l: Letter) => void }) {
  return (
    <div role={onSelect ? "radiogroup" : "list"} aria-label="Options" className="grid gap-2">
      {q.options.map((o) => {
        const chosen = selected === o.label;
        const right = correct?.includes(o.label);
        const tone = correct ? (right ? "good" : chosen ? "bad" : undefined) : undefined;
        const body = (
          <>
            <Bubble letter={o.label} filled={chosen || right} tone={tone} />
            <span className="paper min-w-0 flex-1 pt-0.5 text-left"><MathText text={o.text} figures={o.figures} /></span>
            {correct && (right || chosen) && (
              <span className={cn("pt-1 text-sm font-medium", right ? "text-good" : "text-bad")}>
                {right ? (chosen ? "Your answer, correct" : "Correct answer") : "Your answer"}
              </span>
            )}
          </>
        );
        const cls = cn("flex min-h-14 w-full items-start gap-3 rounded-[18px] border px-3.5 py-3 transition-[background-color,border-color,transform] duration-200 ease-smooth", chosen && !correct && "border-accent bg-accent-soft",
          tone === "good" && "border-good bg-good-soft", tone === "bad" && "border-bad bg-bad-soft");
        return onSelect ? (
          <button key={o.label} type="button" role="radio" aria-checked={chosen} className={cn(cls, !chosen && "bg-surface hover:border-accent active:scale-[0.99]")} onClick={() => onSelect(o.label)}>
            {body}
          </button>
        ) : (
          <div key={o.label} role="listitem" className={cls}>{body}</div>
        );
      })}
    </div>
  );
}
