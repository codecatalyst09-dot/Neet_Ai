import type { Letter } from "@neet/shared-types";
import { ApiError } from "./api";

export interface Change {
  selected: Letter | null;
  marked_for_review: boolean;
  low_confidence: boolean;
  /** seconds spent since the last successful save; the server adds them up */
  time_spent_seconds: number;
  /** every choice since the last successful save, only when there was more than one */
  path?: (Letter | null)[];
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

/** The queue in charge of each attempt. Leaving the page does not stop it, so that kept answers still go out. */
const inCharge = new Map<string, AnswerQueue>();

/** Sends answers one at a time in order, keeps them on disk until the server confirms, and retries when offline. */
export class AnswerQueue {
  private pending = new Map<string, Entry>();
  private running: Promise<void> | null = null;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private failures = 0;
  private version = 0;
  private closed = false;
  private sending: string | null = null;
  private latest = new Map<string, Change>();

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
    return [...this.pending].map(([id, e]) => { const { version, ...change } = e; void version; return [id, change]; });
  }

  put(questionId: string, change: Change) {
    if (this.closed) return;
    const before = this.pending.get(questionId);
    const path = before && before.selected !== change.selected ? [...(before.path ?? [before.selected]), change.selected].slice(-60) : before?.path;
    this.pending.set(questionId, { ...change, ...(path && { path }), time_spent_seconds: change.time_spent_seconds + (before?.time_spent_seconds ?? 0), version: ++this.version });
    this.latest.set(questionId, change);
    this.persist();
    void this.flush();
  }

  /** Call when the page opens. The queue of an earlier visit stops, or its retry could put an old answer over a newer one. */
  takeOver() {
    const old = inCharge.get(this.o.key);
    inCharge.set(this.o.key, this);
    if (!old || old === this) return;
    old.dispose();
    const id = old.sending;
    // its last request may still reach the server after ours, so the newest answer is sent once more behind it
    if (id) void old.running?.then(() => { const now = this.latest.get(id); if (now) this.put(id, { ...now, time_spent_seconds: 0 }); });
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
    if (inCharge.get(this.o.key) === this) inCharge.delete(this.o.key);
  }

  private persist() {
    if (this.closed) return; // the storage belongs to a newer queue
    try {
      if (this.pending.size) this.o.storage.setItem(this.o.key, JSON.stringify(this.unsent()));
      else this.o.storage.removeItem(this.o.key);
    } catch { /* storage full or blocked: the server copy still works */ }
  }

  private async drain() {
    while (this.pending.size && !this.closed) {
      const [id, { version, ...change }] = this.pending.entries().next().value!;
      this.o.onState(this.failures ? "offline" : "saving", this.pending.size);
      this.sending = id;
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
      else if (now) { // changed while it was being sent: keep only what came after
        now.time_spent_seconds -= change.time_spent_seconds;
        const rest = now.path?.slice(change.path?.length ?? 1);
        if (rest && rest.length > 1) now.path = rest;
        else delete now.path;
      }
      this.persist();
    }
    if (!this.closed) this.o.onState("saved", 0);
  }
}
