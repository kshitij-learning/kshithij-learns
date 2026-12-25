"use client";

import type { LucideIcon } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { cn } from "@/lib/cn";

/** `also`: a path outside `href` that belongs to the same tab. */
export type NavItem = { href: string; label: string; icon: LucideIcon; also?: string };

/** The pill tabs of a work area (Studio, Ops Console). An area's root (`/ops`) is current only
 * on itself; every other tab is current on the pages below it too. */
export function NavTabs({ label, items }: { label: string; items: readonly NavItem[] }) {
  const path = usePathname();
  const current = ({ href, also }: NavItem) => {
    const root = href.lastIndexOf("/") === 0;
    return path === href || (!root && path.startsWith(href)) || (also !== undefined && path.startsWith(also));
  };
  return (
    <nav aria-label={label} className="mb-6 inline-flex max-w-full gap-1 overflow-x-auto rounded-full bg-surface p-1 shadow-card ring-1 ring-border">
      {items.map((i) => (
        <Link
          key={i.href}
          href={i.href}
          aria-current={current(i) ? "page" : undefined}
          className={cn(
            "inline-flex shrink-0 items-center gap-1.5 rounded-full px-4 py-1.5 text-sm font-semibold text-muted-fg transition hover:text-fg",
            current(i) && "bg-primary text-primary-fg hover:text-primary-fg",
          )}
        >
          <i.icon aria-hidden="true" className="size-4" />
          {i.label}
        </Link>
      ))}
    </nav>
  );
}
