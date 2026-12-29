import type { Letter } from "@neet/shared-types";
import { ApiError } from "./api";

export interface Change {
  selected: Letter | null;
  marked_for_review: boolean;
  low_confidence: boolean;
  /** seconds spent since the last successful save; the server adds them up */
  time_spent_seconds: number;
}
type Entry = Change & { version: number };
export type SaveState = "saved" | "saving" | "offline";

interface Options {
  send: (questionId: string, change: Change) => Promise<unknown>;
  /** localStorage in the browser; survives a crash, a refresh or a dead battery */
  storage: Pick<Storage, "getItem" | "setItem" | "removeItem">;
  key: string;
  onState: (state: SaveState, waiting: number) => void;
  /** the server says the attempt is over */
  onClosed: () => void;
  onRejected: (message: string) => void;
  retryMs?: number;
}

/** Sends answers one at a time in order, keeps them on disk until the server confirms, and retries when offline. */
export class AnswerQueue {
  private pending = new Map<string, Entry>();
  private running: Promise<void> | null = null;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private failures = 0;
  private version = 0;
  private closed = false;

  constructor(private o: Options) {
    try {
      const saved = JSON.parse(o.storage.getItem(o.key) ?? "[]") as [string, Change][];
      for (const [id, c] of saved) this.pending.set(id, { ...c, version: ++this.version });
    } catch {
      o.storage.removeItem(o.key);
    }
  }

  /** Changes that never reached the server, for restoring the screen after a reload. */
  unsent(): [string, Change][] {
    return [...this.pending].map(([id, { selected, marked_for_review, low_confidence, time_spent_seconds }]) => [id, { selected, marked_for_review, low_confidence, time_spent_seconds }]);
  }

  put(questionId: string, change: Change) {
    if (this.closed) return;
    const before = this.pending.get(questionId);
    this.pending.set(questionId, { ...change, time_spent_seconds: change.time_spent_seconds + (before?.time_spent_seconds ?? 0), version: ++this.version });
    this.persist();
    void this.flush();
  }

  /** Resolves when everything is saved or a send fails. */
  flush(): Promise<void> {
    this.stopTimer();
    this.running ??= this.drain().then(() => {
      this.running = null;
      // a change that arrived just as the round ended still has to go out
      if (this.pending.size && !this.closed && this.timer === undefined) return this.flush();
    });
    return this.running;
  }

  dispose() {
    this.closed = true;
    this.stopTimer();
  }

  private stopTimer() {
    clearTimeout(this.timer);
    this.timer = undefined;
  }

  forget() {
    this.dispose();
    this.pending.clear();
    this.o.storage.removeItem(this.o.key);
  }

  private persist() {
    try {
      if (this.pending.size) this.o.storage.setItem(this.o.key, JSON.stringify(this.unsent()));
      else this.o.storage.removeItem(this.o.key);
    } catch { /* storage full or blocked: the server copy still works */ }
  }

  private async drain() {
    while (this.pending.size && !this.closed) {
      const [id, { version, ...change }] = this.pending.entries().next().value!;
      this.o.onState(this.failures ? "offline" : "saving", this.pending.size);
      try {
        await this.o.send(id, change);
        this.failures = 0;
      } catch (e) {
        const status = e instanceof ApiError ? e.status : 0;
        if (status === 409 || status === 410) {
          this.forget();
          this.o.onClosed();
          return;
        }
        if (status === 0 || status === 429 || status >= 500) {
          this.failures++;
          this.o.onState("offline", this.pending.size);
          if (!this.closed) this.timer = setTimeout(() => void this.flush(), Math.min((this.o.retryMs ?? 1000) * 2 ** (this.failures - 1), 15_000));
          return;
        }
        this.o.onRejected(e instanceof Error ? e.message : "An answer could not be saved.");
      }
      const now = this.pending.get(id);
      if (now?.version === version) this.pending.delete(id);
      else if (now) now.time_spent_seconds -= change.time_spent_seconds; // changed while it was being sent
      this.persist();
    }
    if (!this.closed) this.o.onState("saved", 0);
  }
}
