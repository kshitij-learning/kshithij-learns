"use client";

import { LogOut } from "lucide-react";
import type { ReactNode } from "react";

import { Brand } from "@/components/Brand";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";
import { cn } from "@/lib/cn";

/** `wide` for work screens such as the Studio, where the source sits beside the draft. */
export function Shell({ title, children, wide = false }: { title: string; children: ReactNode; wide?: boolean }) {
  const { user, signOut } = useAuth();
  return (
    <div className="min-h-screen bg-bg text-fg">
      <header className="sticky top-0 z-30 border-b border-border bg-bg/85 backdrop-blur">
        <div className={cn("mx-auto flex items-center justify-between px-4 py-3", wide ? "max-w-6xl" : "max-w-3xl")}>
          <Brand title={title} />
          <span className="flex items-center gap-2 text-sm">
            {user?.phoneNumber && (
              <span className="hidden rounded-full bg-surface px-3 py-1 font-medium text-muted-fg ring-1 ring-border sm:inline">
                {user.phoneNumber}
              </span>
            )}
            <Button variant="ghost" onClick={() => void signOut()} className="px-3">
              <LogOut aria-hidden="true" className="size-4" />
              Sign out
            </Button>
          </span>
        </div>
      </header>
      <main className={cn("mx-auto px-4 pt-6 pb-24", wide ? "max-w-6xl" : "max-w-3xl")}>{children}</main>
    </div>
  );
}
