"use client";

import { Bar, BarChart, CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipContentProps } from "recharts";
import { Count } from "@/components/count";
import type { Dashboard, PaceKey, SubjectCode } from "@neet/shared-types";
import { cn, day, FULL_MARKS, num, PACE, pct, SUBJECTS } from "@/lib/utils";

const TICK = { fill: "var(--muted)", fontSize: 12 };

function Tip({ children }: { children: React.ReactNode }) {
  return <div className="rounded-md bg-surface px-3.5 py-2.5 text-sm shadow-lift-2">{children}</div>;
}

/** Score of each finished test, in order. One series, so the title names it and there is no legend. */
export function ScoreTrend({ data, target }: { data: Dashboard["trend"]; target?: number }) {
  const rows = data.map((d, i) => ({ ...d, n: i + 1, marks: Math.round((d.score / d.max_score) * FULL_MARKS) }));
  const low = Math.floor(Math.min(0, ...rows.map((r) => r.marks)) / 180) * 180; // wrong answers can take a score below zero
  return (
    <figure>
      <div className="draw h-56" role="img" aria-label={`Marks by test, out of 720: ${rows.map((r) => `${r.title} ${r.marks}`).join(", ")}`}>
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={rows} margin={{ top: 16, right: 44, bottom: 0, left: -18 }} accessibilityLayer>
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis dataKey="n" tick={TICK} tickLine={false} axisLine={{ stroke: "var(--line)" }} allowDecimals={false} />
            <YAxis tick={TICK} tickLine={false} axisLine={false} domain={[low, FULL_MARKS]} ticks={Array.from({ length: (FULL_MARKS - low) / 180 + 1 }, (_, i) => low + i * 180)} />
            {target !== undefined && <ReferenceLine y={target} stroke="var(--muted)" strokeWidth={1.5} strokeDasharray="6 4" label={{ value: `Target ${target}`, position: "insideTopLeft", fill: "var(--muted)", fontSize: 12 }} />}
            <Tooltip cursor={{ stroke: "var(--line-strong)" }} content={({ active, payload }: TooltipContentProps) => {
              const d = payload?.[0]?.payload as (typeof rows)[number] | undefined;
              return active && d ? <Tip><b>{d.score} / {d.max_score}</b> {d.max_score !== FULL_MARKS && ` (${d.marks} of 720)`}<br /><span className="text-muted">{d.title}, {day(d.date)}</span></Tip> : null;
            }} />
            <Line type="linear" dataKey="marks" stroke="var(--physics)" strokeWidth={2.5} isAnimationActive={false}
              dot={{ r: 4, fill: "var(--physics)", stroke: "var(--surface)", strokeWidth: 2 }} activeDot={{ r: 6, stroke: "var(--surface)", strokeWidth: 2 }}
              label={({ index, x, y, value }) => index === rows.length - 1 ? <text x={Number(x) + 9} y={Number(y) + 4} fontSize={13} fontWeight={600} fill="var(--ink)">{Number(value)}</text> : <g />} />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <figcaption className="text-center text-sm text-muted">Test number, oldest first</figcaption>
    </figure>
  );
}

