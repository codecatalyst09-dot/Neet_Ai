import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRouter } from "next/navigation";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { AdminQuestion, BankChapter, Chapter } from "@neet/shared-types";
import { QuestionEditor } from "@/components/admin/question-editor";
import { RequireSession } from "@/components/session";
import { Builder } from "@/components/test-builder";
import BankPage from "@/app/(app)/bank/page";
import { Options, Stem } from "@/components/question";
import PatternPage from "@/app/(app)/pattern/page";
import { LoginForm } from "@/app/login/form";
import { serve, show, Status } from "./helpers";

const pattern = { sections: [{ subject: "physics", count: 45 }, { subject: "chemistry", count: 45 }, { subject: "biology", count: 90 }], total_questions: 180, duration_minutes: 180, marks_correct: 4, marks_wrong: -1 };
const chapter = (id: number, name: string, pyq_count = 100, bank_count = 0): Chapter => ({ id, name, slug: name, subject: "physics", section: "physics", class_level: 11, included: true, pyq_count, bank_count, ai_count: 0 });
const chapters = [chapter(1, "Kinematics", 5000), chapter(2, "Optics", 8, 6)];
const routes = { "GET /syllabus": { version: { pattern }, versions: [], units: [], left_out: { chapters: [], subtopics: [] } }, "GET /chapters": chapters, "POST /mock-tests/generate": { id: "t9" } };

