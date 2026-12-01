import { fireEvent, render, screen } from "@testing-library/react";

import type { Question } from "@/lib/types";

import { choiceOf, QuestionView } from "./QuestionView";

const mcq: Question = {
  question_id: "Q1",
  concept_id: "C",
  question_type: "MCQ",
  text: "Domain of $\\sqrt{x}$?",
  options: [
    { label: "A", text: "$x \\ge 0$" },
    { label: "B", text: "$x > 0$" },
  ],
};
const numeric: Question = { ...mcq, question_id: "Q2", question_type: "numeric", options: [] };

describe("choiceOf", () => {
  it("accepts only an option the question has, or a number in the API's format", () => {
    expect(choiceOf(mcq, "B")).toEqual({ option_label: "B" });
    expect(choiceOf(mcq, "E")).toBeNull();
    expect(choiceOf(numeric, " 5.0 ")).toEqual({ numeric_answer: "5.0" });
    for (const bad of ["", "1e5", "five", "1.1234567"]) expect(choiceOf(numeric, bad)).toBeNull();
  });
});

describe("QuestionView", () => {
  it("lets the student pick an option", () => {
    const onChange = vi.fn();
    render(<QuestionView question={mcq} value="" onChange={onChange} />);
    fireEvent.click(screen.getByRole("radio", { name: /B\./ }));
    expect(onChange).toHaveBeenCalledWith("B");
  });

  it("takes a number for a numeric question and flags anything else", () => {
    const onChange = vi.fn();
    const { rerender } = render(<QuestionView question={numeric} value="" onChange={onChange} />);
    fireEvent.change(screen.getByLabelText("Your answer (a number)"), { target: { value: "4" } });
    expect(onChange).toHaveBeenCalledWith("4");
    rerender(<QuestionView question={numeric} value="abc" onChange={onChange} />);
    expect(screen.getByText("Enter a number, like 5 or -2.5.")).toBeInTheDocument();
  });
});
