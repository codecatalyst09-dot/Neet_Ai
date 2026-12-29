"use client";

import { cva, type VariantProps } from "class-variance-authority";
import { AlertCircle, ChevronDown, Loader2, X } from "lucide-react";
import Link from "next/link";
import { Dialog as RDialog, Slot } from "radix-ui";
import { motion } from "motion/react";
import { useId, type ComponentProps, type ReactNode } from "react";
import { Art } from "@/components/art";
import { springs } from "@/lib/motion";
import { cn } from "@/lib/utils";

const button = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 rounded-full font-medium whitespace-nowrap transition-[background-color,border-color,box-shadow,transform,filter] duration-200 ease-smooth active:scale-[0.97] active:duration-75 disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        primary: "bg-accent text-on-accent shadow-gloss hover:brightness-110",
        outline: "border border-line-strong bg-surface hover:border-accent hover:text-accent",
        ghost: "hover:bg-sunken",
        paper: "bg-white text-[#1a37cf] shadow-lift-2 hover:brightness-95",
        danger: "bg-bad-soft text-bad hover:brightness-95",
      },
      size: { sm: "h-9 px-4 text-sm", md: "h-11 px-5 text-[15px]", lg: "h-14 px-7 text-base", icon: "size-10" },
    },
    defaultVariants: { variant: "outline", size: "md" },
  },
);

type ButtonProps = ComponentProps<"button"> & VariantProps<typeof button> & { asChild?: boolean; loading?: boolean };

