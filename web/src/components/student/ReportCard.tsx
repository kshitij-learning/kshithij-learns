import {
  Calculator,
  CheckCircle2,
  Footprints,
  Lightbulb,
  ListChecks,
  type LucideIcon,
  MessageCircleQuestion,
  RotateCcw,
  Wrench,
  XCircle,
} from "lucide-react";

import { MathText } from "@/components/Math";
import { Card as Box } from "@/components/ui/card";
import { cn } from "@/lib/cn";
import type { Answer, Card, FallbackCard, MisconceptionCard, SlipCard } from "@/lib/types";

import { WhyPanel } from "./WhyPanel";

const LOOKS = {
  plain: { box: "", head: "text-primary" },
  belief: { box: "rounded-2xl bg-primary-soft p-4 text-primary-soft-fg", head: "text-primary-soft-fg" },
  fix: { box: "rounded-2xl bg-success-soft p-4 text-success-soft-fg", head: "text-success-soft-fg" },
} as const;

function Label({ icon: Icon, children, className }: { icon: LucideIcon; children: string; className?: string }) {
  return (
    <h3 className={cn("mb-1 flex items-center gap-1.5 text-xs font-extrabold tracking-wide text-primary uppercase", className)}>
      <Icon aria-hidden="true" className="size-4" />
      {children}
    </h3>
  );
}

function Field({
  label,
  text,
  icon,
  look = "plain",
}: {
  label: string;
  text: string;
  icon: LucideIcon;
  look?: keyof typeof LOOKS;
}) {
  return (
    <div className={LOOKS[look].box}>
      <Label icon={icon} className={LOOKS[look].head}>
        {label}
      </Label>
      <MathText text={text} className="block leading-relaxed" />
    </div>
  );
}

function Hints({ hints }: { hints: MisconceptionCard["prereq_hints"] }) {
  if (!hints.length) return null;
  return (
    <div>
      <Label icon={RotateCcw}>Worth revisiting</Label>
      <ul className="mt-2 space-y-2">
        {hints.map((h) => (
          <li key={h.concept_id} className="rounded-2xl border border-border bg-bg p-3 text-sm leading-relaxed">
            <strong className="font-bold">{h.name}</strong>: <MathText text={h.why} />
          </li>
        ))}
      </ul>
    </div>
  );
}

function Misconception({ card }: { card: MisconceptionCard }) {
  return (
    <>
      <Field label="What you calculated" text={card.what_you_calculated} icon={Calculator} />
      <Field label="Why this mistake happens" text={card.why_it_felt_right} icon={MessageCircleQuestion} />
      <Field label="The belief behind it" text={card.root_belief} icon={Lightbulb} look="belief" />
      <Field label="How to fix it" text={card.how_to_fix} icon={Wrench} look="fix" />
      <Hints hints={card.prereq_hints} />
    </>
  );
}

function Slip({ card }: { card: SlipCard }) {
  return (
    <>
      <p className="rounded-2xl bg-warning-bg p-3 text-sm text-warning-fg">
        A slip, not a gap in understanding: <strong>{card.slip_pattern.name}</strong>.
      </p>
      <Field label="What happened" text={card.what_happened} icon={Footprints} />
      <Field label="The correct step" text={card.correct_step} icon={Wrench} look="fix" />
    </>
  );
}

function Fallback({ card }: { card: FallbackCard }) {
  // Cards compiled before B48 hold only the mistakes; later ones say what to remember instead.
  const ideas = card.top_misconceptions.flatMap((m) => (m.correct_idea ? [{ ...m, text: m.correct_idea }] : []));
  return (
    <>
      <div>
        <Label icon={ListChecks}>How to solve it</Label>
        <ol className="mt-2 space-y-2">
          {card.solution_path.map((step, i) => (
            <li key={i} className="flex gap-3 leading-relaxed">
              <span
                aria-hidden="true"
                className="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full bg-primary-soft text-xs font-extrabold text-primary-soft-fg"
              >
                {i + 1}
              </span>
              <MathText text={step} />
            </li>
          ))}
        </ol>
      </div>
      {ideas.length > 0 && (
        <div className="rounded-2xl bg-success-soft p-4 text-success-soft-fg">
          <Label icon={Lightbulb} className="text-success-soft-fg">
            Keep in mind
          </Label>
          <ul className="list-disc space-y-1 pl-5 leading-relaxed">
            {ideas.map((m) => (
              <li key={m.misconception_id}>
                <MathText text={m.text} />
              </li>
            ))}
          </ul>
        </div>
      )}
      {ideas.length === 0 && card.top_misconceptions.length > 0 && (
        <div className="rounded-2xl bg-danger-soft p-4 text-danger-soft-fg">
          <Label icon={XCircle} className="text-danger-soft-fg">
            Common mistakes here
          </Label>
          <ul className="list-disc space-y-1 pl-5 leading-relaxed">
            {card.top_misconceptions.map((m) => (
              <li key={m.misconception_id}>
                <MathText text={m.statement} />
              </li>
            ))}
          </ul>
        </div>
      )}
      <Hints hints={card.prereq_hints} />
    </>
  );
}

const TITLES: Record<Card["card_type"], string> = {
  misconception: "The belief behind this answer",
  execution_slip: "A slip in working",
  concept_fallback: "Let's go through this one",
};

export function CardBody({ card }: { card: Card }) {
  return (
    <section aria-label="Report card" data-card-type={card.card_type} className="space-y-4">
      <div>
        <h2 className="text-xl font-extrabold tracking-tight sm:text-2xl">{TITLES[card.card_type]}</h2>
        <p className="mt-1 text-sm font-medium text-muted-fg">{card.concept_name}</p>
      </div>
      {card.card_type === "misconception" && <Misconception card={card} />}
      {card.card_type === "execution_slip" && <Slip card={card} />}
      {card.card_type === "concept_fallback" && <Fallback card={card} />}
      <WhyPanel provenance={card.provenance} />
    </section>
  );
}

/** The marked answer: correct with its key, or wrong with its card (C4: never nothing). */
export function ReportCard({ answer }: { answer: Answer }) {
  if (answer.is_correct === null) {
    return <Box className="text-muted-fg">Answer saved. Marks and cards appear when you finish the test.</Box>;
  }
  return (
    <Box className="space-y-5">
      <p role="status" className="flex flex-wrap items-center gap-2">
        <span
          className={cn(
            "inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-sm font-extrabold",
            answer.is_correct ? "bg-success-soft text-success-soft-fg" : "bg-danger-soft text-danger-soft-fg",
          )}
        >
          {answer.is_correct ? (
            <CheckCircle2 aria-hidden="true" className="size-4" />
          ) : (
            <XCircle aria-hidden="true" className="size-4" />
          )}
          {answer.is_correct ? "Correct" : "Not quite"}
        </span>
        {answer.correct_answer && (
          <>
            <span className="sr-only"> · </span>
            <span className="rounded-full bg-muted px-3 py-1 text-sm font-semibold text-fg">Answer: {answer.correct_answer}</span>
          </>
        )}
      </p>
      {answer.card && <CardBody card={answer.card} />}
    </Box>
  );
}