describe("test builder", () => {
  beforeEach(() => window.history.replaceState(null, "", "/tests/new"));
  it("creates a full mock without sending settings nobody changed", async () => {
    const calls = serve(routes);
    show(<Builder />);
    await userEvent.click(await screen.findByRole("button", { name: "Create test" }));
    await waitFor(() => expect(useRouter().push).toHaveBeenCalledWith("/tests/t9"));
    expect(calls.at(-1)!.body).toEqual({ kind: "full" });
  });
  it("never offers AI-written questions", async () => {
    serve(routes);
    show(<Builder />);
    await screen.findByRole("button", { name: "Create test" });
    expect(screen.queryByRole("radio", { name: /AI|new/i })).toBeNull();
  });
  it("opens on the chapter named in the link and refuses more questions than exist", async () => {
    window.history.replaceState(null, "", "/tests/new?kind=chapter&chapter=2");
    const calls = serve(routes);
    show(<Builder />);
    expect(await screen.findByRole("checkbox", { name: /optics/i })).toBeChecked();
    expect(screen.getByRole("button", { name: "Create test" })).toBeDisabled();
    expect(screen.getByText(/only 14 questions match/i)).toBeInTheDocument();
    const count = screen.getByLabelText("Number of questions");
    await userEvent.clear(count);
    await userEvent.type(count, "5");
    await userEvent.click(screen.getByRole("button", { name: "Create test" }));
    await waitFor(() => expect(calls.at(-1)!.body).toMatchObject({ kind: "chapter", chapter_ids: [2], count: 5 }));
  });
  it("draws on past papers or on the question bank alone", async () => {
    window.history.replaceState(null, "", "/tests/new?kind=chapter&chapter=2&from=bank");
    const calls = serve(routes);
    show(<Builder />);
    expect(await screen.findByText(/only 6 question-bank questions match/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("radio", { name: "Past papers" }));
    expect(screen.getByText(/only 8 past questions match/i)).toBeInTheDocument();
    const count = screen.getByLabelText("Number of questions");
    await userEvent.clear(count);
    await userEvent.type(count, "8");
    await userEvent.click(screen.getByRole("button", { name: "Create test" }));
    await waitFor(() => expect(calls.at(-1)!.body).toMatchObject({ collection: "past", count: 8 }));
  });
  it("needs a difficulty mix of 100", async () => {
    serve(routes);
    show(<Builder />);
    await userEvent.click(await screen.findByRole("radio", { name: "My own mix" }));
    const hard = screen.getByLabelText("Hard, %");
    await userEvent.clear(hard);
    expect(screen.getByRole("button", { name: "Create test" })).toBeDisabled();
    expect(screen.getByText(/adds up to 60%/)).toBeInTheDocument();
  });
});

describe("question bank", () => {
  const row = (id: number, name: string, more: Partial<BankChapter> = {}): BankChapter => ({
    id, name, subject: "physics", unit: { number: 2, title: "Kinematics" }, books: ["NCERT Class 11 Physics Part I, ch. 2 Motion in a Straight Line"], sheets: ["Formula sheet: Motion in a Straight Line"],
    questions: 9, usable: 9, repeats: 0, outside: 0, unverified: 0, ...more,
  });
  it("lists each chapter with its unit, book and formula sheet, and starts a test from it", async () => {
    const calls = serve({ "GET /question-bank": [row(1, "Motion in One Dimension", { usable: 6, repeats: 1, outside: 2 }), row(2, "Gravitation", { usable: 0, outside: 9 }), row(3, "Genetics", { subject: "biology" })], "POST /mock-tests/generate": { id: "t5" } });
    show(<BankPage />);
    expect(await screen.findByRole("heading", { name: "Motion in One Dimension" })).toBeInTheDocument();
    expect(screen.getByText("1 already in the past papers, 2 outside the syllabus")).toBeInTheDocument();
    expect(screen.getAllByText(/ch. 2 Motion in a Straight Line/)).toHaveLength(2);
    expect(screen.queryByText("Genetics")).toBeNull();
    expect(screen.getByRole("button", { name: "Practise Gravitation" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Practise Motion in One Dimension" }));
    await waitFor(() => expect(calls.at(-1)!.body).toEqual({ kind: "chapter", collection: "bank", chapter_ids: [1], count: 6, title: "Motion in One Dimension: question bank" }));
  });
  it("shows typed text, with pictures only where the text has a place for them", () => {
    const options = (["A", "B", "C", "D"] as const).map((label) => ({ label, text: label === "B" ? "[[figure]]" : `Typed ${label}`, figures: label === "B" ? ["/api/media/questions/q/figures/1"] : [] }));
    const { container } = show(<><Stem q={{ stem: "Look at $x^2$\n[[figure]]", figures: ["/api/media/questions/q/figures/0"] }} /><Options q={{ options }} selected={null} /></>);
    expect(screen.getByText("Typed C")).toBeInTheDocument();
    expect(container.querySelector(".katex")).not.toBeNull();
    expect([...container.querySelectorAll("img")].map((i) => i.getAttribute("src"))).toEqual(["/api/media/questions/q/figures/0", "/api/media/questions/q/figures/1"]);
  });
});

describe("signing in", () => {
  afterEach(() => window.history.replaceState(null, "", "/"));
  it("shows the server's message, then goes where the visitor wanted", async () => {
    window.history.replaceState(null, "", "/login?next=%2Fprogress");
    let good = false;
    serve({ "POST /auth/login": () => (good ? { role: "student" } : new Status(401, "Wrong email or password")) });
    show(<LoginForm />);
    await userEvent.type(screen.getByLabelText("Email"), "a@b.co");
    await userEvent.type(screen.getByLabelText("Password"), "x");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Wrong email or password");
    good = true;
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(useRouter().replace).toHaveBeenCalledWith("/progress"));
  });
  it("sends signed-out visitors to the sign-in page and students away from admin pages", async () => {
    serve({ "GET /auth/me": new Status(401, "Sign in") });
    const first = show(<RequireSession><p>secret</p></RequireSession>);
    await waitFor(() => expect(useRouter().replace).toHaveBeenCalledWith("/login?next=%2F"));
    expect(screen.queryByText("secret")).toBeNull();
    first.unmount();
    serve({ "GET /auth/me": { role: "student", email: "s@x.co" } });
    show(<RequireSession role="admin"><p>secret</p></RequireSession>);
    expect(await screen.findByText("This area is for administrators")).toBeInTheDocument();
    expect(screen.queryByText("secret")).toBeNull();
  });
});

it("sends only what an administrator changed", async () => {
  const q = {
    id: "q1", public_id: "X", stem: "Stem", options: ["A", "B", "C", "D"].map((label) => ({ label, text: label, figures: [] })), figures: [], type: "conceptual", origin: "pyq",
    correct_answers: ["A"], scoring: "normal", chapter_id: 1, topic_id: null, chapter: "Kinematics", difficulty: "easy", solution: null, status: "approved", verified: true, parse_issues: [], quality: null, source: {},
  } as unknown as AdminQuestion;
  const calls = serve({ "GET /topics?chapter_id=1": [], "PATCH /admin/questions/q1": { regraded_attempts: 0 } });
  show(<QuestionEditor q={q} chapters={chapters} onDone={() => {}} />);
  expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
  await userEvent.click(screen.getByRole("checkbox", { name: "A is correct" }));
  await userEvent.click(screen.getByRole("checkbox", { name: "C is correct" }));
  await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(calls.at(-1)!.body).toEqual({ correct_answers: ["C"], scoring: "normal" }));
});

it("shows what recent papers asked and what a mock will hold", async () => {
  const section = (subject: string, name: string) => ({ subject, count: 45, types: { numerical: 0.6, match: 0.4 }, types_before_2019: { numerical: 0.9 }, levels: { easy: 0.2, medium: 0.5, hard: 0.3 }, chapters: [{ id: 7, name, expected: 2.8, bank: 90, per_paper: [4, null, 3.5, 3, 3] }] });
  serve({ "GET /pattern": { years: [2024, 2025, 2026], papers: 5, span: [2022, 2023, 2024, 2025, 2026], sections: [section("physics", "Current Electricity"), section("chemistry", "Equilibrium"), section("biology", "Evolution")] } });
  show(<PatternPage />);
  expect(await screen.findByRole("link", { name: "Current Electricity" })).toHaveAttribute("href", "/tests/new?kind=chapter&chapter=7");
  expect(screen.getByText("90% before 2019")).toBeInTheDocument();
  expect(screen.getByRole("cell", { name: "–" })).toBeInTheDocument(); // no paper that year is not the same as no questions
  await userEvent.click(screen.getByRole("radio", { name: "Biology" }));
  expect(screen.getByRole("link", { name: "Evolution" })).toBeInTheDocument();
});
