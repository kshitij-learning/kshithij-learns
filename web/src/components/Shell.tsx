"use client";

import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";

export function Shell({ title, children }: { title: string; children: ReactNode }) {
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
      <main className="mx-auto max-w-3xl p-4">{children}</main>
    </div>
  );
}
