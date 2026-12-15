"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useApi } from "@/lib/api";
import { idempotencyKey, message, unwrap, withRetry } from "@/lib/errors";
import { useOnline } from "@/lib/online";
import type { Answer, Question } from "@/lib/types";

import { choiceOf, QuestionView } from "./QuestionView";

type Props = {
  question: Question;
  testId?: string;
  onAnswered: (answer: Answer) => void;
};

/** One attempt at a question. The Idempotency-Key is fixed for the attempt, so a retry
 * after a dropped connection never records the answer twice (B42 decision 3). */
export function AnswerBox({ question, testId, onAnswered }: Props) {
  const api = useApi();
  const online = useOnline();
  const [value, setValue] = useState("");
  const [key] = useState(idempotencyKey);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const choice = choiceOf(question, value);

  async function submit() {
    if (!choice) return;
    setBusy(true);
    setError(null);
    try {
      const { data } = await withRetry(() =>
        unwrap(
          api.POST("/v1/answers", {
            params: { header: { "idempotency-key": key } },
            body: { question_id: question.question_id, chapter_test_id: testId ?? null, ...choice },
          }),
        ),
      );
      onAnswered(data);
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="space-y-4" data-question-id={question.question_id} data-question-type={question.question_type}>
      <QuestionView question={question} value={value} onChange={setValue} disabled={busy} />
      <Button onClick={() => void submit()} disabled={!choice || busy || !online} className="w-full sm:w-auto sm:px-8">
        {busy ? "Sending…" : "Submit"}
      </Button>
      {!online && <p className="text-sm text-muted-fg">Reconnect to submit.</p>}
      {error && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </Card>
  );
}
