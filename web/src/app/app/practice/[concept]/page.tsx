"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { AnswerBox } from "@/components/student/AnswerBox";
import { ProbePanel } from "@/components/student/ProbePanel";
import { ReportCard } from "@/components/student/ReportCard";
import { ErrorNote, Skeleton } from "@/components/student/States";
import { Button } from "@/components/ui/button";
import { useApi } from "@/lib/api";
import { unwrap } from "@/lib/errors";
import type { Answer } from "@/lib/types";

/** Practice by topic: a question, its mark and card, the probe, then the next question. */
export default function Practice() {
  const concept = decodeURIComponent(useParams<{ concept: string }>().concept);
  const api = useApi();
  const [round, setRound] = useState(0);
  const [answer, setAnswer] = useState<Answer | null>(null);
  const next = useQuery({
    queryKey: ["practice-next", concept, round],
    queryFn: async () =>
      (await unwrap(api.GET("/v1/practice/next", { params: { query: { concept_id: concept } } }))).data,
    staleTime: Infinity,
  });

  if (next.isPending) return <Skeleton lines={6} />;
  if (next.isError) return <ErrorNote error={next.error} />;
  const { question, seen_before, questions_in_topic } = next.data;
  const probe = answer?.card && "probe" in answer.card ? answer.card.probe : null;

  return (
    <section className="space-y-4">
      <p className="text-sm font-medium text-muted-fg">
        <Link href="/app" className="font-bold text-primary underline-offset-4 hover:underline">
          Topics
        </Link>{" "}
        · {questions_in_topic} questions in this topic{seen_before ? " · you have seen this one before" : ""}
      </p>
      {answer === null ? (
        <AnswerBox key={question.question_id + round} question={question} onAnswered={setAnswer} />
      ) : (
        <>
          <ReportCard answer={answer} />
          {probe && <ProbePanel answerId={answer.answer_id} probe={probe} />}
          <Button
            onClick={() => {
              setAnswer(null);
              setRound((r) => r + 1);
            }}
          >
            Next question
          </Button>
        </>
      )}
    </section>
  );
}
