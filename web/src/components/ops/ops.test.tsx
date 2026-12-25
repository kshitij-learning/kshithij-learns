import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import { ok, refused, withClient } from "@/components/studio/testkit";
import { against, budgetTone, isEntity, runActions, runTone, usd } from "@/lib/ops";

import { CostView } from "./CostView";
import { DecisionsView } from "./DecisionsView";
import { OpsShell } from "./OpsShell";
import { RunsView } from "./RunsView";
import { StatusView } from "./StatusView";

const GET = vi.fn();
const POST = vi.fn();
let path = "/ops";
vi.mock("@/lib/api", () => ({ useApi: () => ({ GET, POST }) }));
vi.mock("next/navigation", () => ({ usePathname: () => path }));
vi.mock("@/components/Guarded", () => ({ Guarded: ({ children }: { children: React.ReactNode }) => <>{children}</> }));
vi.mock("@/components/Shell", () => ({ Shell: ({ children }: { children: React.ReactNode }) => <>{children}</> }));

beforeEach(() => {
  GET.mockReset();
  POST.mockReset();
  path = "/ops";
});

const replies = (by: Record<string, unknown>) =>
  GET.mockImplementation((route: string) => Promise.resolve(by[route] ?? refused("not_found", 404)));

describe("lib/ops", () => {
  it("writes money so that small sums never look free", () => {
    expect([usd(null), usd(0), usd("0.00031855"), usd("10.62025")]).toEqual(["–", "$0.00", "$0.00032", "$10.62"]);
    expect([against(null), against("1.42"), against("0.031")]).toEqual(["–", "1.4×", "0.031×"]);
  });

  it("colours the budget at the alert levels", () => {
    expect([budgetTone(1, 25), budgetTone(12.5, 25), budgetTone(20, 25)]).toEqual(["lime", "amber", "coral"]);
  });

  it("knows what may be done to a run", () => {
    expect([runActions("running"), runActions("budget_hold"), runActions("succeeded")]).toEqual([["pause"], ["resume"], []]);
    expect(["succeeded", "failed", "paused", "running", "cancelled"].map(runTone)).toEqual([
      "lime",
      "coral",
      "amber",
      "violet",
      "plain",
    ]);
  });

  it("recognises a record reference", () => {
    expect(["card:C1", " concept:MAT.X ", "C1", "card:", ":x"].map(isEntity)).toEqual([true, true, false, false, false]);
  });
});

describe("OpsShell", () => {
  it.each([
    ["/ops", "Status"],
    ["/ops/cost", "Cost"],
  ])("marks only its own tab on %s", (at, name) => {
    path = at;
    render(<OpsShell>page</OpsShell>);
    const current = screen.getAllByRole("link").filter((l) => l.getAttribute("aria-current") === "page");
    expect(current.map((l) => l.textContent)).toEqual([name]);
  });
});

const status = {
  environment: "dev",
  service: "kshitij-api",
  schema_version: "0029",
  content_versions: ["mat-conics-v4"],
  breakers: [
    { name: "gemini@global", state: "open" },
    { name: "embed@global", state: "closed" },
    { name: "lite@global", state: "half_open" },
  ],
  daily_cap_usd: "25",
  spent_today_usd: "21",
  today_by_service: [
    { service: "kshitij-api", spent_usd: "20" },
    { service: "kshitij-chat", spent_usd: "0.5" },
  ],
  runs: { budget_hold: 2 },
  review_pending: 3,
  review_oldest_seconds: 7200,
  dashboards_url: "https://console.cloud.google.com/monitoring/dashboards?project=p",
};

