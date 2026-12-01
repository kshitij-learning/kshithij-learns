"use client";

import { useMutation } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { ErrorNote, Skeleton } from "@/components/student/States";
import { useTopics } from "@/components/student/StudentShell";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useApi, useMe } from "@/lib/api";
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
  if (!list.length) return <p className="text-muted-fg">No topics have questions yet.</p>;

  return (
    <section className="space-y-4">
      <h1 className="text-xl font-semibold">Choose a topic</h1>
      {me.data && <p className="sr-only">Signed in as a student (roles: {me.data.roles.join(", ")}).</p>}
      <Card className="flex flex-wrap items-center gap-2 text-sm">
        <label htmlFor="size">Chapter test size</label>
        <select
          id="size"
          value={size}
          onChange={(e) => setSize(Number(e.target.value))}
          className="rounded-md border border-border bg-bg px-2 py-1"
        >
          {SIZES.map((n) => (
            <option key={n} value={n}>
              {n} questions
            </option>
          ))}
        </select>
      </Card>
      {start.isError && <ErrorNote error={start.error} />}
      <ul className="space-y-2">
        {list.map((t) => (
          <li
            key={t.concept_id}
            className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-border p-3"
            style={{ marginLeft: `${Math.min(t.level - 1, 3)}rem` }}
          >
            <span>
              <span className={t.level <= 2 ? "font-semibold" : ""}>{t.name}</span>{" "}
              <span className="text-sm text-muted-fg">
                · {t.questions} {t.questions === 1 ? "question" : "questions"}
              </span>
            </span>
            <span className="flex gap-2">
              <Link
                href={`/app/practice/${encodeURIComponent(t.concept_id)}`}
                className="rounded-md bg-primary px-3 py-1.5 text-sm text-primary-fg"
              >
                Practise
              </Link>
              {t.level === 2 && (
                <Button variant="ghost" onClick={() => start.mutate(t.concept_id)} disabled={start.isPending}>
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
