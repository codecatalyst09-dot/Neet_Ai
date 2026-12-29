"use client";

import type { Letter, QuestionView } from "@neet/shared-types";
import { Bubble } from "@/components/brand";
import { MathText } from "@/components/math-text";
import { cn } from "@/lib/utils";

export function Original({ url, className }: { url: string; className?: string }) {
  // Shrunk to a phone's width the print is unreadable, so there it keeps a readable width and scrolls sideways.
  return (
    <div className={cn("scroll-x rounded-md border bg-white", className)} tabIndex={0} role="group" aria-label="The question as printed">
      {/* eslint-disable-next-line @next/next/no-img-element -- private, cookie-protected image of unknown size */}
      <img src={url} alt="The question as printed in the source paper" className="max-w-full max-sm:w-[40rem] max-sm:max-w-none" />
    </div>
  );
}

export function Stem({ q }: { q: QuestionView }) {
  if (q.show_original && q.original_url)
    return (
      <figure>
        <Original url={q.original_url} />
        <figcaption className="mt-2 text-sm text-muted">Shown as printed, because its layout does not convert to text reliably. Read the options in the picture.<span className="sm:hidden"> Swipe it sideways to see all of it.</span></figcaption>
      </figure>
    );
  return <div className="paper"><MathText text={q.stem} figures={q.figures} /></div>;
}

/** Selectable options (exam) or marked options (review). */
export function Options({ q, selected, correct, onSelect }: { q: QuestionView; selected: Letter | null; correct?: Letter[]; onSelect?: (l: Letter) => void }) {
  return (
    <div role={onSelect ? "radiogroup" : "list"} aria-label="Options" className={cn("grid gap-2", q.show_original && "sm:grid-cols-4")}>
      {q.options.map((o) => {
        const chosen = selected === o.label;
        const right = correct?.includes(o.label);
        const tone = correct ? (right ? "good" : chosen ? "bad" : undefined) : undefined;
        const body = (
          <>
            <Bubble letter={o.label} filled={chosen || right} tone={tone} />
            <span className={cn("min-w-0 flex-1 pt-0.5 text-left", !q.show_original && "paper")}>
              {q.show_original ? `Option ${o.label}` : <MathText text={o.text} figures={o.figures} />}
            </span>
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
