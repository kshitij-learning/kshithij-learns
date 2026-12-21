import { fireEvent, screen, waitFor } from "@testing-library/react";

import type { Paper, PaperLayout } from "@/lib/papers";

import { PaperView } from "./PaperView";
import { PapersView } from "./PapersView";
import { ok, refused, withClient } from "./testkit";

const GET = vi.fn();
const POST = vi.fn();
let roles = ["ops"];
vi.mock("@/lib/api", () => ({ useApi: () => ({ GET, POST }), useMe: () => ({ data: { roles } }) }));
vi.mock("next/link", () => ({
  default: ({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) => (
    <a href={href} className={className}>
      {children}
    </a>
  ),
}));

const paper = (over: Partial<Paper> = {}): Paper => ({
  paper_id: "JEE_APR26_4S2",
  exam_type: "JEE_MAIN",
  year: 2026,
  session: "2026-04-04 Shift 2",
  question_paper_name: "B.E./B.Tech",
  filename: "p.pdf",
  size_bytes: 100,
  sha256: "x",
  pages: 40,
  state: "valid",
  issues: [],
  questions: 75,
  by_subject: [
    { subject: "Physics", mcq: 20, numeric: 5 },
    { subject: "Chemistry", mcq: 20, numeric: 5 },
    { subject: "Mathematics", mcq: 20, numeric: 5 },
  ],
  uploaded_by: "ops-1",
  ingested_at: "2026-12-21T10:00:00Z",
  parsed_at: null,
  validated_at: null,
  ...over,
});
const layout = (over: Partial<Paper> = {}): PaperLayout => ({ paper: paper(over), layout: [] });

const pdf = () => new File(["%PDF-1.4"], "paper.pdf", { type: "application/pdf" });
const choose = (label: string) => fireEvent.change(screen.getByLabelText(label), { target: { files: [pdf()] } });

const report = {
  paper_id: "JEE_APR26_4S2",
  source: "NTA key k.pdf",
  version: 1,
  matched: [1, 2, 3],
  missing: [4],
  dropped: [],
  invalid: [],
  foreign: [],
  changed: [],
  joined: 0, // what this request wrote: always 0 on a read
  awaiting: [3],
};

/** Answers the paper page's reads; `over` replaces any by path. */
function reads(over: Record<string, unknown> = {}) {
  const base: Record<string, unknown> = {
    "/v1/papers/{paper_id}": ok(layout()),
    "/v1/papers/{paper_id}/transcription": ok({
      paper_id: "JEE_APR26_4S2",
      subjects: [
        { subject: "Physics", state: "approved", item_id: "it-1", flags: 0 },
        { subject: "Chemistry", state: "not_started", item_id: null, flags: 0 },
        { subject: "Mathematics", state: "pending", item_id: "it-3", flags: 2 },
      ],
    }),
    "/v1/papers/{paper_id}/answer-key": ok(report),
    "/v1/dedupe/pairs": ok({
      pairs: [
        { question_id: "JEE_APR26_4S2_Q003", duplicate_of: "JEE_APR26_5S1_Q010", kind: "near", similarity: 0.95, threshold: 0.92, status: "flagged" },
        { question_id: "JEE_APR26_5S1_Q001", duplicate_of: "JEE_APR26_6S1_Q001", kind: "exact", similarity: 1, threshold: 0.92, status: "flagged" },
      ],
    }),
    "/v1/mapping/papers/{paper_id}": ok({
      paper_id: "JEE_APR26_4S2",
      questions: [{ question_id: "JEE_APR26_4S2_Q051", subject: "Mathematics", signal: "llm", concept_id: "MAT.X", confidence: 0.9, status: "applied" }],
    }),
    "/v1/manifest": ok({ nodes: [], next_cursor: null, locks: { Mathematics: { locked_by: "admin", nodes: 174 } } }),
    ...over,
  };
  GET.mockImplementation((path: string) => Promise.resolve(base[path]));
}

beforeEach(() => {
  GET.mockReset();
  POST.mockReset();
  roles = ["ops"];
});

describe("PapersView", () => {
  it("lists every paper with its sitting, layout state and counts", async () => {
    GET.mockResolvedValue(ok({ papers: [paper(), paper({ paper_id: "JEE_APR26_5S1", state: "invalid" })], next_cursor: null }));
    withClient(<PapersView />);
    const rows = await screen.findAllByTestId("paper-row");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("4 Apr 2026, Shift 2");
    expect(rows[0]).toHaveTextContent("Layout OK");
    expect(rows[1]).toHaveTextContent("Layout problems");
    expect(screen.getByRole("link", { name: "JEE_APR26_4S2" })).toHaveAttribute("href", "/studio/papers/JEE_APR26_4S2");
  });

  it("uploads a paper as a PDF body, then reads and checks its layout", async () => {
    GET.mockResolvedValue(ok({ papers: [], next_cursor: null }));
    POST.mockImplementation((path: string) =>
      Promise.resolve(path === "/v1/papers" ? ok(paper({ state: "uploaded" }), 201) : ok(layout())),
    );
    withClient(<PapersView />);
    choose("Question paper PDF");
    fireEvent.click(screen.getByRole("button", { name: "Upload paper" }));

    expect(await screen.findByRole("status")).toHaveTextContent("JEE_APR26_4S2 (4 Apr 2026, Shift 2) uploaded: Layout OK");
    expect(POST.mock.calls.map((c) => c[0])).toEqual([
      "/v1/papers",
      "/v1/papers/{paper_id}/parse",
      "/v1/papers/{paper_id}/validate",
    ]);
    const [, init] = POST.mock.calls[0] as [string, { params: { query: object }; headers: object; body: unknown }];
    expect(init.params.query).toEqual({ filename: "paper.pdf" });
    expect(init.headers).toEqual({ "Content-Type": "application/pdf" });
    expect(init.body).toBeInstanceOf(File);
  });

  it("shows the API's own words when an upload is refused", async () => {
    GET.mockResolvedValue(ok({ papers: [], next_cursor: null }));
    POST.mockResolvedValue(refused("duplicate_session", 409, "2026-04-04 Shift 2 is already uploaded as JEE_APR26_4S2"));
    withClient(<PapersView />);
    choose("Question paper PDF");
    fireEvent.click(screen.getByRole("button", { name: "Upload paper" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("2026-04-04 Shift 2 is already uploaded as JEE_APR26_4S2");
  });

  it("uploads an answer key and reports each paper it covered", async () => {
    GET.mockResolvedValue(ok({ papers: [], next_cursor: null }));
    POST.mockResolvedValue(
      ok({
        source: "NTA key k.pdf",
        lines: 300,
        papers: [{ paper_id: "JEE_APR26_4S2", status: "stored", report }],
        unmatched: 225,
        unusual: [{ nta_question_id: "695278372", answer: "41,42", printed: "41 or 42" }],
      }),
    );
    withClient(<PapersView />);
    choose("Answer key PDF");
    fireEvent.click(screen.getByRole("button", { name: "Upload key" }));
    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent("NTA key k.pdf: 300 answers read");
    expect(status).toHaveTextContent("JEE_APR26_4S2: stored as version 1 · 3 matched, 1 missing, 0 dropped");
    expect(status).toHaveTextContent("225 answers are for papers not uploaded here");
    expect(status).toHaveTextContent("695278372 “41 or 42”");
    expect(POST.mock.calls[0]?.[0]).toBe("/v1/answer-keys");
  });

  it("gives faculty the list but no uploads", async () => {
    roles = ["faculty"];
    GET.mockResolvedValue(ok({ papers: [paper()], next_cursor: null }));
    withClient(<PapersView />);
    expect(await screen.findAllByTestId("paper-row")).toHaveLength(1);
    expect(screen.queryByLabelText("Question paper PDF")).not.toBeInTheDocument();
    expect(screen.getByText(/needs the ops or admin role/)).toBeInTheDocument();
  });
});

describe("PaperView", () => {
  it("shows the layout, key, transcription states, this paper's duplicates and its mapping", async () => {
    reads();
    withClient(<PaperView id="JEE_APR26_4S2" />);
    expect(await screen.findByText(/4 Apr 2026, Shift 2/)).toBeInTheDocument();
    const key = await screen.findByRole("region", { name: "Answer key" });
    expect(key).toHaveTextContent("Version 1 from NTA key k.pdf: 3 matched, 1 missing");
    expect(key).toHaveTextContent("2 questions carry their answer; 1 wait for an approved transcription");
    const transcription = await screen.findByRole("region", { name: "Transcription" });
    expect(transcription).toHaveTextContent("Approved");
    expect(transcription).toHaveTextContent("2 flagged");
    expect(screen.getAllByRole("link", { name: "Open review" })[0]).toHaveAttribute("href", "/studio/items/it-1");
    // only the subject not started can be transcribed
    expect(screen.getByRole("button", { name: "Transcribe Chemistry" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Transcribe Physics" })).not.toBeInTheDocument();
    const duplicates = screen.getByRole("region", { name: "Duplicates" });
    expect(duplicates).toHaveTextContent("JEE_APR26_4S2_Q003 is a near duplicate of JEE_APR26_5S1_Q010 (95%, flagged)");
    expect(duplicates).not.toHaveTextContent("JEE_APR26_5S1_Q001");
    const mapping = await screen.findByRole("region", { name: "Concept mapping" });
    await waitFor(() => expect(mapping).toHaveTextContent("JEE_APR26_4S2_Q051"));
    expect(screen.getByRole("button", { name: "Map Mathematics" })).toBeInTheDocument();
    expect(mapping).toHaveTextContent("PhysicsNo concept graph yet");
  });

  it("transcribes a subject with the spend cap, asking again while it is partial", async () => {
    reads();
    const result = (status: string) => ({
      paper_id: "JEE_APR26_4S2",
      cost_usd: "0.04",
      subjects: [{ subject: "Chemistry", status, reason: "staged for review", item_id: "it-2", questions: 25, flagged: 1, failed: 0, chunks: [], cost_usd: "0.04" }],
    });
    POST.mockResolvedValueOnce(ok(result("partial"))).mockResolvedValueOnce(ok(result("staged")));
    withClient(<PaperView id="JEE_APR26_4S2" />);
    fireEvent.click(await screen.findByRole("button", { name: "Transcribe Chemistry" }));
    expect(await screen.findByText(/Chemistry: staged, 25 questions, 1 flagged/)).toHaveTextContent("Spent $0.08");
    expect(POST).toHaveBeenCalledTimes(2);
    const [path, init] = POST.mock.calls[0] as [string, { body: object }];
    expect(path).toBe("/v1/papers/{paper_id}/transcribe");
    expect(init.body).toEqual({ subjects: ["Chemistry"], run_cap_usd: 1 });
  });

  it("maps a locked subject and finds duplicates", async () => {
    reads();
    POST.mockImplementation((path: string) =>
      Promise.resolve(
        path === "/v1/mapping/run"
          ? ok({ subject: "Mathematics", run_id: "r", mapped: [{ status: "applied" }, { status: "review" }], skipped: 3, review_item_ids: [], frequency_rows: 0, co_tested_edges: 0, cost_usd: "0.02" })
          : ok({ questions: 75, hashed: 75, embedded: 75, threshold: 0.92, exact: [], near: [{}], cost_usd: "0.001" }),
      ),
    );
    withClient(<PaperView id="JEE_APR26_4S2" />);
    fireEvent.click(await screen.findByRole("button", { name: "Map Mathematics" }));
    expect(await screen.findByText(/Mathematics: 2 mapped \(1 sent to faculty\), 3 already mapped/)).toBeInTheDocument();
    expect(POST.mock.calls[0]?.[1]).toEqual({ body: { subject: "Mathematics", paper_id: "JEE_APR26_4S2", run_cap_usd: 1, remap: false } });
    fireEvent.click(screen.getByRole("button", { name: "Find duplicates" }));
    expect(await screen.findByText(/Checked 75 questions: 0 exact and 1 near/)).toBeInTheDocument();
  });

  it("offers a layout re-check on an invalid paper, and says when there is no key", async () => {
    reads({
      "/v1/papers/{paper_id}": ok(layout({ state: "invalid", issues: [{ code: "count", message: "Physics has 19 MCQ" }] })),
      "/v1/papers/{paper_id}/answer-key": refused("no_key", 404),
    });
    POST.mockResolvedValue(ok(layout()));
    withClient(<PaperView id="JEE_APR26_4S2" />);
    expect(await screen.findByText("Physics has 19 MCQ")).toBeInTheDocument();
    expect(await screen.findByText(/No key yet/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Transcribe Chemistry" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Check the layout again" }));
    await waitFor(() => expect(POST).toHaveBeenCalledTimes(2));
  });

  it("is read-only for faculty", async () => {
    roles = ["faculty"];
    reads();
    withClient(<PaperView id="JEE_APR26_4S2" />);
    await screen.findByRole("region", { name: "Transcription" });
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
