"use client";

import { useQuery } from "@tanstack/react-query";
import { BookOpen, Sparkles, TrendingUp } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { FixtureBanner, isFixture } from "@/components/FixtureBanner";
import { Guarded } from "@/components/Guarded";
import { Shell } from "@/components/Shell";
import { useApi } from "@/lib/api";
import { unwrap } from "@/lib/errors";
import { cn } from "@/lib/cn";

import { TutorProvider, useTutor } from "@/components/tutor/TutorContext";
import { TutorPanel } from "@/components/tutor/TutorPanel";
import { useAuth } from "@/lib/auth";

import { OfflineBanner } from "./States";

export function useTopics() {
  const api = useApi();
  return useQuery({
    queryKey: ["topics"],
    queryFn: async () => (await unwrap(api.GET("/v1/topics"))).data,
    staleTime: 5 * 60_000,
  });
}

function Nav() {
  const path = usePathname();
  const items = [
    { href: "/app", label: "Topics", icon: BookOpen },
    { href: "/app/progress", label: "Progress", icon: TrendingUp },
  ];
  return (
    <nav aria-label="Student" className="mb-6 inline-flex gap-1 rounded-full bg-surface p-1 shadow-card ring-1 ring-border">
      {items.map((i) => (
        <Link
          key={i.href}
          href={i.href}
          aria-current={path === i.href ? "page" : undefined}
          className={cn(
            "inline-flex items-center gap-1.5 rounded-full px-4 py-1.5 text-sm font-semibold text-muted-fg transition hover:text-fg",
            path === i.href && "bg-primary text-primary-fg hover:text-primary-fg",
          )}
        >
          <i.icon aria-hidden="true" className="size-4" />
          {i.label}
        </Link>
      ))}
    </nav>
  );
}

function AskButton() {
  const { config } = useAuth();
  const { isOpen, open } = useTutor();
  if (!config.tutorEnabled || isOpen) return null;
  return (
    <button
      type="button"
      onClick={() => open()}
      className="fixed right-4 bottom-4 z-40 inline-flex items-center gap-2 rounded-full bg-ink px-5 py-3 text-sm font-bold text-ink-fg shadow-pop transition hover:-translate-y-0.5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
    >
      <Sparkles aria-hidden="true" className="size-4" />
      Ask the tutor
    </button>
  );
}

function Frame({ children }: { children: ReactNode }) {
  const topics = useTopics();
  const { config } = useAuth();
  return (
    <TutorProvider>
      <OfflineBanner />
      <FixtureBanner version={topics.data?.content_versions.find(isFixture)} />
      <Shell title="Practice">
        <Nav />
        {children}
      </Shell>
      <AskButton />
      {config.tutorEnabled && <TutorPanel />}
    </TutorProvider>
  );
}

/** Every student screen: signed in as a student, with the nav and the banners. */
export function StudentShell({ children }: { children: ReactNode }) {
  return (
    <Guarded>
      <Frame>{children}</Frame>
    </Guarded>
  );
}