/** Accuracy by how long an answer took: shows whether rushing costs marks. */
export function PaceChart({ data }: { data: { bucket: PaceKey; answered: number; accuracy: number | null }[] }) {
  const rows = data.filter((d) => d.answered > 0).map((d) => ({ ...d, name: PACE[d.bucket], accuracy: d.accuracy ?? 0 }));
  if (!rows.length) return <p className="text-muted">No answers yet.</p>;
  return (
    <div className="h-52" role="img" aria-label={rows.map((r) => `${r.name}: ${Math.round(r.accuracy)}% correct of ${r.answered}`).join(", ")}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={rows} margin={{ top: 22, right: 8, bottom: 0, left: -18 }} accessibilityLayer>
          <CartesianGrid vertical={false} stroke="var(--grid)" />
          <XAxis dataKey="name" tick={TICK} tickLine={false} axisLine={{ stroke: "var(--line)" }} />
          <YAxis tick={TICK} tickLine={false} axisLine={false} domain={[0, 100]} tickFormatter={(v) => `${v}%`} />
          <Tooltip cursor={{ fill: "var(--sunken)" }} content={({ active, payload }: TooltipContentProps) => {
            const d = payload?.[0]?.payload as (typeof rows)[number] | undefined;
            return active && d ? <Tip><b>{pct(d.accuracy)} correct</b><br /><span className="text-muted">{num(d.answered)} answers, {d.name.toLowerCase()} each</span></Tip> : null;
          }} />
          <Bar dataKey="accuracy" fill="var(--physics)" maxBarSize={24} radius={[4, 4, 0, 0]} isAnimationActive={false} label={{ position: "top", fill: "var(--ink)", fontSize: 13, formatter: (v) => pct(Number(v)) }} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

/** Horizontal bars as plain HTML: label, bar, one number at the tip. Also serves as its own table view. */
export function Bars({ rows, max = 100, format = pct }: {
  rows: { key: string; label: React.ReactNode; value: number | null; note?: string; subject?: SubjectCode }[]; max?: number; format?: (v: number | null) => string;
}) {
  return (
    <dl className="space-y-3">
      {rows.map((r) => (
        <div key={r.key}>
          <div className="flex items-baseline justify-between gap-3">
            <dt className="flex min-w-0 items-center gap-2"><span className="truncate">{r.label}</span></dt>
            <dd className="flex shrink-0 items-baseline gap-2">
              {r.note && <span className="text-sm text-muted">{r.note}</span>}
              <span className="min-w-10 text-right font-semibold tabular-nums">{format(r.value)}</span>
            </dd>
          </div>
          <div className="mt-1.5 h-2.5 overflow-hidden rounded-full bg-sunken" aria-hidden>
            <div className="grow-x h-full rounded-full" style={{ width: `${Math.max(0, Math.min(100, (100 * (r.value ?? 0)) / max))}%`, background: r.subject ? SUBJECTS[r.subject].color : "var(--physics)" }} />
          </div>
        </div>
      ))}
    </dl>
  );
}

/** One whole split into correct, wrong and skipped. */
export function Split({ correct, incorrect, unanswered, className }: { correct: number; incorrect: number; unanswered: number; className?: string }) {
  const total = correct + incorrect + unanswered || 1;
  const parts = [["Correct", correct, "var(--good)"], ["Wrong", incorrect, "var(--bad)"], ["Skipped", unanswered, "var(--line-strong)"]] as const;
  return (
    <div className={className}>
      <div className="flex h-3 gap-0.5" role="img" aria-label={parts.map(([k, v]) => `${k} ${v}`).join(", ")}>
        {parts.filter(([, v]) => v > 0).map(([k, v, c]) => <div key={k} className="grow-x rounded-full" style={{ width: `${(100 * v) / total}%`, background: c }} />)}
      </div>
      <ul className="mt-2.5 flex flex-wrap gap-x-5 gap-y-1 text-sm">
        {parts.map(([k, v, c]) => (
          <li key={k} className="flex items-center gap-1.5"><span className={cn("size-2 rounded-full")} style={{ background: c }} aria-hidden /><b className="tabular-nums">{v}</b> <span className="text-muted">{k.toLowerCase()}</span></li>
        ))}
      </ul>
    </div>
  );
}

export function Stat({ label, value, note }: { label: string; value: React.ReactNode; note?: React.ReactNode }) {
  return (
    <div className="rounded-lg bg-surface p-5 shadow-lift">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="mt-2 font-display text-3xl font-semibold tracking-tight sm:text-4xl">{typeof value === "string" || typeof value === "number" ? <Count text={value} /> : value}</dd>
      {note && <dd className="mt-0.5 text-sm text-muted">{note}</dd>}
    </div>
  );
}
export const Stats = ({ children }: { children: React.ReactNode }) => (
  <dl className="enter grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">{children}</dl>
);
