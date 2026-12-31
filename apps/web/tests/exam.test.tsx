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
    id: `q${position}`, position, section, stem: `Stem ${position}`, type: "conceptual", origin: "pyq" as const, figures: [],
    chapter: "Work, Energy and Power", topic: position === 2 ? null : "Collisions", reference: { kind: "book" as const, label: `NCERT Class 11 Physics Part I, ch. 5, p. ${70 + position}`, heading: null },
    options: (["A", "B", "C", "D"] as Letter[]).map((label) => ({ label, text: `${label}${position}`, figures: [] })),
  });
  return {
    id: "a1", test_id: "t1", title: "Mock", status: "in_progress", started_at: new Date(now).toISOString(), server_time: new Date(now).toISOString(),
    deadline_at: new Date(now + minutes * 60_000).toISOString(), duration_minutes: minutes, marks_correct: 4, marks_wrong: -1,
    questions: [q(1, "physics"), q(2, "physics"), q(3, "chemistry")], responses: {}, warnings: 0, max_warnings: 3, ...patch,
  };
}
const ok = { "POST /attempts/a1/answer": {}, "POST /mock-tests/t1/submit": { attempt_id: "a1" } };
const answers = (calls: Call[]) => calls.filter((c) => c.path.endsWith("/answer")).map((c) => c.body!);
const option = (l: string) => screen.getByRole("radio", { name: new RegExp(`^${l}`) });

