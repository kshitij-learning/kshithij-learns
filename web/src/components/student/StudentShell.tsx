"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { FixtureBanner } from "@/components/FixtureBanner";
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
    { href: "/app", label: "Topics" },
    { href: "/app/progress", label: "Progress" },
  ];
  return (
    <nav aria-label="Student" className="mb-4 flex gap-2">
      {items.map((i) => (
        <Link
          key={i.href}
          href={i.href}
          aria-current={path === i.href ? "page" : undefined}
          className={cn(
            "rounded-md px-3 py-1.5 text-sm hover:bg-muted",
            path === i.href && "bg-muted font-medium",
          )}
        >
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
      className="fixed bottom-4 right-4 z-40 rounded-full bg-primary px-4 py-3 text-sm font-medium text-primary-fg shadow-lg"
    >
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
      <FixtureBanner version={topics.data?.content_version} />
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
