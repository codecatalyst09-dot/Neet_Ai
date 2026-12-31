"use client";

import { Flag } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import type { AnalysedQuestion, Explanation } from "@neet/shared-types";
import { StepsIcon } from "@/components/brand";
import { SourceLine } from "@/components/citations";
import { MathText } from "@/components/math-text";
import { Options, Place, Stem } from "@/components/question";
import { Report } from "@/components/report";
import { Badge, Button } from "@/components/ui";
import { api, messageOf } from "@/lib/api";
import { DIFFICULTY, duration, signed } from "@/lib/utils";

/** Shown only when there is something to say. Most answers come from the key printed with the paper or book ("publisher_key"). */
const ANSWER_SOURCE: Record<string, string> = {
  corrected_key: "Answer corrected after checking a second key and the NCERT book",
  official_key: "Answer from the official key",
  uploaded_key: "Answer from an uploaded key",
  admin: "Answer set by an administrator",
  ai_cross_checked: "Written by AI. Solved twice by software, not yet reviewed by a person",
  damaged_copy: "Withdrawn from tests: this copy of the paper is damaged",
  conflicting_keys: "Two sources disagree about this answer",
};

export function ReviewQuestion({ q, canExplain, trusted }: { q: AnalysedQuestion; canExplain: boolean; trusted: boolean }) {
  const [exp, setExp] = useState<Explanation>();
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const visual = q.figures.length > 0 || q.options.some((o) => o.figures.length > 0);

  async function explain() {
    setBusy(true);
    setError(undefined);
    try { setExp(await api<Explanation>("/ai/explain-question", { json: { question_id: q.id } })); } catch (e) { setError(messageOf(e)); }
    setBusy(false);
  }
  const text = exp?.explanation ?? q.solution;

  return (
    <article id={`q-${q.id}`} aria-label={`Question ${q.position}`} className="scroll-mt-24 rounded-lg bg-surface p-5 shadow-lift sm:p-7">
      <header className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
        <h3 className="text-base font-semibold">Question {q.position}</h3>
        <Badge tone={q.is_correct === null ? "neutral" : q.is_correct ? "good" : "bad"}>{q.scoring === "dropped" ? "Dropped, full marks" : q.is_correct === null ? "Skipped" : q.is_correct ? "Correct" : "Wrong"} {q.marks !== 0 && signed(q.marks)}</Badge>
        {q.marked_for_review && <Badge tone="warn"><Flag className="size-3" aria-hidden />Marked</Badge>}
        {q.low_confidence && <Badge tone="warn">You were guessing</Badge>}
        <span className="text-muted">{DIFFICULTY[q.difficulty]}, {duration(q.time_spent_seconds)}{q.answer_path && q.answer_path.length > 1 ? `, answers in order: ${[...q.answer_path].map((c) => (c === "-" ? "cleared" : c)).join(" → ")}` : q.answer_changes > 0 && `, answer changed ${q.answer_changes}×`}</span>
      </header>
      <Place q={q} className="mb-4" />
      <Stem q={q} />
      <div className="mt-5"><Options q={q} selected={q.selected} correct={q.correct_answers} /></div>
      {text && <div className="mt-5 rounded-md bg-sunken p-4"><MathText text={text} />{(exp?.source ?? q.solution_source) && <p className="mt-3 text-sm text-muted">Written by {exp?.source ?? q.solution_source}. {exp && !trusted ? "This model hasn't passed its accuracy check, so its working may be wrong." : "Check anything that looks wrong."}</p>}</div>}
      {exp && !exp.agrees_with_key && <p className="mt-5 rounded-md bg-warn-soft p-4 text-warn">{exp.model_answer && exp.correct_answers.includes(exp.model_answer) ? "The model couldn't back up the key with its own working." : `The model worked this out as option ${exp.model_answer}, but the key says ${exp.correct_answers.join(" or ")}.`} We don&apos;t show an explanation we can&apos;t trust. Check your textbook or ask a teacher.</p>}
      {error && <p role="alert" className="mt-5 text-bad">{error}</p>}
      <footer className="mt-5 flex flex-wrap items-center gap-2 border-t pt-4 text-sm">
        <p className="mr-auto min-w-0 flex-1 basis-60"><SourceLine c={q.source} />{ANSWER_SOURCE[q.answer_source] && <><br /><span className="text-muted">{ANSWER_SOURCE[q.answer_source]}</span></>}</p>
        {!text && canExplain && !visual && <Button size="sm" loading={busy} onClick={() => void explain()}><StepsIcon />Explain</Button>}
        {canExplain && !visual && <Link className="pl-2 font-medium text-accent" href={`/assistant?question=${q.id}`}>Ask about this</Link>}
        <Report questionId={q.id} report={q.report} className="[&>button]:-mr-4 max-sm:[&>button]:-ml-4" />
      </footer>
    </article>
  );
}
