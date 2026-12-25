"use client";

import { Activity, BookOpen, Coins, GitBranch, ListChecks } from "lucide-react";
import type { ReactNode } from "react";

import { Guarded } from "@/components/Guarded";
import { type NavItem, NavTabs } from "@/components/NavTabs";
import { Shell } from "@/components/Shell";

const NAV: readonly NavItem[] = [
  { href: "/ops", label: "Status", icon: Activity },
  { href: "/ops/cost", label: "Cost", icon: Coins },
  { href: "/ops/decisions", label: "Decisions", icon: GitBranch },
  { href: "/ops/runs", label: "Runs", icon: ListChecks },
  { href: "/studio", label: "Studio", icon: BookOpen },
];

/** The Ops Console's frame (§13; B44): ops and admin only, read-mostly. */
export function OpsShell({ children }: { children: ReactNode }) {
  return (
    <Guarded>
      <Shell title="Ops Console" wide>
        <NavTabs label="Ops Console" items={NAV} />
        {children}
      </Shell>
    </Guarded>
  );
}
