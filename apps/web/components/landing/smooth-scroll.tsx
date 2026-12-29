"use client";

import Lenis from "lenis";
import { useEffect } from "react";

/** Eases wheel scrolling on the landing page. Touch keeps the phone's own scrolling, and reduced motion turns it off. */
export function SmoothScroll() {
  useEffect(() => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const lenis = new Lenis({ autoRaf: true, anchors: { offset: -72 }, lerp: 0.11 });
    return () => lenis.destroy();
  }, []);
  return null;
}
