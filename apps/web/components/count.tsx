"use client";

import { animate, useInView, useReducedMotion } from "motion/react";
import { useEffect, useRef } from "react";
import { ease, seconds } from "@/lib/motion";

/** Counts up to the number inside `text` ("44%", "6,214") when it comes into view. The real text is there from the start. */
export function Count({ text }: { text: string | number }) {
  const ref = useRef<HTMLSpanElement>(null);
  const seen = useInView(ref, { once: true });
  const still = useReducedMotion();
  const full = String(text);
  useEffect(() => {
    const node = ref.current?.firstChild;
    const m = full.match(/^(\D*)(\d[\d,]*)(\D*)$/);
    if (!node || !m || !seen || still || typeof matchMedia !== "function") return;
    const run = animate(0, Number(m[2].replaceAll(",", "")), {
      duration: seconds.count, ease: ease.smooth,
      onUpdate: (v) => { node.nodeValue = m[1] + (m[2].includes(",") ? Math.round(v).toLocaleString("en-IN") : Math.round(v)) + m[3]; },
      onComplete: () => { node.nodeValue = full; },
    });
    return () => { run.stop(); node.nodeValue = full; };
  }, [full, seen, still]);
  return <span ref={ref} className="tabular-nums">{full}</span>;
}
