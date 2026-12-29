"use client";

import { ExternalLink, Flag, Sparkles } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import type { AnalysedQuestion, Explanation } from "@neet/shared-types";
import { SourceLine, webUrl } from "@/components/citations";
import { MathText } from "@/components/math-text";
import { Options, Original, Stem } from "@/components/question";
import { Badge, Button, Dialog } from "@/components/ui";
import { api, messageOf } from "@/lib/api";
import { DIFFICULTY, duration, signed } from "@/lib/utils";

const ANSWER_SOURCE: Record<string, string> = {
  publisher_key: "Answer from the publisher's key, not an official one",
  official_key: "Answer from the official key",
  uploaded_key: "Answer from an uploaded key",
  admin: "Answer set by an administrator",
  ai_cross_checked: "Written by AI. Solved twice by software, not yet reviewed by a person",
  conflicting_keys: "Two sources disagree about this answer",
};

export function ReviewQuestion({ q, canExplain, trusted }: { q: AnalysedQuestion; canExplain: boolean; trusted: boolean }) {
  const [exp, setExp] = useState<Explanation>();
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [original, setOriginal] = useState(false);
  const visual = q.show_original || q.figures.length > 0 || q.options.some((o) => o.figures.length > 0);
  const official = webUrl(q.source.url);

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
        <span className="text-muted">{q.chapter}, {DIFFICULTY[q.difficulty].toLowerCase()}, {duration(q.time_spent_seconds)}{q.answer_changes > 0 && `, answer changed ${q.answer_changes}×`}</span>
      </header>
      <Stem q={q} />
      <div className="mt-5"><Options q={q} selected={q.selected} correct={q.correct_answers} /></div>
      {text && <div className="mt-5 rounded-md bg-sunken p-4"><MathText text={text} />{(exp?.source ?? q.solution_source) && <p className="mt-3 text-sm text-muted">Written by {exp?.source ?? q.solution_source}. {exp && !trusted ? "This model hasn't passed its accuracy check, so its working may be wrong." : "Check anything that looks wrong."}</p>}</div>}
      {exp && !exp.agrees_with_key && <p className="mt-5 rounded-md bg-warn-soft p-4 text-warn">{exp.model_answer && exp.correct_answers.includes(exp.model_answer) ? "The model couldn't back up the key with its own working." : `The model worked this out as option ${exp.model_answer}, but the key says ${exp.correct_answers.join(" or ")}.`} We don&apos;t show an explanation we can&apos;t trust. Compare with the publisher&apos;s solution or ask a teacher.</p>}
      {error && <p role="alert" className="mt-5 text-bad">{error}</p>}
      <footer className="mt-5 flex flex-wrap items-center gap-2 border-t pt-4 text-sm">
        <p className="mr-auto min-w-0"><SourceLine c={{ ...q.source, url: null }} /><br /><span className="text-muted">{ANSWER_SOURCE[q.answer_source] ?? q.answer_source}</span></p>
        {q.original_url && <Button size="sm" variant="ghost" onClick={() => setOriginal(true)}>As printed</Button>}
        {official && <Button size="sm" asChild><a href={official} target="_blank" rel="noreferrer noopener">Publisher&apos;s solution<ExternalLink /></a></Button>}
        {!text && canExplain && !visual && <Button size="sm" loading={busy} onClick={() => void explain()}><Sparkles />Explain</Button>}
        {canExplain && !visual && <Link className="px-2 font-medium text-accent" href={`/assistant?question=${q.id}`}>Ask about this</Link>}
      </footer>
      {q.original_url && <Dialog wide open={original} onClose={() => setOriginal(false)} title={`${q.source.label} as printed`}><Original url={q.original_url} /></Dialog>}
    </article>
  );
}
