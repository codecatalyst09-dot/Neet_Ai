"use client";

import { BookOpen } from "lucide-react";
import type { StudyChapter } from "@neet/shared-types";
import { CreateTestButton } from "@/components/create-test";
import { Failed, Panel, PanelTitle, Skeleton } from "@/components/ui";
import { useApi } from "@/lib/api";
import { SUBJECTS } from "@/lib/utils";

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

function place(r: StudyChapter["read"][number]) {
  const pages = r.first_page == null ? "" : r.first_page === r.last_page || r.last_page == null ? `, page ${r.first_page}` : `, pages ${r.first_page} to ${r.last_page}`;
  return r.kind === "book" ? `${r.book}, chapter ${r.chapter}${r.section ? `, section ${r.section}` : ""}${pages}` : `${r.book}, unit ${r.chapter}${pages}`;
}

/** The three chapters that cost the most marks, what to read for each, and a short test. */
export function StudyNext({ className }: { className?: string }) {
  const { data, error, mutate } = useApi<StudyChapter[]>("/analytics/study-next");
  if (error) return error.status === 404 ? null : <Failed error={error} retry={() => void mutate()} />;
  if (!data) return <Skeleton className="h-64" />;
  return (
    <Panel className={className}>
      <PanelTitle note="The chapters likely to cost you the most marks in a full paper">What to study next</PanelTitle>
      {!data.length ? <p className="text-muted">No chapter has cost you marks in two or more questions yet. Take a longer test to find out where to start.</p> : (
        <ol className="-my-5 divide-y">
          {data.map((c) => (
            <li key={c.chapter_id} className="grid gap-x-8 gap-y-4 py-5 md:grid-cols-[7rem_minmax(0,1fr)_auto]">
              <p className="tabular-nums"><span className="font-display text-4xl leading-none font-semibold tracking-tight">{c.marks_per_paper}</span><span className="block text-sm text-muted max-md:inline max-md:pl-2">marks a paper</span></p>
              <div className="min-w-0">
                <h3 className="font-medium"><span className="mr-2 inline-block size-2 rounded-full" style={{ background: SUBJECTS[c.subject].color }} title={SUBJECTS[c.subject].name} />{c.chapter}</h3>
                <p className="mt-0.5 text-sm text-muted">{c.wrong} wrong and {c.skipped} skipped in your last {plural(c.questions, "question")}. A paper has about {plural(Math.round(c.expected_questions) || 1, "question")} from here.</p>
                {c.read.length > 0 && (
                  <ul aria-label={`What to read for ${c.chapter}`} className="mt-3 space-y-2">
                    {c.read.map((r) => (
                      <li key={`${r.book}${r.chapter}${r.section}`} className="flex gap-2 text-sm text-pretty">
                        <BookOpen className="mt-[3px] size-3.5 shrink-0 text-muted" aria-hidden />
                        <span className="min-w-0"><span className="font-medium">{r.heading || r.title}</span><span className="block text-muted">{place(r)}</span></span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <CreateTestButton size="sm" config={c.config} aria-label={`Short test: ${c.chapter}`} className="justify-self-start">{c.config.count}-question test</CreateTestButton>
            </li>
          ))}
        </ol>
      )}
    </Panel>
  );
}
