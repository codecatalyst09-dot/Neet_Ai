"use client";

import { useInView } from "motion/react";
import Image from "next/image";
import { useRef } from "react";
import type { SubjectCode } from "@neet/shared-types";
import { cn } from "@/lib/utils";

const SIZE = { mark: [900, 900], papers: [1100, 900], macro: [1200, 1500] } as const;

/** A still made in Blender (design/blender). Decoration only, so it has no text alternative. */
export function Art({ name, className, sizes = "24rem", priority }: { name: keyof typeof SIZE; className?: string; sizes?: string; priority?: boolean }) {
  const [width, height] = SIZE[name];
  return <Image src={`/art/${name}.webp`} alt="" width={width} height={height} sizes={sizes} priority={priority} className={cn("pointer-events-none select-none object-contain", className)} />;
}

/** A turning 3D object: 48 rendered frames on one sheet, stepped by CSS. It loads and turns only while it can be seen. */
export function Spin({ subject, className }: { subject: SubjectCode; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const seen = useInView(ref, { once: true, margin: "300px" });
  const visible = useInView(ref);
  return (
    <span ref={ref} aria-hidden className={cn("spin block aspect-square", className)}
      style={{ backgroundImage: seen ? `url(/art/${subject}.webp)` : undefined, animationPlayState: visible ? "running" : "paused" }} />
  );
}

/** A panel of wet ink with the answer sheet lying across it. One per page, for the thing that matters most there. */
export function InkPanel({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <section className={cn("relative isolate overflow-hidden rounded-xl bg-[#1a37cf] text-white shadow-lift-2", className)}>
      <Image src="/art/sheet/l/044.webp" alt="" width={1600} height={900} sizes="(min-width: 1024px) 46rem, 100vw" priority
        className="pointer-events-none absolute top-1/2 right-0 -z-10 w-[46rem] max-w-none translate-x-[34%] -translate-y-1/2 animate-[float_9s_ease-in-out_infinite_alternate] select-none max-sm:opacity-0" />
      {children}
    </section>
  );
}
