type WithKeyboard = Navigator & { keyboard?: { lock?: (keys: string[]) => Promise<void>; unlock?: () => void } };

/** False on iPhones and other browsers that cannot show a page in full screen. */
export const canFill = () => !!document.fullscreenEnabled && typeof document.documentElement.requestFullscreen === "function";

/** Also true when the student pressed F11. */
export const isFull = () => !!document.fullscreenElement || !!window.matchMedia?.("(display-mode: fullscreen)").matches;

/** Browsers allow this only just after a click or a key press; otherwise the answer is false. */
export async function openFullScreen(): Promise<boolean> {
  if (!canFill()) return false;
  if (isFull()) return true;
  try { await document.documentElement.requestFullscreen({ navigationUI: "hide" }); } catch { return false; }
  // Esc closes a dialog first; holding it still leaves full screen (Chrome and Edge)
  (navigator as WithKeyboard).keyboard?.lock?.(["Escape"]).catch(() => {});
  return true;
}

export function closeFullScreen() {
  (navigator as WithKeyboard).keyboard?.unlock?.();
  if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
}
