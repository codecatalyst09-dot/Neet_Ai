"use client";

import { useState } from "react";
import type { FeedbackList } from "@neet/shared-types";
import { Bars, Stat, Stats } from "@/components/charts";
import { HARDNESS, RATINGS } from "@/components/feedback";
import { Badge, Empty, Failed, Loading, PageHeader, Pager, Panel, PanelTitle, Segmented } from "@/components/ui";
import { query, useApi } from "@/lib/api";
import { num, when } from "@/lib/utils";

type Show = "all" | "note" | "low";
const NONE: Record<Show, string> = { all: "No feedback yet", note: "No comments yet", low: "No low ratings" };

export function FeedbackPage() {
  const [show, setShow] = useState<Show>("all");
  const [page, setPage] = useState(1);
  const { data, error, mutate } = useApi<FeedbackList>(`/admin/feedback${query({ show, page })}`, { keepPreviousData: true });
  const s = data?.summary;
  return (
    <>
      <PageHeader title="Student feedback" note="Students are asked after every finished test. Names are not shown." />
      {error ? <Failed error={error} retry={() => void mutate()} /> : !data || !s ? <Loading /> : !s.count ? <Empty title={NONE.all}>It appears here as soon as a student rates a test.</Empty> : (
        <div className="space-y-6">
          <Stats>
            <Stat label="Average rating" value={s.average ?? "–"} note="out of 5" />
            <Stat label="Tests rated" value={num(s.count)} note={`of ${num(s.finished)} finished`} />
            <Stat label="Said too hard" value={num(s.difficulty.hard)} note={`${num(s.difficulty.right)} said about right`} />
            <Stat label="Said too easy" value={num(s.difficulty.easy)} />
          </Stats>
          <Panel>
            <PanelTitle>Ratings</PanelTitle>
            <Bars max={Math.max(1, ...Object.values(s.ratings))} format={(v) => num(v ?? 0)} rows={[5, 4, 3, 2, 1].map((r) => ({ key: String(r), label: RATINGS[r - 1], value: s.ratings[r] ?? 0 }))} />
          </Panel>
          <div>
            <Segmented label="Feedback" className="mb-5" value={show} onChange={(v) => { setShow(v); setPage(1); }} options={[{ value: "all", label: "All" }, { value: "note", label: "With a comment" }, { value: "low", label: "Poor or fair" }]} />
            {!data.items.length ? <Panel className="text-muted">{NONE[show]}</Panel> : (
              <ul className="space-y-3">
                {data.items.map((f) => (
                  <li key={f.id} className="rounded-lg bg-surface p-5 shadow-lift">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={f.rating >= 4 ? "good" : f.rating === 3 ? "neutral" : "bad"}>{RATINGS[f.rating - 1]}</Badge>
                      {f.difficulty && <Badge>{HARDNESS[f.difficulty]}</Badge>}
                      <span className="font-medium">{f.test}</span>
                      <span className="text-sm text-muted">{String(f.score).replace("-", "−")} of {f.max_score} marks, {when(f.created_at)}</span>
                    </div>
                    {f.note && <p className="mt-3 max-w-[75ch] break-words whitespace-pre-line">{f.note}</p>}
                  </li>
                ))}
              </ul>
            )}
            <Pager {...data} onPage={(p) => { setPage(p); window.scrollTo(0, 0); }} />
          </div>
        </div>
      )}
    </>
  );
}
