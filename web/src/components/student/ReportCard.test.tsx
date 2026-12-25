import { render, screen } from "@testing-library/react";

import fixture from "@/test/fixture-cards.json";
import type { Answer, Card, FallbackCard } from "@/lib/types";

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
    content_version: "fixture-functions-domain-v2",
    answered_at: "2026-12-01T10:00:00Z",
    ...overrides,
  };
}

describe("ReportCard", () => {
  it("shows a misconception card in full, with its maths and provenance", () => {
    const { container } = render(<ReportCard answer={answer(cards.misconception!)} />);
    expect(screen.getByRole("status")).toHaveTextContent("Not quite · Answer: A");
    for (const label of ["What you calculated", "Why this mistake happens", "The belief behind it", "How to fix it"]) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
    expect(screen.getByText("Properties of logarithms")).toBeInTheDocument(); // the prerequisite hint
    expect(container.querySelector("[data-card-type=misconception] .katex")).not.toBeNull();
    expect(screen.getByText("Why am I seeing this?")).toBeInTheDocument();
    expect(screen.getByText(/practice fixture/)).toBeInTheDocument();
    expect(screen.getByText(/fixture, checked by the project owner, 2026-12-02/)).toBeInTheDocument();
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

  it("shows what to remember, not the mistakes, once a card holds the correct ideas", () => {
    const card = structuredClone(cards["concept_fallback/numeric"]!) as FallbackCard;
    const first = card.top_misconceptions[0]!;
    card.top_misconceptions = [{ ...first, statement: "The student adds the ratios", correct_idea: "Multiply the ratios" }];
    render(<ReportCard answer={answer(card)} />);
    expect(screen.getByText("Keep in mind")).toBeInTheDocument();
    expect(screen.getByText("Multiply the ratios")).toBeInTheDocument();
    expect(screen.queryByText(/The student adds/)).toBeNull();
    expect(screen.queryByText("Common mistakes here")).toBeNull();
  });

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
