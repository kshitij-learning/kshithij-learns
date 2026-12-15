import { render, screen } from "@testing-library/react";

import { Guarded } from "@/components/Guarded";
import { Shell } from "@/components/Shell";

const replace = vi.fn();
let path = "/app";
vi.mock("next/navigation", () => ({ usePathname: () => path, useRouter: () => ({ replace }) }));

let auth: { status: string; user: unknown; signOut: () => Promise<void> } = {
  status: "loading",
  user: null,
  signOut: vi.fn(async () => {}),
};
let me: { data?: { roles: string[] }; isError: boolean } = { isError: false };
vi.mock("@/lib/auth", () => ({ useAuth: () => auth }));
vi.mock("@/lib/api", () => ({ useMe: () => me }));

describe("Guarded", () => {
  beforeEach(() => {
    replace.mockClear();
    path = "/app";
    me = { isError: false };
  });

  it("shows loading, and nothing protected, while sign-in is unknown", () => {
    auth = { ...auth, status: "loading" };
    render(<Guarded>secret</Guarded>);
    expect(screen.queryByText("secret")).toBeNull();
    expect(screen.getByText("Loading…")).toBeInTheDocument();
  });

  it("redirects a signed-out visitor to sign in", () => {
    auth = { ...auth, status: "signed-out" };
    render(<Guarded>secret</Guarded>);
    expect(screen.queryByText("secret")).toBeNull();
    expect(replace).toHaveBeenCalledWith("/sign-in?next=%2Fapp");
  });

  it("shows the area to its role", () => {
    auth = { ...auth, status: "signed-in" };
    me = { data: { roles: ["student"] }, isError: false };
    render(<Guarded>secret</Guarded>);
    expect(screen.getByText("secret")).toBeInTheDocument();
    expect(replace).not.toHaveBeenCalled();
  });

  it("sends someone whose roles cannot be read to no-access", () => {
    auth = { ...auth, status: "signed-in" };
    me = { isError: true };
    render(<Guarded>secret</Guarded>);
    expect(replace).toHaveBeenCalledWith("/no-access");
  });
});

describe("Shell", () => {
  it("names the area and the signed-in number, and signs out", () => {
    auth = { status: "signed-in", user: { phoneNumber: "+16505550101" }, signOut: vi.fn(async () => {}) };
    render(<Shell title="Practice">body</Shell>);
    expect(screen.getByRole("img", { name: "Kshitij · Practice" })).toBeInTheDocument();
    expect(screen.getByText("+16505550101")).toBeInTheDocument();
    screen.getByRole("button", { name: "Sign out" }).click();
    expect(auth.signOut).toHaveBeenCalled();
  });
});
