import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

import type { Probe, Question } from "@/lib/types";

import { AnswerBox } from "./AnswerBox";
import { ProbePanel } from "./ProbePanel";
import { ErrorNote, OfflineBanner, Skeleton } from "./States";

const POST = vi.fn();
vi.mock("@/lib/api", () => ({ useApi: () => ({ POST }) }));
let online = true;
vi.mock("@/lib/online", () => ({ useOnline: () => online }));

const ok = (data: unknown, status = 201) => ({ data, response: new Response(null, { status }) });
const refused = (code: string, status: number) => ({ error: { code }, response: new Response(null, { status }) });

const question: Question = {
  question_id: "FIX_Q01",
  concept_id: "FIX.MAT.FUNC.DOMAIN",
  question_type: "MCQ",
  text: "Pick one",
  options: [
    { label: "A", text: "one" },
    { label: "B", text: "two" },
  ],
};
const probe: Probe = {
  probe_id: 1,
  misconception_id: "FIX.MIS.FUNC_DOMAIN.01",
  prompt: "If $\\log_{0.5} t \\ge 0$, which is true?",
  options: [
    { label: "A", text: "$t \\ge 1$" },
    { label: "B", text: "$0 < t \\le 1$" },
  ],
  correct_label: "B",
};

beforeEach(() => {
  POST.mockReset();
  online = true;
});

describe("AnswerBox", () => {
  it("sends the choice with an Idempotency-Key and hands back the marked answer", async () => {
    const onAnswered = vi.fn();
    POST.mockResolvedValue(ok({ answer_id: 9, is_correct: false }));
    render(<AnswerBox question={question} onAnswered={onAnswered} />);
    expect(screen.getByRole("button", { name: "Submit" })).toBeDisabled();

    fireEvent.click(screen.getByRole("radio", { name: /B\./ }));
    fireEvent.click(screen.getByRole("button", { name: "Submit" }));

    await waitFor(() => expect(onAnswered).toHaveBeenCalledWith({ answer_id: 9, is_correct: false }));
    const [path, init] = POST.mock.calls[0] as [string, { params: { header: Record<string, string> }; body: object }];
    expect(path).toBe("/v1/answers");
    expect(init.body).toEqual({ question_id: "FIX_Q01", chapter_test_id: null, option_label: "B" });
    expect(init.params.header["idempotency-key"]).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("retries a dropped connection with the same key, so the answer is recorded once", async () => {
    const onAnswered = vi.fn();
    POST.mockRejectedValueOnce(new TypeError("fetch failed")).mockResolvedValueOnce(ok({ answer_id: 9 }));
    render(<AnswerBox question={question} testId="t-1" onAnswered={onAnswered} />);
    fireEvent.click(screen.getByRole("radio", { name: /A\./ }));
    fireEvent.click(screen.getByRole("button", { name: "Submit" }));

    await waitFor(() => expect(onAnswered).toHaveBeenCalled(), { timeout: 3000 });
    const keys = POST.mock.calls.map((c) => (c[1] as { params: { header: Record<string, string> } }).params.header["idempotency-key"]);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
    expect((POST.mock.calls[0]![1] as { body: { chapter_test_id: string } }).body.chapter_test_id).toBe("t-1");
  });

  it("explains a refusal and cannot submit while offline", async () => {
    POST.mockResolvedValue(refused("test_finished", 409));
    const { rerender } = render(<AnswerBox question={question} onAnswered={vi.fn()} />);
    fireEvent.click(screen.getByRole("radio", { name: /A\./ }));
    fireEvent.click(screen.getByRole("button", { name: "Submit" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This chapter test is finished");

    online = false;
    rerender(<AnswerBox question={question} onAnswered={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Submit" })).toBeDisabled();
    expect(screen.getByText("Reconnect to submit.")).toBeInTheDocument();
  });
});

describe("ProbePanel", () => {
  const moved = {
    probe_answer_id: 3,
    probe_id: 1,
    answer_id: 9,
    option_label: "A",
    is_correct: false,
    correct_label: "B",
    answered_at: "2026-12-01T10:00:00Z",
    gaps: [
      {
        concept_id: "FIX.MAT.FUNC.DOMAIN",
        concept_name: "Domain of a function",
        gap_probability: 0.75,
        alpha: 3,
        beta: 1,
        observations: 2,
        confirmed: true,
        attempts: 2,
        last_updated: null,
        evidence: [
          {
            event: "probe_wrong",
            weight: 1,
            answer_id: 9,
            probe_answer_id: 3,
            gap_before: 0.6667,
            gap_after: 0.75,
            confirmed_after: true,
            recorded_at: "2026-12-01T10:00:00Z",
          },
        ],
      },
    ],
  };

  it("checks the answer and shows the gap moving", async () => {
    POST.mockResolvedValue(ok(moved));
    render(<ProbePanel answerId={9} probe={probe} />);
    expect(screen.getByText("Quick check (30 seconds)")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: /A\./ }));
    fireEvent.click(screen.getByRole("button", { name: "Check" }));

    expect(await screen.findByText(/Not quite \(answer: B\)/)).toBeInTheDocument();
    expect(screen.getByText(/67% → 75%, gap confirmed/)).toBeInTheDocument();
    const [path, init] = POST.mock.calls[0] as [string, { params: { path: { probe_id: number } }; body: object }];
    expect(path).toBe("/v1/probes/{probe_id}/answer");
    expect(init.params.path.probe_id).toBe(1);
    expect(init.body).toEqual({ answer_id: 9, option_label: "A" });
    expect(screen.getByRole("radio", { name: /A\./ })).toBeDisabled(); // one answer per card
  });

  it("says when the probe was right", async () => {
    POST.mockResolvedValue(ok({ ...moved, is_correct: true, option_label: "B" }));
    render(<ProbePanel answerId={9} probe={probe} />);
    fireEvent.click(screen.getByRole("radio", { name: /B\./ }));
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByText(/probably a slip/)).toBeInTheDocument();
  });

  it("explains a probe already answered", async () => {
    POST.mockResolvedValue(refused("already_answered", 409));
    render(<ProbePanel answerId={9} probe={probe} />);
    fireEvent.click(screen.getByRole("radio", { name: /B\./ }));
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("already answered");
  });
});

describe("States", () => {
  it("shows the offline banner only when offline", () => {
    const { rerender, container } = render(<OfflineBanner />);
    expect(container).toBeEmptyDOMElement();
    online = false;
    rerender(<OfflineBanner />);
    expect(screen.getByRole("alert")).toHaveTextContent("You are offline");
  });

  it("renders an error plainly and a loading skeleton", () => {
    render(
      <>
        <ErrorNote error={new Error("boom")} />
        <Skeleton lines={2} />
      </>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Something went wrong");
    expect(screen.getByLabelText("Loading")).toHaveAttribute("aria-busy", "true");
  });
});

describe("online hook", () => {
  it("follows the browser's online and offline events", async () => {
    vi.doUnmock("@/lib/online");
    const { useOnline } = await vi.importActual<typeof import("@/lib/online")>("@/lib/online");
    function Probe() {
      return <p>{useOnline() ? "on" : "off"}</p>;
    }
    const spy = vi.spyOn(navigator, "onLine", "get").mockReturnValue(true);
    render(<Probe />);
    expect(screen.getByText("on")).toBeInTheDocument();
    spy.mockReturnValue(false);
    act(() => void window.dispatchEvent(new Event("offline")));
    expect(screen.getByText("off")).toBeInTheDocument();
    spy.mockRestore();
  });
});
