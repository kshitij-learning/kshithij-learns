import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";

import { TutorProvider, useTutor } from "./TutorContext";
import { TutorPanel } from "./TutorPanel";

const GET = vi.fn();
vi.mock("@/lib/api", () => ({ useApi: () => ({ GET }) }));
let online = true;
vi.mock("@/lib/online", () => ({ useOnline: () => online }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { uid: "u1" }, token: async () => "tok" }) }));
vi.mock("next/link", () => ({
  default: ({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) => (
    <a href={href} className={className}>
      {children}
    </a>
  ),
}));

const sse = (event: string, data: object) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
function stream(text: string): Response {
  return new Response(new TextEncoder().encode(text), { status: 200 });
}

function Opener({ prefill }: { prefill?: string }) {
  const { open } = useTutor();
  return <button onClick={() => open(prefill)}>open</button>;
}

function mount(prefill?: string) {
  render(
    <TutorProvider>
      <Opener prefill={prefill} />
      <TutorPanel />
    </TutorProvider>,
  );
  fireEvent.click(screen.getByText("open"));
}

function ask(text: string) {
  fireEvent.change(screen.getByLabelText("Your question"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
}

beforeEach(() => {
  online = true;
  GET.mockReset();
  window.sessionStorage.clear();
  vi.unstubAllGlobals();
});

describe("TutorPanel", () => {
  it("streams progress, then the answer with its maths and a chip to the report card", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (..._args: unknown[]) =>
        stream(
          sse("conversation", { conversation_id: "c1" }) +
            sse("progress", { tool: "get_report_card", label: "Opening your report card" }) +
            sse("answer", { text: "The base $0.5$ is below 1. " }) +
            sse("answer", { text: "So the inequality flips." }) +
            sse("citations", { ids: ["answer:7"] }) +
            sse("done", { outcome: "answered", message_id: 3 }),
        ),
      ),
    );
    mount();
    expect(screen.getByRole("dialog", { name: "Tutor" })).toBeInTheDocument();
    ask("Why was I wrong?");

    await waitFor(() => expect(screen.getByText(/So the inequality flips/)).toBeInTheDocument());
    expect(screen.getByText("Why was I wrong?")).toBeInTheDocument();
    expect(screen.getByTestId("tutor-turn").querySelector(".katex")).not.toBeNull();
    expect(screen.getByRole("link", { name: "Your answer" })).toHaveAttribute("href", "/app/report/7");
    expect(window.sessionStorage.getItem("kshitij.tutor.u1")).toBe("c1");
  });

  it("shows the cap's note, and a refusal plainly without resending", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) =>
      stream(sse("answer", { text: "You've reached today's limit." }) + sse("done", { outcome: "limit", message_id: 4 })),
    );
    vi.stubGlobal("fetch", fetchMock);
    mount();
    ask("again");
    expect(await screen.findByText("You've reached today's limit.")).toBeInTheDocument();
    expect(screen.getByTestId("tutor-turn")).toHaveAttribute("data-outcome", "limit");

    fetchMock.mockImplementation(async () => Response.json({ code: "tutor_busy" }, { status: 409 }));
    ask("once more");
    expect(await screen.findByRole("alert")).toHaveTextContent("Wait for the tutor's reply");
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("reports a stream that ended without a reply, and a server error event", async () => {
    vi.stubGlobal("fetch", vi.fn(async (..._args: unknown[]) => stream(sse("conversation", { conversation_id: "c" }))));
    mount();
    ask("hello");
    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong");

    vi.stubGlobal(
      "fetch",
      vi.fn(async (..._args: unknown[]) => stream(sse("error", { code: "not_found", message: "No such conversation." }))),
    );
    ask("hello again");
    await waitFor(() => expect(screen.getAllByRole("alert")[1]).toHaveTextContent("No such conversation."));
  });

  it("restores the session's conversation, starts afresh, and takes a suggested question", async () => {
    window.sessionStorage.setItem("kshitij.tutor.u1", "c9");
    GET.mockResolvedValue({
      data: {
        conversation_id: "c9",
        messages: [
          { message_id: 1, role: "student", text: "Earlier question", citations: [], outcome: null, created_at: "" },
          { message_id: 2, role: "tutor", text: "Earlier answer", citations: ["gap:X"], outcome: "answered", created_at: "" },
        ],
      },
    });
    mount("Why was my answer 7 wrong?");

    expect(await screen.findByText("Earlier answer")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Your gaps" })).toHaveAttribute("href", "/app/progress");
    expect(screen.getByLabelText("Your question")).toHaveValue("Why was my answer 7 wrong?");

    fireEvent.click(screen.getByRole("button", { name: "New conversation" }));
    expect(screen.queryByText("Earlier answer")).toBeNull();
    expect(window.sessionStorage.getItem("kshitij.tutor.u1")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Close the tutor" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("cannot send offline or empty, and sends on Enter", async () => {
    online = false;
    mount();
    expect(screen.getByLabelText("Your question")).toBeDisabled();
    expect(screen.getByPlaceholderText("You're offline")).toBeInTheDocument();
  });

  it("sends on Enter but not Shift+Enter", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) => stream(sse("done", { outcome: "declined", message_id: 1 })));
    vi.stubGlobal("fetch", fetchMock);
    mount();
    const box = screen.getByLabelText("Your question");
    fireEvent.change(box, { target: { value: "hi" } });
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
    expect(fetchMock).not.toHaveBeenCalled();
    await act(async () => {
      fireEvent.keyDown(box, { key: "Enter" });
    });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
  });
});