describe("StatusView", () => {
  it("shows the budget, the connections, the queue and the runs", async () => {
    replies({ "/v1/ops/status": ok(status) });
    withClient(<StatusView />);
    expect(await screen.findByText("$21.00 of $25.00")).toHaveClass("bg-danger-soft");
    expect(screen.getByText("$0.50 kshitij-chat, which has its own cap")).toBeInTheDocument();
    expect(["stopped", "working", "testing"].map((t) => screen.getByText(t).textContent)).toHaveLength(3);
    expect(screen.getByText("3 waiting, the oldest for 2h")).toBeInTheDocument();
    expect(screen.getByText("2 budget hold")).toBeInTheDocument();
    expect(screen.getByText(/mat-conics-v4/)).toHaveTextContent("Database schema 0029");
  });

  it("says so when nothing has happened yet", async () => {
    replies({
      "/v1/ops/status": ok({ ...status, breakers: [], runs: {}, content_versions: [], review_pending: 0, review_oldest_seconds: null }),
    });
    withClient(<StatusView />);
    expect(await screen.findByText(/No model has been called/)).toBeInTheDocument();
    expect(screen.getByText("No runs yet.")).toBeInTheDocument();
    expect(screen.getByText("0 waiting")).toBeInTheDocument();
    expect(screen.getByText(/Live for students: nothing/)).toBeInTheDocument();
  });

  it("names a failure", async () => {
    replies({ "/v1/ops/status": refused("forbidden", 403) });
    withClient(<StatusView />);
    expect(await screen.findByRole("alert")).toHaveTextContent("can't open that");
  });
});

const totals = {
  calls: 4,
  cost_usd: "1.5",
  input_tokens: 1000,
  cached_tokens: 0,
  output_tokens: 50,
  thinking_tokens: 25,
  thinking_usd: "0.4",
  failed_usd: "0.1",
  retry_usd: "0",
  cache_hits: 1,
  saved_usd: "0.2",
};

describe("CostView", () => {
  const cost = () =>
    replies({
      "/v1/cost/summary": ok({ totals }),
      "/v1/cost/by/{dimension}": ok({ groups: [{ key: "layer_l5", totals }, { key: null, totals }], next_cursor: "x" }),
      "/v1/cost/estimates": ok({
        estimates: [
          { estimate_id: "a", description: "Nine layers", unit: "concept node", estimate_usd: "0.21", source: "doc 17", units_seen: 13, actual_usd: "0.42", ratio: "2.000" },
          { estimate_id: "b", description: "Mapping", unit: "question", estimate_usd: "0.0003", source: "doc 17", units_seen: 0, actual_usd: null, ratio: null },
        ],
      }),
    });

  it("puts each estimate beside its actual cost", async () => {
    cost();
    withClient(<CostView />);
    const measured = await screen.findByRole("row", { name: /Nine layers/ });
    expect(within(measured).getAllByRole("cell").map((c) => c.textContent)).toEqual([
      "Nine layers", "concept node", "$0.21", "$0.42", "2.0×", "13",
    ]);
    expect(screen.getByRole("row", { name: /Mapping/ })).toHaveTextContent("no data yet");
  });

  it("breaks spend down another way and for other dates", async () => {
    cost();
    withClient(<CostView />);
    expect(await screen.findByRole("row", { name: /layer_l5/ })).toHaveTextContent("$1.504$0.101,00075");
    expect(screen.getByRole("row", { name: /not recorded/ })).toBeInTheDocument();
    expect(screen.getByText("Showing the 100 largest.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Break down by"), { target: { value: "model" } });
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-12-01" } });
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-12-25" } });
    await waitFor(() =>
      expect(GET).toHaveBeenCalledWith("/v1/cost/by/{dimension}", {
        params: { path: { dimension: "model" }, query: { from: "2026-12-01", to: "2026-12-25", limit: 100 } },
      }),
    );
    expect(await screen.findByText("By model")).toBeInTheDocument();
  });

  it("names a failure", async () => {
    replies({});
    withClient(<CostView />);
    await waitFor(() => expect(screen.getAllByRole("alert")).toHaveLength(3));
  });
});

const decision = (id: string, entity: string) => ({
  decision_id: id,
  kind: "gate_block",
  entity_type: "card",
  entity_id: entity,
  outcome: "refused",
  actor: "system",
  reason: `why ${entity}`,
  created_at: "2026-12-25T07:00:00Z",
});

