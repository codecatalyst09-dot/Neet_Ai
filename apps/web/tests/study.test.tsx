import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { AttemptTiming, Mistake, NotebookCard, SyllabusRules, SyllabusVersion } from "@neet/shared-types";
import { FeedbackPage } from "@/components/admin/feedback";
import { Checklist } from "@/components/admin/new-syllabus";
import { Reports } from "@/components/admin/reports";
import { Feedback } from "@/components/feedback";
import { Notebook, verdict } from "@/components/notebook";
import { Report } from "@/components/report";
import { StudyNext } from "@/components/study-next";
import { TimeUse } from "@/components/time-use";
import { AnswerQueue, type Change } from "@/lib/answer-queue";
import { serve, show, Status } from "./helpers";

const mistake = (p: Partial<Mistake> = {}): Mistake => ({ reason: "wrong", step: 0, missed: 1, due_at: "2027-01-05T18:30:00Z", learned_at: null, added_at: "2027-01-04T10:00:00Z", ready: true, ...p });
const card = (id: string): NotebookCard => ({
  id, stem: `Stem ${id}`, options: (["A", "B", "C", "D"] as const).map((label) => ({ label, text: `${label} text`, figures: [] })), figures: [], type: "conceptual", origin: "pyq",
  chapter: "Optics", topic: null, reference: null, subject: "physics", mistake: mistake(),
});

describe("mistake notebook", () => {
  it("asks the due questions one by one, hides the answer until it is checked, and says when each comes back", async () => {
    const result = { ...card("n1"), public_id: "X", correct_answers: ["B"], scoring: "normal", answer_source: "publisher_key", solution: null, solution_source: null, difficulty: "easy", chapter_id: 1, source: { label: "NEET 2020" }, quality: null, verified: true, selected: "B", is_correct: true, low_confidence: true, time_spent_seconds: 4, mistake: mistake({ reason: "guessed" }), report: null };
    const calls = serve({
      "GET /notebook/summary": { due: 2, waiting: 1, learned: 0, next_due_at: null }, "GET /notebook?show=open&page=1": { items: [card("n1")], total: 1, page: 1, size: 20 },
      "GET /notebook/due": [card("n1"), card("n2")], "POST /notebook/n1/answer": result, "POST /notebook/n2/answer": { ...result, id: "n2", selected: null, is_correct: false, low_confidence: false }, "GET /ai/status": { model_available: false, trusted: false },
    });
    vi.stubGlobal("scrollTo", vi.fn());
    const user = userEvent.setup();
    show(<Notebook />);
    await user.click(await screen.findByRole("button", { name: "Start" }));
    expect(await screen.findByText("Stem n1")).toBeVisible();
    expect(screen.queryByText("Correct answer")).toBeNull();
    expect(screen.getByRole("button", { name: "Check answer" })).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: /^B/ }));
    await user.click(screen.getByRole("checkbox", { name: "I'm guessing" }));
    await user.click(screen.getByRole("button", { name: "Check answer" }));
    expect(await screen.findByRole("status")).toHaveTextContent("a guess doesn't count");
    expect(calls.find((c) => c.path === "/notebook/n1/answer")!.body).toMatchObject({ selected: "B", guessed: true });
    await user.click(screen.getByRole("button", { name: "Next question" }));
    expect(screen.getByText("Stem n2")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "I don't know" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Finish" })).toBeVisible());
    expect(calls.find((c) => c.path === "/notebook/n2/answer")!.body).toMatchObject({ selected: null, guessed: false });
  });
  it("words every outcome", () => {
    expect(verdict(true, false, mistake({ step: 2 }))).toMatch(/^Right\. It comes back in 7 days/);
    expect(verdict(false, false, mistake())).toBe("It comes back tomorrow.");
    expect(verdict(true, false, mistake({ step: 3, learned_at: "2027-02-10T00:00:00Z" }))).toMatch(/learned/);
  });
});

