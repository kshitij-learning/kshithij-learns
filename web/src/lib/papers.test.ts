import { ApiFailure } from "@/lib/errors";

import { counts, failureText, ofPaper, sitting, spent, type TranscribeResult, transcribeUntilDone, usd } from "./papers";

const round = (status: "staged" | "partial", cost = "0.05"): TranscribeResult => ({
  paper_id: "P",
  cost_usd: cost,
  subjects: [
    { subject: "Physics", status, reason: "", item_id: null, questions: 25, flagged: 0, failed: 0, chunks: [], cost_usd: cost },
  ],
});

describe("papers helpers", () => {
  it("words a sitting the way a person reads it", () => {
    expect(sitting("2026-04-04 Shift 2")).toBe("4 Apr 2026, Shift 2");
    expect(sitting("something else")).toBe("something else");
  });

  it("counts questions per subject", () => {
    expect(counts({ by_subject: [{ subject: "Physics", mcq: 20, numeric: 5 }] })).toBe("Physics 20 + 5");
  });

  it("shows small costs with enough digits", () => {
    expect(usd("0.0042")).toBe("$0.0042");
    expect(usd(1)).toBe("$1.00");
    expect(usd("0")).toBe("$0.00");
    expect(spent([{ cost_usd: "0.1" }, { cost_usd: "0.25" }])).toBeCloseTo(0.35);
  });

  it("tells a paper's questions from another's", () => {
    expect(ofPaper("JEE_APR26_4S2", "JEE_APR26_4S2_Q003")).toBe(true);
    expect(ofPaper("JEE_APR26_4S2", "JEE_APR26_4S1_Q003")).toBe(false);
  });

  it("says what the API said when it refused", () => {
    expect(failureText(new ApiFailure(409, "duplicate_session", "2026-04-04 Shift 2 is already JEE_APR26_4S2"))).toBe(
      "2026-04-04 Shift 2 is already JEE_APR26_4S2",
    );
    expect(failureText(new ApiFailure(403, "forbidden"))).toBe("This account can't open that.");
  });

  it("asks again while a subject is partial, and stops when it is done or out of rounds", async () => {
    const once = vi.fn().mockResolvedValueOnce(round("partial")).mockResolvedValueOnce(round("staged"));
    expect(await transcribeUntilDone(once)).toHaveLength(2);

    const stuck = vi.fn().mockResolvedValue(round("partial"));
    expect(await transcribeUntilDone(stuck, 3)).toHaveLength(3);
    expect(stuck).toHaveBeenCalledTimes(3);
  });
});
