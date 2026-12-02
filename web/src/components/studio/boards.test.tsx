import { act, fireEvent, render, screen } from "@testing-library/react";

import { layerColumns, ManifestBoard } from "./ManifestBoard";
import { age, percent, StatsView } from "./StatsView";
import { StudioShell } from "./StudioShell";
import { ok, refused, withClient } from "./testkit";

const GET = vi.fn();
let roles = ["faculty"];
vi.mock("@/lib/api", () => ({ useApi: () => ({ GET }), useMe: () => ({ data: { roles } }) }));
vi.mock("next/navigation", () => ({ usePathname: () => "/studio/items/x" }));
vi.mock("@/components/Guarded", () => ({ Guarded: ({ children }: { children: React.ReactNode }) => <>{children}</> }));
vi.mock("@/components/Shell", () => ({
  Shell: ({ children, title }: { children: React.ReactNode; title: string }) => (
    <div>
      <h1>{title}</h1>
      {children}
    </div>
  ),
}));
vi.mock("@/lib/online", () => ({ useOnline: () => true }));

beforeEach(() => {
  GET.mockReset();
  roles = ["faculty"];
});

const node = (id: string, layers: Record<string, string> | null) => ({
  concept_id: id,
  subject: "Mathematics",
  chapter: "Functions",
  topic_group: "Domain",
  position: 1,
  layers,
});

describe("ManifestBoard", () => {
  it("shows each node's state per layer and the subject's lock", async () => {
    GET.mockResolvedValue(
      ok({
        nodes: [node("K1", { L2: "staged", L1: "approved" }), node("K2", {})],
        locks: { Mathematics: { subject: "Mathematics", locked_at: "x", locked_by: "admin-1", nodes: 2 } },
        next_cursor: "more",
      }),
    );
    withClient(<ManifestBoard />);

    const table = await screen.findByRole("table");
    expect([...table.querySelectorAll("thead th")].map((th) => th.textContent)).toEqual(["Concept", "Chapter · group", "L1", "L2"]);
    expect(screen.getByRole("row", { name: /K1/ })).toHaveTextContent("approvedstaged");
    expect(screen.getByRole("row", { name: /K2/ })).toHaveTextContent("––");
    expect(screen.getByText("Mathematics: locked by admin-1, 2 nodes")).toBeInTheDocument();
    expect(screen.getByText("Showing the first 500 nodes.")).toBeInTheDocument();
    const [, init] = GET.mock.calls[0] as [string, { params: { query: object } }];
    expect(init.params.query).toEqual({ layers: true, limit: 500 });
  });

  it("says the manifest is empty until the concept graph fills it", async () => {
    GET.mockResolvedValue(ok({ nodes: [], locks: {}, next_cursor: null }));
    withClient(<ManifestBoard />);
    expect(await screen.findByText(/No concept nodes in the manifest yet/)).toBeInTheDocument();
  });

  it("names a failure", async () => {
    GET.mockResolvedValue(refused("forbidden", 403));
    withClient(<ManifestBoard />);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("orders the layer columns", () => {
    expect(layerColumns([node("a", { L5: "x" }), node("b", { L1: "y", L5: "z" }), node("c", null)])).toEqual(["L1", "L5"]);
  });
});

describe("StatsView", () => {
  it("shows the queue and the reviewers", async () => {
    GET.mockResolvedValue(
      ok({
        window_from: "2026-11-03",
        window_to: "2026-12-02",
        queue: [
          {
            kind: "demo_review",
            subject: "Mathematics",
            layer: null,
            pending: 6,
            approved: 1,
            edited: 1,
            rejected: 0,
            oldest_pending_seconds: 7200,
            median_pending_seconds: 90,
            approve_rate: "0.5",
            edit_rate: "0.5",
            reject_rate: "0",
            rejected_by_code: { duplicate: 1 },
          },
        ],
        reviewers: [
          { actor: "demo-admin", actions: 2, approved: 1, edited: 1, rejected: 0, active_hours: 1, actions_per_active_hour: "2" },
        ],
      }),
    );
    withClient(<StatsView />);

    expect(await screen.findByRole("row", { name: /demo_review/ })).toHaveTextContent("62h1m1 (50%)1 (50%)0 (0%)duplicate 1");
    expect(screen.getByRole("row", { name: /demo-admin/ })).toHaveTextContent("2.0");
    expect(screen.getByText("Reviewers, 2026-11-03 to 2026-12-02")).toBeInTheDocument();
  });

  it("says when nothing is staged or reviewed", async () => {
    GET.mockResolvedValue(ok({ window_from: "a", window_to: "b", queue: [], reviewers: [] }));
    withClient(<StatsView />);
    expect(await screen.findByText("Nothing has been staged for review yet.")).toBeInTheDocument();
    expect(screen.getByText("No reviews in this window.")).toBeInTheDocument();
  });

  it("names a failure", async () => {
    GET.mockResolvedValue(refused("forbidden", 403));
    withClient(<StatsView />);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });

  it("formats rates and ages", () => {
    expect([percent(null), percent("0.333"), percent(1)]).toEqual(["–", "33%", "100%"]);
    expect([age(null), age(45), age(720), age(10800), age(172800)]).toEqual(["–", "45s", "12m", "3h", "2d"]);
  });
});

describe("StudioShell", () => {
  it("marks the queue in the nav on an item's page and opens the shortcut help with ?", () => {
    render(<StudioShell>page</StudioShell>);
    expect(screen.getByRole("link", { name: "Review queue" })).toHaveAttribute("aria-current", "page");
    expect(screen.queryByText(/need the faculty role/)).not.toBeInTheDocument();

    act(() => void fireEvent.keyDown(window, { key: "?" }));
    const help = screen.getByRole("dialog", { name: "Keyboard shortcuts" });
    expect(help).toHaveTextContent("Approve");
    act(() => void fireEvent.keyDown(window, { key: "Escape" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Shortcuts (?)" }));
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("tells someone without the faculty role that the Studio is read-only for them", () => {
    roles = ["ops"];
    render(<StudioShell>page</StudioShell>);
    expect(screen.getByText(/need the faculty role/)).toBeInTheDocument();
  });
});
