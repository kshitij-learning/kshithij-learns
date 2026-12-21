"use client";

import { BarChart3, BookOpen, FileText, Inbox, Keyboard, Network } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useMemo, useState } from "react";

import { Guarded } from "@/components/Guarded";
import { Shell } from "@/components/Shell";
import { OfflineBanner } from "@/components/student/States";
import { cn } from "@/lib/cn";
import { SHORTCUTS } from "@/lib/studio";

import { useCanAct, useShortcuts } from "./hooks";

const NAV = [
  { href: "/studio", label: "Review queue", icon: Inbox },
  { href: "/studio/manifest", label: "Manifest", icon: Network },
  { href: "/studio/stats", label: "Stats", icon: BarChart3 },
  { href: "/studio/papers", label: "Papers", icon: FileText },
  { href: "/studio/chapters", label: "Chapters", icon: BookOpen },
];

function Nav() {
  const path = usePathname();
  const current = (href: string) =>
    href === "/studio" ? path === "/studio" || path.startsWith("/studio/items") : path.startsWith(href);
  return (
    <nav aria-label="Studio" className="mb-6 inline-flex max-w-full gap-1 overflow-x-auto rounded-full bg-surface p-1 shadow-card ring-1 ring-border">
      {NAV.map((i) => (
        <Link
          key={i.href}
          href={i.href}
          aria-current={current(i.href) ? "page" : undefined}
          className={cn(
            "inline-flex shrink-0 items-center gap-1.5 rounded-full px-4 py-1.5 text-sm font-semibold text-muted-fg transition hover:text-fg",
            current(i.href) && "bg-primary text-primary-fg hover:text-primary-fg",
          )}
        >
          <i.icon aria-hidden="true" className="size-4" />
          {i.label}
        </Link>
      ))}
    </nav>
  );
}

export function ShortcutHelp({ onClose }: { onClose: () => void }) {
  return (
    <div role="dialog" aria-modal="true" aria-label="Keyboard shortcuts" className="fixed inset-0 z-50 flex items-center justify-center bg-[#1e1b3a]/50 p-4 backdrop-blur-sm">
      <div className="animate-rise w-full max-w-md rounded-3xl border border-border bg-surface p-6 shadow-pop">
        <h2 className="mb-4 text-lg font-extrabold">Keyboard shortcuts</h2>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          {SHORTCUTS.map((s) => (
            <div key={s.keys} className="contents">
              <dt>
                <kbd className="rounded-md border border-border-strong bg-primary-soft px-1.5 py-0.5 font-mono text-xs font-bold text-primary-soft-fg">{s.keys}</kbd>
              </dt>
              <dd className="text-muted-fg">
                {s.what}
                {s.where !== "both" && <span className="sr-only"> ({s.where === "queue" ? "queue" : "item"})</span>}
              </dd>
            </div>
          ))}
        </dl>
        <p className="mt-3 text-xs text-muted-fg">Shortcuts are off while you type in a field.</p>
        <button type="button" autoFocus onClick={onClose} className="mt-5 rounded-full bg-primary-soft px-4 py-1.5 text-sm font-bold text-primary-soft-fg hover:bg-primary-soft/70">
          Close
        </button>
      </div>
    </div>
  );
}

function Frame({ children }: { children: ReactNode }) {
  const [help, setHelp] = useState(false);
  const canAct = useCanAct();
  const keys = useMemo(() => ({ "?": () => setHelp((h) => !h), Escape: () => setHelp(false) }), []);
  useShortcuts(keys);
  return (
    <>
      <OfflineBanner />
      <Shell title="Faculty Studio" wide>
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0"><Nav /></div>
          <button
            type="button"
            onClick={() => setHelp(true)}
            className="inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-sm font-semibold text-muted-fg ring-1 ring-border hover:bg-surface hover:text-fg"
          >
            <Keyboard aria-hidden="true" className="size-4" />
            Shortcuts (?)
          </button>
        </div>
        {!canAct && (
          <p className="mb-4 rounded-2xl border border-warning-border/40 bg-warning-bg p-3 text-sm text-warning-fg">
            You can read the Studio. Approving, editing and rejecting need the faculty role.
          </p>
        )}
        {children}
      </Shell>
      {help && <ShortcutHelp onClose={() => setHelp(false)} />}
    </>
  );
}

/** The Faculty Studio's frame (§13): role-gated, wide, with its nav and shortcut help. */
export function StudioShell({ children }: { children: ReactNode }) {
  return (
    <Guarded>
      <Frame>{children}</Frame>
    </Guarded>
  );
}
