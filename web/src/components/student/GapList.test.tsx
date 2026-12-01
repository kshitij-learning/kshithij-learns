import { render, screen } from "@testing-library/react";

import type { Gap } from "@/lib/types";

import { describe as say, GapList, GapMove } from "./GapList";

const evidence = (event: string, before: number, after: number, confirmed = false) => ({
  event,
  weight: 1,
  answer_id: 1,
  probe_answer_id: null,
  gap_before: before,
  gap_after: after,
  confirmed_after: confirmed,
  recorded_at: "2026-12-01T10:00:00Z",
});

const gap: Gap = {
  concept_id: "FIX.MAT.FUNC.DOMAIN",
  concept_name: "Domain of a function",
  gap_probability: 0.75,
  alpha: 3,
  beta: 1,
  observations: 2,
  confirmed: true,
  attempts: 2,
  last_updated: "2026-12-01T10:00:00Z",
  evidence: [evidence("probe_wrong", 0.6667, 0.75, true), evidence("misconception", 0.5, 0.6667)],
};

describe("GapList", () => {
  it("shows each concept's gap as a meter, with the evidence behind it", () => {
    render(<GapList gaps={[gap]} />);
    expect(screen.getByRole("meter", { name: /Domain of a function/ })).toHaveAttribute("aria-valuenow", "75");
    expect(screen.getByText("· confirmed")).toBeInTheDocument();
    expect(screen.getByText("From 2 answers")).toBeInTheDocument();
    expect(screen.getByText("a quick check answered wrong: 67% → 75% (gap confirmed)")).toBeInTheDocument();
  });

  it("explains an empty profile", () => {
    render(<GapList gaps={[]} />);
    expect(screen.getByText(/Answer a few questions/)).toBeInTheDocument();
  });

  it("describes a slip without a move, and an unknown event by name", () => {
    expect(say(evidence("execution_slip", 0.5, 0.5))).toBe("a slip (does not count): 50%");
    expect(say(evidence("other", 0.5, 0.6))).toBe("other: 50% → 60%");
  });

  it("shows how a gap moved, or where it stands", () => {
    const { rerender } = render(<GapMove gap={gap} />);
    expect(screen.getByText(/67% → 75%, gap confirmed/)).toBeInTheDocument();
    rerender(<GapMove gap={{ ...gap, evidence: [], confirmed: false, attempts: 1 }} />);
    expect(screen.getByText(/75%/)).toBeInTheDocument();
  });
});
