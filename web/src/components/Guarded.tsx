"use client";

import { usePathname, useRouter } from "next/navigation";
import { type ReactNode, useEffect } from "react";

import { useMe } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { guard, type Session } from "@/lib/guard";

/** Renders its children only when the guard allows this path for the signed-in roles. */
export function Guarded({ children }: { children: ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const { status } = useAuth();
  const me = useMe();
  const session: Session =
    status === "signed-in"
      ? { status, roles: me.data ? me.data.roles : me.isError ? [] : null }
      : { status };
  const decision = guard(path, session);

  useEffect(() => {
    if (decision.kind === "redirect") router.replace(decision.to);
  }, [decision, router]);

  if (decision.kind !== "allow") {
    return (
      <p className="p-8 text-muted-fg" aria-live="polite">
        Loading…
      </p>
    );
  }
  return <>{children}</>;
}
