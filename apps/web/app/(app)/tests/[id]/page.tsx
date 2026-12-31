"use client";

import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import type { MockTest, QuestionType } from "@neet/shared-types";
import { InkPanel } from "@/components/art";
import { CreateTestButton } from "@/components/create-test";
import { Badge, Button, ButtonLink, Failed, Loading, Meter, PageHeader, Panel, PanelTitle } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { api, messageOf, useApi } from "@/lib/api";
import { closeFullScreen, openFullScreen } from "@/lib/full-screen";
import { duration, KINDS, pct, SUBJECT_ORDER, SUBJECTS, TYPES, when } from "@/lib/utils";

export default function TestPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { data: t, error, mutate } = useApi<MockTest>(`/mock-tests/${id}`, { refreshInterval: (d) => (d?.status === "generating" ? 1500 : 0) });
  const [busy, setBusy] = useState(false);
  if (error) return <Failed error={error} retry={() => void mutate()} />;
  if (!t) return <Loading />;
  const running = t.attempts.find((a) => a.status === "in_progress");
  const done = t.attempts.filter((a) => a.status !== "in_progress");

  async function start() {
    setBusy(true);
    void openFullScreen(); // before anything is awaited: browsers allow it only as part of the click
    try {
      const a = await api<{ attempt_id: string }>(`/mock-tests/${id}/start`, { method: "POST" });
      router.push(`/exam/${a.attempt_id}`);
    } catch (e) { closeFullScreen(); toast.fail(messageOf(e)); setBusy(false); }
  }

  if (t.status === "generating")
    return (
      <>
        <PageHeader title={t.title} />
        <Panel className="max-w-xl">
          <h2 className="font-semibold">Building your test</h2>
          <p className="mt-1 text-muted" role="status">{t.stage}</p>
          <Meter className="mt-4" value={t.progress} label="Progress" />
        </Panel>
      </>
    );
  if (t.status === "failed")
    return (
      <>
        <PageHeader title={t.title} />
        <Panel className="max-w-xl">
          <h2 className="font-semibold">This test could not be built</h2>
          <p className="mt-1 text-muted">{t.error}</p>
          <div className="mt-5 flex flex-wrap gap-2">
            <CreateTestButton variant="primary" config={{ ...t.config, source: "pyq", title: t.title }}>Try again</CreateTestButton>
          </div>
        </Panel>
      </>
    );

  const c = t.composition;
  return (
    <>
      <PageHeader title={t.title} note={`${KINDS[t.kind]}, created ${when(t.created_at)}`} />
      <InkPanel className="mb-6 p-7 sm:p-10">
        <dl className="flex flex-wrap gap-x-12 gap-y-5">
          {[["Questions", t.total_questions], ["Time", duration(t.duration_minutes * 60)], ["Marks", t.max_score]].map(([k, v]) => <div key={k}><dt className="text-white/80">{k}</dt><dd className="font-display text-5xl font-semibold tracking-tight sm:text-7xl">{v}</dd></div>)}
        </dl>
        <Button variant="paper" size="lg" className="mt-9" loading={busy} onClick={() => void start()}>{running ? "Continue the test" : done.length ? "Take it again" : "Start the test"}</Button>
      </InkPanel>
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <Panel>
          <div className="flex flex-wrap gap-1.5">
            {SUBJECT_ORDER.filter((s) => c.by_subject?.[s]).map((s) => <Badge key={s}><span className="size-2 rounded-full" style={{ background: SUBJECTS[s].color }} aria-hidden />{SUBJECTS[s].name} {c.by_subject![s]}</Badge>)}
          </div>
          <p className="mt-4 text-muted">
            {!c.bank ? "Every question is from a past paper" : !c.pyq ? "Every question is from the question bank" : `${c.pyq} questions are from past papers and ${c.bank} from the question bank, all`}{!c.bank || !c.pyq ? " and" : ""} inside the current syllabus.
            {c.by_type && ` ${(Object.keys(TYPES) as QuestionType[]).filter((k) => c.by_type![k]).map((k) => `${TYPES[k]} ${c.by_type![k]}`).join(", ")}.`}
          </p>
          <h2 className="mt-7 text-[17px] font-semibold">Before you start</h2>
          <ul className="mt-2 list-disc space-y-1.5 pl-5 text-muted">
            <li>Right answer +{t.marks_correct}, wrong answer −{Math.abs(t.marks_wrong)}, blank 0.</li>
            <li>The clock keeps running if you close the page. Come back any time before it ends to continue.</li>
            <li>Answers save as you choose them. At zero the test submits itself.</li>
            <li>The test opens in full screen. Leaving full screen, switching to another window or minimising it gives a warning. At the 3rd warning the test submits itself.</li>
            <li>Questions can&apos;t be copied during the test.</li>
            <li>Solutions and explanations open after you submit.</li>
          </ul>
        </Panel>
        <Panel>
          <PanelTitle>Your attempts</PanelTitle>
          {!done.length ? <p className="text-muted">None finished yet.</p> : (
            <ul className="-my-2 divide-y">
              {done.map((a) => (
                <li key={a.id} className="flex items-center justify-between gap-3 py-2.5">
                  <div><b className="tabular-nums">{a.score} / {a.max_score}</b><p className="text-sm text-muted">{when(a.submitted_at!)}, {a.accuracy == null ? "nothing answered" : `${pct(a.accuracy)} accurate`}</p></div>
                  <ButtonLink size="sm" href={`/results/${a.id}`}>Review</ButtonLink>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>
    </>
  );
}
