import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRouter } from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Attempt, Letter } from "@neet/shared-types";
import { Exam } from "@/components/exam/exam";
import { serve, show, Status, type Call } from "./helpers";

function attempt(patch: Partial<Attempt> = {}, minutes = 180): Attempt {
  const now = Date.now();
  const q = (position: number, section: "physics" | "chemistry") => ({
    id: `q${position}`, position, section, stem: `Stem ${position}`, type: "conceptual", origin: "pyq" as const, show_original: false, original_url: null, figures: [],
    options: (["A", "B", "C", "D"] as Letter[]).map((label) => ({ label, text: `${label}${position}`, figures: [] })),
  });
  return {
    id: "a1", test_id: "t1", title: "Mock", status: "in_progress", started_at: new Date(now).toISOString(), server_time: new Date(now).toISOString(),
    deadline_at: new Date(now + minutes * 60_000).toISOString(), duration_minutes: minutes, marks_correct: 4, marks_wrong: -1,
    questions: [q(1, "physics"), q(2, "physics"), q(3, "chemistry")], responses: {}, ...patch,
  };
}
const ok = { "POST /attempts/a1/answer": {}, "POST /mock-tests/t1/submit": { attempt_id: "a1" } };
const answers = (calls: Call[]) => calls.filter((c) => c.path.endsWith("/answer")).map((c) => c.body!);
const option = (l: string) => screen.getByRole("radio", { name: new RegExp(`^${l}`) });

describe("exam", () => {
  it("saves a choice, changes it, marks and clears it", async () => {
    const calls = serve(ok);
    const user = userEvent.setup();
    show(<Exam attempt={attempt()} />);
    await user.click(option("B"));
    expect(option("B")).toBeChecked();
    await user.click(option("C"));
    expect(option("B")).not.toBeChecked();
    await user.click(screen.getByRole("button", { name: /mark for review/i }));
    await user.click(screen.getByRole("button", { name: "Clear" }));
    await waitFor(() => expect(answers(calls).at(-1)).toMatchObject({ question_id: "q1", selected: null, marked_for_review: true }));
    expect(screen.getByText("Saved")).toBeInTheDocument();
  });

  it("moves with buttons, the palette, sections and the keyboard", async () => {
    serve(ok);
    const user = userEvent.setup();
    show(<Exam attempt={attempt()} />);
    const at = (n: number) => expect(screen.getByRole("heading", { name: new RegExp(`^Question ${n}`) })).toBeInTheDocument();
    at(1);
    expect(screen.getByRole("button", { name: /previous/i })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: /save and next/i }));
    at(2);
    await user.click(within(screen.getByRole("navigation", { name: "Sections" })).getByRole("button", { name: /chemistry/i }));
    at(3);
    await user.keyboard("p");
    at(2);
    await user.keyboard("2");
    expect(option("B")).toBeChecked();
    await user.keyboard("m{Backspace}");
    expect(option("B")).not.toBeChecked();
    await user.keyboard("{ArrowLeft}");
    at(1);
  });

  it("restores saved answers and answers that never reached the server", () => {
    serve({ "POST /attempts/a1/answer": () => new Promise(() => {}) });
    localStorage.setItem("exam:a1:queue", JSON.stringify([["q2", { selected: "D", marked_for_review: false, low_confidence: false, time_spent_seconds: 4 }]]));
    localStorage.setItem("exam:a1:at", "1");
    show(<Exam attempt={attempt({ responses: { q1: { selected: "A", marked_for_review: false, low_confidence: false, time_spent_seconds: 9 } } })} />);
    expect(option("D")).toBeChecked();
    fireEvent.keyDown(window, { key: "ArrowLeft" });
    expect(option("A")).toBeChecked();
  });

  it("submits after a summary and opens the result", async () => {
    const calls = serve(ok);
    const user = userEvent.setup();
    show(<Exam attempt={attempt()} />);
    await user.click(option("A"));
    await user.click(screen.getByRole("button", { name: "Submit" }));
    const d = screen.getByRole("dialog", { name: "Submit this test?" });
    expect(within(d).getByText("Unanswered").nextSibling).toHaveTextContent("2");
    await user.click(within(d).getByRole("button", { name: "Submit test" }));
    await waitFor(() => expect(useRouter().replace).toHaveBeenCalledWith("/results/a1"));
    expect(calls.at(-1)!.path).toBe("/mock-tests/t1/submit");
    expect(Object.keys(localStorage)).toEqual([]);
  });

  it("does not submit while answers are stuck on the device", async () => {
    const calls = serve({ ...ok, "POST /attempts/a1/answer": new Status(503, "down") });
    const user = userEvent.setup();
    show(<Exam attempt={attempt()} />);
    await user.click(option("A"));
    await waitFor(() => expect(screen.getByText(/offline, 1 kept/i)).toBeInTheDocument());
    await user.click(screen.getByRole("button", { name: "Submit" }));
    await user.click(screen.getByRole("button", { name: "Submit test" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Submit test" })).toBeEnabled());
    expect(calls.some((c) => c.path.endsWith("/submit"))).toBe(false);
    expect(localStorage.getItem("exam:a1:queue")).toContain("q1");
  });

  it("leaves when the server has already closed the attempt", async () => {
    serve({ ...ok, "POST /attempts/a1/answer": new Status(409, "This test has been submitted") });
    show(<Exam attempt={attempt()} />);
    fireEvent.click(option("A"));
    await waitFor(() => expect(useRouter().replace).toHaveBeenCalledWith("/results/a1"));
  });

  describe("clock", () => {
    beforeEach(() => { vi.useFakeTimers(); });
    afterEach(() => { vi.useRealTimers(); });
    it("counts down and submits by itself at zero", async () => {
      const calls = serve(ok);
      show(<Exam attempt={attempt({}, 1)} />);
      expect(screen.getByRole("timer")).toHaveTextContent("1:00");
      await act(() => vi.advanceTimersByTimeAsync(30_000));
      expect(screen.getByRole("timer")).toHaveTextContent("0:30");
      expect(calls.some((c) => c.path.endsWith("/submit"))).toBe(false);
      await act(() => vi.advanceTimersByTimeAsync(31_000));
      expect(calls.filter((c) => c.path.endsWith("/submit"))).toHaveLength(1);
      expect(useRouter().replace).toHaveBeenCalledWith("/results/a1");
    });
  });
});
