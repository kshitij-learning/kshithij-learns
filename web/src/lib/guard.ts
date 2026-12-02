// Which screen a signed-in person may see (baseline §13: three route groups, role-gated).
// The API checks every request again; this only decides what to show.

export type Session =
  | { status: "loading" }
  | { status: "signed-out" }
  | { status: "signed-in"; roles: readonly string[] | null }; // null while /v1/me loads

export type Decision = { kind: "wait" } | { kind: "allow" } | { kind: "redirect"; to: string };

// Who may open each area. Ops may read the Studio's queue (B41 decision 4); the API refuses
// their actions anyway.
const AREAS: Record<string, readonly string[]> = {
  "/app": ["student"],
  "/studio": ["faculty", "admin", "ops"],
  "/ops": ["ops", "admin"],
};
// Where each role starts, in this order: ops start in the Ops Console, not the Studio.
const HOMES: readonly [string, readonly string[]][] = [
  ["/app", ["student"]],
  ["/studio", ["faculty", "admin"]],
  ["/ops", ["ops"]],
];

/** Where someone with these roles starts: the first area they may enter. */
export function landing(roles: readonly string[]): string {
  for (const [home, allowed] of HOMES) {
    if (allowed.some((r) => roles.includes(r))) return home;
  }
  return "/no-access";
}

function area(path: string): string | undefined {
  return Object.keys(AREAS).find((a) => path === a || path.startsWith(`${a}/`));
}

export function guard(path: string, session: Session): Decision {
  if (session.status === "loading") return { kind: "wait" };
  if (session.status === "signed-out") {
    if (path === "/sign-in") return { kind: "allow" };
    const next = path === "/" ? "" : `?next=${encodeURIComponent(path)}`;
    return { kind: "redirect", to: `/sign-in${next}` };
  }
  if (session.roles === null) return { kind: "wait" };
  const home = landing(session.roles);
  if (path === "/" || path === "/sign-in") return { kind: "redirect", to: home };
  if (path === "/no-access") return home === "/no-access" ? { kind: "allow" } : { kind: "redirect", to: home };
  const gated = area(path);
  if (gated === undefined) return { kind: "allow" };
  const allowed = AREAS[gated] ?? [];
  return allowed.some((r) => session.roles?.includes(r)) ? { kind: "allow" } : { kind: "redirect", to: home };
}

/** A `next` value from the sign-in URL, only if it is a path on this site. */
export function safeNext(next: string | null): string | null {
  return next && next.startsWith("/") && !next.startsWith("//") ? next : null;
}