describe("exam", () => {
  it("shows the topic of each question and where the book teaches it", async () => {
    serve(ok);
    const user = userEvent.setup();
    show(<Exam attempt={attempt()} />);
    expect(screen.getByText("Collisions", { exact: false })).toBeVisible();
    expect(screen.getByText("NCERT Class 11 Physics Part I, ch. 5, p. 71")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Save and next" }));
    expect(screen.queryByText("Collisions", { exact: false })).toBeNull();
    expect(screen.getByText("NCERT Class 11 Physics Part I, ch. 5, p. 72")).toBeVisible();
  });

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

  it("never lets an answer from an earlier visit to the page replace a newer one", async () => {
    serve({ ...ok, "POST /attempts/a1/answer": new Status(503, "down") });
    const first = show(<Exam attempt={attempt()} />);
    fireEvent.click(option("A"));
    await waitFor(() => expect(screen.getByText(/offline, 1 kept/i)).toBeInTheDocument());
    first.unmount();
    const calls = serve(ok);
    show(<Exam attempt={attempt()} />);
    expect(option("A")).toBeChecked();
    fireEvent.click(option("C"));
    await new Promise((done) => setTimeout(done, 1300)); // the first page would try again after a second
    expect(answers(calls).at(-1)).toMatchObject({ question_id: "q1", selected: "C" });
    expect(localStorage.getItem("exam:a1:queue")).toBeNull();
  });

  it("leaves when the server has already closed the attempt", async () => {
    serve({ ...ok, "POST /attempts/a1/answer": new Status(409, "This test has been submitted") });
    show(<Exam attempt={attempt()} />);
    fireEvent.click(option("A"));
    await waitFor(() => expect(useRouter().replace).toHaveBeenCalledWith("/results/a1"));
  });

  describe("full screen and warnings", () => {
    let full: boolean, hidden: boolean, allowed: boolean;
    const change = (type: "fullscreenchange" | "visibilitychange", set: () => void) => act(async () => { set(); document.dispatchEvent(new Event(type)); await vi.advanceTimersByTimeAsync(0); });
    const exit = () => change("fullscreenchange", () => { full = false; });
    const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
    const sent = (calls: Call[]) => calls.filter((c) => c.path.endsWith("/warnings")).map((c) => c.body!.count);
    const routes = { ...ok, "POST /attempts/a1/warnings": (c: Call) => ({ warnings: c.body!.count, status: c.body!.count === 3 ? "auto_submitted" : "in_progress" }) };
    beforeEach(async () => {
      await new Promise((done) => setTimeout(done, 150)); // the exam of the test before leaves full screen 100 ms after it is gone
      vi.useFakeTimers();
      full = true; hidden = false; allowed = true;
      const own = (o: object, k: string, d: PropertyDescriptor) => Object.defineProperty(o, k, { configurable: true, ...d });
      own(document, "fullscreenEnabled", { get: () => true });
      own(document, "fullscreenElement", { get: () => (full ? document.documentElement : null) });
      own(document, "hidden", { get: () => hidden });
      own(document, "exitFullscreen", { value: async () => { full = false; } });
      own(document.documentElement, "requestFullscreen", { value: async () => {
        if (!allowed) throw new TypeError("needs a click");
        full = true; document.dispatchEvent(new Event("fullscreenchange"));
      } });
      vi.spyOn(document, "hasFocus").mockReturnValue(true);
    });
    afterEach(() => {
      vi.useRealTimers();
      for (const k of ["fullscreenEnabled", "fullscreenElement", "hidden", "exitFullscreen"]) Reflect.deleteProperty(document, k);
      Reflect.deleteProperty(document.documentElement, "requestFullscreen");
    });

    it("warns, counts three seconds and goes back to full screen by itself", async () => {
      const calls = serve(routes);
      show(<Exam attempt={attempt()} />);
      expect(screen.queryByRole("dialog")).toBeNull();
      await exit();
      expect(screen.getByRole("dialog", { name: "Warning 1 of 3" })).toHaveTextContent("Going back to the test in 3");
      fireEvent.keyDown(window, { key: "2" });
      await wait(3000);
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(full).toBe(true);
      expect(option("B")).not.toBeChecked(); // keys do nothing while the question is covered
      expect(sent(calls)).toEqual([1]);
    });

    it("waits for a click when the browser refuses, and never locks the student out", async () => {
      serve(routes);
      show(<Exam attempt={attempt()} />);
      allowed = false;
      await exit();
      await wait(5000);
      expect(screen.getByRole("dialog")).toHaveTextContent("Click anywhere to go back to the test");
      allowed = true;
      await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Back to the test" })); await vi.advanceTimersByTimeAsync(0); });
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(full).toBe(true);
      allowed = false;
      await exit();
      await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Back to the test" })); await vi.advanceTimersByTimeAsync(0); });
      expect(screen.queryByRole("dialog")).toBeNull();
    });

    it("counts minimising once, and starts the three seconds when the student is back", async () => {
      const calls = serve(routes);
      show(<Exam attempt={attempt()} />);
      await change("visibilitychange", () => { hidden = true; });
      await exit();
      await wait(60_000);
      expect(screen.getByRole("dialog", { name: "Warning 1 of 3" })).toHaveTextContent("in 3");
      await change("visibilitychange", () => { hidden = false; });
      await wait(3000);
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(sent(calls)).toEqual([1]);
    });

    it("submits at the third warning, with the answers", async () => {
      const calls = serve(routes);
      show(<Exam attempt={attempt({ warnings: 1 })} />);
      fireEvent.click(option("C"));
      await exit();
      await wait(3000);
      expect(calls.some((c) => c.path.endsWith("/submit"))).toBe(false);
      await exit();
      await wait(0);
      expect(sent(calls)).toEqual([2, 3]);
      expect(answers(calls).at(-1)).toMatchObject({ question_id: "q1", selected: "C" });
      expect(calls.findIndex((c) => c.path.endsWith("/answer"))).toBeLessThan(calls.findIndex((c) => c.body?.count === 3));
      expect(useRouter().replace).toHaveBeenCalledWith("/results/a1");
      expect(Object.keys(localStorage)).toEqual([]);
      expect(full).toBe(false);
    });

    it("keeps warnings given without a connection, and still submits after a reload", async () => {
      serve({ ...ok, "POST /attempts/a1/warnings": new Status(503, "down") });
      const first = show(<Exam attempt={attempt({ warnings: 2 })} />);
      await exit();
      expect(screen.getByRole("dialog", { name: "Warning 3 of 3" })).toHaveTextContent("Submitting");
      first.unmount();
      const calls = serve(routes);
      show(<Exam attempt={attempt({ warnings: 2 })} />);
      await wait(0);
      expect(sent(calls)).toContain(3);
      expect(useRouter().replace).toHaveBeenCalledWith("/results/a1");
    });

    it("asks for full screen after a reload, without a warning", async () => {
      full = false;
      const calls = serve(routes);
      show(<Exam attempt={attempt({ warnings: 1 })} />);
      expect(screen.getByRole("dialog", { name: "Open the test in full screen" })).toHaveTextContent("You have 1 of 3 warnings");
      await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Open full screen" })); await vi.advanceTimersByTimeAsync(0); });
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(sent(calls)).toEqual([]);
    });
  });

  it("does not let questions be copied, but leaves typed text alone", async () => {
    serve(ok);
    const user = userEvent.setup();
    show(<Exam attempt={attempt()} />);
    for (const type of ["copy", "cut", "contextmenu", "dragstart"] as const) {
      const e = new Event(type, { bubbles: true, cancelable: true });
      act(() => { screen.getByText("Stem 1").dispatchEvent(e); });
      expect(e.defaultPrevented, type).toBe(true);
    }
    await user.click(screen.getByRole("button", { name: "Report a mistake" }));
    await user.click(screen.getByRole("radio", { name: "Something else" }));
    const typed = new Event("copy", { bubbles: true, cancelable: true });
    screen.getByLabelText("What did you find?", { exact: false }).dispatchEvent(typed);
    expect(typed.defaultPrevented).toBe(false);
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
