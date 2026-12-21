import { fireEvent, screen, waitFor, within } from "@testing-library/react";

import { type Cell, type Chapter, type ChapterBuild, LAYERS, type Release } from "@/lib/chapters";

import { ChaptersView } from "./ChaptersView";
import { ChapterView } from "./ChapterView";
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

const cell = (state: Cell["state"], over: Partial<Cell> = {}): Cell => ({ state, item_id: null, rejected: false, ...over });
const layers = (state: Cell["state"], over: Record<string, Cell> = {}) => ({
  ...Object.fromEntries(LAYERS.map((l) => [l.id, cell(state)])),
  ...over,
});
const concept = (id: string, of: Record<string, Cell>) => ({
  concept_id: id,
  name: `Concept ${id}`,
  mcq: 1,
  numeric: 1,
  awaiting_key: 0,
  layers: of,
});
const release = (over: Partial<Release> = {}): Release => ({
  version_id: "mat-c-v1",
  state: "draft",
  questions: 2,
  cards: 4,
  left_out: [],
  item_id: "it-9",
  published_by: null,
  published_at: null,
  served: false,
  ...over,
});
const build = (over: Partial<ChapterBuild> = {}): ChapterBuild => ({
  chapter_id: "MAT.C",
  name: "Functions",
  subject: "Mathematics",
  concepts: [
    concept("A", layers("blocked", { L1: cell("ready") })),
    concept("B", layers("blocked", { L1: cell("ready", { rejected: true }) })),
    concept("C", layers("blocked", { L1: cell("pending", { item_id: "it-1" }) })),
  ],
  vocabulary: { state: "blocked", item_id: null, new_tokens: [], merged: [] },
  questions: [],
  releases: [],
  next_version: "mat-c-v1",
  spent: { L1: "0.08", match: "0.02" },
  ...over,
});
const done = (over: Partial<ChapterBuild> = {}) => build({ concepts: [concept("A", layers("approved"))], ...over });
const show = (b: ChapterBuild) => {
  GET.mockResolvedValue(ok(b));
  withClient(<ChapterView id="MAT.C" />);
};
const bodies = () => POST.mock.calls.map((c) => (c[1] as { body: object }).body);

beforeEach(() => {
  GET.mockReset();
  POST.mockReset();
  roles = ["ops"];
});

describe("ChaptersView", () => {
  it("lists each chapter with its questions, progress and newest release", async () => {
    const chapter = (over: Partial<Chapter>): Chapter => ({
      chapter_id: "MAT.C", name: "Functions", subject: "Mathematics", concepts: 7, questions: 16, awaiting_key: 2,
      layers_approved: 63, layers_total: 63, release: release({ state: "published", served: true, item_id: null }), ...over,
    });
    GET.mockResolvedValue(
      ok({ chapters: [chapter({}), chapter({ chapter_id: "MAT.S", name: "Series", layers_approved: 1, awaiting_key: 0, release: null })] }),
    );
    withClient(<ChaptersView />);
    const rows = await screen.findAllByTestId("chapter-row");
    expect(rows[0]).toHaveTextContent("2 more without an answer");
    expect(rows[0]).toHaveTextContent("100%");
    expect(rows[0]).toHaveTextContent("Live for students");
    expect(rows[1]).toHaveTextContent("1%");
    expect(rows[1]).toHaveTextContent("None");
    expect(screen.getByRole("link", { name: "Series" })).toHaveAttribute("href", "/studio/chapters/MAT.S");
  });
});

