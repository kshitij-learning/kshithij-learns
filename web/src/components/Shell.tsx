"use client";

import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/cn";

/** `wide` for work screens such as the Studio, where the source sits beside the draft. */
export function Shell({ title, children, wide = false }: { title: string; children: ReactNode; wide?: boolean }) {
  const { user, signOut } = useAuth();
  return (
    <div className="min-h-screen bg-bg text-fg">
      <header className="flex items-center justify-between border-b border-border px-4 py-3">
        <span className="font-semibold">Kshitij · {title}</span>
        <span className="flex items-center gap-3 text-sm">
          {user?.phoneNumber && <span className="text-muted-fg">{user.phoneNumber}</span>}
          <Button variant="ghost" onClick={() => void signOut()}>
            Sign out
          </Button>
        </span>
      </header>
      <main className={cn("mx-auto p-4", wide ? "max-w-6xl" : "max-w-3xl")}>{children}</main>
    </div>
  );
}
