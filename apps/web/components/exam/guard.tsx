"use client";

import { Loader2, Maximize, TriangleAlert } from "lucide-react";
import { Dialog as RDialog } from "radix-ui";
import { useCallback, useEffect, useRef, useState, type RefObject } from "react";
import { Button } from "@/components/ui";
import { toast } from "@/components/ui/toast";
import { canFill, closeFullScreen, isFull, openFullScreen } from "@/lib/full-screen";

const SECONDS = 3;
const present = () => !document.hidden && document.hasFocus();

export interface Guard { cover: "gate" | "warned" | null; warnings: number; max: number; left: number; over: boolean; back: () => Promise<void> }

/**
 * Keeps the test in full screen. Leaving it, switching tab or window, or minimising gives a warning and covers the
 * question until the student is back. `onLimit` runs at the last warning.
 */
export function useGuard(p: {
  storageKey: string; initial: number; max: number;
  finishedRef: RefObject<boolean>; // the test is being submitted: nothing counts any more
  onCover: (covered: boolean) => void;
  onLimit: () => void;
  send: (count: number) => Promise<void>;
}): Guard {
  const { storageKey, max, finishedRef } = p;
  const [warnings, setWarnings] = useState(() => Math.min(max, Math.max(p.initial, Number(localStorage.getItem(storageKey)) || 0)));
  const [cover, setCover] = useState<Guard["cover"]>(() => (canFill() && !isFull() ? "gate" : null));
  const [left, setLeft] = useState(SECONDS);
  const now = useRef({ cover, warnings, sent: p.initial, blocked: false });
  const latest = useRef(p);
  useEffect(() => { latest.current = p; });

  const show = useCallback((next: Guard["cover"]) => {
    if (!!next !== !!now.current.cover) latest.current.onCover(!!next);
    now.current.cover = next;
    setCover(next);
  }, []);

  /** Uncover the question once the student is back, in full screen where the browser has it. */
  const settle = useCallback(() => {
    const s = now.current;
    if (s.cover && s.warnings < max && present() && (isFull() || !canFill() || s.blocked)) show(null);
  }, [max, show]);

  const sync = useCallback(async () => {
    const s = now.current;
    if (finishedRef.current || s.warnings <= s.sent) return;
    const count = s.warnings;
    try { await latest.current.send(count); s.sent = Math.max(s.sent, count); } catch { /* kept on this device and sent again later */ }
  }, [finishedRef]);

  const away = useCallback(() => {
    const s = now.current;
    if (finishedRef.current || s.cover === "warned" || s.warnings >= max) return;
    s.warnings++;
    localStorage.setItem(storageKey, String(s.warnings));
    setWarnings(s.warnings);
    setLeft(SECONDS);
    show("warned");
    if (s.warnings >= max) latest.current.onLimit();
    else void sync();
  }, [finishedRef, max, show, storageKey, sync]);

  useEffect(() => {
    if (now.current.cover) latest.current.onCover(true);
    if (now.current.warnings >= max) latest.current.onLimit(); // reloaded before the submission got through
    else void sync();

    let unloading = false; // reloading or closing the page also hides it, and is not a warning
    let blurred: ReturnType<typeof setTimeout> | undefined;
    const onPageHide = () => { unloading = true; };
    const onPageShow = () => { unloading = false; };
    const onVisibility = () => { if (document.hidden && !unloading) away(); };
    const onFull = () => { if (isFull()) settle(); else if (canFill() && !now.current.blocked && !now.current.cover) away(); };
    // another window in front of the test; a phone's own panels also take the focus, so only with a mouse
    const onBlur = () => {
      clearTimeout(blurred);
      if (window.matchMedia?.("(pointer: fine)").matches) blurred = setTimeout(() => { if (!document.hasFocus() && !unloading) away(); }, 1000);
    };
    const onFocus = () => clearTimeout(blurred);
    const mode = window.matchMedia?.("(display-mode: fullscreen)");
    window.addEventListener("pagehide", onPageHide);
    window.addEventListener("pageshow", onPageShow);
    window.addEventListener("blur", onBlur);
    window.addEventListener("focus", onFocus);
    window.addEventListener("online", sync);
    document.addEventListener("visibilitychange", onVisibility);
    document.addEventListener("fullscreenchange", onFull);
    mode?.addEventListener("change", onFull);
    return () => {
      clearTimeout(blurred);
      window.removeEventListener("pagehide", onPageHide);
      window.removeEventListener("pageshow", onPageShow);
      window.removeEventListener("blur", onBlur);
      window.removeEventListener("focus", onFocus);
      window.removeEventListener("online", sync);
      document.removeEventListener("visibilitychange", onVisibility);
      document.removeEventListener("fullscreenchange", onFull);
      mode?.removeEventListener("change", onFull);
      // after the page has changed, and not when React only re-runs the effect
      setTimeout(() => { if (!location.pathname.startsWith("/exam/")) closeFullScreen(); }, 100);
    };
  }, [away, max, settle, sync]);

  const over = warnings >= max;
  useEffect(() => {
    if (cover !== "warned" || over) return;
    let n = SECONDS;
    const id = setInterval(() => {
      if (!present()) return; // the three seconds start when the student is back
      n--;
      setLeft(n);
      if (n > 0) return;
      clearInterval(id);
      void openFullScreen().then(settle);
    }, 1000);
    return () => clearInterval(id);
  }, [cover, over, settle]);

  const back = useCallback(async () => {
    // refused even after a click: this browser does not allow it, and the student must not be locked out
    if (canFill() && !(await openFullScreen())) now.current.blocked = true;
    settle();
  }, [settle]);

  return { cover, warnings, max, left, over, back };
}