describe("ChapterView", () => {
  it("runs a step one concept per request, capped, and fresh after a rejection", async () => {
    POST.mockResolvedValueOnce(ok({ concepts: [{ status: "staged" }] })).mockResolvedValueOnce(ok({ concepts: [{ status: "human" }] }));
    show(build());
    const row = await screen.findByRole("listitem", { name: "Factsheets" });
    expect(row).toHaveTextContent("1 waiting for review");
    expect(row).toHaveTextContent("spent $0.08");
    expect(row).toHaveTextContent("cap $1.00 a concept");
    expect(within(row).getByRole("link", { name: "Review" })).toHaveAttribute("href", "/studio?kind=layer_l1&subject=Mathematics");
    expect(screen.getByText(/model cost so far \$0\.10/)).toBeInTheDocument();
    expect(screen.getAllByRole("button")).toHaveLength(1); // later steps are not open yet
    const button = screen.getByRole("button", { name: "Write for 2 concepts" });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(await screen.findByText(/Done: 1 sent to review, 1 sent to review with failed checks/)).toBeInTheDocument();
    expect(POST.mock.calls[0]?.[0]).toBe("/v1/layers/{layer}/generate");
    expect(bodies()).toEqual([
      { scope_id: "A", run_cap_usd: 1, regenerate: false, fresh: false },
      { scope_id: "B", run_cap_usd: 1, regenerate: false, fresh: true },
    ]);
  });

  it("stops at the first failure and says how far it got", async () => {
    POST.mockResolvedValueOnce(ok({ concepts: [{ status: "staged" }] })).mockResolvedValueOnce(
      refused("budget_stop", 402, "the run cap is spent"),
    );
    show(build());
    fireEvent.click(await screen.findByRole("button", { name: "Write for 2 concepts" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Stopped after 1 of 2: the run cap is spent");
    await waitFor(() => expect(screen.getByRole("button", { name: "Write for 2 concepts" })).toBeEnabled());
  });

  it("stops between concepts once the page is left", async () => {
    let answer: (v: unknown) => void = () => {};
    POST.mockImplementation(() => new Promise((resolve) => (answer = resolve)));
    GET.mockResolvedValue(ok(build()));
    const { unmount } = withClient(<ChapterView id="MAT.C" />);
    fireEvent.click(await screen.findByRole("button", { name: "Write for 2 concepts" }));
    expect(await screen.findByRole("status")).toHaveTextContent("0 of 2 done");
    unmount();
    answer(ok({ concepts: [{ status: "staged" }] }));
    await new Promise((r) => setTimeout(r, 20));
    expect(POST).toHaveBeenCalledTimes(1);
  });

  it("proposes the new words, and says which waiting templates to edit", async () => {
    POST.mockResolvedValue(ok({ status: "staged" }));
    show(build({ vocabulary: { state: "ready", item_id: null, new_tokens: ["common_ratio"], merged: [{ token: "ratio_rule", use: "ratio" }] } }));
    const box = await screen.findByRole("region", { name: "2. Vocabulary" });
    expect(box).toHaveTextContent("common_ratio");
    expect(box).toHaveTextContent("use ratio for ratio_rule");
    fireEvent.click(screen.getByRole("button", { name: "Propose the new words" }));
    await waitFor(() => expect(box).toHaveTextContent("Done: 1 sent to review"));
    expect(POST.mock.calls[0]).toEqual(["/v1/vocabulary/lock", { body: { scope_id: "MAT.C", run_cap_usd: 1 } }]);
  });

  it("matches ready questions one concept at a time", async () => {
    const q = (question_id: string, concept_id: string, of: Cell) => ({ question_id, concept_id, ...of });
    POST.mockResolvedValue(ok({ questions: [{ status: "staged" }] }));
    show(
      done({
        questions: [
          q("Q1", "A", cell("ready")),
          q("Q2", "A", cell("ready", { rejected: true })),
          q("Q3", "B", cell("ready")),
          q("Q4", "B", cell("approved")),
        ],
      }),
    );
    fireEvent.click(await screen.findByRole("button", { name: "Match 3 questions" }));
    await screen.findByText(/Done: 2 sent to review/);
    expect(bodies()).toEqual([
      { scope_id: "A", run_cap_usd: 1, regenerate: false, fresh: true },
      { scope_id: "B", run_cap_usd: 1, regenerate: false, fresh: false },
    ]);
  });

  it("compiles the next version once all content is approved, naming what is left out", async () => {
    POST.mockResolvedValue(ok({}));
    show(done({ questions: [{ question_id: "Q1", concept_id: "A", ...cell("pending", { item_id: "it-2" }) }], releases: [release()] }));
    const box = await screen.findByRole("region", { name: "6. Release" });
    expect(box).toHaveTextContent("Left out until their options are matched and approved: Q1");
    expect(box).toHaveTextContent("mat-c-v1Waiting for review2 questions, 4 cards");
    fireEvent.click(screen.getByRole("button", { name: "Compile mat-c-v1" }));
    await waitFor(() =>
      expect(POST).toHaveBeenCalledWith("/v1/content/compile", { body: { scope_id: "MAT.C", version_id: "mat-c-v1" } }),
    );
  });

  it("shows faculty the steps without any button", async () => {
    roles = ["faculty"];
    show(build());
    expect(await screen.findByText(/needs the ops or admin role/)).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "6. Release" })).toHaveTextContent("Opens once every concept's content is approved");
  });
});
