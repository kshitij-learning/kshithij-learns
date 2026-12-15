"use client";

import { MathText } from "@/components/Math";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/cn";
import type { Question } from "@/lib/types";

export const NUMBER = /^-?[0-9]{1,12}(\.[0-9]{1,6})?$/; // the API's own format (AnswerIn)

export type Choice = { option_label: string } | { numeric_answer: string };

type Props = {
  question: Question;
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  // The right and the chosen option, once marked.
  correct?: string | null;
};

export function choiceOf(question: Question, value: string): Choice | null {
  if (question.question_type === "numeric") {
    const trimmed = value.trim();
    return NUMBER.test(trimmed) ? { numeric_answer: trimmed } : null;
  }
  return question.options.some((o) => o.label === value) ? { option_label: value } : null;
}

/** A question and its answer control: options as a radio group, or a number field. */
export function QuestionView({ question, value, onChange, disabled, correct }: Props) {
  const name = `q-${question.question_id}`;
  return (
    <div>
      <MathText text={question.text} className="block text-[1.05rem] leading-relaxed" />
      {question.question_type === "numeric" ? (
        <div className="mt-4 max-w-xs">
          <label className="mb-1.5 block text-sm font-bold" htmlFor={name}>
            Your answer (a number)
          </label>
          <Input
            id={name}
            inputMode="decimal"
            value={value}
            onChange={(e) => onChange(e.target.value)}
            disabled={disabled}
            aria-invalid={value.trim() !== "" && !NUMBER.test(value.trim())}
          />
          {value.trim() !== "" && !NUMBER.test(value.trim()) && (
            <p className="mt-1 text-sm text-danger">Enter a number, like 5 or -2.5.</p>
          )}
        </div>
      ) : (
        <fieldset className="mt-5 space-y-2.5" disabled={disabled}>
          <legend className="sr-only">Options</legend>
          {question.options.map((o) => (
            <label
              key={o.label}
              className={cn(
                "group relative flex cursor-pointer items-start gap-3 rounded-2xl border-2 border-border bg-surface p-3.5 transition",
                "hover:border-border-strong hover:bg-bg",
                "has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-ring",
                value === o.label && "border-primary bg-primary-soft/60 hover:border-primary hover:bg-primary-soft/60",
                correct === o.label && "border-success",
              )}
            >
              <input
                type="radio"
                name={name}
                value={o.label}
                checked={value === o.label}
                onChange={() => onChange(o.label)}
                className="absolute inset-0 size-full cursor-pointer appearance-none opacity-0"
              />
              <span
                className={cn(
                  "inline-block size-7 shrink-0 rounded-full bg-muted text-center text-sm leading-7 font-extrabold text-muted-fg transition",
                  value === o.label && "bg-primary text-primary-fg",
                )}
              >
                {o.label}
                <span className="text-[0px]">.</span>
              </span>
              <MathText text={o.text} className="pt-0.5" />
            </label>
          ))}
        </fieldset>
      )}
    </div>
  );
}
