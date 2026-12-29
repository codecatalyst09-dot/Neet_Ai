import type { SavedResponse } from "@neet/shared-types";

/** The five states of the official NTA question palette. */
export type Status = "not_visited" | "not_answered" | "answered" | "marked" | "answered_marked";

export function statusOf(r: SavedResponse | undefined, visited: boolean): Status {
  if (r?.marked_for_review) return r.selected ? "answered_marked" : "marked";
  if (r?.selected) return "answered";
  return visited || r ? "not_answered" : "not_visited";
}

export const STATUS: Record<Status, string> = {
  answered: "Answered",
  not_answered: "Not answered",
  not_visited: "Not visited",
  marked: "Marked for review",
  answered_marked: "Answered and marked",
};
export const STATUS_ORDER: Status[] = ["answered", "not_answered", "not_visited", "marked", "answered_marked"];

/** Milliseconds left, using the server's clock. `offset` = server time - device time when the page loaded. */
export const remaining = (deadline: string, offset: number, now = Date.now()) => Math.max(0, Date.parse(deadline) - (now + offset));
