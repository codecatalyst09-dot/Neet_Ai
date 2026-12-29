"use client";

import type { AnalysedQuestion } from "@neet/shared-types";
import { cn, SUBJECT_ORDER, SUBJECTS } from "@/lib/utils";

/** The student's own answer sheet: one bubble per question, in order. Choosing one opens that question. */
export function AnswerMap({ questions, onOpen }: { questions: AnalysedQuestion[]; onOpen: (q: AnalysedQuestion) => void }) {
  const step = Math.min(18, 900 / questions.length); // the whole sheet fills in under a second
  return (
    <div className="space-y-4">
      {SUBJECT_ORDER.map((s) => ({ s, list: questions.filter((q) => q.section === s) })).filter((x) => x.list.length).map(({ s, list }) => (
        <section key={s} aria-label={SUBJECTS[s].name}>
          <h3 className="mb-2 flex items-center gap-2 text-sm font-medium"><span aria-hidden className="size-2.5 rounded-full" style={{ background: SUBJECTS[s].color }} />{SUBJECTS[s].name}</h3>
          <ul className="flex flex-wrap gap-1">
            {list.map((q) => {
              const state = q.is_correct === null ? "skipped" : q.is_correct ? "correct" : "wrong";
              return (
                <li key={q.id}>
                  <button type="button" onClick={() => onOpen(q)} aria-label={`Question ${q.position}: ${state}`} title={`Question ${q.position}, ${state}`}
                    className="group grid size-7 place-items-center rounded-full transition-transform duration-200 ease-ink hover:scale-125">
                    <span style={{ animationDelay: `${Math.round(q.position * step)}ms` }}
                      className={cn("size-5 rounded-full", state === "skipped" ? "border-[1.5px] border-line-strong" : "animate-[ink-in_0.5s_var(--ease-ink)_backwards] shadow-[inset_0_1px_1px_rgb(255_255_255/0.5),inset_0_-1px_2px_rgb(0_0_0/0.25)]",
                        state === "correct" && "bg-good", state === "wrong" && "scale-75 rounded-[5px] bg-bad")} />
                  </button>
                </li>
              );
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}