export function Button({ className, variant, size, asChild, loading, children, disabled, ...p }: ButtonProps) {
  const cls = cn(button({ variant, size }), className);
  if (asChild) return <Slot.Root className={cls} {...p}>{children}</Slot.Root>;
  return (
    <button type="button" className={cls} disabled={disabled || loading} aria-busy={loading || undefined} {...p}>
      {loading && <Loader2 className="animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

export function ButtonLink({ href, className, variant, size, children, ...p }: ComponentProps<typeof Link> & VariantProps<typeof button>) {
  return <Link href={href} className={cn(button({ variant, size }), className)} {...p}>{children}</Link>;
}

export const Panel = ({ className, ...p }: ComponentProps<"section">) => (
  <section className={cn("rounded-lg bg-surface p-5 shadow-lift sm:p-6", className)} {...p} />
);

export function PanelTitle({ children, note, action }: { children: ReactNode; note?: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
      <div>
        <h2 className="text-[17px] font-semibold">{children}</h2>
        {note && <p className="mt-0.5 text-sm text-muted">{note}</p>}
      </div>
      {action}
    </div>
  );
}

export function PageHeader({ title, note, action, art }: { title: ReactNode; note?: ReactNode; action?: ReactNode; art?: ReactNode }) {
  return (
    <header className={cn("mb-8 flex items-end justify-between gap-4", art ? "sm:items-center" : "flex-wrap")}>
      <div className="min-w-0">
        <h1 className="text-3xl font-semibold sm:text-4xl">{title}</h1>
        {note && <p className="mt-2 max-w-[65ch] text-muted">{note}</p>}
        {art && action && <div className="mt-5">{action}</div>}
      </div>
      {!art && action}
      {art && <div className="-my-6 w-40 shrink-0 max-sm:hidden lg:mr-6 lg:w-56">{art}</div>}
    </header>
  );
}

const TONES = {
  neutral: "bg-sunken text-muted",
  accent: "bg-accent-soft text-accent",
  good: "bg-good-soft text-good",
  bad: "bg-bad-soft text-bad",
  warn: "bg-warn-soft text-warn",
};
export type Tone = keyof typeof TONES;
export const Badge = ({ tone = "neutral", className, ...p }: ComponentProps<"span"> & { tone?: Tone }) => (
  <span className={cn("inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium whitespace-nowrap", TONES[tone], className)} {...p} />
);

const control = "w-full rounded-md border border-line-strong bg-surface px-3.5 text-[15px] transition-[border-color,box-shadow] duration-200 placeholder:text-muted hover:border-muted focus-visible:border-accent focus-visible:shadow-[0_0_0_4px_var(--accent-soft)] focus-visible:outline-none disabled:opacity-60 aria-invalid:border-bad";
export const Input = ({ className, ...p }: ComponentProps<"input">) => <input className={cn(control, "h-11", className)} {...p} />;
export const Textarea = ({ className, ...p }: ComponentProps<"textarea">) => <textarea className={cn(control, "min-h-24 py-2", className)} {...p} />;
export const Select = ({ className, children, ...p }: ComponentProps<"select">) => (
  <span className={cn("relative inline-block w-full", className)}>
    <select className={cn(control, "h-11 appearance-none truncate pr-9")} {...p}>{children}</select>
    <ChevronDown className="pointer-events-none absolute top-3.5 right-3.5 size-4 text-muted" aria-hidden />
  </span>
);

export function Field({ label, hint, error, children, className }: { label: string; hint?: ReactNode; error?: string; children: ReactNode; className?: string }) {
  return (
    <label className={cn("block cursor-auto", className)}>
      <span className="mb-1.5 block text-sm font-medium">{label}</span>
      {children}
      {error ? <span role="alert" className="mt-1 block text-sm text-bad">{error}</span> : hint && <span className="mt-1 block text-sm text-muted">{hint}</span>}
    </label>
  );
}

/** A small set of mutually exclusive choices, shown all at once. The thumb slides to the chosen one. */
export function Segmented<T extends string>({ label, value, options, onChange, className }: {
  label: string; value: T; options: { value: T; label: ReactNode; disabled?: boolean }[]; onChange: (v: T) => void; className?: string;
}) {
  const id = useId();
  return (
    <div role="radiogroup" aria-label={label} className={cn("inline-flex max-w-full flex-wrap gap-1 rounded-[22px] bg-sunken p-1", className)}>
      {options.map((o) => (
        <button
          key={o.value} type="button" role="radio" aria-checked={o.value === value} disabled={o.disabled} onClick={() => onChange(o.value)}
          className={cn("relative isolate min-h-9 rounded-full px-4 text-sm font-medium text-muted transition-colors hover:text-ink disabled:opacity-40", o.value === value && "text-ink")}
        >
          {o.value === value && <motion.span layoutId={id} initial={false} transition={springs.snappy} className="absolute inset-0 -z-10 rounded-full bg-surface shadow-lift" />}
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Dialog({ open, onClose, title, description, children, wide }: {
  open: boolean; onClose: () => void; title: string; description?: ReactNode; children: ReactNode; wide?: boolean;
}) {
  return (
    <RDialog.Root open={open} onOpenChange={(o) => !o && onClose()}>
      <RDialog.Portal>
        <RDialog.Overlay className="overlay-in fixed inset-0 z-40 bg-[#070b1f]/55 backdrop-blur-[3px]" />
        <RDialog.Content
          {...(description ? {} : { "aria-describedby": undefined })}
          className={cn("dialog-in fixed inset-0 z-50 m-auto h-fit max-h-[90dvh] w-[calc(100vw-2rem)] overflow-y-auto rounded-xl bg-surface p-6 shadow-lift-2 sm:p-8", wide ? "max-w-3xl" : "max-w-md")}
        >
          <RDialog.Title className="pr-8 text-xl font-semibold">{title}</RDialog.Title>
          {description && <RDialog.Description className="mt-1 text-muted">{description}</RDialog.Description>}
          <div className="mt-5">{children}</div>
          <RDialog.Close className="absolute top-4 right-4 grid size-10 place-items-center rounded-full text-muted transition-colors hover:bg-sunken hover:text-ink" aria-label="Close"><X className="size-4" /></RDialog.Close>
        </RDialog.Content>
      </RDialog.Portal>
    </RDialog.Root>
  );
}

export const Skeleton = ({ className }: { className?: string }) => <div aria-hidden className={cn("relative overflow-hidden rounded-lg bg-sunken after:absolute after:inset-0 after:animate-[shimmer_1.6s_ease-in-out_infinite] after:bg-linear-to-r after:from-transparent after:via-surface/70 after:to-transparent", className)} />;

export function Loading({ rows = 4 }: { rows?: number }) {
  return (
    <div role="status" className="space-y-3">
      <span className="sr-only">Loading</span>
      {Array.from({ length: rows }, (_, i) => <Skeleton key={i} className="h-16" />)}
    </div>
  );
}

export function Failed({ error, retry }: { error: Error; retry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 rounded-lg bg-surface p-5 shadow-lift">
      <AlertCircle className="size-5 shrink-0 text-bad" aria-hidden />
      <p className="min-w-0 flex-1">{error.message}</p>
      {retry && <Button size="sm" onClick={retry}>Try again</Button>}
    </div>
  );
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="rounded-xl bg-surface px-6 pt-6 pb-12 text-center shadow-lift">
      <Art name="mark" className="mx-auto size-44" />
      <p className="mt-2 font-display text-xl font-semibold">{title}</p>
      {children && <p className="mx-auto mt-1 max-w-[52ch] text-muted">{children}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

export function Meter({ value, label, color = "var(--accent)", className }: { value: number; label: string; color?: string; className?: string }) {
  const v = Math.min(100, Math.max(0, value));
  return (
    <div role="progressbar" aria-label={label} aria-valuenow={Math.round(v)} aria-valuemin={0} aria-valuemax={100} className={cn("h-2 overflow-hidden rounded-full bg-sunken", className)}>
      <div className="h-full rounded-full grow-x transition-[width] duration-500 ease-smooth" style={{ width: `${v}%`, background: color }} />
    </div>
  );
}

export function Pager({ page, size, total, onPage }: { page: number; size: number; total: number; onPage: (p: number) => void }) {
  const last = Math.max(1, Math.ceil(total / size));
  if (last === 1) return null;
  return (
    <nav aria-label="Pages" className="mt-4 flex items-center justify-between gap-3">
      <Button size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</Button>
      <span className="text-sm text-muted tabular-nums">Page {page} of {last}</span>
      <Button size="sm" disabled={page >= last} onClick={() => onPage(page + 1)}>Next</Button>
    </nav>
  );
}
