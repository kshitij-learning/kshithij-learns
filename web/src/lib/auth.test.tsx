import { act, render, screen } from "@testing-library/react";
import type { Auth, User } from "firebase/auth";

import { AuthProvider, useAuth } from "@/lib/auth";
import { publicConfig } from "@/lib/config";

const listeners: ((user: User | null) => void)[] = [];
const signOut = vi.fn(async () => {});
vi.mock("firebase/auth", () => ({
  onIdTokenChanged: (_auth: Auth, next: (user: User | null) => void) => {
    listeners.push(next);
    return () => {};
  },
  signOut: (...args: unknown[]) => signOut(...(args as [])),
}));

function Probe() {
  const { status, user, token } = useAuth();
  return (
    <p>
      {status} {user?.uid ?? "-"}{" "}
      <button onClick={async () => document.body.setAttribute("data-token", String(await token()))}>t</button>
    </p>
  );
}

const config = publicConfig({});
const fakeAuth = {} as Auth;

describe("AuthProvider", () => {
  beforeEach(() => listeners.splice(0));

  it("is loading until Identity Platform reports, then signed in or out", async () => {
    render(
      <AuthProvider config={config} auth={fakeAuth}>
        <Probe />
      </AuthProvider>,
    );
    expect(screen.getByText(/loading/)).toBeInTheDocument();

    const user = { uid: "u1", getIdToken: async () => "id-token" } as unknown as User;
    act(() => listeners[0]?.(user));
    expect(screen.getByText(/signed-in u1/)).toBeInTheDocument();
    await act(async () => screen.getByText("t").click());
    expect(document.body.getAttribute("data-token")).toBe("id-token");

    act(() => listeners[0]?.(null));
    expect(screen.getByText(/signed-out -/)).toBeInTheDocument();
    await act(async () => screen.getByText("t").click());
    expect(document.body.getAttribute("data-token")).toBe("null");
  });

  it("is signed out when sign-in is not configured", () => {
    render(
      <AuthProvider config={config} auth={null}>
        <Probe />
      </AuthProvider>,
    );
    expect(screen.getByText(/signed-out/)).toBeInTheDocument();
  });

  it("signs out through the SDK", async () => {
    function Out() {
      const { signOut: out } = useAuth();
      return <button onClick={() => void out()}>out</button>;
    }
    render(
      <AuthProvider config={config} auth={fakeAuth}>
        <Out />
      </AuthProvider>,
    );
    await act(async () => screen.getByText("out").click());
    expect(signOut).toHaveBeenCalledWith(fakeAuth);
  });

  it("refuses use outside the provider", () => {
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() => render(<Probe />)).toThrow("useAuth outside AuthProvider");
    quiet.mockRestore();
  });
});
