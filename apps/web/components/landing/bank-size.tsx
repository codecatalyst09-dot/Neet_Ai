"use client";

import type { PublicStats } from "@neet/shared-types";
import { Count } from "@/components/count";
import { useApi } from "@/lib/api";
import { num } from "@/lib/utils";

/**
 * Live counts of what a test can use. Shows nothing if the API is unreachable: never a made-up number.
 * A count the server does not send (an older version still running during an update) is left out like a zero.
 */
export function BankSize() {
  const { data } = useApi<PublicStats>("/public/stats");
  const items = data?.questions
    ? [
        [num(data.questions), "different ones inside the syllabus"],
        [num(data.papers), `past papers, ${data.first_year}\u00a0to\u00a0${data.last_year}`],
        [num(data.from_banks ?? 0), "from coaching question banks"],
        [num(data.chapters), "chapters to practise"],
        [`${Math.floor((100 * (data.with_book ?? 0)) / data.questions)}%`, "show their NCERT section"],
        [num(data.formula_sheets ?? 0), "formula sheets behind the solutions"],
      ].filter(([v]) => v !== "0" && v !== "0%")
    : [];
  return (
    <dl className="mt-9 grid min-h-96 grid-cols-2 gap-x-6 gap-y-7 sm:min-h-72 sm:grid-cols-3 short:mt-6 short:gap-y-4">
      {!!data?.total && (
        <div className="col-span-full flex flex-col-reverse gap-x-5 gap-y-1 border-b sm:flex-row-reverse sm:items-center sm:justify-end border-line pb-6 short:pb-4">
          <dt className="max-w-[30ch] text-pretty text-muted">questions in all, from every past paper and question bank, repeats included</dt>
          <dd className="font-display text-6xl font-semibold tracking-tight sm:text-7xl short:text-6xl"><Count text={num(data.total)} /></dd>
        </div>
      )}
      {items.map(([v, k]) => (
        <div key={k} className="flex flex-col-reverse justify-end"><dt className="mt-0.5 max-w-[20ch] text-pretty text-muted">{k}</dt><dd className="font-display text-4xl font-semibold tracking-tight"><Count text={v} /></dd></div>
      ))}
    </dl>
  );
}
