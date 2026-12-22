"use client";

import Link from "next/link";

import { ErrorNote, Skeleton } from "@/components/student/States";
import { Pill } from "@/components/ui/pill";
import type { Release } from "@/lib/chapters";

import { useChapters } from "./chapters";

export function ReleaseState({ release }: { release: Release }) {
  if (release.served) return <Pill tone="lime">Live for students</Pill>;
  if (release.state === "published") return <Pill tone="violet">Published, not live</Pill>;
  return <Pill tone="amber">{release.item_id ? "Waiting for review" : "Draft"}</Pill>;
}

/** The Chapters tab (B47): every chapter of a locked subject and how far its build has got. */
export function ChaptersView() {
  const chapters = useChapters();
  return (
    <section className="space-y-4">
      <h1 className="text-2xl font-extrabold tracking-tight">Chapters</h1>
      <p className="text-sm text-muted-fg">
        Build a chapter from its mapped past questions to a published release. Only subjects with a locked concept graph
        are listed.
      </p>
      {chapters.isPending ? (
        <Skeleton lines={6} />
      ) : chapters.isError ? (
        <ErrorNote error={chapters.error} />
      ) : (
        <div className="overflow-x-auto rounded-3xl border border-border bg-surface p-2 shadow-card">
          <table className="w-full border-collapse text-sm">
            <caption className="sr-only">Chapters, the most past questions first</caption>
            <thead>
              <tr className="border-b border-border text-left text-xs uppercase tracking-wide text-muted-fg">
                {["Chapter", "Past questions", "Concepts", "Content approved", "Release"].map((h) => (
                  <th key={h} scope="col" className="p-2">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {chapters.data.length === 0 && (
                <tr>
                  <td colSpan={5} className="p-2 text-muted-fg">
                    No subject has a locked concept graph yet.
                  </td>
                </tr>
              )}
              {chapters.data.map((c) => (
                <tr key={c.chapter_id} data-testid="chapter-row" className="border-b border-border">
                  <td className="p-2 font-bold">
                    <Link
                      href={`/studio/chapters/${c.chapter_id}`}
                      className="text-primary underline-offset-2 hover:underline"
                    >
                      {c.name}
                    </Link>
                    <span className="block text-xs font-normal text-muted-fg">{c.subject}</span>
                  </td>
                  <td className="p-2">
                    {c.questions}
                    {c.awaiting_key > 0 && (
                      <span className="block text-xs text-muted-fg">{c.awaiting_key} more without an answer</span>
                    )}
                  </td>
                  <td className="p-2">{c.concepts}</td>
                  <td className="p-2">{Math.floor((100 * c.layers_approved) / c.layers_total)}%</td>
                  <td className="p-2">
                    {c.release ? (
                      <>
                        <ReleaseState release={c.release} />{" "}
                        <span className="text-xs text-muted-fg">{c.release.version_id}</span>
                        {c.live_version && !c.release.served && (
                          <span className="block text-xs text-muted-fg">Students have {c.live_version}</span>
                        )}
                      </>
                    ) : (
                      <span className="text-muted-fg">None</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
