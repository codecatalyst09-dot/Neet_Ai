"use client";

import Link from "next/link";
import type { MockTest } from "@neet/shared-types";
import { Badge } from "@/components/ui";
import { duration, KINDS, when } from "@/lib/utils";

export function TestRow({ t, action }: { t: MockTest; action?: React.ReactNode }) {
  const last = t.attempts[0];
  const running = last?.status === "in_progress";
  return (
    <li className="relative flex items-center gap-4 px-4 py-3 hover:bg-sunken">
      <div className="min-w-0 flex-1">
        <Link href={`/tests/${t.id}`} className="font-medium after:absolute after:inset-0">{t.title}</Link>
        <p className="text-sm text-muted">{KINDS[t.kind]}{t.total_questions > 0 && `, ${t.total_questions} questions, ${duration(t.duration_minutes * 60)}`}. Created {when(t.created_at)}</p>
      </div>
      {t.status === "generating" ? <Badge tone="accent">Building</Badge>
        : t.status === "failed" ? <Badge tone="bad">Not built</Badge>
        : running ? <Badge tone="warn">In progress</Badge>
        : last?.score != null ? <p className="text-right"><b className="tabular-nums">{last.score}</b><span className="text-sm text-muted"> / {last.max_score}</span></p>
        : <Badge>Not started</Badge>}
      {action && <div className="relative">{action}</div>}
    </li>
  );
}
