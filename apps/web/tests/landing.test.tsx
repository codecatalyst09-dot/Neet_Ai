import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { PublicStats } from "@neet/shared-types";
import { BankSize } from "@/components/landing/bank-size";
import { serve, show, Status } from "./helpers";

const stats: PublicStats = { total: 11154, questions: 6640, from_papers: 5789, from_banks: 851, with_book: 6500, formula_sheets: 86, papers: 37, first_year: 2002, last_year: 2026, chapters: 87, syllabus: "NEET_2026" };
const value = (label: string | RegExp) => screen.getByText(label).nextElementSibling;

describe("the numbers on the home page", () => {
  it("shows the live counts, and never rounds a share up", async () => {
    serve({ "GET /public/stats": stats });
    show(<BankSize />);
    await screen.findByText("different ones inside the syllabus");
    expect(value(/^questions in all/)).toHaveTextContent("11,154");
    expect(value("different ones inside the syllabus")).toHaveTextContent("6,640");
    expect(value("past papers, 2002 to 2026")).toHaveTextContent("37");
    expect(value("from coaching question banks")).toHaveTextContent("851");
    expect(value("show their NCERT section")).toHaveTextContent("97%");
  });
  it("survives a server that is older than the page", async () => {
    serve({ "GET /public/stats": { questions: 6150, papers: 37, first_year: 2002, last_year: 2026, chapters: 87, syllabus: "NEET_2026" } });
    show(<BankSize />);
    await screen.findByText("different ones inside the syllabus");
    expect(screen.queryByText(/in all|coaching|NCERT|formula/)).toBeNull();
  });
  it("leaves out what is not loaded, and everything when the server is away", async () => {
    serve({ "GET /public/stats": { ...stats, from_banks: 0, formula_sheets: 0 } });
    const { unmount } = show(<BankSize />);
    await screen.findByText("different ones inside the syllabus");
    expect(screen.queryByText(/coaching question banks|formula sheets/)).toBeNull();
    unmount();
    serve({ "GET /public/stats": new Status(500, "down") });
    show(<BankSize />);
    expect(screen.queryByText(/questions/)).toBeNull();
  });
});
