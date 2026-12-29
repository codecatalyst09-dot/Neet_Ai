"use client";

import dynamic from "next/dynamic";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import type { Attempt } from "@neet/shared-types";
import { RequireSession } from "@/components/session";
import { Failed } from "@/components/ui";
import { api } from "@/lib/api";

// reads localStorage for unsent answers, so it only ever renders in the browser
const Exam = dynamic(() => import("@/components/exam/exam").then((m) => m.Exam), { ssr: false });

function Loader() {
  const { attemptId } = useParams<{ attemptId: string }>();
  const router = useRouter();
  // fetched once and never from a cache: a stale copy would show old answers and set the clock wrong
  const [attempt, setAttempt] = useState<Attempt>();
  const [error, setError] = useState<Error>();
  const [round, setRound] = useState(0);
  useEffect(() => {
    let live = true;
    api<Attempt>(`/attempts/${attemptId}`).then(
      (a) => live && (a.status === "in_progress" ? setAttempt(a) : router.replace(`/results/${attemptId}`)),
      (e) => live && setError(e),
    );
    return () => { live = false; };
  }, [attemptId, router, round]);
  if (attempt) return <Exam key={attempt.id} attempt={attempt} />;
  if (error) return <main className="mx-auto max-w-xl p-8"><Failed error={error} retry={() => { setError(undefined); setRound(round + 1); }} /></main>;
  return <p role="status" className="p-8 text-muted">Opening your test…</p>;
}

export default function ExamPage() {
  return <RequireSession><Loader /></RequireSession>;
}
