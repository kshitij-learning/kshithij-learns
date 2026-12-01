import { render, screen } from "@testing-library/react";

import fixture from "@/test/fixture-cards.json";
import type { Answer, Card } from "@/lib/types";

import { ReportCard } from "./ReportCard";

const cards = fixture.cards as unknown as Record<string, Card>;

function answer(card: Card | null, overrides: Partial<Answer> = {}): Answer {
  return {
    answer_id: 7,
    question_id: "FIX_Q01",
    chapter_test_id: null,
    option_label: "B",
    numeric_answer: null,
    is_correct: card === null,
    correct_answer: "A",
    card,
    content_version: "fixture-functions-domain-v1",
    answered_at: "2026-12-01T10:00:00Z",
    ...overrides,
  };
}

describe("ReportCard", () => {
  it("shows a misconception card in full, with its maths and provenance", () => {
    const { container } = render(<ReportCard answer={answer(cards.misconception!)} />);
    expect(screen.getByRole("status")).toHaveTextContent("Not quite · Answer: A");
    for (const label of ["What you calculated", "Why it felt right", "The belief behind it", "How to fix it"]) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
    expect(screen.getByText("Properties of logarithms")).toBeInTheDocument(); // the prerequisite hint
    expect(container.querySelector("[data-card-type=misconception] .katex")).not.toBeNull();
    expect(screen.getByText("Why am I seeing this?")).toBeInTheDocument();
    expect(screen.getByText(/practice fixture/)).toBeInTheDocument();
    expect(screen.getByText(/fixture, checked by the project owner, 2026-11-30/)).toBeInTheDocument();
    expect(screen.getByText("FIX.MIS.FUNC_DOMAIN.01")).toBeInTheDocument();
  });

  it("shows an execution slip as a slip, not a gap", () => {
    render(<ReportCard answer={answer(cards.execution_slip!)} />);
    expect(screen.getByText(/A slip, not a gap/)).toBeInTheDocument();
    expect(screen.getByText("Included or dropped an end point")).toBeInTheDocument();
    expect(screen.getByText("The correct step")).toBeInTheDocument();
  });

  it.each(["concept_fallback/unmapped_option", "concept_fallback/numeric"])(
    "shows a %s card with its solution path and common mistakes",
    (kind) => {
      render(<ReportCard answer={answer(cards[kind]!)} />);
      expect(screen.getByText("How to solve it")).toBeInTheDocument();
      expect(screen.getAllByRole("listitem").length).toBeGreaterThan(2);
      expect(screen.getByText("Common mistakes here")).toBeInTheDocument();
    },
  );

  it("shows a right answer with its key and no card", () => {
    render(<ReportCard answer={answer(null, { option_label: "A" })} />);
    expect(screen.getByRole("status")).toHaveTextContent("Correct · Answer: A");
    expect(screen.queryByLabelText("Report card")).toBeNull();
  });

  it("withholds marks for an answer in an open chapter test", () => {
    render(<ReportCard answer={answer(null, { is_correct: null, correct_answer: null })} />);
    expect(screen.getByText(/appear when you finish the test/)).toBeInTheDocument();
  });
});
