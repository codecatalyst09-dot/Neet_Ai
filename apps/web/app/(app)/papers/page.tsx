"use client";

import type { Paper } from "@neet/shared-types";
import { Art } from "@/components/art";
import { CreateTestButton } from "@/components/create-test";
import { Failed, Loading, PageHeader } from "@/components/ui";
import { useApi } from "@/lib/api";
import { duration, paperName } from "@/lib/utils";

export default function PapersPage() {
  const { data, error, mutate } = useApi<Paper[]>("/papers");
  return (
    <>
      <PageHeader title="Previous papers" note="Each paper opens as a timed test at one minute per question. Questions on topics the current syllabus dropped are left out." art={<Art name="papers" priority />} />
      {error ? <Failed error={error} retry={() => void mutate()} /> : !data ? <Loading /> : (
        <>
          <ul className="grid gap-3 sm:grid-cols-2">
            {data.filter((p) => p.eligible > 0).map((p) => (
              <li key={paperName(p)} className="flex items-center gap-4 rounded-lg bg-surface py-4 pr-4 pl-6 shadow-lift transition-shadow duration-300 hover:shadow-lift-2">
                <div className="min-w-0 flex-1">
                  <p className="font-display text-lg font-medium">{paperName(p)}</p>
                  <p className="text-sm text-muted">{p.eligible} questions, {duration(p.eligible * 60)}{p.eligible < p.questions && `. ${p.questions - p.eligible} left out`}</p>
                </div>
                <CreateTestButton size="sm" config={{ kind: "pyq", paper: { exam: p.exam, year: p.year, paper_code: p.paper_code } }} aria-label={`Open ${paperName(p)}`}>Open</CreateTestButton>
              </li>
            ))}
          </ul>
          <p className="mt-4 max-w-[70ch] text-sm text-muted">Text comes from third-party copies of the papers, so numbering differs from the printed paper, and some older papers are incomplete. Every question shows its source after you submit.</p>
        </>
      )}
    </>
  );
}
