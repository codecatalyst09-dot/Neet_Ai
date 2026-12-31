import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { safeNext } from "@/components/auth/use-auth";
import { SourceLine } from "@/components/citations";
import { MathText } from "@/components/math-text";
import { AnswerQueue, type Change } from "@/lib/answer-queue";
import { ApiError } from "@/lib/api";
import { remaining, statusOf } from "@/lib/exam-status";
import { marks } from "@/lib/utils";

const change = (selected: Change["selected"], time = 1): Change => ({ selected, marked_for_review: false, low_confidence: false, time_spent_seconds: time });
function queue(send: (id: string, c: Change) => Promise<unknown>) {
  const cb = { onState: vi.fn(), onClosed: vi.fn(), onRejected: vi.fn() };
  return { cb, make: () => new AnswerQueue({ send, storage: localStorage, key: "k", retryMs: 5, ...cb }) };
}

describe("AnswerQueue", () => {
  it("saves in order and leaves nothing behind", async () => {
    const sent: string[] = [];
    const { make, cb } = queue(async (id, c) => sent.push(id + c.selected));
    const q = make();
    q.put("1", change("A"));
    q.put("2", change("B"));
    await q.flush();
    expect(sent).toEqual(["1A", "2B"]);
    expect(localStorage.getItem("k")).toBeNull();
    expect(cb.onState).toHaveBeenLastCalledWith("saved", 0);
  });

  it("lets the newest answer win over a request that an earlier visit left on its way", async () => {
    const server: (string | null)[] = [];
    let arrive = () => {};
    const first = queue((_, c) => new Promise<void>((done) => { arrive = () => { server.push(c.selected); done(); }; })).make();
    first.takeOver();
    first.put("1", change("A"));
    const second = queue(async (_, c) => server.push(c.selected)).make();
    second.takeOver();
    second.put("1", change("C")); // not held up by the slow request
    await vi.waitFor(() => expect(server).toEqual(["C"]));
    arrive();
    await vi.waitFor(() => expect(server).toEqual(["C", "A", "C"]));
    expect(localStorage.getItem("k")).toBeNull();
    second.dispose();
  });

  it("keeps answers on the device while offline and resends them after a reload", async () => {
    const down = queue(async () => { throw new ApiError("down", 0); });
    const q = down.make();
    q.put("1", change("C", 12));
    await q.flush();
    expect(down.cb.onState).toHaveBeenLastCalledWith("offline", 1);
    q.dispose();

    const got: Change[] = [];
    const up = queue(async (_, c) => got.push(c)).make();
    expect(up.unsent()).toEqual([["1", change("C", 12)]]);
    await up.flush();
    expect(got).toEqual([change("C", 12)]);
    expect(localStorage.getItem("k")).toBeNull();
  });

  it("retries by itself when the connection returns", async () => {
    let tries = 0;
    const { make } = queue(async () => { if (++tries < 3) throw new ApiError("x", 503); });
    const q = make();
    q.put("1", change("A"));
    await vi.waitFor(() => expect(q.unsent()).toEqual([]));
    expect(tries).toBe(3);
  });

  it("never loses or double counts a change made while the previous one is being sent", async () => {
    const got: Change[] = [];
    let release = () => {};
    const { make } = queue((_, c) => { got.push(c); return got.length === 1 ? new Promise<void>((r) => (release = r)) : Promise.resolve(); });
    const q = make();
    q.put("1", change("A", 10));
    q.put("1", change("B", 5));
    release();
    await q.flush();
    expect(got.map((c) => [c.selected, c.time_spent_seconds])).toEqual([["A", 10], ["B", 5]]);
  });

  it("sends a change that arrives just as a round ends", async () => {
    const sent: string[] = [];
    const { make } = queue(async (id) => sent.push(id));
    const q = make();
    void q.flush(); // nothing to do, but it has not settled yet
    q.put("1", change("A"));
    await vi.waitFor(() => expect(sent).toEqual(["1"]));
    expect(q.unsent()).toEqual([]);
  });

  it("stops when the server says the test is over", async () => {
    const { make, cb } = queue(async () => { throw new ApiError("closed", 409); });
    const q = make();
    q.put("1", change("A"));
    await q.flush();
    expect(cb.onClosed).toHaveBeenCalledOnce();
    expect(localStorage.getItem("k")).toBeNull();
  });

  it("drops an answer the server refuses and goes on with the rest", async () => {
    const sent: string[] = [];
    const { make, cb } = queue(async (id) => { if (id === "1") throw new ApiError("bad", 422); sent.push(id); });
    const q = make();
    q.put("1", change("A"));
    q.put("2", change("A"));
    await q.flush();
    expect(cb.onRejected).toHaveBeenCalledWith("bad");
    expect(sent).toEqual(["2"]);
  });

  it("starts clean when the stored copy is damaged", () => {
    localStorage.setItem("k", "{oops");
    expect(queue(async () => {}).make().unsent()).toEqual([]);
  });
});

