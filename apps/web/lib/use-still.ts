"use client";

import { useSyncExternalStore } from "react";

const query = "(prefers-reduced-motion: reduce)";
const watch = (changed: () => void) => {
  const m = matchMedia(query);
  m.addEventListener("change", changed);
  return () => m.removeEventListener("change", changed);
};

/** True when the visitor asked for less motion. The server can't know, so the first render always says no and then corrects itself. */
export const useStill = () => useSyncExternalStore(watch, () => matchMedia(query).matches, () => false);
