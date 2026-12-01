import { MathText } from "@/components/Math";
import { Card as Box } from "@/components/ui/card";
import type { Answer, Card, FallbackCard, MisconceptionCard, SlipCard } from "@/lib/types";

import { WhyPanel } from "./WhyPanel";

function Field({ label, text }: { label: string; text: string }) {
  return (
    <div>
      <h3 className="text-sm font-semibold text-muted-fg">{label}</h3>
      <MathText text={text} className="block" />
    </div>
  );
}

function Hints({ hints }: { hints: MisconceptionCard["prereq_hints"] }) {
  if (!hints.length) return null;
  return (
    <div>
      <h3 className="text-sm font-semibold text-muted-fg">Worth revisiting</h3>
      <ul className="list-disc pl-5">
        {hints.map((h) => (
          <li key={h.concept_id}>
            <strong>{h.name}</strong>: <MathText text={h.why} />
          </li>
        ))}
      </ul>
    </div>
  );
}

function Misconception({ card }: { card: MisconceptionCard }) {
  return (
    <>
      <Field label="What you calculated" text={card.what_you_calculated} />
      <Field label="Why it felt right" text={card.why_it_felt_right} />
      <Field label="The belief behind it" text={card.root_belief} />
      <Field label="How to fix it" text={card.how_to_fix} />
      <Hints hints={card.prereq_hints} />
    </>
  );
}

function Slip({ card }: { card: SlipCard }) {
  return (
    <>
      <p className="text-sm">
        A slip, not a gap in understanding: <strong>{card.slip_pattern.name}</strong>.
      </p>
      <Field label="What happened" text={card.what_happened} />
      <Field label="The correct step" text={card.correct_step} />
    </>
  );
}

function Fallback({ card }: { card: FallbackCard }) {
  return (
    <>
      <div>
        <h3 className="text-sm font-semibold text-muted-fg">How to solve it</h3>
        <ol className="list-decimal space-y-1 pl-5">
          {card.solution_path.map((step, i) => (
            <li key={i}>
              <MathText text={step} />
            </li>
          ))}
        </ol>
      </div>
      {card.top_misconceptions.length > 0 && (
        <div>
          <h3 className="text-sm font-semibold text-muted-fg">Common mistakes here</h3>
          <ul className="list-disc pl-5">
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
    <section aria-label="Report card" data-card-type={card.card_type} className="space-y-3">
      <h2 className="text-lg font-semibold">{TITLES[card.card_type]}</h2>
      <p className="text-sm text-muted-fg">{card.concept_name}</p>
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
    return <Box>Answer saved. Marks and cards appear when you finish the test.</Box>;
  }
  return (
    <Box className="space-y-4">
      <p role="status" className={answer.is_correct ? "font-semibold text-success" : "font-semibold text-danger"}>
        {answer.is_correct ? "Correct" : "Not quite"}
        {answer.correct_answer && <span className="font-normal text-fg"> · Answer: {answer.correct_answer}</span>}
      </p>
      {answer.card && <CardBody card={answer.card} />}
    </Box>
  );
}