describe("reporting a mistake", () => {
  it("needs a reason, needs words for “something else”, and then shows the state of the report", async () => {
    const calls = serve({ "POST /questions/q1/report": { kind: "other", note: "Two options are the same", status: "open", reply: "", created_at: "2027-01-01T00:00:00Z" } });
    const user = userEvent.setup();
    show(<Report questionId="q1" />);
    await user.click(screen.getByRole("button", { name: "Report a mistake" }));
    const send = screen.getByRole("button", { name: "Send report" });
    expect(send).toBeDisabled();
    await user.click(screen.getByRole("radio", { name: "Something else" }));
    expect(send).toBeDisabled();
    await user.type(screen.getByLabelText("What did you find?"), "Two options are the same");
    await user.click(send);
    expect(await screen.findByText("Being checked")).toBeVisible();
    expect(calls[0].body).toEqual({ kind: "other", note: "Two options are the same" });
    expect(screen.getByRole("button", { name: "Change report" })).toBeVisible();
  });
  it("keeps the dialog open when sending fails", async () => {
    serve({ "POST /questions/q1/report": new Status(429, "Too many reports") });
    const user = userEvent.setup();
    show(<Report questionId="q1" />);
    await user.click(screen.getByRole("button", { name: "Report a mistake" }));
    await user.click(screen.getByRole("radio", { name: "The answer is wrong" }));
    await user.click(screen.getByRole("button", { name: "Send report" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many reports");
  });
  it("lets an administrator close reports with a reply", async () => {
    const question = { ...card("q1"), public_id: "NEET_1", correct_answers: ["A"], status: "approved", source: { label: "NEET 2020" } };
    const calls = serve({ "GET /admin/reports?status=open&page=1": { items: [{ question, reports: [{ id: "r1", kind: "answer", note: "It should be C", created_at: "2027-01-01T00:00:00Z", reply: "", closed_at: null }] }], total: 1, page: 1, size: 20 }, "GET /chapters": [], "POST /admin/questions/q1/reports/close": { closed: 1 } });
    const user = userEvent.setup();
    show(<Reports />);
    expect(await screen.findByText("It should be C")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Close the reports on NEET_1" }));
    await user.type(screen.getByLabelText("Reply to the students (optional)"), "The key is right");
    await user.click(screen.getByRole("button", { name: "Close reports" }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST")!.body).toEqual({ status: "dismissed", reply: "The key is right" }));
  });
});

describe("feedback after a test", () => {
  const given = { rating: 2, difficulty: "hard" as const, note: "Too long", created_at: "2027-01-01T00:00:00Z" };
  it("asks for a rating first, sends it, and lets the student change it", async () => {
    const calls = serve({ "POST /attempts/a1/feedback": (c: { body?: Record<string, unknown> }) => ({ ...c.body, created_at: given.created_at }) });
    const user = userEvent.setup();
    show(<Feedback attemptId="a1" given={null} />);
    expect(screen.queryByRole("button", { name: "Send feedback" })).toBeNull();
    await user.click(screen.getByRole("radio", { name: "Good" }));
    await user.click(screen.getByRole("radio", { name: "Too hard" }));
    await user.type(screen.getByLabelText("What should we improve? (optional)"), " More time ");
    await user.click(screen.getByRole("button", { name: "Send feedback" }));
    expect(await screen.findByText("Good")).toBeVisible();
    expect(calls[0].body).toEqual({ rating: 4, difficulty: "hard", note: "More time" });
    await user.click(screen.getByRole("button", { name: "Change" }));
    await user.click(screen.getByRole("radio", { name: "Poor" }));
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByText("Good")).toBeVisible();
  });
  it("keeps what was written when sending fails", async () => {
    serve({ "POST /attempts/a1/feedback": new Status(429, "Too many requests") });
    const user = userEvent.setup();
    show(<Feedback attemptId="a1" given={null} />);
    await user.click(screen.getByRole("radio", { name: "Okay" }));
    await user.type(screen.getByLabelText("What should we improve? (optional)"), "Bigger pictures");
    await user.click(screen.getByRole("button", { name: "Send feedback" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many requests");
    expect(screen.getByDisplayValue("Bigger pictures")).toBeVisible();
  });
  it("shows administrators the totals and the comments", async () => {
    const summary = { count: 1, finished: 3, average: 2, ratings: { "1": 0, "2": 1, "3": 0, "4": 0, "5": 0 }, difficulty: { easy: 0, right: 0, hard: 1 } };
    const list = { summary, items: [{ ...given, id: "a1", test: "Full NEET mock", kind: "full", score: -4, max_score: 720 }], total: 1, page: 1, size: 20 };
    serve({ "GET /admin/feedback?show=all&page=1": list, "GET /admin/feedback?show=low&page=1": list, "GET /admin/feedback?show=note&page=1": { ...list, items: [], total: 0 } });
    const user = userEvent.setup();
    show(<FeedbackPage />);
    expect(await screen.findByText("Too long")).toBeVisible();
    expect(screen.getByText("of 3 finished")).toBeVisible();
    expect(screen.getByText(/−4 of 720 marks/)).toBeVisible();
    await user.click(screen.getByRole("radio", { name: "With a comment" }));
    expect(await screen.findByText("No comments yet")).toBeVisible();
  });
});

it("names the chapter to study, its pages, and starts a test of it", async () => {
  const config = { kind: "chapter", source: "pyq", count: 10, chapter_ids: [7], title: "Optics: short test" };
  const calls = serve({
    "GET /analytics/study-next": [{ chapter_id: 7, chapter: "Optics", subject: "physics", marks_per_paper: 9, marks_lost: 21, questions: 6, wrong: 4, skipped: 1, expected_questions: 2.8, config, read: [
      { kind: "book", book: "NCERT Class 12 Physics Part II", chapter: 9, title: "Ray Optics", section: "9.4", heading: "Total Internal Reflection", first_page: 229, last_page: 232, marks: 10 }, { kind: "syllabus", book: "NEET (UG) 2026 syllabus", chapter: 16, title: "Optics", section: "", heading: null, first_page: 5, last_page: 5, marks: 4 }] }],
    "POST /mock-tests/generate": { id: "t1" },
  });
  show(<StudyNext />);
  expect(await screen.findByText("NCERT Class 12 Physics Part II, chapter 9, section 9.4, pages 229 to 232")).toBeVisible();
  expect(screen.getByText("NEET (UG) 2026 syllabus, unit 16, page 5")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Short test: Optics" }));
  await waitFor(() => expect(calls.at(-1)!.body).toEqual(config));
});

it("opens the questions behind each line of the time analysis", async () => {
  const t: AttemptTiming = { pace_seconds: 60, slow_over: 120, rushed_under: 20, slow: ["a", "b"], slow_seconds: 400, slow_right: 1, rushed: [], rushed_marks: 0, changed_to_wrong: ["c"], changed_to_wrong_marks: 5, changed_to_right: [], changed_to_right_marks: 0, unopened: 3, changes_not_recorded: 0 };
  const onShow = vi.fn();
  show(<TimeUse t={t} onShow={onShow} />);
  await userEvent.click(screen.getByRole("button", { name: /Right answer changed/ }));
  expect(onShow).toHaveBeenCalledWith("Right answer changed", ["c"]);
  expect(screen.getByRole("button", { name: /Rushed and wrong/ })).toBeDisabled();
  expect(screen.getByText("3 questions never opened.")).toBeVisible();
});

describe("the order of answers", () => {
  const change = (selected: Change["selected"]): Change => ({ selected, marked_for_review: false, low_confidence: false, time_spent_seconds: 1 });
  it("keeps every choice made while a save is on its way", async () => {
    const got: Change[] = [];
    let release = () => {};
    const q = new AnswerQueue({ send: (_, c) => { got.push(c); return got.length === 1 ? new Promise<void>((r) => (release = r)) : Promise.resolve(); }, storage: localStorage, key: "k", onState: () => {}, onClosed: () => {}, onRejected: () => {} });
    for (const l of ["A", "B", "B", null, "C"] as const) q.put("1", change(l));
    release();
    await q.flush();
    expect(got.map((c) => [c.selected, c.path])).toEqual([["A", undefined], ["C", ["B", null, "C"]]]);
  });
});

it("ticks off a changed syllabus unit and lets something back in", async () => {
  const rules = { eligible: 1, ineligible: 1, exclusions: [{ id: 5, label: "Doppler effect", chapter_ids: [1], is_enabled: true }], entries: [], review: [{ id: 0, status: "changed", subject: "physics", number: 10, title: "Oscillations and Waves", removed: ["Beats"], added: ["Doppler effect"], topics: [], rules: [], back: [{ type: "rule", id: 5, label: "Doppler effect" }], checked: false }] } as unknown as SyllabusRules;
  const calls = serve({ "PATCH /admin/syllabus/exclusions/5": {}, "PATCH /admin/syllabus/v1/review/0": {} });
  const onChange = vi.fn(async () => {});
  show(<Checklist v={{ id: "v1" } as SyllabusVersion} rules={rules} onChange={onChange} />);
  expect(screen.getByText("Beats")).toBeVisible();
  await userEvent.click(screen.getByRole("checkbox", { name: "Doppler effect" }));
  await waitFor(() => expect(calls.at(-1)).toMatchObject({ path: "/admin/syllabus/exclusions/5", body: { is_enabled: false } }));
  await userEvent.click(screen.getByRole("checkbox", { name: /Checked against the PDF/ }));
  await waitFor(() => expect(calls.at(-1)).toMatchObject({ path: "/admin/syllabus/v1/review/0", body: { checked: true } }));
  expect(onChange).toHaveBeenCalledTimes(2);
});