describe("DecisionsView", () => {
  it("lists decisions, pages on, and explains the one picked", async () => {
    GET.mockImplementation((route: string, init: { params: { query: { cursor?: string } } }) =>
      Promise.resolve(
        route === "/v1/decisions/explain"
          ? ok({
              decisions: [{ depth: 0, decision: decision("d1", "C1") }, { depth: 1, decision: decision("d9", "C9") }],
              entities: [{}, {}],
              cost_usd: "0.03",
              truncated: true,
            })
          : init.params.query.cursor
            ? ok({ decisions: [decision("d2", "C2")], next_cursor: null })
            : ok({ decisions: [decision("d1", "C1")], next_cursor: "more" }),
      ),
    );
    withClient(<DecisionsView />);
    fireEvent.click(await screen.findByRole("button", { name: "Show more" }));
    expect(await screen.findByText("why C2")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show more" })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "card:C1" }));
    expect(await screen.findByRole("heading", { name: "Why card:C1" })).toBeInTheDocument();
    expect(screen.getByText(/Decisions: 2, over records: 2. Model calls: \$0.03/)).toHaveTextContent("longer than shown");
    expect(GET).toHaveBeenCalledWith("/v1/decisions/explain", { params: { query: { entity: "card:C1" } } });
  });

  it("asks for type:id when the text is not a record", async () => {
    replies({ "/v1/decisions": ok({ decisions: [], next_cursor: null }) });
    withClient(<DecisionsView />);
    expect(await screen.findByText("No decisions in the last 30 days.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Explain a record"), { target: { value: "C1" } });
    fireEvent.click(screen.getByRole("button", { name: "Explain" }));
    expect(screen.getByRole("alert")).toHaveTextContent("type:id");
  });

  it("names a failure", async () => {
    replies({ "/v1/decisions/explain": ok({ decisions: [], entities: [], cost_usd: "0", truncated: false }) });
    withClient(<DecisionsView />);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Explain a record"), { target: { value: "card:none" } });
    fireEvent.click(screen.getByRole("button", { name: "Explain" }));
    expect(await screen.findByText("Nothing is recorded for this.")).toBeInTheDocument();
  });
});

const run = {
  run_id: "r-1",
  pipeline: "dummy",
  subject: "Mathematics",
  chapter: null,
  state: "running",
  reason: null,
  run_cap_usd: null,
  spent_usd: "0.75",
  started_by: "ops-1",
  created_at: "2026-12-25T07:00:00Z",
  updated_at: "2026-12-25T07:00:00Z",
};

describe("RunsView", () => {
  it("opens a run, pauses it, and shows the server's refusal", async () => {
    let state = "running";
    GET.mockImplementation((route: string) =>
      Promise.resolve(
        route === "/v1/runs"
          ? ok({ runs: [run], next_cursor: null })
          : ok({
              ...run,
              state,
              reason: "cap reached",
              run_cap_usd: "2",
              steps: { succeeded: 3, failed: 1 },
              attention: [{ step_id: "s", step: "l5", entity_id: "K1", state: "failed", attempts: 2, last_error: "timeout" }],
            }),
      ),
    );
    POST.mockImplementationOnce(() => {
      state = "paused";
      return Promise.resolve(ok({}));
    }).mockResolvedValueOnce(refused("run_conflict", 409, "run r-1 is succeeded"));
    withClient(<RunsView />);

    fireEvent.click(await screen.findByRole("button", { name: "Open run r-1" }));
    expect(await screen.findByText("timeout")).toBeInTheDocument();
    expect(screen.getByText(/3 succeeded, 1 failed/)).toHaveTextContent("Spend cap: $2.00");
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    fireEvent.click(await screen.findByRole("button", { name: "Resume" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("run r-1 is succeeded");
    expect(POST.mock.calls.map((c) => c[0] as string)).toEqual(["/v1/runs/{run_id}/pause", "/v1/runs/{run_id}/resume"]);
  });

  it("filters by state and pages on", async () => {
    GET.mockImplementation((_route: string, init: { params: { query: { state?: string; cursor?: string } } }) =>
      Promise.resolve(
        ok(
          init.params.query.state
            ? { runs: [], next_cursor: null }
            : init.params.query.cursor
              ? { runs: [{ ...run, run_id: "r-2" }], next_cursor: null }
              : { runs: [run], next_cursor: "more" },
        ),
      ),
    );
    withClient(<RunsView />);
    fireEvent.click(await screen.findByRole("button", { name: "Show more" }));
    expect(await screen.findByRole("button", { name: "Open run r-2" })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("State"), { target: { value: "budget_hold" } });
    expect(await screen.findByText("No budget hold runs.")).toBeInTheDocument();
  });

  it("names a failure in the list and in a run", async () => {
    replies({ "/v1/runs": ok({ runs: [run], next_cursor: null }) });
    const { unmount } = withClient(<RunsView />);
    fireEvent.click(await screen.findByRole("button", { name: "Open run r-1" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be found");
    unmount();
    replies({});
    withClient(<RunsView />);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});
