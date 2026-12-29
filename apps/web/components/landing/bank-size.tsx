"use client";

import type { PublicStats } from "@neet/shared-types";
import { Count } from "@/components/count";
import { useApi } from "@/lib/api";
import { num } from "@/lib/utils";

/** Live counts from the question bank. Shows nothing if the API is unreachable: never a made-up number. */
export function BankSize() {
  const { data } = useApi<PublicStats>("/public/stats");
  const items = data?.questions
    ? [[num(data.questions), "different questions"], [num(data.papers), "papers"], [`${data.first_year}–${data.last_year}`, "years covered"], [num(data.chapters), "chapters in the syllabus"]]
    : [];
  return (
    <dl className="mt-10 grid min-h-44 grid-cols-2 gap-x-6 gap-y-8">
      {items.map(([v, k]) => (
        <div key={k} className="flex flex-col-reverse justify-end"><dt className="text-muted">{k}</dt><dd className="font-display text-4xl font-semibold tracking-tight sm:text-5xl"><Count text={v} /></dd></div>
      ))}
    </dl>
  );
}
