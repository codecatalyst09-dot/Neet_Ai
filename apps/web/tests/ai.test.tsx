import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { AnalysedQuestion } from "@neet/shared-types";
import { Assistant } from "@/components/assistant";
import { ReviewQuestion } from "@/components/review-question";
import { serve, show } from "./helpers";

const q = {
  id: "q1", position: 1, stem: "What is the unit of force?", figures: [], difficulty: "easy", chapter: "Laws of Motion",
  options: ["joule", "newton", "watt", "pascal"].map((text, i) => ({ label: "ABCD"[i], text, figures: [] })),
  correct_answers: ["B"], selected: "A", is_correct: false, marks: -1, scoring: "normal", time_spent_seconds: 9, answer_changes: 0, marked_for_review: false, low_confidence: false,
  solution: null, solution_source: null, answer_source: "third_party_key", source: { label: "NEET 2024, Q1", url: null, publisher: "PYQBox", origin: "pyq", page: 1, chapter: "Laws of Motion" },
} as unknown as AnalysedQuestion;
const reply = (over: object) => ({ "POST /ai/explain-question": { question_id: "q1", correct_answers: ["B"], citations: [], source: "test-model", cached: false, explanation: null, agrees_with_key: false, ...over } });
const explain = () => userEvent.click(screen.getByRole("button", { name: "Explain" }));

it("mentions where an answer comes from only when something is unusual about it", () => {
  const { rerender } = show(<ReviewQuestion q={{ ...q, answer_source: "publisher_key" }} canExplain trusted />);
  expect(screen.getByText("NEET 2024, Q1")).toBeInTheDocument();
  expect(screen.queryByText(/publisher|official key/i)).toBeNull();
  rerender(<ReviewQuestion q={{ ...q, answer_source: "conflicting_keys" }} canExplain trusted />);
  expect(screen.getByText("Two sources disagree about this answer")).toBeInTheDocument();
});

describe("explanations", () => {
  it("says which option the model reached when it disagrees with the key", async () => {
    serve(reply({ model_answer: "D" }));
    show(<ReviewQuestion q={q} canExplain trusted />);
    await explain();
    expect(await screen.findByText(/as option D, but the key says B/)).toBeInTheDocument();
  });
  it("never claims a disagreement when both name the same option", async () => {
    serve(reply({ model_answer: "B" }));
    show(<ReviewQuestion q={q} canExplain trusted />);
    await explain();
    expect(await screen.findByText(/couldn't back up the key/)).toBeInTheDocument();
    expect(screen.queryByText(/but the key says/)).toBeNull();
  });
  it("warns when the model has not passed its accuracy check", async () => {
    serve(reply({ model_answer: "B", agrees_with_key: true, explanation: "Force is mass times acceleration." }));
    show(<ReviewQuestion q={q} canExplain trusted={false} />);
    await explain();
    expect(await screen.findByText(/hasn't passed its accuracy check/)).toBeInTheDocument();
  });
});

describe("asking about a solution", () => {
  beforeEach(() => window.history.replaceState(null, "", "/assistant?question=q1"));
  afterEach(() => window.history.replaceState(null, "", "/"));
  const source = (n: number, used: boolean) => ({ n, used, label: `NEET 2024, Q${n}`, chapter: "Optics", url: null, publisher: "PYQBox", page: 1, origin: "pyq" });
  const routes = (citations: object[], trusted = true) => ({
    "GET /ai/threads": [], "GET /ai/status": { model_available: true, trusted },
    "POST /ai/chat": { id: "m1", thread_id: "t1", reply: "Light bends.", citations, actions: [] },
  });
  const ask = async () => { await userEvent.type(screen.getByLabelText("Message"), "Why?"); await userEvent.click(screen.getByRole("button", { name: "Send" })); };
  it("separates cited sources from the rest", async () => {
    serve(routes([source(1, true), source(2, false)]));
    show(<Assistant />);
    await ask();
    expect(await screen.findByRole("heading", { name: "Sources" })).toBeInTheDocument();
    expect(screen.getByText("1 more found, not cited in the answer")).toBeInTheDocument();
  });
  it("shows what it found, without calling it unused, when the answer cites nothing", async () => {
    serve(routes([source(1, false)], false));
    show(<Assistant />);
    expect(await screen.findByText(/hasn't passed its accuracy check/)).toBeInTheDocument();
    await ask();
    expect(await screen.findByRole("heading", { name: "Found for this answer" })).toBeInTheDocument();
    expect(screen.getByText("NEET 2024, Q1")).toBeVisible();
  });
  it("sends the question once, and has no message box without one", async () => {
    const calls = serve(routes([]));
    const first = show(<Assistant />);
    await ask();
    await screen.findByText("Light bends.");
    await ask();
    const sent = calls.filter((c) => c.path === "/ai/chat").map((c) => c.body);
    expect(sent).toEqual([{ message: "Why?", thread_id: null, question_id: "q1" }, { message: "Why?", thread_id: "t1", question_id: null }]);
    first.unmount();
    window.history.replaceState(null, "", "/assistant");
    show(<Assistant />);
    expect(await screen.findByText("Pick a question first")).toBeInTheDocument();
    expect(screen.queryByLabelText("Message")).toBeNull();
  });
});
