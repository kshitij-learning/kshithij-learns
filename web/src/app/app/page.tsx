"use client";

import { useMutation } from "@tanstack/react-query";
import { ClipboardCheck, Play } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { ErrorNote, Skeleton } from "@/components/student/States";
import { useTopics } from "@/components/student/StudentShell";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useApi, useMe } from "@/lib/api";
import { cn } from "@/lib/cn";
import { idempotencyKey, unwrap } from "@/lib/errors";

const SIZES = [5, 10, 20];

/** Topics to practise, and chapter tests (§3 "practice by topic", "chapter test"). */
export default function Topics() {
  const topics = useTopics();
  const me = useMe();
  const api = useApi();
  const router = useRouter();
  const [size, setSize] = useState(10);
  const start = useMutation({
    mutationFn: async (chapter: string) =>
      (
        await unwrap(
          api.POST("/v1/chapter-tests", {
            params: { header: { "idempotency-key": idempotencyKey() } },
            body: { chapter_id: chapter, size },
          }),
        )
      ).data,
    onSuccess: (test) => router.push(`/app/test/${test.test_id}`),
  });

  if (topics.isPending) return <Skeleton lines={5} />;
  if (topics.isError) return <ErrorNote error={topics.error} />;
  const list = topics.data.topics;
  if (!list.length) {
    return (
      <p className="rounded-3xl border border-dashed border-border-strong bg-surface p-6 text-center text-muted-fg">
        No topics have questions yet.
      </p>
    );
  }

  return (
    <section className="space-y-5">
      <h1 className="text-2xl font-extrabold tracking-tight sm:text-3xl">Choose a topic</h1>
      {me.data && <p className="sr-only">Signed in as a student (roles: {me.data.roles.join(", ")}).</p>}
      <Card className="flex flex-wrap items-center gap-3 bg-ink py-4 text-sm text-ink-fg sm:py-4">
        <ClipboardCheck aria-hidden="true" className="size-5" />
        <label htmlFor="size" className="font-bold">
          Chapter test size
        </label>
        <select
          id="size"
          value={size}
          onChange={(e) => setSize(Number(e.target.value))}
          className="rounded-full border-0 bg-surface px-3 py-1.5 font-bold text-fg focus-visible:outline-2 focus-visible:outline-ring"
        >
          {SIZES.map((n) => (
            <option key={n} value={n}>
              {n} questions
            </option>
          ))}
        </select>
      </Card>
      {start.isError && <ErrorNote error={start.error} />}
      <ul className="space-y-2.5">
        {list.map((t) => (
          <li
            key={t.concept_id}
            className={cn(
              "animate-rise flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-border bg-surface p-4 transition hover:border-border-strong hover:shadow-card",
              t.level <= 2 && "border-l-4 border-l-primary",
            )}
            style={{ marginLeft: `${Math.min(t.level - 1, 3)}rem` }}
          >
            <span className="min-w-0">
              <span className={t.level <= 2 ? "font-extrabold" : "font-semibold"}>{t.name}</span>{" "}
              <span className="text-sm font-medium text-muted-fg">
                · {t.questions} {t.questions === 1 ? "question" : "questions"}
              </span>
            </span>
            <span className="flex gap-2">
              <Link
                href={`/app/practice/${encodeURIComponent(t.concept_id)}`}
                className="inline-flex items-center gap-1.5 rounded-full bg-primary px-4 py-1.5 text-sm font-bold text-primary-fg transition hover:bg-primary-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
              >
                <Play aria-hidden="true" className="size-3.5 fill-current" />
                Practise
              </Link>
              {t.level === 2 && (
                <Button variant="soft" onClick={() => start.mutate(t.concept_id)} disabled={start.isPending} className="h-auto py-1.5">
                  Chapter test
                </Button>
              )}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
