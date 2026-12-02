import { act, fireEvent, screen, waitFor } from "@testing-library/react";

import { RecordView } from "./RecordView";
import { detail, ok, refused, withClient } from "./testkit";

const GET = vi.fn();
const POST = vi.fn();
let roles = ["faculty"];
vi.mock("@/lib/api", () => ({ useApi: () => ({ GET, POST }), useMe: () => ({ data: { roles } }) }));
const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }) }));
vi.mock("next/link", () => ({
  default: ({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) => (
    <a href={href} className={className}>
      {children}
    </a>
  ),
}));

const item = detail();
const other = detail({ item_id: "22222222-2222-2222-2222-222222222222", entity_id: "FIX_Q01:A" });

function serve(current = item) {
  GET.mockImplementation(async (path: string) =>
    path === "/v1/review/items/{item_id}" ? ok(current) : ok({ items: [current, other], next_cursor: null }),
  );
}

const press = (key: string) => act(() => void fireEvent.keyDown(window, { key }));

beforeEach(() => {
  GET.mockReset();
  POST.mockReset();
  push.mockReset();
  roles = ["faculty"];
});

describe("RecordView", () => {
  it("puts the source beside the draft, with the option under review marked and the flag shown", async () => {
    serve();
    withClient(<RecordView id={item.item_id} />);

    expect(await screen.findByRole("heading", { name: "FIX_Q08:B" })).toBeInTheDocument();
    const source = screen.getByRole("region", { name: "Source" });
    expect(source.querySelector('[data-highlight="true"]')).toHaveTextContent(/B\..*Under review/);
    expect(source.querySelectorAll("[data-math]").length).toBeGreaterThan(0); // KaTeX
    expect(screen.getByRole("list", { name: "Flags" })).toHaveTextContent("no why_held");
    expect(screen.getByRole("region", { name: "Draft" })).toHaveTextContent("(empty)");
  });

  it("shows an approval at once and rolls it back with the server's reason when refused", async () => {
    serve();
    let answer: (v: unknown) => void = () => {};
    POST.mockReturnValue(new Promise((r) => (answer = r)));
    const { client } = withClient(<RecordView id={item.item_id} />);
    await screen.findByRole("heading", { name: "FIX_Q08:B" });
    await screen.findByRole("button", { name: "Next pending item (n)" }); // the queue has loaded
    const queued = () =>
      (client.getQueryData(["review-items", { state: "pending" }]) as { items: { item_id: string; state: string }[] }).items.find(
        (i) => i.item_id === item.item_id,
      )?.state;
    GET.mockReturnValue(new Promise(() => {})); // no refetch lands while the action is in flight

    press("a");

    expect(await screen.findByRole("status")).toHaveTextContent("Approved… saving");
    expect(queued()).toBe("approved"); // the queue shows the decision at once
    const [path, init] = POST.mock.calls[0] as [string, { body: object; params: { header: Record<string, string> } }];
    expect(path).toBe("/v1/review/items/{item_id}/approve");
    expect(init.body).toEqual({ version: 1 });
    expect(init.params.header["idempotency-key"]).toMatch(/^[0-9a-f-]{36}$/);

    answer(refused("invalid_review", 422, "why_held: a non-empty string is required"));

    expect(await screen.findByRole("alert")).toHaveTextContent("Not saved: why_held: a non-empty string is required");
    expect(screen.getByRole("button", { name: "Approve (a)" })).toBeEnabled(); // back to pending
    expect(queued()).toBe("pending"); // and so is the queue
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("edits a field, previews its maths, and saves the changed draft", async () => {
    serve();
    POST.mockResolvedValue(ok({ ...item, state: "edited" }));
    withClient(<RecordView id={item.item_id} />);
    await screen.findByRole("heading", { name: "FIX_Q08:B" });

    press("e");
    const save = screen.getByRole("button", { name: "Save and approve" });
    expect(save).toBeDisabled(); // nothing changed yet
    fireEvent.change(screen.getByLabelText("why_held"), { target: { value: "It looks like $x > 0$ always" } });
    expect(screen.getByLabelText("why_held preview").querySelector("[data-math]")).not.toBeNull();
    fireEvent.click(save);

    await waitFor(() => expect(POST).toHaveBeenCalled());
    const [path, init] = POST.mock.calls[0] as [string, { body: { payload: object; version: number } }];
    expect(path).toBe("/v1/review/items/{item_id}/edit");
    expect(init.body).toEqual({ version: 1, payload: { statement: "Uses $x > 0$", why_held: "It looks like $x > 0$ always" } });
  });

  it("edits the whole draft as JSON, and Escape leaves the edit", async () => {
    serve();
    withClient(<RecordView id={item.item_id} />);
    await screen.findByRole("heading", { name: "FIX_Q08:B" });

    press("e");
    fireEvent.click(screen.getByRole("button", { name: "Edit as JSON" }));
    const raw = screen.getByLabelText("Draft as JSON");
    fireEvent.change(raw, { target: { value: "{" } });
    expect(screen.getByRole("alert")).toHaveTextContent("This is not valid JSON");
    fireEvent.change(raw, { target: { value: '{"statement": "s", "why_held": "w"}' } });
    fireEvent.click(screen.getByRole("button", { name: "Edit as fields" }));
    expect(screen.getByLabelText("why_held")).toHaveValue("w");

    press("Escape");
    expect(screen.queryByRole("form", { name: "Edit draft" })).not.toBeInTheDocument();
    expect(POST).not.toHaveBeenCalled();
  });

  it("rejects only with a code and a reason", async () => {
    serve();
    POST.mockResolvedValue(ok({ ...item, state: "rejected" }));
    withClient(<RecordView id={item.item_id} />);
    await screen.findByRole("heading", { name: "FIX_Q08:B" });

    press("r");
    const reject = screen.getByRole("button", { name: "Reject" });
    expect(reject).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Reason code"), { target: { value: "duplicate" } });
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: " Same as Q01 A " } });
    fireEvent.click(reject);

    await waitFor(() => expect(POST).toHaveBeenCalled());
    const [path, init] = POST.mock.calls[0] as [string, { body: object }];
    expect(path).toBe("/v1/review/items/{item_id}/reject");
    expect(init.body).toEqual({ version: 1, reason: "Same as Q01 A", reason_code: "duplicate" });
  });

  it("goes to the next pending item with n, and back to the queue with u", async () => {
    serve();
    withClient(<RecordView id={item.item_id} />);
    await screen.findByRole("heading", { name: "FIX_Q08:B" });
    await screen.findByRole("button", { name: "Next pending item (n)" });

    press("n");
    press("u");

    expect(push.mock.calls).toEqual([[`/studio/items/${other.item_id}`], ["/studio"]]);
  });

  it("is read-only for ops, and shows a decided item's edit and history", async () => {
    roles = ["ops"];
    serve(
      detail({
        state: "edited",
        final: { statement: "Uses $x > 0$", why_held: "w" },
        decided_by: "demo-admin",
        actions: [
          {
            action_id: "a1",
            action: "edit",
            version: 1,
            actor: "demo-admin",
            diff: [{ op: "replace", path: "/why_held", value: "w" }],
            reason: null,
            reason_code: null,
            created_at: "2026-12-02T10:05:00Z",
          },
        ],
      }),
    );
    withClient(<RecordView id={item.item_id} />);

    expect(await screen.findByText("Read only.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve (a)" })).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "As approved" })).toHaveTextContent("w");
    expect(screen.getByRole("region", { name: "History" })).toHaveTextContent("edit by demo-admin on version 1");
    press("a");
    expect(POST).not.toHaveBeenCalled();
  });

  it("names a missing item", async () => {
    GET.mockResolvedValue(refused("not_found", 404));
    withClient(<RecordView id="nope" />);
    expect(await screen.findByRole("alert")).toHaveTextContent("That could not be found.");
  });
});
