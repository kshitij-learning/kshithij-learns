import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";

import { QueueView, summary } from "./QueueView";
import { detail, ok, refused, withClient } from "./testkit";

const GET = vi.fn();
const POST = vi.fn();
let roles = ["faculty"];
vi.mock("@/lib/api", () => ({ useApi: () => ({ GET, POST }), useMe: () => ({ data: { roles } }) }));
const push = vi.fn();
const replace = vi.fn();
let search = "";
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  useSearchParams: () => new URLSearchParams(search),
}));
vi.mock("next/link", () => ({
  default: ({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) => (
    <a href={href} className={className}>
      {children}
    </a>
  ),
}));

const a = detail({ item_id: "a", entity_id: "FIX_Q01:A", flags: [], draft: { statement: "First $x$" } });
const b = detail({ item_id: "b", entity_id: "FIX_Q08:B" });
const c = detail({ item_id: "c", entity_id: "FIX_Q02:A", flags: [], draft: { text: "Third" }, version: 3 });

const press = (key: string) => act(() => void fireEvent.keyDown(window, { key }));

beforeEach(() => {
  GET.mockReset();
  POST.mockReset();
  push.mockReset();
  replace.mockReset();
  roles = ["faculty"];
  search = "";
  GET.mockResolvedValue(ok({ items: [a, b, c], next_cursor: null }));
});

describe("QueueView", () => {
  it("lists the pending queue with each draft's summary and flags", async () => {
    withClient(<QueueView />);
    const rows = await screen.findAllByTestId("review-row");

    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveAttribute("aria-current", "true");
    expect(rows[0]?.querySelector("[data-math]")).not.toBeNull();
    expect(rows[1]).toHaveTextContent("Flagged: The draft has no why_held");
    const [, init] = GET.mock.calls[0] as [string, { params: { query: object } }];
    expect(init.params.query).toEqual({ state: "pending", limit: 200 });
  });

  it("leaves out an item whose state no longer matches the filter", async () => {
    GET.mockResolvedValue(ok({ items: [a, { ...b, state: "approved" }, c], next_cursor: null }));
    withClient(<QueueView />);
    expect(await screen.findAllByTestId("review-row")).toHaveLength(2);
    expect(screen.queryByText("FIX_Q08:B")).not.toBeInTheDocument();
  });

  it("moves with j and k, selects with x and opens with Enter", async () => {
    withClient(<QueueView />);
    const rows = await screen.findAllByTestId("review-row");

    press("j");
    press("j");
    press("j"); // stays on the last row
    press("k");
    expect(rows[1]).toHaveAttribute("aria-current", "true");
    press("x");
    expect(screen.getByLabelText("Select FIX_Q08:B")).toBeChecked();
    expect(screen.getByText("1 selected")).toBeInTheDocument();
    press("Enter");
    expect(push).toHaveBeenCalledWith("/studio/items/b");
  });

  it("approves the selected items in one request and reports each refusal", async () => {
    POST.mockResolvedValue(
      ok({
        done: 1,
        refused: 1,
        results: [
          { item_id: "a", ok: true, item: a, code: null, detail: null },
          { item_id: "c", ok: false, item: null, code: "review_conflict", detail: "item c is at version 4, not 3" },
        ],
      }),
    );
    withClient(<QueueView />);
    await screen.findAllByTestId("review-row");
    fireEvent.click(screen.getByLabelText("Select FIX_Q01:A"));
    fireEvent.click(screen.getByLabelText("Select FIX_Q02:A"));

    fireEvent.click(screen.getByRole("button", { name: "Approve selected" }));

    const result = await screen.findByRole("status");
    expect(result).toHaveTextContent("1 decided, 1 refused");
    expect(result).toHaveTextContent("item c is at version 4, not 3");
    const [path, init] = POST.mock.calls[0] as [string, { body: object }];
    expect(path).toBe("/v1/review/items/bulk");
    expect(init.body).toEqual({
      action: "approve",
      items: [
        { item_id: "a", version: 1 },
        { item_id: "c", version: 3 },
      ],
    });
    await waitFor(() => expect(screen.queryByText(/selected$/)).not.toBeInTheDocument());
  });

  it("rejects the selected items with a code and a reason", async () => {
    POST.mockResolvedValue(ok({ done: 1, refused: 0, results: [{ item_id: "a", ok: true, item: a, code: null, detail: null }] }));
    withClient(<QueueView />);
    await screen.findAllByTestId("review-row");
    fireEvent.click(screen.getByLabelText("Select FIX_Q01:A"));
    fireEvent.click(screen.getByRole("button", { name: "Reject selected…" }));
    const form = screen.getByRole("form", { name: "Reject" });
    fireEvent.change(within(form).getByLabelText("Reason code"), { target: { value: "off_syllabus" } });
    fireEvent.change(within(form).getByLabelText("Reason"), { target: { value: "Not in JEE 2026" } });
    fireEvent.click(within(form).getByRole("button", { name: "Reject" }));

    await waitFor(() => expect(POST).toHaveBeenCalled());
    const [, init] = POST.mock.calls[0] as [string, { body: object }];
    expect(init.body).toEqual({
      action: "reject",
      items: [{ item_id: "a", version: 1 }],
      reason: "Not in JEE 2026",
      reason_code: "off_syllabus",
    });
  });

  it("shows a bulk request the server refused outright", async () => {
    POST.mockResolvedValue(refused("forbidden", 403));
    withClient(<QueueView />);
    await screen.findAllByTestId("review-row");
    fireEvent.click(screen.getByLabelText("Select FIX_Q01:A"));
    fireEvent.click(screen.getByRole("button", { name: "Approve selected" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Only faculty can approve, edit or reject.");
  });

  it("keeps the filters in the URL and sends them to the API", async () => {
    search = "state=rejected&kind=demo_review&concept=FIX.MAT.FUNC.DOMAIN";
    GET.mockResolvedValue(ok({ items: [], next_cursor: "more" }));
    withClient(<QueueView />);

    expect(await screen.findByText("Nothing rejected matches these filters.")).toBeInTheDocument();
    const [, init] = GET.mock.calls[0] as [string, { params: { query: object } }];
    expect(init.params.query).toEqual({
      state: "rejected",
      limit: 200,
      kind: "demo_review",
      concept_id: "FIX.MAT.FUNC.DOMAIN",
    });
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "all" } });
    expect(replace).toHaveBeenLastCalledWith("/studio?state=all&kind=demo_review&concept=FIX.MAT.FUNC.DOMAIN");
    fireEvent.change(screen.getByLabelText("Layer"), { target: { value: "L5" } });
    fireEvent.change(screen.getByLabelText("Concept"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Filter" }));
    expect(replace).toHaveBeenLastCalledWith("/studio?state=all&kind=demo_review&layer=L5");
  });

  it("offers no selection to someone who may only read", async () => {
    roles = ["ops"];
    withClient(<QueueView />);
    await screen.findAllByTestId("review-row");
    press("x");
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve selected" })).not.toBeInTheDocument();
  });

  it("names the queue's failure", async () => {
    GET.mockResolvedValue(refused("forbidden", 403));
    withClient(<QueueView />);
    expect(await screen.findByRole("alert")).toHaveTextContent("This account can't open that.");
  });
});

describe("summary", () => {
  it("uses the draft's statement or text, else the entity id", () => {
    expect(summary(a)).toBe("First $x$");
    expect(summary(c)).toBe("Third");
    expect(summary(detail({ draft: { n: 1 } }))).toBe("FIX_Q08:B");
  });
});
