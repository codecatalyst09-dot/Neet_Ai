import type { AnalysedQuestion } from "@neet/shared-types";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { AnswerMap } from "@/components/answer-map";

it("shows every answer under its subject and opens the one chosen", async () => {
  const q = (position: number, section: string, is_correct: boolean | null) => ({ id: `q${position}`, position, section, is_correct }) as AnalysedQuestion;
  const list = [q(1, "physics", true), q(2, "physics", false), q(3, "biology", null)];
  const open = vi.fn();
  render(<AnswerMap questions={list} onOpen={open} />);

  expect(within(screen.getByRole("region", { name: "Physics" })).getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual(["Question 1: correct", "Question 2: wrong"]);
  expect(screen.queryByRole("region", { name: "Chemistry" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Question 3: skipped" }));
  expect(open).toHaveBeenCalledWith(list[2]);
});
