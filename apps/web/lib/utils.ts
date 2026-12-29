import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";
import type { Difficulty, PaceKey, QuestionType, SubjectCode, TestKind } from "@neet/shared-types";

export const cn = (...v: ClassValue[]) => twMerge(clsx(v));

export const SUBJECTS: Record<SubjectCode, { name: string; color: string }> = {
  physics: { name: "Physics", color: "var(--physics)" },
  chemistry: { name: "Chemistry", color: "var(--chemistry)" },
  biology: { name: "Biology", color: "var(--biology)" },
};
export const SUBJECT_ORDER: SubjectCode[] = ["physics", "chemistry", "biology"];
export const KINDS: Record<TestKind, string> = {
  full: "Full mock",
  subject: "Subject test",
  chapter: "Chapter test",
  topic: "Topic test",
  pyq: "Previous paper",
  custom: "Custom test",
  adaptive: "Adaptive test",
};
export const DIFFICULTY: Record<Difficulty, string> = { easy: "Easy", medium: "Medium", hard: "Hard" };
export const TYPES: Record<QuestionType, string> = {
  conceptual: "Direct concept",
  numerical: "Numerical",
  statements: "Statements",
  match: "Match the lists",
  assertion_reason: "Assertion–reason",
  diagram: "Diagram",
};
export const PACE: Record<PaceKey, string> = {
  under_30s: "Under 30 s",
  "30_to_60s": "30–60 s",
  "60_to_120s": "1–2 min",
  over_120s: "Over 2 min",
};

/** 3725 -> "1:02:05", 65 -> "1:05" */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const [h, m, r] = [Math.floor(s / 3600), Math.floor((s % 3600) / 60), s % 60];
  const two = (n: number) => String(n).padStart(2, "0");
  return h ? `${h}:${two(m)}:${two(r)}` : `${m}:${two(r)}`;
}

/** 5400 -> "1 h 30 min" */
export function duration(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)} s`;
  const m = Math.round(seconds / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ""}`;
}

export const pct = (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v)}%`);
/** A share of full marks as marks in a full paper: students think in marks out of 720, not in percent. */
export const FULL_MARKS = 720;
export const marks = (percent: number | null | undefined) => (percent == null ? "–" : signless(Math.round((percent / 100) * FULL_MARKS)));
const signless = (v: number) => String(v).replace("-", "−");
export const num = (v: number) => v.toLocaleString("en-IN");
export const signed = (v: number) => (v > 0 ? `+${v}` : String(v).replace("-", "−"));

export const day = (iso: string) => new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
export const when = (iso: string) =>
  new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });

/** same wording as paper_name() in the API */
const paperPart = (code: string | null) => {
  if (!code || code === "main") return "";
  if (code === "re-exam") return code;
  const words = code.replaceAll("-", " ");
  return /^(phase|mains|screening)/.test(code) ? words : words.replace(/\b[a-z]/g, (c) => c.toUpperCase());
};
export const paperName = (p: { exam: string; year: number | null; paper_code: string | null }) =>
  `${p.exam} ${p.year ?? ""} ${paperPart(p.paper_code)}`.trim();
