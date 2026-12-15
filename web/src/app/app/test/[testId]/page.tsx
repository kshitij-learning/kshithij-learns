"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";

import { AnswerBox } from "@/components/student/AnswerBox";
import { ReportCard } from "@/components/student/ReportCard";
import { ErrorNote, Skeleton } from "@/components/student/States";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useApi } from "@/lib/api";
import { unwrap } from "@/lib/errors";
import type { ChapterTest } from "@/lib/types";

function Finished({ test }: { test: ChapterTest }) {
  const result = test.result;
  return (
    <section className="space-y-4">
      <Card className="bg-ink text-ink-fg">
        <h1 className="text-2xl font-extrabold tracking-tight">Chapter test finished</h1>
        {result && (
          <p role="status" className="mt-2 text-lg">
            You got <strong className="text-3xl font-extrabold">{result.correct}</strong> of {result.total} right (
            {result.answered} answered).
          </p>
        )}
      </Card>
      {test.answers.map((a, i) => (
        <div key={a.answer_id} className="space-y-1">
          <p className="text-sm font-semibold text-muted-fg">
            Answer {i + 1} ·{" "}
            <Link className="font-bold text-primary underline-offset-4 hover:underline" href={`/app/report/${a.answer_id}`}>
              open report
            </Link>
          </p>
          <ReportCard answer={a} />
        </div>
      ))}
    </section>
  );
}

/** A chapter test: questions in order with no marks, then finish to see the score and every
 * card. It resumes where it was left after a reload. */
export default function ChapterTestPage() {
  const testId = useParams<{ testId: string }>().testId;
  const api = useApi();
  const client = useQueryClient();
  const test = useQuery({
    queryKey: ["test", testId],
    queryFn: async () =>
      (await unwrap(api.GET("/v1/chapter-tests/{test_id}", { params: { path: { test_id: testId } } }))).data,
  });
  const finish = useMutation({
    mutationFn: async () =>
      (await unwrap(api.POST("/v1/chapter-tests/{test_id}/finish", { params: { path: { test_id: testId } } })))
        .data,
    onSuccess: (data) => client.setQueryData(["test", testId], data),
  });

  if (test.isPending) return <Skeleton lines={6} />;
  if (test.isError) return <ErrorNote error={test.error} />;
  if (test.data.finished_at) return <Finished test={test.data} />;

  const questions = test.data.questions;
  const done = questions.filter((q) => q.answered).length;
  const current = questions.find((q) => !q.answered);
  return (
    <section className="space-y-4">
      <div className="h-2 overflow-hidden rounded-full bg-muted" aria-hidden="true">
        <div className="h-2 rounded-full bg-primary transition-[width] duration-500" style={{ width: `${(done / Math.max(questions.length, 1)) * 100}%` }} />
      </div>
      <p className="text-sm font-medium text-muted-fg" aria-live="polite">
        Chapter test · question {Math.min(done + 1, questions.length)} of {questions.length} · marks appear
        when you finish
      </p>
      {current ? (
        <AnswerBox
          key={current.question.question_id}
          question={current.question}
          testId={testId}
          onAnswered={() => void test.refetch()}
        />
      ) : (
        <Card>All questions answered.</Card>
      )}
      {finish.isError && <ErrorNote error={finish.error} />}
      <Button variant={current ? "ghost" : "primary"} onClick={() => finish.mutate()} disabled={finish.isPending}>
        Finish test{current ? ` now (${questions.length - done} unanswered)` : ""}
      </Button>
    </section>
  );
}