/** Questions cannot be copied, dragged out, printed or saved while the test is open. Text the student types still can. */
export function useNoCopy() {
  useEffect(() => {
    const typed = (e: Event) => e.target instanceof Element && !!e.target.closest("input, textarea");
    const stop = (e: Event) => { if (!typed(e)) e.preventDefault(); };
    const copy = (e: Event) => { if (!typed(e)) { e.preventDefault(); toast.fail("Copying is off during the test."); } };
    const keys = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && ["p", "s"].includes(e.key.toLowerCase())) e.preventDefault(); };
    document.addEventListener("copy", copy);
    document.addEventListener("cut", copy);
    document.addEventListener("contextmenu", stop);
    document.addEventListener("dragstart", stop);
    window.addEventListener("keydown", keys);
    return () => {
      document.removeEventListener("copy", copy);
      document.removeEventListener("cut", copy);
      document.removeEventListener("contextmenu", stop);
      document.removeEventListener("dragstart", stop);
      window.removeEventListener("keydown", keys);
    };
  }, []);
}

export function GuardCover({ guard: g, submitting, timeLeft, onRetry }: { guard: Guard; submitting: boolean; timeLeft: string; onRetry: () => void }) {
  const waiting = !submitting && !g.over;
  const more = g.max - g.warnings;
  const Icon = g.cover === "gate" ? Maximize : TriangleAlert;
  return (
    <RDialog.Root open={!!g.cover}>
      <RDialog.Portal>
        <RDialog.Content onEscapeKeyDown={(e) => e.preventDefault()} onInteractOutside={(e) => e.preventDefault()} onClick={() => { if (waiting) void g.back(); }}
          className="fixed inset-0 z-[55] grid place-items-center overflow-y-auto bg-bg p-6 text-center outline-none">
          <div className="max-w-md">
            <Icon className={`mx-auto size-12 ${g.cover === "gate" ? "text-accent" : "text-bad"}`} aria-hidden />
            <RDialog.Title className="mt-5 font-display text-3xl font-semibold tracking-tight sm:text-4xl">
              {g.cover === "gate" ? "Open the test in full screen" : `Warning ${g.warnings} of ${g.max}`}
            </RDialog.Title>
            <RDialog.Description className="mt-3 text-muted">
              {g.over ? "You left the test window too many times. Your test is being submitted with the answers you gave."
                : g.cover === "gate" ? `Leaving full screen, switching to another window or minimising it gives a warning. ${g.warnings ? `You have ${g.warnings} of ${g.max} warnings.` : `At warning ${g.max} the test submits itself.`}`
                : `You left the test window. ${more === 1 ? "Next time, your test will be submitted." : `At warning ${g.max} your test will be submitted.`}`}
            </RDialog.Description>
            {waiting && g.cover === "warned" && (
              <p role="status" className="mt-7 font-medium">{g.left > 0 ? `Going back to the test in ${g.left}` : "Click anywhere to go back to the test"}</p>
            )}
            <div className="mt-7">
              {submitting ? <p role="status" className="inline-flex items-center gap-2 font-medium"><Loader2 className="size-5 animate-spin" aria-hidden /> Submitting</p>
                : g.over ? <Button variant="primary" size="lg" onClick={onRetry}>Submit again</Button>
                : <Button variant="primary" size="lg">{g.cover === "gate" ? "Open full screen" : "Back to the test"}</Button>}
            </div>
            <p className="mt-6 text-sm text-muted tabular-nums">Time left: {timeLeft}</p>
          </div>
        </RDialog.Content>
      </RDialog.Portal>
    </RDialog.Root>
  );
}
