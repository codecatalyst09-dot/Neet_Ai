"use client";

import { CheckCircle2, XCircle } from "lucide-react";
import { useEffect, useState } from "react";

type Toast = { id: number; text: string; bad?: boolean };
let push: (t: Toast) => void = () => {};
let next = 0;

/** toast.ok("Saved") / toast.fail(message) */
export const toast = {
  ok: (text: string) => push({ id: next++, text }),
  fail: (text: string) => push({ id: next++, text, bad: true }),
};

export function Toaster() {
  const [items, set] = useState<Toast[]>([]);
  useEffect(() => {
    push = (t) => {
      set((x) => [...x.slice(-2), t]);
      setTimeout(() => set((x) => x.filter((i) => i.id !== t.id)), t.bad ? 7000 : 3500);
    };
    return () => { push = () => {}; };
  }, []);
  return (
    <div aria-live="polite" className="pointer-events-none fixed right-4 bottom-4 left-4 z-[60] flex flex-col items-end gap-2">
      {items.map((t) => (
        <p key={t.id} className="pointer-events-auto flex max-w-sm items-start gap-2.5 rounded-[18px] bg-ink px-5 py-3.5 text-sm text-bg shadow-lift-2 animate-[pop_0.35s_var(--ease-smooth)]">
          {t.bad ? <XCircle className="mt-0.5 size-4 shrink-0" aria-hidden /> : <CheckCircle2 className="mt-0.5 size-4 shrink-0" aria-hidden />}
          {t.text}
        </p>
      ))}
    </div>
  );
}
