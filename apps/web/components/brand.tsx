import Link from "next/link";
import { cn } from "@/lib/utils";

/** Four answer bubbles, one filled. */
export function Mark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={cn("size-6", className)} aria-hidden>
      {[[6, 6], [18, 6], [6, 18], [18, 18]].map(([x, y], i) => (
        <circle key={i} cx={x} cy={y} r="4.4" fill={i === 1 ? "var(--accent)" : "none"} stroke={i === 1 ? "var(--accent)" : "currentColor"} strokeWidth="1.8" />
      ))}
    </svg>
  );
}

export const Brand = ({ href = "/" }: { href?: string }) => (
  <Link href={href} className="inline-flex items-center gap-2.5 font-display text-[17px] font-semibold tracking-tight"><Mark /> NEET AI</Link>
);

/** The option marker used everywhere: an OMR bubble. */
export function Bubble({ letter, filled, tone, size = "md" }: { letter: string; filled?: boolean; tone?: "good" | "bad"; size?: "sm" | "md" }) {
  const color = tone === "good" ? "border-good text-surface" : tone === "bad" ? "border-bad text-surface" : "border-accent text-on-accent";
  const ink = tone === "good" ? "bg-good" : tone === "bad" ? "bg-bad" : "bg-accent";
  return (
    <span aria-hidden className={cn("relative isolate inline-flex shrink-0 items-center justify-center rounded-full border-[1.5px] font-medium transition-colors duration-200",
      size === "sm" ? "size-6 text-xs" : "size-8 text-sm", filled ? color : "border-line-strong text-muted")}>
      {filled && <span className={cn("absolute -inset-px -z-10 animate-[ink-in_0.32s_var(--ease-ink)] rounded-full shadow-[inset_0_1px_1px_rgb(255_255_255/0.45),inset_0_-2px_3px_rgb(0_0_0/0.22)]", ink)} />}
      {letter}
    </span>
  );
}

/** An empty answer bubble, the steps of the working, and the filled one: the mark for a worked solution. */
export function StepsIcon({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden>
      <circle cx="5" cy="19" r="3" />
      <path d="M8 19h4v-6.5h6.5V10" />
      <circle cx="18.5" cy="5.5" r="4.5" fill="var(--accent)" stroke="none" />
    </svg>
  );
}
