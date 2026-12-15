import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";

import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useMe } from "@/lib/api";

let auth = { status: "signed-in", user: { uid: "u1" }, token: async () => "id-token" as string | null };
vi.mock("@/lib/auth", () => ({ useAuth: () => auth }));

function wrap(children: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function Who() {
  const me = useMe();
  return <p>{me.isError ? "error" : me.data ? me.data.roles.join(",") : me.fetchStatus}</p>;
}

describe("useMe", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("reads /v1/me through the proxy with the token", async () => {
    const fetchMock = vi.fn(async (..._args: unknown[]) =>
      Response.json({ user_id: "u1", roles: ["student"], student_id: null }),
    );
    vi.stubGlobal("fetch", fetchMock);
    render(wrap(<Who />));
    await waitFor(() => expect(screen.getByText("student")).toBeInTheDocument());
    expect((fetchMock.mock.calls[0]?.[0] as Request).headers.get("authorization")).toBe("Bearer id-token");
  });

  it("fails when the API refuses", async () => {
    vi.stubGlobal("fetch", vi.fn(async (..._args: unknown[]) => new Response("{}", { status: 401 })));
    render(wrap(<Who />));
    await waitFor(() => expect(screen.getByText("error")).toBeInTheDocument());
  });

  it("does not ask while signed out", () => {
    auth = { ...auth, status: "signed-out" };
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    render(wrap(<Who />));
    expect(screen.getByText("idle")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("ui", () => {
  it("renders the card and input with their tokens", () => {
    render(
      <Card data-testid="card">
        <Input aria-label="phone" className="extra" />
      </Card>,
    );
    expect(screen.getByTestId("card")).toHaveClass("border-border");
    expect(screen.getByLabelText("phone")).toHaveClass("extra", "border-border-strong");
  });
});
