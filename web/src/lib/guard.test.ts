import { guard, landing, safeNext, type Session } from "@/lib/guard";

const as = (...roles: string[]): Session => ({ status: "signed-in", roles });

describe("landing", () => {
  it.each([
    [["student"], "/app"],
    [["faculty"], "/studio"],
    [["ops"], "/ops"],
    [["admin"], "/studio"],
    [["student", "faculty"], "/app"],
    [["worker"], "/no-access"],
    [[], "/no-access"],
  ])("%j starts at %s", (roles, home) => expect(landing(roles)).toBe(home));
});

describe("guard", () => {
  it("waits while sign-in or roles are loading", () => {
    expect(guard("/app", { status: "loading" })).toEqual({ kind: "wait" });
    expect(guard("/app", { status: "signed-in", roles: null })).toEqual({ kind: "wait" });
  });

  it("sends a signed-out visitor to sign in, remembering where they were going", () => {
    expect(guard("/app", { status: "signed-out" })).toEqual({ kind: "redirect", to: "/sign-in?next=%2Fapp" });
    expect(guard("/", { status: "signed-out" })).toEqual({ kind: "redirect", to: "/sign-in" });
    expect(guard("/sign-in", { status: "signed-out" })).toEqual({ kind: "allow" });
  });

  it("sends a signed-in person from / and /sign-in to their area", () => {
    expect(guard("/", as("student"))).toEqual({ kind: "redirect", to: "/app" });
    expect(guard("/sign-in", as("faculty"))).toEqual({ kind: "redirect", to: "/studio" });
  });

  it("allows each area only to its roles", () => {
    expect(guard("/app", as("student"))).toEqual({ kind: "allow" });
    expect(guard("/app/report/1", as("student"))).toEqual({ kind: "allow" });
    expect(guard("/studio", as("student"))).toEqual({ kind: "redirect", to: "/app" });
    expect(guard("/ops", as("faculty"))).toEqual({ kind: "redirect", to: "/studio" });
    expect(guard("/ops", as("admin"))).toEqual({ kind: "allow" });
    expect(guard("/studio", as("admin"))).toEqual({ kind: "allow" });
    // B41 decision 4: ops may read the Studio, though they start in the Ops Console.
    expect(guard("/studio/items/x", as("ops"))).toEqual({ kind: "allow" });
    expect(guard("/", as("ops"))).toEqual({ kind: "redirect", to: "/ops" });
    expect(guard("/application", as("faculty"))).toEqual({ kind: "allow" }); // not under /app
  });

  it("shows no-access only to someone with no role", () => {
    expect(guard("/app", as())).toEqual({ kind: "redirect", to: "/no-access" });
    expect(guard("/no-access", as())).toEqual({ kind: "allow" });
    expect(guard("/no-access", as("student"))).toEqual({ kind: "redirect", to: "/app" });
  });
});

describe("safeNext", () => {
  it("keeps only paths on this site", () => {
    expect(safeNext("/app")).toBe("/app");
    expect(safeNext("//evil.example")).toBeNull();
    expect(safeNext("https://evil.example")).toBeNull();
    expect(safeNext(null)).toBeNull();
  });
});
