"use client";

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
  { href: "/studio", label: "Review queue" },
  { href: "/studio/manifest", label: "Manifest" },
  { href: "/studio/stats", label: "Stats" },
];

function Nav() {
  const path = usePathname();
  const current = (href: string) =>
    href === "/studio" ? path === "/studio" || path.startsWith("/studio/items") : path.startsWith(href);
  return (
    <nav aria-label="Studio" className="mb-4 flex gap-2">
      {NAV.map((i) => (
        <Link
          key={i.href}
          href={i.href}
          aria-current={current(i.href) ? "page" : undefined}
          className={cn("rounded-md px-3 py-1.5 text-sm hover:bg-muted", current(i.href) && "bg-muted font-medium")}
        >
          {i.label}
        </Link>
      ))}
    </nav>
  );
}

export function ShortcutHelp({ onClose }: { onClose: () => void }) {
  return (
    <div role="dialog" aria-modal="true" aria-label="Keyboard shortcuts" className="fixed inset-0 z-50 flex items-center justify-center bg-fg/40 p-4">
      <div className="w-full max-w-md rounded-lg border border-border bg-bg p-5 shadow-lg">
        <h2 className="mb-3 font-semibold">Keyboard shortcuts</h2>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          {SHORTCUTS.map((s) => (
            <div key={s.keys} className="contents">
              <dt>
                <kbd className="rounded border border-border bg-muted px-1.5 font-mono text-xs">{s.keys}</kbd>
              </dt>
              <dd className="text-muted-fg">
                {s.what}
                {s.where !== "both" && <span className="sr-only"> ({s.where === "queue" ? "queue" : "item"})</span>}
              </dd>
            </div>
          ))}
        </dl>
        <p className="mt-3 text-xs text-muted-fg">Shortcuts are off while you type in a field.</p>
        <button type="button" autoFocus onClick={onClose} className="mt-4 rounded-md px-3 py-1.5 text-sm hover:bg-muted">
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
          <Nav />
          <button type="button" onClick={() => setHelp(true)} className="text-sm text-muted-fg underline">
            Shortcuts (?)
          </button>
        </div>
        {!canAct && (
          <p className="mb-4 rounded-md border border-border bg-muted p-3 text-sm">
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