it("maps answers to the five palette states", () => {
  const r = { selected: null, marked_for_review: false, low_confidence: false, time_spent_seconds: 0 } as const;
  expect(statusOf(undefined, false)).toBe("not_visited");
  expect(statusOf(undefined, true)).toBe("not_answered");
  expect(statusOf(r, true)).toBe("not_answered");
  expect(statusOf({ ...r, selected: "A" }, true)).toBe("answered");
  expect(statusOf({ ...r, marked_for_review: true }, true)).toBe("marked");
  expect(statusOf({ ...r, selected: "A", marked_for_review: true }, true)).toBe("answered_marked");
});

it("counts down on the server's clock, not the device's", () => {
  expect(remaining("2027-01-01T03:00:00Z", 3_600_000, Date.parse("2027-01-01T01:00:00Z"))).toBe(3_600_000);
  expect(remaining("2027-01-01T03:00:00Z", 0, Date.parse("2027-01-01T04:00:00Z"))).toBe(0);
});

it("only redirects inside this site after signing in", () => {
  expect(safeNext("/tests/1?x=2")).toBe("/tests/1?x=2");
  for (const bad of ["//evil.test", "/\\evil.test", "https://evil.test", "javascript:alert(1)", "", null]) expect(safeNext(bad)).toBeNull();
});

describe("MathText", () => {
  it("renders maths, tables, figures and citations", () => {
    const { container } = render(<MathText text={"Speed $v^2$ is **big** [2]\n| P | Q |\n|---|---|\n| a \\| b | $x$ |\n[[figure]]"} figures={["/one.png", "/two.png"]} cite={(n) => <a href="#s">{`source ${n}`}</a>} />);
    expect(container.querySelectorAll(".katex")).toHaveLength(2);
    // plain selectors: jsdom cannot compute styles for KaTeX output, which role queries need
    expect(container.querySelector("th")).toHaveTextContent("P");
    expect(container.querySelector("td")).toHaveTextContent("a | b");
    expect(container.querySelector("a")).toHaveTextContent("source 2");
    expect([...container.querySelectorAll("img")].map((i) => i.getAttribute("src"))).toEqual(["/one.png", "/two.png"]);
  });
  it("never turns text into HTML", () => {
    const { container } = render(<MathText text={'<img src=x onerror=alert(1)> $\\href{javascript:alert(1)}{x}$ $\\htmlData{a=b}{y}$'} />);
    expect(container.querySelector("img, a, script, [data-a]")).toBeNull();
  });
  it("survives broken maths", () => {
    render(<p data-testid="t"><MathText text={"cost $\\frac{1$ and more"} /></p>);
    expect(screen.getByTestId("t")).toHaveTextContent("and more");
  });
});

it("links a source only when its address is a web page", () => {
  const c = { kind: "question", id: "1", ref: "r", label: "NEET 2020", document: null, publisher: "P", page: 3, chapter: "Optics", origin: "pyq" as const };
  render(<><SourceLine full c={{ ...c, url: "javascript:alert(1)" }} /><SourceLine full c={{ ...c, label: "Good", url: "https://example.org/a" }} /></>);
  expect(screen.getAllByRole("link").map((a) => a.textContent)).toEqual(["Good"]);
});

it("names a past paper by its exam alone, and tells administrators whose copy it is", () => {
  const c = { kind: "question", id: "1", ref: "r", label: "NEET 2013, Q133", document: null, publisher: "P", page: 26, url: "https://example.org/a", chapter: "Optics", origin: "pyq" as const };
  const { container, rerender } = render(<SourceLine c={c} />);
  expect(container).toHaveTextContent(/^NEET 2013, Q133$/);
  expect(screen.queryByRole("link")).toBeNull();
  rerender(<SourceLine full c={c} />);
  expect(container).toHaveTextContent("NEET 2013, Q133 (copy by P, page 26)");
  rerender(<SourceLine c={{ ...c, label: "A bank, Q1", origin: "bank" }} />);
  expect(container).toHaveTextContent("A bank, Q1 (P, page 26)");
});

describe("marks", () => {
  it("turns a share of full marks into marks out of 720", () => {
    expect([marks(2.04), marks(100), marks(0), marks(-5), marks(null)]).toEqual(["15", "720", "0", "−36", "–"]);
  });
});
